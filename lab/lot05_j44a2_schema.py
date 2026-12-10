"""Schema-only reconciliation for the fresh, isolated SQLCipher CI baseline.

No application row queries, DDL strings, defaults, database bytes, media, keys,
or runtime activation in this exporter. Existing baseline provisioning is separate.
"""
from contextlib import closing
import hashlib
import json
import re
import sqlite3

from backend.services import offline_backup_runtime_lab as offline
from backend.core.key_material import sqlcipher_passphrase

# Frozen from Notion J4.4-A2 POST registry, before observing the physical set.
REGISTRY = frozenset(
    """actes
    agenda_exceptions
    agenda_resources
    ai_feedback
    alembic_version
    appointments
    audit_logs
    bot_messages
    bot_pending_actions
    bot_sessions
    cabinet_catalog_act_preferences
    cabinet_catalog_acts
    cabinet_catalog_reference_state
    cabinet_configs
    cabinet_motifs
    cabinet_pathologies
    cabinet_settings
    cabinet_specialties
    catalog_acts
    cephalo_analyses
    clinical_act_catalog
    clinical_assets
    clinical_categories
    clinical_conclusions
    clinical_contraindications
    clinical_drugs
    clinical_protocols
    clinical_protocols_db
    device_tokens
    doctor_act_correlations
    doctor_act_habits
    doctor_medication_habits
    doctor_prescription_preferences
    doctor_trigger_habits
    document_archives
    document_templates
    dossiers_cliniques
    ghost_memory_logs
    imaging_trash_records
    installment_plans
    installments
    journey_milestones
    lab_jobs
    labs
    license_history
    marketplace_governance_events
    marketplace_stock_lots
    marketplace_stock_mappings
    marketplace_stock_movements
    medications
    mobile_paired_devices
    mobile_passkey_credentials
    mobile_push_subscriptions
    mobile_webauthn_challenges
    ngap_catalog_mappings
    ortho_cases
    ortho_controls
    ortho_phase_events
    ortho_timepoint_evidences
    ortho_timepoints
    panoramic_analyses
    partner_catalog_products
    partner_order_dispatches
    partner_order_events
    partner_order_procurement
    partner_order_receipts
    partner_orders
    partner_supplier_agreements
    partner_supplier_invoices
    partner_supplier_sync_audits
    partner_supplier_sync_states
    partner_suppliers
    pathologies
    patient_clinical_contexts
    patient_companion_accesses
    patient_companion_agenda_slots
    patient_companion_appointment_refs
    patient_companion_cabinet_remote_keys
    patient_companion_consent_evidence
    patient_companion_consent_requests
    patient_companion_emergency_photo_chunks
    patient_companion_emergency_photo_uploads
    patient_companion_identities
    patient_companion_invitations
    patient_companion_messages
    patient_companion_notification_preferences
    patient_companion_notification_receipts
    patient_companion_practitioner_refs
    patient_companion_questionnaire_assignments
    patient_companion_questionnaire_definitions
    patient_companion_questionnaire_submissions
    patient_companion_relay_bindings
    patient_companion_relay_outbox
    patient_companion_remote_keysets
    patient_companion_remote_receipts
    patient_companion_share_grants
    patient_companion_teleconsult_sessions
    patient_companion_teleconsult_signals
    patient_odontograms
    patient_practitioner_assignments
    patients
    payments
    practitioner_agenda_exceptions
    practitioner_agenda_settings
    proactive_alerts
    r5_desktop_preferences
    revoked_tokens
    specialties
    station_print_claim_events
    station_print_config_audit
    station_print_config_printers
    station_print_config_stations
    station_print_configurations
    station_print_device_evidence
    station_print_held_claims
    station_print_printer_drafts
    station_print_uncertain_reviews
    stock_items
    treatment_master_plan_revisions
    treatment_master_plans
    treatment_plan_catalog_snapshots
    treatment_plan_steps
    trial_activation_codes
    users
    workstation_modes
    workstation_pairing_codes
    workstation_patient_sessions
    workstation_security_policies
    zka_pairing_tokens""".split()
)
EXPECTED_TABLES = 130
EXPECTED_COLUMNS = 1328


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", value):
        raise ValueError("SCHEMA_IDENTIFIER_INVALID")
    return value


def declared_type(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:[A-Za-z][A-Za-z0-9_ ]{0,63}(?:\([0-9]+(?:,\s*[0-9]+)?\))?)?", value
    ):
        raise ValueError("SCHEMA_TYPE_INVALID")
    return value


