import os
import logging
from typing import Optional, Any
from datetime import datetime
from secrets import token_hex
from xml.sax.saxutils import escape
from jinja2 import Environment, FileSystemLoader, select_autoescape

from backend.services.base_template import BaseTemplate
from backend import schemas

import importlib.util

WEASYPRINT_AVAILABLE = importlib.util.find_spec("weasyprint") is not None
logger = logging.getLogger(__name__)


class BilanOrthoPDFGenerator(BaseTemplate):
    """Render the R17 renderer-neutral cephalometric document projection.

    No diagnosis, indication, technique, treatment, calculability or R13/R14
    decision is derived here. HTML and ReportLab consume the exact same model.
    """

    def __init__(self, output_dir="static/reports"):
        super().__init__()
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.jinja_env = Environment(
            loader=FileSystemLoader(os.path.join(base_dir, "templates")),
            autoescape=select_autoescape(enabled_extensions=("html", "xml"), default_for_string=True),
        )

    def generate(
        self,
        vm: schemas.CephaloViewModel,
        filename: Optional[str] = None,
        *,
        projection: Optional[dict[str, Any]] = None,
        manual_observation_draft: Optional[dict[str, Any]] = None,
        com_geometry_draft: Optional[dict[str, Any]] = None,
        compact_com_prebilan: bool = False,
    ):
        if not filename:
            date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            identity = ("_ETUDE_" + str(projection["analysis_id"])) if projection and isinstance(projection.get("analysis_id"), int) else ""
            version = ("_REV_" + str(projection["analysis_revision"])) if projection and isinstance(projection.get("analysis_revision"), int) else ""
            filename = f"BILAN_ORTHO_{vm.patient_nom.upper()}{identity}{version}_{date_str}_{token_hex(6)}.pdf"
        file_path = os.path.join(self.output_dir, filename)

        # Fail closed even for non-product direct calls: absence of the backend
        # projection is represented explicitly rather than reconstructed from vm.
        document = projection or {
            "contract_version": "CEPHALO_PDF_PROJECTION_V1",
            "document_state": "INCOMPLETE",
            "authority": "BACKEND_TYPED_EVIDENCE_AND_R15_STUDIO",
            "active_runtime_chain_verified": False,
            "evidence_graph_present": False,
            "measurements": [],
            "stages": [],
            "blocking_gates": ["authoritative_pdf_projection_missing"],
            "clinical_validation_available": False,
            "clinical_validation_reason": "Projection clinique autoritaire indisponible.",
        }

        # Use the same canonical PDF design engine as the other cabinet documents.
        # The authoritative projection and its completeness gate are unchanged.
        groups = None
        raw_com_rows = None
        if manual_observation_draft is not None:
            from backend.services.cephalo_manual_draft import manual_draft_groups
            groups = manual_draft_groups(manual_observation_draft, patient_id=vm.patient_id,
                is_pre_bilan=vm.is_pre_bilan, projection=document)
        if com_geometry_draft is not None:
            from backend.services.cephalo_com_raw_draft import com_raw_draft_rows
            raw_com_rows = com_raw_draft_rows(com_geometry_draft, patient_id=vm.patient_id,
                is_pre_bilan=vm.is_pre_bilan, projection=document)
        if compact_com_prebilan:
            # Explicit presentation-only mode. The canonical projection is
            # unchanged, and the compact geometry must agree with that projection.
            if vm.is_pre_bilan is not True or document.get("document_state") != "INCOMPLETE" or document.get("clinical_validation_available") is not False or document.get("active_runtime_chain_verified") is not True or type(document.get("analysis_revision")) is not int or document["analysis_revision"] <= 0 or raw_com_rows is None:
                raise ValueError("Format COM compact réservé à un pré-bilan de chaîne vérifiée, non validé.")
            canonical = {r["canonical_measurement_id"]:r for r in document.get("canonical_measurements",[])}
            for row in raw_com_rows:
                matching = canonical.get(row["canonical_measurement_id"])
                if matching is None:
                    if row["availability_status"] != "MISSING" or row["value"] is not None:
                        raise ValueError("Mesure COM non concordante avec la projection.")
                elif any(row[key] != matching.get(key) for key in ("value","unit","availability_status","measurement_refs")):
                    raise ValueError("Mesure COM non concordante avec la projection.")
        if groups is not None or raw_com_rows is not None:
            return self._generate_reportlab(vm, file_path, projection=document, manual_draft_groups=groups,
                raw_com_rows=raw_com_rows, compact_com_prebilan=compact_com_prebilan)
        return self._generate_reportlab(vm, file_path, projection=document)

    @staticmethod
    def _measurement_display(row: dict[str, Any]) -> dict[str, str]:
        status = str(row.get("availability_status") or "NOT_COMPUTABLE")
        value = row.get("value")
        unit = str(row.get("unit") or "")
        if status != "AVAILABLE" or value is None:
            displayed = status
        else:
            displayed = f"{value:g} {unit}".strip() if isinstance(value, (int, float)) else f"{value} {unit}".strip()
        return {
            "measurement_id": str(row.get("measurement_id") or "mesure inconnue"),
            "value": displayed,
            "availability_status": status,
            "method": f"{row.get('method_id') or 'N/A'} v{row.get('method_version') or 'N/A'}",
            "source": str(row.get("scientific_source") or "N/A"),
            "calibration": str(row.get("calibration_ref") or ("requise / absente" if row.get("requires_calibration") else "non requise")),
        }

    @staticmethod
    def _protocol_row_display(row: dict[str, Any]) -> dict[str, str]:
        status=str(row.get("availability_status") or "NOT_COMPUTABLE")
        value=row.get("value") if status=="AVAILABLE" else None
        unit=str(row.get("unit") or "")
        reference=row.get("historical_reference")
        delta=row.get("reference_delta")
        def show(number):
            return f"{number:g}" if isinstance(number,(int,float)) else "?"
        interpretation = str(row.get("interpretation_status") or "")
        if interpretation == "REFERENCE_DISPLAY_ONLY_NO_CLASSIFICATION":
            interpretation = "Référence historique — aucune classification clinique"
        return {
            "canonical_measurement_id":str(row.get("canonical_measurement_id") or ""),
            "label":str(row.get("label") or row.get("canonical_measurement_id") or "Mesure"),
            "layer":str(row.get("layer") or ""),
            "value":f"{show(value)} {unit}".strip() if value is not None else "Non calculable",
            "reference":f"{show(reference)} {unit}".strip() if reference is not None else "?",
            "delta":f"{show(delta)} {unit}".strip() if delta is not None else "?",
            "reference_authority":str(row.get("reference_authority") or ""),
            "interpretation_status":interpretation,
        }

    def _shared_context(self, vm: schemas.CephaloViewModel, projection: dict[str, Any]) -> dict[str, Any]:
        config = vm.cabinet_config or {}
        measurements = [self._measurement_display(row) for row in projection.get("measurements", [])]
        protocol_profiles = dict(projection.get("protocol_profiles") or {})
        steiner_profile = dict(protocol_profiles.get("steiner") or {})
        steiner_rows = [self._protocol_row_display(row) for row in steiner_profile.get("rows", [])]
        tweed_merrifield_profile = dict(protocol_profiles.get("tweed_merrifield") or {})
        tweed_merrifield_rows = []
        for row in tweed_merrifield_profile.get("rows", []):
            value = row.get("value")
            unit = str(row.get("unit") or "")
            tweed_merrifield_rows.append({
                "label": str(row.get("label") or row.get("canonical_measurement_id") or "Mesure"),
                "value": f"{value:g} {unit}".strip() if isinstance(value, (int, float)) else "Non calculable",
                "profile_section": str(row.get("profile_section") or ""),
                "reference_authority": str(row.get("reference_authority") or ""),
                "interpretation_status": str(row.get("interpretation_status") or ""),
            })
        stages = []
        for stage in projection.get("stages", []):
            stages.append({
                "stage_id": stage.get("stage_id"),
                "title": stage.get("title"),
                "presentation_state": stage.get("presentation_state"),
                "authoritative_status": stage.get("authoritative_status"),
                "summary": stage.get("summary"),
                "blocking_gates": list(stage.get("blocking_gates") or []),
                "missing_data_refs": list(stage.get("missing_data_refs") or []),
                "contradictions": list(stage.get("contradictions") or []),
                "contraindications": list(stage.get("contraindications") or []),
                "provenance": list(stage.get("provenance") or []),
            })
        return {
            "primary_color": config.get("primary_color", "#003380"),
            "secondary_color": config.get("secondary_color", "#64748B"),
            "patient_nom": vm.patient_nom,
            "patient_prenom": vm.patient_prenom,
            "patient_age": vm.patient_age,
            "cephalo_source_patient_id": projection.get("patient_id"),
            "cephalo_source_analysis_id": projection.get("analysis_id"),
            "cephalo_source_analysis_revision": projection.get("analysis_revision"),
            "date_analyse": vm.date_generation,
            "doctor_name": vm.doctor_name,
            "is_pre_bilan": vm.is_pre_bilan,
            "validation_warnings": list(vm.validation_warnings or []),
            "document_state": projection.get("document_state", "INCOMPLETE"),
            "contract_version": projection.get("contract_version"),
            "authority": projection.get("authority"),
            "active_runtime_chain_verified": bool(projection.get("active_runtime_chain_verified")),
            "evidence_graph_present": bool(projection.get("evidence_graph_present")),
            "clinical_validation_available": bool(projection.get("clinical_validation_available")),
            "clinical_validation_reason": projection.get("clinical_validation_reason"),
            "blocking_gates": list(projection.get("blocking_gates") or []),
            "measurements": measurements,
            "steiner_protocol": {
                "protocol_profile_id": steiner_profile.get("protocol_profile_id"),
                "source_lock_status": (steiner_profile.get("source_lock_gate") or {}).get("status"),
                "final_gate_status": (steiner_profile.get("final_gate") or {}).get("status"),
                "norm_set": dict(steiner_profile.get("norm_set") or {}),
                "rows": steiner_rows,
            } if steiner_profile else None,
            "tweed_merrifield_protocol": {
                "protocol_profile_id": tweed_merrifield_profile.get("protocol_profile_id"),
                "source_lock_status": (tweed_merrifield_profile.get("source_lock_gate") or {}).get("status"),
                "final_gate_status": (tweed_merrifield_profile.get("final_gate") or {}).get("status"),
                "rows": tweed_merrifield_rows,
                "reference_contexts": list(tweed_merrifield_profile.get("reference_contexts") or []),
            } if tweed_merrifield_profile else None,
            "stages": stages,
        }

    def _generate_weasyprint(
        self,
        vm: schemas.CephaloViewModel,
        output_path: str,
        *,
        projection: Optional[dict[str, Any]] = None,
    ):
        import weasyprint
        from backend.services.generators.document_typography import short_label

        # Historical marker kept only for a regression test that asserts those
        # calibration-dependent legacy values are not rendered as legacy metrics.
        LINEAR_MEASURES_EXCLUDED = {"Profondeur_Faciale", "Situation_A", "Situation_B", "Decalage_A_B"}
        _ = LINEAR_MEASURES_EXCLUDED

        context = self._shared_context(vm, projection or {})
        context["measurements"] = [
            {
                **measurement,
                "measurement_id": short_label(measurement["measurement_id"].rsplit(":", 1)[-1]),
            }
            for measurement in context["measurements"]
        ]
        template = self.jinja_env.get_template("bilan_ortho_authoritative.html")
        html_content = template.render(context)
        weasyprint.HTML(string=html_content).write_pdf(output_path)
        return output_path

    def _generate_reportlab(
        self,
        vm: schemas.CephaloViewModel,
        file_path: str,
        *,
        projection: Optional[dict[str, Any]] = None,
        manual_draft_groups: Optional[list] = None,
        raw_com_rows: Optional[list] = None,
        compact_com_prebilan: bool = False,
    ):
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, KeepTogether
        from backend.services.base_template import NAVY_BLUE, PageCounter
        from backend.services.generators.document_typography import (
            TITLE_SIZE as DOCUMENT_TITLE_SIZE, SECTION_TITLE_SIZE, BODY_SIZE as DOCUMENT_BODY_SIZE,
            DOCUMENT_META_SIZE, SMALL_SIZE as DOCUMENT_SMALL_SIZE, FOOTER_SIZE as DOCUMENT_FOOTER_SIZE,
            TABLE_HEADER_SIZE, TABLE_CELL_SIZE, LINE_HEIGHT_RATIO, short_label,
        )

        context = self._shared_context(vm, projection or {})
        config = dict(vm.cabinet_config or {})
        # A pre-bilan may inherit an informational cabinet vCard, never an
        # authenticity/payment QR. The renderer has no archive identity here.
        qr_type = getattr(config.get("qr_code_type", "VCARD"), "value", config.get("qr_code_type", "VCARD"))
        if qr_type in {"VALIDATION", "PAYMENT"}:
            config["qr_code_enabled"] = False
        if context["is_pre_bilan"] or context["document_state"] != "COMPLETE" or not context["clinical_validation_available"]:
            qr_value = str(config.get("qr_code_value") or "").strip()
            if qr_type != "VCARD" or (qr_value and not (qr_value.startswith("BEGIN:VCARD") and qr_value.endswith("END:VCARD"))):
                config["qr_code_enabled"] = False
            elif config.get("qr_code_enabled"):
                config["qr_code_label"] = "Contact cabinet"
        # Do not let the shared header's editor placeholders create a fictitious practitioner.
        if not self._get_val(config, "header_lines_fr", []):
            config["header_lines_fr"] = [str(config.get("nom_praticien") or "Praticien non renseigné")]
        if not self._get_val(config, "header_lines_ar", []):
            config["header_lines_ar"] = [str(config.get("nom_praticien_ar") or "الطبيب غير محدد")]
        self.update_active_fonts(config)
        primary = colors.HexColor(self._get_val(config, "primary_color", "#003380"))
        secondary = colors.HexColor(self._get_val(config, "secondary_color", "#64748B"))
        font, bold = self.premium_font, self.premium_bold
        styles = getSampleStyleSheet()
        title = ParagraphStyle("DCBilanTitle", parent=styles["Normal"], fontName=bold,
            fontSize=DOCUMENT_TITLE_SIZE, leading=DOCUMENT_TITLE_SIZE*1.2, textColor=primary,
            alignment=TA_CENTER, spaceAfter=12)
        h2 = ParagraphStyle("DCBilanSection", parent=styles["Normal"], fontName=bold,
            fontSize=SECTION_TITLE_SIZE, leading=SECTION_TITLE_SIZE*1.2, textColor=primary,
            spaceBefore=9, spaceAfter=5, keepWithNext=True)
        body = ParagraphStyle("DCBilanBody", parent=styles["Normal"], fontName=font,
            fontSize=DOCUMENT_BODY_SIZE, leading=DOCUMENT_BODY_SIZE*LINE_HEIGHT_RATIO,
            textColor=NAVY_BLUE, spaceAfter=4, splitLongWords=1)
        meta = ParagraphStyle("DCBilanMeta", parent=body, fontSize=DOCUMENT_META_SIZE,
            leading=DOCUMENT_META_SIZE*LINE_HEIGHT_RATIO, textColor=secondary)
        small = ParagraphStyle("DCBilanSmall", parent=body, fontSize=DOCUMENT_SMALL_SIZE,
            leading=DOCUMENT_SMALL_SIZE*LINE_HEIGHT_RATIO, spaceAfter=2)
        warning = ParagraphStyle("DCBilanWarning", parent=body, fontName=bold,
            textColor=colors.HexColor("#B91C1C"), spaceBefore=8, spaceAfter=8)
        cell = ParagraphStyle("DCBilanCell", parent=body, fontSize=TABLE_CELL_SIZE,
            leading=TABLE_CELL_SIZE*1.25, spaceAfter=0)
        cell_header = ParagraphStyle("DCBilanTableHeader", parent=cell, fontName=bold,
            fontSize=TABLE_HEADER_SIZE, leading=TABLE_HEADER_SIZE*1.25, textColor=colors.white)

        m_top, m_bottom, m_left, m_right = self.get_document_margins(config, A4[0])
        doc = SimpleDocTemplate(file_path, pagesize=A4, rightMargin=m_right, leftMargin=m_left,
            topMargin=m_top, bottomMargin=m_bottom)
        # Leave the ReportLab frame's two internal six-point paddings available.
        usable = A4[0] - m_left - m_right - 12
        def para(value, style=body):
            return Paragraph(escape(str(value if value is not None else "")), style)
        def render_table(headers, rows, fractions):
            data = [[para(x, cell_header) for x in headers]]
            data += [[para(x, cell) for x in row] for row in rows]
            table = Table(data, repeatRows=1, colWidths=[usable*f for f in fractions])
            table.setStyle(TableStyle([
                ("BACKGROUND",(0,0),(-1,0),primary), ("TEXTCOLOR",(0,0),(-1,0),colors.white),
                ("GRID",(0,0),(-1,-1),0.25,colors.HexColor("#CBD5E1")),
                ("VALIGN",(0,0),(-1,-1),"TOP"), ("LEFTPADDING",(0,0),(-1,-1),5),
                ("RIGHTPADDING",(0,0),(-1,-1),5), ("TOPPADDING",(0,0),(-1,-1),3 if compact_com_prebilan else 5),
                ("BOTTOMPADDING",(0,0),(-1,-1),3 if compact_com_prebilan else 5),
            ]))
            return table

        elements = [para("PRÉ-BILAN COM DIGITAL CROWN" if compact_com_prebilan else "BILAN ORTHODONTIQUE", title),
            para(("Restitution descriptive de la chaîne typée - " if compact_com_prebilan else "Restitution scientifique autoritaire - ")+str(context.get("contract_version") or "contrat indisponible"), meta),
            para(f"Patient : {vm.patient_nom.upper()} {vm.patient_prenom.capitalize()} | Étude Céphalo ID : {context.get('cephalo_source_analysis_id') or 'NON VÉRIFIÉ'} | Révision : {context.get('cephalo_source_analysis_revision') or 'NON VÉRIFIÉE'}", meta),
            para(f"Âge : {vm.patient_age} | Date : {vm.date_generation}", meta),
            para(f"Autorité : {context.get('authority') or 'indisponible'}", small),
            para("Chaîne typée active : " + ("VERIFIED" if context["active_runtime_chain_verified"] else "NON VERIFIED"), small),
        ]
        if context["document_state"] != "COMPLETE":
            elements.extend([para("DOCUMENT CLINIQUE INCOMPLET", warning),
                para("Données absentes ou non validées : aucune conclusion clinique ni thérapeutique reconstruite." if compact_com_prebilan else "Les données absentes, non calculables ou non validées restent explicitement non résolues. Aucune conclusion clinique ou thérapeutique n'est reconstruite pour compléter le document.")])
        else:
            elements.append(para("État documentaire : COMPLETE", small))
        if context["clinical_validation_reason"]:
            elements.append(para(context["clinical_validation_reason"], small))
        if context["is_pre_bilan"]:
            elements.append(para("PRÉ-BILAN - document de travail non archivé.", warning))
        if context["validation_warnings"]:
            if compact_com_prebilan:
                elements.append(para("Points à vérifier : "+" ; ".join(str(item) for item in context["validation_warnings"]), small))
            else:
                elements.append(para("Points à vérifier :", h2))
                elements.extend(para("• "+str(item), small) for item in context["validation_warnings"])

        if compact_com_prebilan:
            from reportlab.platypus import PageBreak
            elements.extend([para("1. Céphalométrie COM — 10 mesures historiques", h2),
                para("Valeurs géométriques descriptives du même graphe. Aucun seuil, référence clinique ni classification. Le rapport détaillé reste disponible séparément.", small)])
            display_status={"AVAILABLE":"Disponible","MISSING":"Non renseigné","INVALID":"Invalide","NOT_APPLICABLE":"Non applicable","NOT_COMPUTABLE":"Non calculable"}
            def com_value(m):
                return f"{m['value']:g} {'°' if m['unit']=='deg' else m['unit']}" if m["availability_status"]=="AVAILABLE" else "Non calculable"
            for heading, measure_group in (("Dento-alvéolaire",raw_com_rows[:5]),("Osseux",raw_com_rows[5:])):
                elements.append(para(heading,h2))
                rows=[[m["label"],com_value(m),display_status.get(m["availability_status"],"Non calculable")] for m in measure_group]
                elements.append(render_table(["Mesure","Valeur brute","Disponibilité"],rows,[.53,.23,.24]))
            elements.extend([PageBreak(),para("2. Moulages et photographies",h2),
                para("Observations manuelles non validées ; ne constituent ni un diagnostic ni une indication thérapeutique.",warning)])
            if manual_draft_groups:
                for section,group_rows in manual_draft_groups:
                    elements.extend([para(section,h2),render_table(["Observation","Valeur descriptive"],group_rows,[.46,.54])])
            else:
                elements.append(para("Observations manuelles non renseignées."))
            elements.extend([Spacer(1,0.15*cm),para("3. Diagnostic — non validé",h2),
                para("À établir et confirmer par le praticien à partir du dossier clinique complet."),
                para("4. Traitement — non validé",h2),
                para("Aucune indication ni prescription automatique. La décision, les alternatives, le suivi et le consentement relèvent du praticien."),
                para("État et limites scientifiques : les blocages, données manquantes, contradictions, contre-indications et provenances de la projection restent visibles ci-dessous.",small)])
        else:
            elements.append(para("Mesures scientifiques", h2))
            rows = [[short_label(m["measurement_id"].rsplit(":",1)[-1]), m["value"]+" / "+m["availability_status"],m["method"],m["source"],m["calibration"]] for m in context["measurements"]]
            if not rows:
                rows=[["Aucune mesure typée autoritaire disponible", "NOT_COMPUTABLE / indisponible selon la preuve backend", "-", "-", "-"]]
            elements.append(render_table(["Mesure","Valeur / disponibilité","Méthode","Source","Calibration"],rows,[.24,.24,.19,.15,.18]))
            steiner=context["steiner_protocol"]
            if steiner:
                elements.extend([para("Analyse protocolaire Steiner",h2),
                    para(f"{steiner.get('protocol_profile_id') or 'Steiner'} - source-lock {steiner.get('source_lock_status') or 'non vérifié'}. Références historiques affichées à titre comparatif uniquement. Elles ne constituent pas une classification clinique universelle.",small)])
                rows=[[r["label"],r["value"],r["reference"],r["delta"],r["interpretation_status"]] for r in steiner.get("rows",[])]
                elements.append(render_table(["Mesure","Valeur","Réf. hist.","Écart réf.","État interprétatif"],rows,[.24,.13,.14,.14,.35]))
            tweed=context["tweed_merrifield_protocol"]
            if tweed:
                elements.extend([para("Analyse protocolaire Tweed–Merrifield",h2),
                    para(f"{tweed.get('protocol_profile_id') or 'Tweed–Merrifield'} - source-lock {tweed.get('source_lock_status') or 'non vérifié'}. Variante Digital Crown Po_anatomic-Or / Go-Me. Aucune équivalence géométrique stricte avec Tweed 1954 n'est revendiquée; les références historiques restent contextuelles et non classificatoires.",small)])
                rows=[[r["label"],r["value"],r["profile_section"],r["reference_authority"],r["interpretation_status"]] for r in tweed.get("rows",[])]
                elements.append(render_table(["Mesure","Valeur","Profil","Autorité","État"],rows,[.22,.14,.18,.22,.24]))

        elements.append(para("Chaîne clinique R11 → R14",h2))
        for stage in context["stages"]:
            stage_elements = []
            stage_elements.append(para(f"{stage.get('stage_id') or ''} - {stage.get('title') or ''} : {stage.get('presentation_state') or 'INCONNU'}",h2))
            if stage.get("summary"):
                stage_elements.append(para(stage["summary"]))
            for heading,key in (("Blockers","blocking_gates"),("Données manquantes","missing_data_refs"),("Contradictions","contradictions"),("Contre-indications","contraindications")):
                if stage.get(key):
                    stage_elements.append(para(heading+":",small))
                    stage_elements.extend(para("• "+str(v),small) for v in stage[key])
            if stage.get("provenance"):
                stage_elements.append(para("Provenance :",small))
                stage_elements.extend(para("• "+str(it.get("label"))+" : "+str(it.get("value")),small) for it in stage["provenance"])
            elements.append(KeepTogether(stage_elements))
        if context["blocking_gates"]:
            elements.append(para("Blockers globaux",h2))
            elements.append(para(" ; ".join(str(v) for v in context["blocking_gates"]),small))
        elements.extend([Spacer(1,0.3*cm),para(f"Praticien responsable : {vm.doctor_name or 'non renseigné'}.",small),
            para("Ce document restitue l'état clinique autoritaire disponible. EVALUABLE n'implique jamais sélection ; BLOCKED n'implique jamais DROPPED ; une validation finale R14 exige une preuve praticien autoritaire.",small)])
        if raw_com_rows is not None and not compact_com_prebilan:
            from reportlab.platypus import PageBreak
            elements.extend([PageBreak(),para("COM - MESURES GÉOMÉTRIQUES DESCRIPTIVES NON VALIDÉES",warning),
                para("Mesures brutes du graphe typé contrôlé. Aucun seuil, référence clinique, diagnostic ni traitement. Le document clinique autoritaire reste incomplet.",small)])
            display_status={"AVAILABLE":"Disponible","MISSING":"Non renseigné","INVALID":"Invalide","NOT_APPLICABLE":"Non applicable","NOT_COMPUTABLE":"Non calculable"}
            rows=[[m["label"],f"{m['value']:g} {'°' if m['unit']=='deg' else m['unit']}" if m["availability_status"]=="AVAILABLE" else "Non calculable",display_status.get(m["availability_status"],"Non calculable")] for m in raw_com_rows]
            elements.append(render_table(["Mesure COM","Valeur brute non validée","Disponibilité"],rows,[.50,.27,.23]))
        if manual_draft_groups is not None and not compact_com_prebilan:
            from reportlab.platypus import PageBreak
            elements.extend([PageBreak(), para("ANNEXE - OBSERVATIONS MANUELLES NON VALIDÉES", warning),
                para("Pré-bilan descriptif. Les observations et mesures saisies ne constituent ni un diagnostic, ni une indication thérapeutique, ni une validation clinique. Révision scientifique du dossier à vérifier.", small)])
            for section, group_rows in manual_draft_groups:
                elements.extend([para(section,h2),render_table(["Observation","Valeur descriptive non validée"],group_rows,[.46,.54])])
        def draw_method(canv,d):
            self.draw_static_elements(canv,d,config=config)
            canv.saveState()
            canv.setFont(font,DOCUMENT_FOOTER_SIZE)
            canv.setFillColor(secondary)
            canv.drawCentredString(A4[0]/2,0.42*cm,f"Page {d.page}")
            canv.restoreState()
        page_counter=PageCounter()
        doc.build(elements,onFirstPage=draw_method,onLaterPages=draw_method,
                  canvasmaker=page_counter.make_canvas_class())
        return file_path
