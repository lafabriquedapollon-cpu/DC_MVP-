"""Pending-only fresh SQLCipher coordinator candidate; no clinical runtime or grant.
No existing cabinet migration; no HTTP registration in this source stage.
"""
from __future__ import annotations
from contextvars import ContextVar
from datetime import datetime,timezone
import json,os,re,sys,threading,uuid
from pathlib import Path
from local_owner_admission_common import fixed_pending_roots,verify_private_acl,_ordinary,unseal,require,RECORD,MAX_REF
from backend.core.oidc_independent_admission import read_verified_pending_context

FRESH_HEAD="dc_pending_fresh_036"
KEY_RECORD="pending-clinical-keys.dpapi"
CLINICAL_NAME="clinical-instance"
_PROCESS_GATE=threading.Lock()
_ACTIVE=ContextVar("pending_fresh_transaction",default=None)
KEY_NAMES={"SQLCIPHER_KEY_HEX","MOBILE_PAIRING_KEY_HEX","CABINET_MASTER_KEY_HEX","SECRET_KEY"}

def _key_material(store,context):
    path=store/KEY_RECORD
    require(path.is_file() and _ordinary(path) and path.stat().st_size<=65536,"CLINICAL_KEY_RECORD_REQUIRED")
    verify_private_acl([store,path])
    rec=json.loads(unseal(path.read_bytes()).decode("utf-8"))
    require(type(rec) is dict and set(rec)=={"installation_id","reference_sha256","keys"} and
            rec["installation_id"]==context.installation_id and rec["reference_sha256"]==context.installation_reference,
            "CLINICAL_KEY_SCOPE")
    keys=rec["keys"]
    require(type(keys) is dict and set(keys)==KEY_NAMES and len(set(keys.values()))==len(KEY_NAMES) and
            all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v) for v in keys.values()),"DEDICATED_KEYS_REQUIRED")
    platform_path=store/RECORD
    require(platform_path.is_file() and _ordinary(platform_path) and platform_path.stat().st_size<=MAX_REF*2,"PLATFORM_RECORD_REQUIRED")
    verify_private_acl([platform_path])
    platform_record=json.loads(unseal(platform_path.read_bytes()).decode("utf-8"))
    require(platform_record.get("reference_sha256")==context.installation_reference and
            platform_record.get("key_hex") not in keys.values(),"PLATFORM_KEY_SEPARATION")
    return keys

def _marker_identity(context):
    return {"installation_id":context.installation_id,"reference_sha256":context.installation_reference,
            "issuer":context.issuer,"subject":context.subject,"consent_version":context.consent_version,
            "consent_at":context.consent_at,"schema":FRESH_HEAD}

def _prepare_root(store,context):
    root=store/CLINICAL_NAME
    marker=root/"pending-bootstrap.json"
    ident=_marker_identity(context)
    if root.exists():
        require(root.is_dir() and root.resolve(strict=True)==root and _ordinary(root) and
                marker.is_file() and _ordinary(marker) and marker.stat().st_size<=16384,
                "EXISTING_ROOT_REVIEW_REQUIRED")
        verify_private_acl([root,marker])
        record=json.loads(marker.read_text(encoding="utf-8"))
        require(record==dict(ident,state="pending") or record==dict(ident,state="complete"),
                "EXISTING_INTENT_MISMATCH")
        state=record["state"]
    else:
        require(not root.is_symlink(),"ALIAS_REFUSED")
        root.mkdir()
        verify_private_acl([root])
        with marker.open("x",encoding="utf-8") as out:json.dump(dict(ident,state="pending"),out)
        verify_private_acl([root,marker])
        state="pending"
    require({p.name for p in root.iterdir()}<={"pending-bootstrap.json","data","config","runtime","logs","media"},"UNEXPECTED_CLINICAL_ROOT_CONTENT")
    return root,marker,state

