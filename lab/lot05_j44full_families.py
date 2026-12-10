"""A-F structural and representative populated refusal campaign, not semantic certification."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a2_schema import describe
from lab.lot05_j44a3_r3_photos import check_schema,require
from lab.lot05_j44a3_r71_documents import sha

FAMILIES = {
  "A": [
    "alembic_version",
    "cabinet_configs",
    "cephalo_analyses",
    "clinical_assets",
    "document_archives",
    "panoramic_analyses",
    "patients",
    "users"
  ],
  "B": [
    "actes",
    "document_templates",
    "imaging_trash_records",
    "ortho_timepoint_evidences",
    "patient_companion_consent_requests",
    "patient_companion_emergency_photo_uploads",
    "patient_companion_share_grants"
  ],
  "C": [
    "patient_companion_consent_evidence",
    "patient_companion_emergency_photo_chunks"
  ],
  "D": [
    "device_tokens",
    "mobile_bridge_contexts",
    "mobile_paired_devices",
    "mobile_passkey_credentials",
    "mobile_push_subscriptions",
    "mobile_webauthn_challenges",
    "patient_companion_accesses",
    "patient_companion_cabinet_remote_keys",
    "patient_companion_identities",
    "patient_companion_invitations",
    "patient_companion_notification_receipts",
    "patient_companion_relay_bindings",
    "patient_companion_relay_outbox",
    "patient_companion_remote_keysets",
    "patient_companion_remote_receipts",
    "patient_companion_teleconsult_sessions",
    "patient_companion_teleconsult_signals",
    "revoked_tokens",
    "workstation_modes",
    "workstation_pairing_codes",
    "workstation_patient_sessions",
    "workstation_security_policies",
    "zka_pairing_tokens"
  ],
  "E": [
    "ai_feedback",
    "audit_logs",
    "bot_messages",
    "bot_pending_actions",
    "cabinet_catalog_acts",
    "cabinet_settings",
    "clinical_drugs",
    "clinical_protocols",
    "clinical_protocols_db",
    "doctor_prescription_preferences",
    "ghost_memory_logs",
    "marketplace_governance_events",
    "marketplace_stock_movements",
    "ngap_catalog_mappings",
    "partner_catalog_products",
    "partner_order_events",
    "partner_order_procurement",
    "partner_order_receipts",
    "partner_orders",
    "partner_supplier_invoices",
    "partner_supplier_sync_audits",
    "partner_supplier_sync_states",
    "partner_suppliers",
    "patient_clinical_contexts",
    "patient_companion_questionnaire_definitions",
    "patient_companion_questionnaire_submissions",
    "patient_odontograms",
    "practitioner_agenda_settings",
    "r5_desktop_preferences",
    "station_print_device_evidence",
    "station_print_uncertain_reviews",
    "treatment_master_plan_revisions"
  ],
  "F": [
    "agenda_exceptions",
    "agenda_resources",
    "appointments",
    "bot_sessions",
    "cabinet_catalog_act_preferences",
    "cabinet_catalog_reference_state",
    "cabinet_motifs",
    "cabinet_pathologies",
    "cabinet_specialties",
    "catalog_acts",
    "clinical_act_catalog",
    "clinical_categories",
    "clinical_conclusions",
    "clinical_contraindications",
    "doctor_act_correlations",
    "doctor_act_habits",
    "doctor_medication_habits",
    "doctor_trigger_habits",
    "dossiers_cliniques",
    "installment_plans",
    "installments",
    "journey_milestones",
    "lab_jobs",
    "labs",
    "license_history",
    "marketplace_stock_lots",
    "marketplace_stock_mappings",
    "medications",
    "ortho_cases",
    "ortho_controls",
    "ortho_phase_events",
    "ortho_timepoints",
    "partner_order_dispatches",
    "partner_supplier_agreements",
    "pathologies",
    "patient_companion_agenda_slots",
    "patient_companion_appointment_refs",
    "patient_companion_messages",
    "patient_companion_notification_preferences",
    "patient_companion_practitioner_refs",
    "patient_companion_questionnaire_assignments",
    "patient_practitioner_assignments",
    "payments",
    "practitioner_agenda_exceptions",
    "proactive_alerts",
    "specialties",
    "station_print_claim_events",
    "station_print_config_audit",
    "station_print_config_printers",
    "station_print_config_stations",
    "station_print_configurations",
    "station_print_held_claims",
    "station_print_printer_drafts",
    "stock_items",
    "treatment_master_plans",
    "treatment_plan_catalog_snapshots",
    "treatment_plan_steps",
    "trial_activation_codes"
  ]
}
EXPECTED_COUNTS = {"A":(8,182),"B":(7,83),"C":(2,16),"D":(23,220),"E":(32,374),"F":(58,453)}


def mark(name):
    print("J44FULLFAM_"+name+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend import database,models
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient,_make_station
    from backend.services import backup_pair_lab as pair
    from sqlalchemy import create_engine,event
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        initial=sha(db)
        files=pair._inventory(media)
        with closing(offline._conn(db,key)) as c:
            schema=describe(c)
        check_schema(schema)
        all_names=[name for group in FAMILIES.values() for name in group]
        require(len(all_names)==len(set(all_names))==130 and set(all_names)==set(schema),"FULL_FAMILY_REGISTRY")
        require(set(FAMILIES["A"])==offline.REVIEWED,"FULL_WHITELIST")
        for label,names in FAMILIES.items():
            require((len(names),sum(len(schema[n]["columns"]) for n in names))==EXPECTED_COUNTS[label],"FULL_FAMILY_COUNT")
            require(all(fk["table"] in schema for n in names for fk in schema[n]["foreign_keys"]),"FULL_FK_TARGET")
            mark("STRUCTURAL_"+label)
        cohort=set(FAMILIES["A"]+FAMILIES["B"]+FAMILIES["C"])
        while True:
            expanded=cohort|{fk["table"] for n in cohort for fk in schema[n]["foreign_keys"]}
            if expanded==cohort:
                break
            cohort=expanded
        require(len(cohort)==23,"FULL_COHORT_CLOSURE")
        mark("COHORT_23_FK_CLOSURE")
        # Actual ORM populations in independent copies, not fabricated tables.
        for label,table in (("B","document_templates"),("D","workstation_modes"),
                            ("E","doctor_prescription_preferences"),("F","appointments")):
            with TemporaryDirectory(prefix=".j44full-family-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                engine=create_engine(database.engine.url.set(database=str(copy)),module=cipher,
                    creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),poolclass=NullPool)
                event.listen(engine,"connect",database.set_sqlite_pragma)
                try:
                    with Session(engine) as s:
                        user=_make_user(s,"family-"+label.lower()+"@example.test")
                        patient=_make_patient(s,user.id,"FAMILY-"+label)
                        if label=="B":
                            s.add(models.DocumentTemplate(id=str(uuid4()),type=models.DocumentType.ORDONNANCE,
                                style_key="classic",name="Synthetic",user_id=user.id,is_system=False,
                                is_default=False,body_html="<p>Synthetic</p>",design_config={}))
                        elif label=="D":
                            _make_station(s,user.id,"FAMILY")
                        elif label=="E":
                            s.add(models.DoctorPrescriptionPreference(doctor_id=user.id,
                                act_code="SYNTHETIC",drugs_json={"items":[]}))
                        else:
                            s.add(models.Appointment(patient_id=patient.id,employer_id=user.id,
                                datetime_start=datetime(2030,1,1,12)))
                        s.commit()
                    engine.dispose()
                    offline._sidecars(copy)
                    _,rows=offline.inventory(copy,key,check_scope=False)
                    require(len(rows[table])==1,"FULL_POPULATED_FIXTURE")
                    try:
                        offline.inventory(copy,key)
                    except ValueError as exc:
                        require(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:"+table,"FULL_REFUSAL")
                    else:
                        raise ValueError("FULL_UNREVIEWED_ACCEPTED")
                    mark("POPULATED_"+label+"_REFUSED")
                finally:
                    engine.dispose()
        offline._sidecars(db)
        require(sha(db)==initial and pair._inventory(media)==files,"FULL_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44FULLFAM_12_CHECKS_COMPLETE_STRUCTURAL_AND_REPRESENTATIVE_NOT_FULL_SEMANTIC",flush=True)


if __name__=="__main__":
    main()