def metadata_authorizer(action, arg1, arg2, database, source):
    # Restrict SQL to metadata only, even if the exporter is later changed.
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and arg1 in ("sqlite_master", "sqlite_schema"):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and arg1 in ("table_xinfo", "foreign_key_list"):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def describe(conn):
    result = {}
    conn.set_authorizer(metadata_authorizer)
    # Only catalog identifiers; never select the SQL DDL or a business row.
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                          "AND substr(name,1,7) <> 'sqlite_' ORDER BY name").fetchall()
    for (name,) in tables:
        name = ident(name)
        if name in result:
            raise ValueError("SCHEMA_DUPLICATE_TABLE")
        columns = []
        for cid, col, typ, notnull, _default, pk, hidden in conn.execute(
            "PRAGMA table_xinfo(" + offline._id(name) + ")"
        ):
            # Default expressions deliberately discarded, never serialized.
            columns.append({"cid": int(cid), "name": ident(col),
                            "type": declared_type(typ), "not_null": bool(notnull),
                            "pk_order": int(pk), "hidden": int(hidden)})
        if not columns or len({c["name"] for c in columns}) != len(columns):
            raise ValueError("SCHEMA_COLUMNS_INVALID")
        fks = []
        for id_, seq, target, frm, to, on_update, on_delete, match in conn.execute(
            "PRAGMA foreign_key_list(" + offline._id(name) + ")"
        ):
            if on_update not in ("NO ACTION","RESTRICT","SET NULL","SET DEFAULT","CASCADE") or \
               on_delete not in ("NO ACTION","RESTRICT","SET NULL","SET DEFAULT","CASCADE") or \
               match not in ("NONE","SIMPLE","PARTIAL","FULL"):
                raise ValueError("SCHEMA_FK_ACTION_INVALID")
            fks.append({"id": int(id_), "seq": int(seq), "table": ident(target),
                        "from": ident(frm), "to": None if to is None else ident(to),
                        "on_update": on_update, "on_delete": on_delete, "match": match})
        result[name] = {"columns": columns, "foreign_keys": sorted(fks, key=lambda f:(f["id"], f["seq"]))}
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def negative_control():
    # In-memory toy, no cabinet DB involved: prove the authorizer refuses a row
    # query and that a synthetic default marker never appears in schema output.
    with closing(sqlite3.connect(":memory:")) as c:
        c.execute("CREATE TABLE toy (id INTEGER PRIMARY KEY, data TEXT DEFAULT 'NOT_EXPORTED_MARKER')")
        c.execute("INSERT INTO toy(data) VALUES ('NOT_EXPORTED_ROW')")
        info = describe(c)
        if "NOT_EXPORTED" in canonical(info):
            raise RuntimeError("SCHEMA_VALUE_LEAK")
        try:
            c.execute("SELECT data FROM toy").fetchall()
        except sqlite3.DatabaseError:
            pass
        else:
            raise RuntimeError("SCHEMA_ROW_READ_ALLOWED")
    print("J44A2_METADATA_ONLY_NEGATIVE_PASS", flush=True)


def main():
    if len(REGISTRY) != 129:
        raise RuntimeError("SCHEMA_REGISTRY_COUNT")
    negative_control()
    with offline.exclusive(8765) as (_, db, _media):
        offline._sidecars(db)
        with closing(offline._conn(db, sqlcipher_passphrase())) as conn:
            schema = describe(conn)
            # Native SQLCipher negative control: a direct business row read must fail.
            try:
                conn.execute("SELECT id FROM users").fetchall()
            except Exception as exc:
                if "not authorized" not in str(exc).lower() and "prohibited" not in str(exc).lower():
                    raise RuntimeError("SCHEMA_NATIVE_DENIAL_UNEXPECTED") from None
            else:
                raise RuntimeError("SCHEMA_NATIVE_ROW_READ_ALLOWED")
        offline._sidecars(db)
    physical = set(schema)
    missing = sorted(REGISTRY - physical)
    extra = sorted(physical - REGISTRY)
    columns = sum(len(v["columns"]) for v in schema.values())
    fk_count = sum(len(v["foreign_keys"]) for v in schema.values())
    # Emit only allowlisted schema fields after collecting and validating all.
    for table in sorted(schema):
        print("J44A2_TABLE " + canonical({"table":table, **schema[table]}), flush=True)
    summary = {"tables": len(physical), "columns": columns, "fk_column_links": fk_count,
               "registry": len(REGISTRY), "matched": len(REGISTRY & physical),
               "missing": missing, "extra": extra,
               "schema_sha256": hashlib.sha256(canonical(schema).encode("ascii")).hexdigest()}
    print("J44A2_RECONCILIATION " + canonical(summary), flush=True)
    if len(physical) != EXPECTED_TABLES or columns != EXPECTED_COLUMNS or missing or len(extra) != 1:
        raise RuntimeError("SCHEMA_REGISTRY_DIFF_REQUIRES_REVIEW")
    print("J44A2_130_PHYSICAL_TABLES_129_REGISTRY_MATCH_1_IDENTIFIED_PASS", flush=True)


if __name__ == "__main__":
    main()