def _configure(root,keys,context,state):
    paths={name:root/name for name in ("data","config","runtime","logs","media")}
    for p in paths.values():
        if not p.exists():
            require(state=="pending" and not p.is_symlink(),"MISSING_COMPLETE_ROOT")
            p.mkdir()
        require(p.is_dir() and p.resolve(strict=True)==p and _ordinary(p),"CLINICAL_PATH")
    envfile=paths["config"]/"pending-local.env"
    if not envfile.exists():
        require(state=="pending" and not envfile.is_symlink(),"ENV_FILE_REQUIRED")
        with envfile.open("x",encoding="utf-8"):pass
    require(envfile.is_file() and _ordinary(envfile) and envfile.stat().st_size==0,"ENV_FILE_SCOPE")
    verify_private_acl([root,*paths.values(),envfile])
    dbpath=paths["data"]/"clinical_vault.db"
    require({p.name for p in paths["data"].iterdir()}<={"clinical_vault.db","clinical_vault.db-wal","clinical_vault.db-shm"},"UNEXPECTED_CLINICAL_DATA_CONTENT")
    if dbpath.exists():
        require(dbpath.is_file() and _ordinary(dbpath),"DB_PATH")
        verify_private_acl([dbpath])
        for sidecar in (dbpath.with_name(dbpath.name+"-wal"),dbpath.with_name(dbpath.name+"-shm")):
            if sidecar.exists():
                require(sidecar.is_file() and _ordinary(sidecar),"CLINICAL_SIDECAR_SCOPE")
                verify_private_acl([sidecar])
    else:
        require(state=="pending" and not dbpath.is_symlink(),"MISSING_COMPLETE_DB")
    values={"ENVIRONMENT":"cabinet","DIGITALCROWN_INSTANCE_ID":context.installation_id,
            "DIGITALCROWN_USER_DATA_DIR":str(paths["data"]),"DIGITALCROWN_CONFIG_DIR":str(paths["config"]),
            "DIGITALCROWN_RUNTIME_DIR":str(paths["runtime"]),"DIGITALCROWN_LOG_DIR":str(paths["logs"]),
            "MEDIA_ROOT":str(paths["media"]),"DIGITALCROWN_ENV_FILE":str(envfile),
            "DATABASE_URL":"sqlite:///"+dbpath.as_posix(),**keys}
    # Do not rebind an already-running clinical database to another root.
    if "backend.database" in sys.modules:
        require(all(os.environ.get(k)==v for k,v in values.items()),"EXISTING_RUNTIME_SCOPE")
    else:
        require("backend.main" not in sys.modules and "backend.config" not in sys.modules,"CONFIG_ALREADY_LOADED")
        os.environ.update(values)
    from backend.core.key_material import sqlcipher_passphrase,mobile_pairing_key_hex
    require(sqlcipher_passphrase()==keys["SQLCIPHER_KEY_HEX"] and
            mobile_pairing_key_hex()==keys["MOBILE_PAIRING_KEY_HEX"],"DEDICATED_KEY_BINDING")
    return dbpath

def register_pending_baseline_metadata(models):
    """Restore R12's explicit model declarations; never start the clinical application."""
    require("backend.main" not in sys.modules,"CLINICAL_RUNTIME_NOT_ALLOWED")
    from backend import (
        models_agenda_a3, models_appointments_p0, models_catalog_plan, models_clinic_p2,
        models_clinical_p3, models_document_layout, models_document_provenance_p3,
        models_identity_p4, models_imaging_p4, models_insurance_linkage,
        models_marketplace_dispatch, models_marketplace_finance, models_marketplace_governance,
        models_marketplace_procurement, models_marketplace_receipts, models_marketplace_stock,
        models_marketplace_sync, models_media_core, models_mobile_passkey, models_mobile_push,
        models_ngap_reference, models_patient_clinical_context,
        models_patient_companion, models_patient_companion_notifications,
    )
    from backend.models_mobile_bridge_context import BRIDGE_CONTEXT_TABLE
    require(models.Base.metadata.tables.get("mobile_bridge_contexts") is BRIDGE_CONTEXT_TABLE,
            "MOBILE_BRIDGE_METADATA_REQUIRED")
    models_document_layout.attach_document_layout_columns()
    models_document_provenance_p3.install_document_provenance_p3()
    models_insurance_linkage.install_insurance_linkage()
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    register_operator_baseline_metadata(models.Base.metadata)
    require("backend.main" not in sys.modules,"CLINICAL_RUNTIME_NOT_ALLOWED")

