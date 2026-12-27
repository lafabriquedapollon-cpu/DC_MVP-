# ==============================================================================
# FICHIER 2 : backend/services/document_factory.py (Version SaaS Multi-Tenant)
# ==============================================================================
import os
import logging
import uuid
from datetime import datetime, date
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.services.generators.ordonnance_gen import OrdonnanceGenerator
from backend.services.generators.certificat_gen import CertificatGenerator
from backend.services.generators.tenant_aware_accounting_gen import TenantAwareAccountingGenerator
from backend.services.generators.libre_gen import LibreGenerator
from backend.services.generators.bilan_ortho_gen import BilanOrthoPDFGenerator
from backend.services.generators.installment_gen import generate_installment_plan
from backend.services.archive_service import ArchiveService
from backend.services.certificate_payload_policy import normalize_and_validate_certificate_data
from backend.services.document_provenance_context import effective_document_practitioner_id
from backend.services.honoraires_contract import validate_honoraires_document_data
from backend.services.cephalo_pdf_projection import build_cephalo_pdf_projection

logger = logging.getLogger(__name__)

class DocumentFactory:
    """
    Façade S.O.L.I.D. révisée pour l'architecture SaaS Multi-Tenant.
    """

    def __init__(self, output_dir="static/documents", static_dir="static"):
        self.output_dir = output_dir
        self.static_dir = static_dir
        os.makedirs(self.output_dir, exist_ok=True)

        # Générateurs PDF réellement utilisés par les routes produit.
        self.ord_gen = OrdonnanceGenerator(self.output_dir)
        self.cert_gen = CertificatGenerator(self.output_dir)
        self.acc_gen = TenantAwareAccountingGenerator(self.output_dir)
        self.libre_gen = LibreGenerator(self.output_dir)
        self.ceph_gen = BilanOrthoPDFGenerator(self.output_dir)

    def _get_cabinet_config(self, user_id: int, db: Session) -> models.CabinetConfig:
        """Récupère la config du cabinet — filtre sur l'employeur (isolation multi-tenant)."""
        user = db.query(models.User).filter(models.User.id == user_id).first()
        employer_id = user.get_employer_id() if user else user_id
        config = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == employer_id).first()
        if not config:
            raise ValueError(f"Cabinet non configuré pour l'employeur {employer_id}")
        return config

    def _build_output_path(self, patient, doc_type: str) -> str:
        """Construit le chemin de sortie pour le PDF."""
        now = datetime.now()
        year_month = now.strftime('%Y/%m')
        save_dir = os.path.join(self.output_dir, year_month)
        os.makedirs(save_dir, exist_ok=True)
        safe_name = f"{patient.nom.upper()}_{patient.prenom.capitalize()}".replace(" ", "_")
        timestamp = now.strftime('%Y%m%d_%H%M%S')
        return os.path.join(save_dir, f"{doc_type.upper()}_{safe_name}_{timestamp}.pdf")

    def _calculate_age(self, born):
        """Calcule l'âge à partir de la date de naissance."""
        if not born: return 0
        today = date.today()
        birth = born.date() if hasattr(born, 'date') else born
        return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))

    def _create_settings_preview_ordonnance(self, patient, data, db: Session, user_id: int, custom_config: dict):
        """Génère un PDF de preview Settings dans un espace isolé et borné par utilisateur."""
        preview_root = os.path.join(self.output_dir, ".previews", "settings_branding", str(user_id or "anonymous"))
        os.makedirs(preview_root, exist_ok=True)

        for root, _, files in os.walk(preview_root):
            for filename in files:
                if filename.lower().endswith(".pdf"):
                    try:
                        os.remove(os.path.join(root, filename))
                    except OSError as exc:
                        logger.warning("Impossible de nettoyer un ancien preview Settings %s: %s", filename, exc)

        preview_config = dict(custom_config or {})
        preview_config.pop("settings_preview", None)
        preview_generator = OrdonnanceGenerator(preview_root)
        return preview_generator.generate(patient, data, db=db, user_id=user_id, custom_config=preview_config)

    def create_ordonnance(self, patient, data, db: Session = None, user_id: int = None, custom_config: dict = None):
        if custom_config and custom_config.get("settings_preview"):
            return self._create_settings_preview_ordonnance(patient, data, db, user_id, custom_config)
        render_user_id = effective_document_practitioner_id(user_id)
        return self.ord_gen.generate(patient, data, db=db, user_id=render_user_id, custom_config=custom_config)

    def create_certificat(self, patient, data, db: Session = None, user_id: int = None):
        validated_data = normalize_and_validate_certificate_data(data)
        render_user_id = effective_document_practitioner_id(user_id)
        return self.cert_gen.generate(patient, validated_data, db=db, user_id=render_user_id)

    def create_note_honoraires(self, patient, data, db: Session = None, user_id: int = None):
        validated_data = validate_honoraires_document_data(data)
        facture_seq = getattr(validated_data, 'facture_numero', None)
        render_user_id = effective_document_practitioner_id(user_id)
        return self.acc_gen.generate_note(patient, validated_data, facture_number=facture_seq, db=db, user_id=render_user_id)

    def create_devis(self, patient, data, db: Session = None, user_id: int = None):
        devis_seq = getattr(data, 'devis_numero', None)
        render_user_id = effective_document_practitioner_id(user_id)
        return self.acc_gen.generate_devis(patient, data, document_number=devis_seq, db=db, user_id=render_user_id)

    def create_document_libre(self, patient, data, db: Session = None, user_id: int = None):
        render_user_id = effective_document_practitioner_id(user_id)
        return self.libre_gen.generate(patient, data, db=db, user_id=render_user_id)

    def create_cephalo_report(self, patient, analysis, db: Session = None, user_id: int = None, *, bound_manual_source=None, compact_com_prebilan=False):
        """Generate a cephalometric PDF strictly from backend scientific authority."""
        try:
            cabinet, user = None, None
            render_user_id = effective_document_practitioner_id(user_id)
            if db and render_user_id:
                cabinet = self._get_cabinet_config(render_user_id, db)
                user = db.query(models.User).filter(models.User.id == render_user_id).first()

            results_dict = analysis.results if hasattr(analysis, 'results') else analysis.get('results', analysis)
            analysis_id = getattr(analysis, 'id', None)
            if analysis_id is None and isinstance(analysis, dict):
                analysis_id = analysis.get('id')
            patient_id = getattr(patient, 'id', None)

            # R17: build authority before Pydantic legacy compatibility filtering.
            # The projection ignores ai_diagnostic/ai_narrative/clinical_data as
            # clinical authorities, so client-injected legacy values cannot alter it.
            projection = build_cephalo_pdf_projection(
                patient_id=patient_id,
                analysis_id=analysis_id,
                angles_data=results_dict,
            )

            radio_image_path = getattr(analysis, 'image_path', getattr(analysis, 'image_original_path', None))
            if isinstance(analysis, dict):
                radio_image_path = analysis.get('image_path') or analysis.get('image_original_path')

            is_pre_bilan = analysis.get("_is_pre_bilan", False) if isinstance(analysis, dict) else False
            validation_warnings = analysis.get("_validation_warnings", []) if isinstance(analysis, dict) else []

            # Only the typed backend projection is allowed to supply clinical
            # authority to the PDF. Stored/client narrative dictionaries can
            # contain free-form legacy keys (analyse_dentaire/is_fallback)
            # incompatible with the strict DiagnosticSLM display-only DTO.
            # Do not silently turn those keys into validated clinical claims.
            # Keep the archive payload/digest unchanged: this copy is solely
            # for the legacy view-model required by the report renderer.
            display_results = dict(results_dict)
            display_results.pop("ai_diagnostic", None)
            display_results.pop("ai_narrative", None)
            vm = schemas.CephaloViewModel(
                patient_nom=patient.nom,
                patient_prenom=patient.prenom,
                patient_age=str(self._calculate_age(patient.date_naissance)),
                patient_id=patient_id,
                analysis=schemas.CephaloAnalysisResult.model_validate(display_results),
                cabinet_config={
                    # The same already-authorized cabinet's document presentation settings.
                    # No additional lookup, tenant change, or scientific authority.
                    **({key: getattr(cabinet, key) for key in (
                        "selected_template", "font_fr", "font_ar", "accent_color",
                        "nom_cabinet", "nom_praticien", "nom_praticien_ar",
                        "header_lines_fr", "header_lines_ar", "header_customized",
                        "specialty_ids", "custom_specialty_fr", "custom_specialty_ar",
                        "footer_address", "footer_phones",
                        "header_scale", "header_font_scale", "header_logo_scale", "header_line_height",
                        "header_logo_offset_x", "header_logo_offset_y",
                        "footer_font_scale", "footer_qr_scale", "footer_line_height",
                        "qr_code_type", "qr_code_value", "qr_code_label",
                        "qr_code_offset_x", "qr_code_offset_y",
                        "watermark_enabled", "watermark_opacity", "letterhead_path", "use_letterhead", "hide_header", "hide_footer",
                    )} if cabinet else {}),
                    "primary_color": cabinet.primary_color if cabinet else "#1A365D",
                    "secondary_color": cabinet.secondary_color if cabinet else "#64748B",
                    "logo_path": cabinet.logo_path if cabinet else None,
                    "margin_top": cabinet.margin_top if cabinet else 4.5,
                    "margin_bottom": cabinet.margin_bottom if cabinet else 3.5,
                    "qr_code_style": cabinet.qr_code_style if cabinet else "dots",
                    "qr_code_color": cabinet.qr_code_color if cabinet else None,
                    "qr_code_enabled": cabinet.qr_code_enabled if cabinet else False
                },
                doctor_name=(user.nom_complet if user.nom_complet.startswith("Dr") else f"Dr. {user.nom_complet}") if user and user.nom_complet else None,
                radio_image_path=radio_image_path,
                is_pre_bilan=is_pre_bilan,
                validation_warnings=validation_warnings
            )
            if compact_com_prebilan and bound_manual_source is None:
                raise ValueError("Observations enregistrées requises pour le pré-bilan COM compact.")
            if bound_manual_source is not None:
                # The product route binds the persisted study before requesting presentation.
                from backend.services.cephalo_bound_manual_source import prepare_bound_manual_source
                if not isinstance(bound_manual_source, tuple) or len(bound_manual_source) != 2 or not isinstance(bound_manual_source[0], models.CephaloAnalysis):
                    raise ValueError("Source persistée de pré-bilan obligatoire.")
                selected, expected_revision = bound_manual_source
                if is_pre_bilan is not True:
                    raise ValueError("Observations manuelles réservées au pré-bilan.")
                # A complete authoritative document must keep its established
                # rendering; never append an unvalidated manual claim to it.
                if projection.get("document_state") == "COMPLETE" and projection.get("clinical_validation_available") is True:
                    if compact_com_prebilan:
                        raise ValueError("Format COM compact réservé au pré-bilan non validé.")
                    return self.ceph_gen.generate(vm, projection=projection)
                manual_draft = prepare_bound_manual_source(
                    selected=selected, expected_revision=expected_revision,
                    patient_id=patient_id, analysis_id=analysis_id,
                    results=results_dict, projection=projection, is_pre_bilan=is_pre_bilan,
                )
                if compact_com_prebilan:
                    from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY
                    stored = selected.angles_data
                    geometry = {
                        "patient_id": patient_id, "analysis_id": analysis_id,
                        "case_id": stored[EVIDENCE_GRAPH_KEY].get("case_id"),
                        "revision": expected_revision, "angles_data": stored,
                    }
                    return self.ceph_gen.generate(vm, projection=projection,
                        manual_observation_draft=manual_draft, com_geometry_draft=geometry,
                        compact_com_prebilan=True)
                return self.ceph_gen.generate(vm, projection=projection, manual_observation_draft=manual_draft)
            return self.ceph_gen.generate(vm, projection=projection)
        except Exception as e:
            logger.error(f"Erreur rapport céphalo: {e}")
            raise

    def create_installment_plan(self, db: Session, plan_id: int, user_id: int, archive: bool = True) -> dict:
        actor = db.query(models.User).filter(models.User.id == user_id).first()
        if not actor:
            raise ValueError("Utilisateur introuvable")

        plan = db.query(models.InstallmentPlan).filter(models.InstallmentPlan.id == plan_id).first()
        if not plan:
            raise ValueError("Plan introuvable")

        patient = plan.patient
        if not patient or patient.employer_id != actor.get_employer_id():
            raise ValueError("Accès refusé: le plan n'appartient pas au cabinet de l'utilisateur")

        config = self._get_cabinet_config(user_id, db)
        filepath = generate_installment_plan(plan, patient, config, self.output_dir)
        filename = os.path.basename(filepath)

        if not archive:
            return {
                "url": f"/static/documents/{filename}",
                "archive_id": None,
                "filename": filename
            }

        with open(filepath, "rb") as handle:
            file_content = handle.read()

        archive_obj, _ = ArchiveService(db).archive_document(
            patient_id=patient.id,
            file_content=file_content,
            filename=filename,
            doc_type=models.DocumentType.AUTRE,
            uploaded_by_id=user_id,
            title=f"Échéancier - {plan.title}",
            tags=["ECHEANCIER"],
            clinical_data={"kind": "ECHEANCIER", "plan_id": plan.id},
            is_accounted=False,
            is_collected=False,
        )

        return {
            "url": f"/static/documents/{filename}",
            "archive_id": archive_obj.id,
            "filename": filename
        }