def _verify_schema(connection,metadata):
    from sqlalchemy import inspect,text
    insp=inspect(connection)
    expected={t.name for t in metadata.sorted_tables}
    require({"users","cabinet_configs","oidc_owner_onboarding_intents","oidc_clinical_relation_reviews"}<=expected,"METADATA_REQUIRED")
    require(set(insp.get_table_names())==expected|{"alembic_version"},"ACTUAL_SCHEMA_TABLES")
    require(connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()==[FRESH_HEAD],"ACTUAL_FRESH_BASELINE_VERSION")
    for table in metadata.sorted_tables:
        require({x["name"] for x in insp.get_columns(table.name)}=={c.name for c in table.columns},"ACTUAL_SCHEMA_COLUMNS")
    user_columns={row["name"]:row for row in insp.get_columns("users")}
    require(user_columns["hashed_password"]["nullable"] is True and user_columns["principal_kind"]["nullable"] is False,"ACTUAL_CREDENTIAL_COLUMNS")
    user_checks={row.get("name") for row in insp.get_check_constraints("users")}
    require("ck_user_principal_credential_scope" in user_checks,"PENDING_CREDENTIAL_SCOPE_REQUIRED")
    user_unique={row.get("name") for row in insp.get_unique_constraints("users")}
    require("uq_user_oidc_principal" in user_unique,"OIDC_UNIQUE_REQUIRED")
    for table in ("oidc_owner_onboarding_intents","oidc_clinical_relation_reviews"):
        require(bool(insp.get_check_constraints(table)),"REVIEW_CHECK_REQUIRED")
    from backend.core.print_audit_ddl import PROTECTED_PRINT_AUDITS
    expected_triggers={f"dc_immutable_{table}_{op}" for table in PROTECTED_PRINT_AUDITS for op in ("update","delete")}|{"dc_appointment_revision_update"}
    triggers=set(connection.execute(text("SELECT name FROM sqlite_master WHERE type=\'trigger\'")).scalars())
    require(expected_triggers<=triggers,"CLINICAL_DDL_GUARDS_REQUIRED")
    # SQLAlchemy 2.0.28 does not reflect SQLite expression-based indexes.
    # Verify the exact historical definitions through SQLite's own catalog instead.
    expected_indexes={
        "ix_appointments_tenant_clinical_end":("employer_id",),
        "ix_appointments_resource_clinical_end":("employer_id","resource_id"),
    }
    rows=connection.exec_driver_sql("PRAGMA index_list('appointments')").all()
    listed={row[1]:row for row in rows}
    for name,columns in expected_indexes.items():
        require(name in listed and len(listed[name])>=5 and listed[name][2]==0 and
                listed[name][3]=="c" and listed[name][4]==0,"APPOINTMENT_GUARD_INDEX_LIST")
        catalog=connection.execute(text("SELECT tbl_name,sql FROM sqlite_master WHERE type='index' AND name=:name"),{"name":name}).all()
        expected_sql="CREATE INDEX "+name+" ON appointments ( "+", ".join(columns)+", (julianday(datetime_start) + duration_minutes / 1440.0) )"
        require(len(catalog)==1 and catalog[0][0]=="appointments" and type(catalog[0][1]) is str and
                " ".join(catalog[0][1].split())==expected_sql,"APPOINTMENT_GUARD_INDEX_DDL")
        # Names are fixed source constants above, never user-controlled identifiers.
        info=connection.exec_driver_sql("PRAGMA index_info('"+name+"')").all()
        xinfo=connection.exec_driver_sql("PRAGMA index_xinfo('"+name+"')").all()
        expected_keys=list(columns)+[None]
        require([row[2] for row in info]==expected_keys and
                [row[0] for row in info]==list(range(len(expected_keys))) and info[-1][1]==-2 and
                all(row[1]>=0 for row in info[:-1]),"APPOINTMENT_GUARD_INDEX_KEYS")
        keyrows=[row for row in xinfo if len(row)>=6 and row[5]==1]
        require([row[2] for row in keyrows]==expected_keys and
                [row[0] for row in keyrows]==list(range(len(expected_keys))) and keyrows[-1][1]==-2 and
                all(row[1]>=0 for row in keyrows[:-1]) and all(row[3]==0 and row[4]=="BINARY" for row in keyrows),
                "APPOINTMENT_GUARD_INDEX_XINFO")
    require(connection.execute(text("PRAGMA cipher_version")).scalar() and
            connection.execute(text("PRAGMA foreign_keys")).scalar()==1 and
            connection.execute(text("PRAGMA integrity_check")).scalar()=="ok" and
            not connection.execute(text("PRAGMA foreign_key_check")).all(),"SQLCIPHER_INTEGRITY")

def assert_pending_fresh_transaction(session,installation_id):
    """Only during coordinator's exact held lock and validated session."""
    current=_ACTIVE.get()
    require(current is not None and current[0] is session and current[1]==installation_id and
            session.in_transaction(),"COORDINATOR_TRANSACTION_REQUIRED")
    require(session.get_bind().dialect.driver=="pysqlcipher","SQLCIPHER_DRIVER_REQUIRED")
    from sqlalchemy import text
    require(session.execute(text("PRAGMA cipher_version")).scalar(),"SQLCIPHER_REQUIRED")

def _review_pending(session,context,models):
    from sqlalchemy import select,func
    owner=session.query(models.User).one_or_none()
    cabinet=session.query(models.CabinetConfig).one_or_none()
    intent=session.query(models.OidcOwnerOnboardingIntent).one_or_none()
    relation=session.query(models.OidcClinicalRelationReview).one_or_none()
    allowed={"users","cabinet_configs","oidc_owner_onboarding_intents","oidc_clinical_relation_reviews"}
    for table in models.Base.metadata.sorted_tables:
        if table.name not in allowed:
            require(session.execute(select(func.count()).select_from(table)).scalar_one()==0,"NONEMPTY_CLINICAL_DATA_REFUSED")
    if owner is None and cabinet is None and intent is None and relation is None:return None
    require(owner is not None and cabinet is not None and intent is not None and relation is not None,
            "PARTIAL_CLINICAL_STATE_REFUSED")
    require(owner.principal_kind=="oidc_clinic_pending" and owner.email==context.verified_email and
            owner.oidc_installation_id==context.installation_id and owner.oidc_issuer==context.issuer and
            owner.oidc_subject==context.subject and owner.hashed_password is None and
            not owner.is_active and not owner.is_licensed and owner.is_suspended and not owner.is_archived and
            owner.approval_status=="pending" and owner.role==models.UserRole.DENTISTE and owner.employer_id is None and
            cabinet.owner_id==owner.id and not cabinet.is_initialized and
            intent.installation_id==context.installation_id and intent.oidc_issuer==context.issuer and
            intent.oidc_subject==context.subject and intent.installation_reference==context.installation_reference and
            intent.consent_version==context.consent_version and intent.status=="pending_review" and
            relation.intent_id==intent.intent_id and relation.cabinet_id==cabinet.id and
            relation.practitioner_id==owner.id and relation.state=="pending_review","PENDING_RECOVERY_MISMATCH")
    stamp=int(intent.consent_at.replace(tzinfo=timezone.utc).timestamp())
    require(stamp==context.consent_at and cabinet.public_id,"PENDING_CONSENT_TIME")
    return cabinet.public_id

def _provision(platform_session_token):
    context=read_verified_pending_context(platform_session_token)
    _,store=fixed_pending_roots()
    keys=_key_material(store,context)
    from backend.core.platform import PlatformAdapter
    adapter=PlatformAdapter(environ={})
    lock_path=store/"pending-clinical-provision.lock"
    if lock_path.exists():
        require(lock_path.is_file() and _ordinary(lock_path),"PENDING_LOCK_SCOPE")
        verify_private_acl([lock_path])
    else:require(not lock_path.is_symlink(),"PENDING_LOCK_SCOPE")
    lock=adapter.try_acquire_process_lock(lock_path)
    require(lock is not None,"PENDING_LOCK_REQUIRED")
    with lock:
        require(lock_path.is_file() and _ordinary(lock_path),"PENDING_LOCK_SCOPE")
        verify_private_acl([lock_path])
        root,marker,state=_prepare_root(store,context)
        dbpath=_configure(root,keys,context,state)
        from backend import database,models
        register_pending_baseline_metadata(models)
        require(len(models.Base.metadata.tables)==131,"PENDING_R12_METADATA_COUNT")
        from sqlalchemy import inspect,text
        from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
        require(database.engine.dialect.driver=="pysqlcipher" and
                Path(database.engine.url.database).resolve()==dbpath,"ACTUAL_DATABASE_SCOPE")
        with database.engine.begin() as connection:
            tables=set(inspect(connection).get_table_names())
            if not tables:
                require(state=="pending" and bootstrap_empty_sqlite_to_head(connection,models.Base.metadata,[FRESH_HEAD]),
                        "FRESH_BASELINE_REQUIRED")
            _verify_schema(connection,models.Base.metadata)
        verify_private_acl([root,dbpath])
        from backend.core.oidc_pending_practitioner_candidate import stage_pending_practitioner
        with database.SessionLocal() as session:
            with session.begin():
                result=_review_pending(session,context,models)
                if result is None:
                    require(state=="pending","COMPLETE_WITHOUT_PENDING_RECORDS")
                    owner_session=_ACTIVE.set((session,context.installation_id))
                    try:result=stage_pending_practitioner(session,context,platform_session_token)
                    finally:_ACTIVE.reset(owner_session)
                    owner=session.query(models.User).one()
                    cabinet=session.query(models.CabinetConfig).one()
                    intent=models.OidcOwnerOnboardingIntent(
                        intent_id=str(uuid.uuid4()),installation_id=context.installation_id,
                        oidc_issuer=context.issuer,oidc_subject=context.subject,
                        installation_reference=context.installation_reference,
                        consent_version=context.consent_version,
                        consent_at=datetime.fromtimestamp(context.consent_at,timezone.utc),status="pending_review")
                    session.add(intent);session.flush()
                    session.add(models.OidcClinicalRelationReview(intent_id=intent.intent_id,
                        cabinet_id=cabinet.id,practitioner_id=owner.id,state="pending_review"))
                    session.flush()
                    require(_review_pending(session,context,models)==result,"PENDING_COMMIT_MISMATCH")
        with database.engine.connect() as connection:_verify_schema(connection,models.Base.metadata)
        # Marker after transaction: if interrupted, exact clinical journal is the recovery proof.
        adapter.atomic_write_text(marker,json.dumps(dict(_marker_identity(context),state="complete")))
        verify_private_acl([root,marker,dbpath])
        return {"cabinet_public_id":result,"state":"pending_review","clinical_access":False}

def provision_pending_cabinet(platform_session_token):
    require(_PROCESS_GATE.acquire(blocking=False),"PENDING_PROCESS_BUSY")
    try:return _provision(platform_session_token)
    finally:_PROCESS_GATE.release()
