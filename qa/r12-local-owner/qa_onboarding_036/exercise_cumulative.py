"""Synthetic-only source QA. Never creates external approval or real login/session."""
import os,sys,sqlite3,secrets,re,json,runpy,hashlib
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from dataclasses import replace
PHASE="ENTRY"
LAST_OPERATION="NONE"
LAST_TABLE="NONE"
def need(ok,code):
    if not ok:raise RuntimeError(code)
def metadata_snapshot(metadata):
    # Source schema only: public table/column names, type, nullability and constraint/index signatures.
    def cols(items):return sorted(str(x.name) for x in items)
    return {t.name:{"columns":{c.name:[str(c.type),bool(c.nullable)] for c in t.columns},
                    "indexes":sorted([str(i.name),bool(i.unique),cols(i.columns)] for i in t.indexes),
                    "constraints":sorted([type(k).__name__,str(k.name),cols(k.columns)] for k in t.constraints)}
            for t in metadata.sorted_tables}

def reference_inventory(repo,source,native):
    """Read-only reference import under original QA policy, no DB connection or server start."""
    global PHASE
    PHASE="REFERENCE_BOOT"
    sys.path.insert(0,str(repo/"scripts"))
    import ci_r02_backend_rehearsal_probe as p
    root,db=p.checked_root()
    expected=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)/"dc-u3-r12-source"/"source"
    need(source==expected and not db.exists(),"EXACT_REFERENCE_SCOPE")
    need(not (source/"backend/.env").exists() and not (source/"backend/.env.local").exists() and not (source/"backend/ai_models").exists(),"REFERENCE_PRIVATE_INPUT_REFUSED")
    p.verify(native);p.verify_single_ffi(False)
    win=Path(os.environ["SystemRoot"]).resolve(strict=True)
    dlls=native/"bin"
    os.environ["PATH"]=os.pathsep.join(map(str,(dlls,win/"System32",win)))
    os.environ["MAGIC"]=str(native/"share"/"misc"/"magic.mgc")
    os.environ["WEASYPRINT_DLL_DIRECTORIES"]=str(dlls)
    sys.path.insert(0,str(source))
    sys.addaudithook(p.network_guard)
    runpy.run_path(str(source/"backend/scripts/ci_v15_lot04_latin_fonts.py"))["provision"]()
    fonts=source/"backend/static/assets/fonts/dc-latin-v1"
    ledger=json.loads((repo/"qa/u3-ucrt-r4-font/font-assets.lock.json").read_bytes())["files"]
    need({p.relative_to(source).as_posix():{"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in fonts.iterdir() if p.is_file()}==ledger,"REFERENCE_FONT_LEDGER")
    p.check_network_guard()
    with os.add_dll_directory(str(dlls)):
        from types import SimpleNamespace
        from backend.core.runtime_safety import REHEARSAL_MIGRATION_ONLY,assert_runtime_startup_allowed,database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        need(assert_runtime_startup_allowed(SimpleNamespace(ENVIRONMENT=os.environ["ENVIRONMENT"],DATABASE_URL=os.environ["DATABASE_URL"]))==REHEARSAL_MIGRATION_ONLY,"REFERENCE_BOOT_POLICY")
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
        @event.listens_for(Engine,"do_connect")
        def deny_connection(*args,**kwargs):
            raise RuntimeError("REFERENCE_DB_CONNECTION_REFUSED")
        PHASE="REFERENCE_METADATA_IMPORT"
        # Original GREEN preflight imports app here. Do NOT run lifespan/startup/serve or baseline.
        from backend.main import app
        from backend import models,database
        from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
        register_operator_baseline_metadata(models.Base.metadata)
        need(app is not None and database.engine.dialect.driver=="pysqlcipher" and not db.exists(),"REFERENCE_READ_ONLY")
        snapshot=metadata_snapshot(models.Base.metadata)
        need(0<len(snapshot)<=200,"REFERENCE_METADATA_COUNT")
        need(all(re.fullmatch(r"[a-z_][a-z0-9_]*",name) for name in snapshot),"REFERENCE_SCHEMA_NAME")
        # Private parent pipe only; runner emits only verified table count or exact safe schema names.
        print("QA_R12_REFERENCE_METADATA_JSON="+json.dumps(snapshot,separators=(",",":"),sort_keys=True),flush=True)
        database.engine.dispose()
        need(not db.exists(),"REFERENCE_DB_CREATED")

def compare_metadata(reference,metadata):
    actual=metadata_snapshot(metadata)
    expected_names=set(reference)|{"oidc_owner_onboarding_intents","oidc_clinical_relation_reviews"}
    missing=sorted(expected_names-set(actual));extra=sorted(set(actual)-expected_names)
    changed=[]
    for table in sorted(set(reference)&set(actual)):
        expected=reference[table];got=actual[table]
        if table=="users":
            oldcols=dict(expected["columns"])
            oldcols["hashed_password"]=[oldcols["hashed_password"][0],True]
            for name in ("principal_kind","oidc_installation_id","oidc_issuer","oidc_subject"):
                if name in got["columns"]:oldcols[name]=got["columns"][name]
            need(set(got["columns"])-set(expected["columns"])=={"principal_kind","oidc_installation_id","oidc_issuer","oidc_subject"},"USER_ADDITIVE_SCOPE")
            oldconstraints=expected["constraints"]
            added=[item for item in got["constraints"] if item not in oldconstraints]
            if got["columns"]!=oldcols or got["indexes"]!=expected["indexes"] or not all(item in got["constraints"] for item in oldconstraints) or sorted(x[1] for x in added)!=["ck_user_principal_credential_scope","uq_user_oidc_principal"]:
                changed.append(table)
        elif got!=expected:changed.append(table)
    # No SQL, value, identity, key or arbitrary error text.
    if missing or extra or changed:
        for label,names in (("MISSING",missing),("EXTRA",extra),("SHAPE",changed)):
            if names and all(re.fullmatch(r"[a-z_][a-z0-9_]*",x) for x in names):
                print("QA_036_METADATA_DIFF "+label+"="+",".join(names),flush=True)
        raise RuntimeError("PENDING_REFERENCE_METADATA_MISMATCH")
    need(len(reference)==129 and len(actual)==131,"PENDING_R12_METADATA_COUNT")
    print("QA_036_REFERENCE_METADATA_EXACT_PASS reference=129 pending=131",flush=True)

def main(repo,source,native):
    global PHASE
    sys.path.insert(0,str(repo/"scripts"))
    import ci_r02_backend_rehearsal_probe as p
    root,db=p.checked_root()
    need(not db.exists(),"FRESH_QA_DB_REQUIRED")
    p.verify(native);p.verify_single_ffi(False)
    win=Path(os.environ["SystemRoot"]).resolve(strict=True)
    dlls=native/"bin"
    os.environ["PATH"]=os.pathsep.join(map(str,(dlls,win/"System32",win)))
    sys.path.insert(0,str(source))
    sys.path.insert(0,str(repo/"qa/r12-local-owner"))
    sys.addaudithook(p.network_guard)
    with os.add_dll_directory(str(dlls)):
        PHASE="RUNTIME_POLICY"
        from types import SimpleNamespace
        from backend.core.runtime_safety import REHEARSAL_MIGRATION_ONLY,assert_runtime_startup_allowed,database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        need(assert_runtime_startup_allowed(SimpleNamespace(ENVIRONMENT=os.environ["ENVIRONMENT"],DATABASE_URL=os.environ["DATABASE_URL"]))==REHEARSAL_MIGRATION_ONLY,"BOOT_POLICY")
        PHASE="IMPORTS"
        from backend import database,models
        from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
        from backend.core.oidc_fresh_clinical_bootstrap import FRESH_HEAD,_verify_schema,_review_pending,provision_pending_cabinet,register_pending_baseline_metadata
        from backend.core.oidc_pending_practitioner_candidate import PendingOnboardingContext,stage_pending_practitioner
        from local_owner_admission_common import Refused
        from platform_pending_first_start_ui_candidate import production_app
        from digitalcrown_pending_owner_entry import main as actual_entry
        from sqlalchemy import inspect,text,event
        from sqlalchemy.exc import IntegrityError
        need(database.engine.dialect.driver=="pysqlcipher" and Path(database.engine.url.database).resolve()==db,"SQLCIPHER_DRIVER")
        PHASE="METADATA_REGISTER"
        register_pending_baseline_metadata(models)
        PHASE="METADATA_COMPARE"
        compare_metadata(json.loads(sys.stdin.read()),models.Base.metadata)
        tables={table.name for table in models.Base.metadata.sorted_tables}|{"alembic_version"}
        @event.listens_for(database.engine,"before_cursor_execute")
        def observe_statement(conn,cursor,statement,parameters,context,executemany):
            # Diagnostic category only, never persist or emit statement, parameters or secrets.
            global LAST_OPERATION,LAST_TABLE
            sql=statement.strip().upper()
            LAST_OPERATION="OTHER"
            LAST_TABLE="NONE"
            for prefix,operation in (("CREATE TABLE","CREATE_TABLE"),("CREATE UNIQUE INDEX","CREATE_INDEX"),("CREATE INDEX","CREATE_INDEX"),("CREATE TRIGGER","CREATE_TRIGGER"),("PRAGMA","PRAGMA"),("SELECT","SELECT"),("INSERT","INSERT"),("UPDATE","UPDATE"),("DELETE","DELETE")):
                if sql.startswith(prefix):
                    LAST_OPERATION=operation
                    break
            # Only recognise exact public schema identifiers; never report arbitrary SQL text.
            if LAST_OPERATION=="CREATE_TABLE":
                hit=re.match(r"CREATE TABLE (?:IF NOT EXISTS )?[\"\x60\[]?([A-Z_][A-Z0-9_]*)",sql)
                if hit and hit.group(1).lower() in tables:LAST_TABLE=hit.group(1).lower()
            elif LAST_OPERATION=="PRAGMA":
                hit=re.match(r"PRAGMA (?:MAIN\.)?([A-Z_]+)",sql)
                if hit and hit.group(1) in {"TABLE_INFO","TABLE_XINFO","INDEX_LIST","INDEX_INFO","FOREIGN_KEY_LIST","FOREIGN_KEY_CHECK","FOREIGN_KEYS","CIPHER_VERSION","INTEGRITY_CHECK","JOURNAL_MODE"}:
                    LAST_OPERATION="PRAGMA_"+hit.group(1)
        PHASE="CONNECT"
        with database.engine.begin() as c:
            PHASE="INSPECT_EMPTY"
            need(not inspect(c).get_table_names(),"EMPTY_REQUIRED")
            PHASE="METADATA_BOOTSTRAP"
            need(bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[FRESH_HEAD]),"REAL_BASELINE")
            PHASE="VERIFY_SCHEMA"
            _verify_schema(c,models.Base.metadata)
        print("QA_CUMULATIVE_036_METADATA_SQLCIPHER_PASS",flush=True)
        PHASE="AUTHORITY_REFUSALS"
        try:actual_entry()
        except Refused:pass
        else:raise RuntimeError("SOURCE_ENTRY_ACCEPTED")
        try:provision_pending_cabinet("synthetic-invalid-token")
        except Refused:pass
        else:raise RuntimeError("SOURCE_ADMISSION_ACCEPTED")
        context=PendingOnboardingContext("fixture-install","fixture-issuer","fixture-sub","fixture-only@example.invalid","f"*64,"v1",1800000000)
        with database.SessionLocal() as s:
            with s.begin():
                need(_review_pending(s,context,models) is None,"FRESH_ROWS")
                try:stage_pending_practitioner(s,context,"synthetic-invalid-token")
                except Refused:pass
                else:raise RuntimeError("SYNTHETIC_PROVIDER_ACCEPTED")
                need(_review_pending(s,context,models) is None,"REFUSAL_MUTATED_DB")
        print("QA_CUMULATIVE_036_SOURCE_AUTHORITY_REFUSALS_PASS",flush=True)
        PHASE="SYNTHETIC_PENDING_FIXTURE"
        # Test the data contract and recovery reader directly, never simulate a verified identity,
        # never invoke active provisioning and never grant access.
        def fixture_rows(s):
            u=models.User(email=context.verified_email,hashed_password=None,
                principal_kind="oidc_clinic_pending",oidc_installation_id=context.installation_id,
                oidc_issuer=context.issuer,oidc_subject=context.subject,role=models.UserRole.DENTISTE,
                employer_id=None,is_active=False,is_licensed=False,is_suspended=True,approval_status="pending")
            s.add(u);s.flush()
            c=models.CabinetConfig(owner_id=u.id,is_initialized=False)
            s.add(c);s.flush()
            i=models.OidcOwnerOnboardingIntent(intent_id="fixture-intent",installation_id=context.installation_id,
                oidc_issuer=context.issuer,oidc_subject=context.subject,installation_reference=context.installation_reference,
                consent_version=context.consent_version,consent_at=datetime.fromtimestamp(context.consent_at,timezone.utc),
                status="pending_review")
            s.add(i);s.flush()
            s.add(models.OidcClinicalRelationReview(intent_id=i.intent_id,cabinet_id=c.id,practitioner_id=u.id,state="pending_review"))
            s.flush()
            need(_review_pending(s,context,models)==c.public_id,"PENDING_REVIEW")
            return c.public_id
        with database.SessionLocal() as s:
            with s.begin():
                fixture_rows(s)
                s.rollback()
        with database.SessionLocal() as s:
            with s.begin():
                need(_review_pending(s,context,models) is None,"TX_ROLLBACK")
                result=fixture_rows(s)
        PHASE="REOPEN_REVIEW"
        database.engine.dispose()
        with database.SessionLocal() as s:
            with s.begin():
                need(_review_pending(s,context,models)==result,"REOPEN_SAME_PENDING_ID")
                for field,value in (("subject","other"),("installation_id","other"),("consent_version","other"),("installation_reference","a"*64)):
                    try:_review_pending(s,replace(context,**{field:value}),models)
                    except Refused:pass
                    else:raise RuntimeError("MISMATCH_ACCEPTED")
                need(_review_pending(s,context,models)==result,"REFUSAL_CHANGED_PENDING")
        PHASE="DENY_TRANSITIONS"
        for statement in ("UPDATE users SET is_active=1","UPDATE users SET is_licensed=1","UPDATE oidc_clinical_relation_reviews SET state='active'"):
            try:
                with database.engine.begin() as c:c.execute(text(statement))
            except IntegrityError:pass
            else:raise RuntimeError("PENDING_AUTHORITY_MUTATION_ACCEPTED")
        with database.engine.connect() as c:
            _verify_schema(c,models.Base.metadata)
        database.engine.dispose()
        PHASE="PLAINTEXT_REFUSAL"
        try:
            with closing(sqlite3.connect(db)) as plain:plain.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError:pass
        else:raise RuntimeError("CLINICAL_PLAINTEXT_ACCEPTED")
        print("QA_CUMULATIVE_036_PENDING_FIXTURE_REOPEN_ROLLBACK_DENY_PASS; NO_AUTHORITY_OR_LICENCE",flush=True)
if __name__=="__main__":
    try:
        if len(sys.argv)==5 and sys.argv[1]=="--reference":
            reference_inventory(*(Path(x).resolve(strict=True) for x in sys.argv[2:]))
        else:
            need(len(sys.argv)==4,"SCOPE_ARGS")
            main(*(Path(x).resolve(strict=True) for x in sys.argv[1:]))
    except Exception as exc:
        allowed={"RuntimeError","Refused","IntegrityError","OperationalError","DatabaseError","ImportError","ModuleNotFoundError","AttributeError","TypeError","ValueError","OSError","FileNotFoundError","PermissionError","AssertionError","ProgrammingError","InvalidRequestError","NameError","KeyError","NotImplementedError"}
        origin=getattr(exc,"orig",exc)
        rawcode=getattr(origin,"sqlite_errorcode",None)
        code=str(rawcode) if type(rawcode) is int and 0<=rawcode<=65535 else "NONE"
        rawname=getattr(origin,"sqlite_errorname","")
        name=rawname if type(rawname) is str and re.fullmatch(r"SQLITE_[A-Z0-9_]{1,40}",rawname) else "NONE"
        # Classify known error families without emitting any native error text.
        msg=str(origin).lower()
        family="OTHER"
        for phrase,label in (("foreign key mismatch","FOREIGN_KEY_MISMATCH"),("no such table","MISSING_TABLE"),("no such column","MISSING_COLUMN"),("already exists","ALREADY_EXISTS"),("syntax error","SYNTAX"),("not a database","NOT_DATABASE"),("database is locked","LOCKED"),("unable to open database file","OPEN_FAILED"),("disk i/o error","IO"),("readonly database","READONLY"),("malformed","MALFORMED"),("constraint failed","CONSTRAINT"),("near ","NEAR_TOKEN")):
            if phrase in msg:
                family=label
                break
        allowed_refusals={"ACL_READER_REQUIRED","ACTUAL_CREDENTIAL_COLUMNS","ACTUAL_DATABASE_SCOPE","ACTUAL_FRESH_BASELINE_VERSION","ACTUAL_SCHEMA_COLUMNS","ACTUAL_SCHEMA_TABLES","ADMISSION_RECORD_REQUIRED","ADMISSION_RECORD_SCOPE","ADMITTED_ROOT","ALIAS_REFUSED","APPOINTMENT_GUARD_INDEX_DDL","APPOINTMENT_GUARD_INDEX_KEYS","APPOINTMENT_GUARD_INDEX_LIST","APPOINTMENT_GUARD_INDEX_XINFO","CALLBACK_SCOPE","CLINICAL_DDL_GUARDS_REQUIRED","CLINICAL_KEY_RECORD_REQUIRED","CLINICAL_KEY_SCOPE","CLINICAL_PATH","CLINICAL_RUNTIME_NOT_ALLOWED","CLINICAL_SIDECAR_SCOPE","COMPLETE_WITHOUT_PENDING_RECORDS","CONFIG_ALREADY_LOADED","COORDINATOR_TRANSACTION_REQUIRED","DB_PATH","DEDICATED_KEYS_REQUIRED","DEDICATED_KEY_BINDING","DPAPI_INPUT","DPAPI_OUTPUT","DPAPI_REFUSED","ENV_FILE_REQUIRED","ENV_FILE_SCOPE","EXACT_PAYLOAD_SET","EXISTING_INTENT_MISMATCH","EXISTING_ROOT_REVIEW_REQUIRED","EXISTING_RUNTIME_SCOPE","FRESH_BASELINE_REQUIRED","FULL_EXECUTABLE_REQUIRED","INDEPENDENT_REFERENCE_MISMATCH","INSTALLATION_ID","INSTALL_ROOT","LOCAL_OWNER_PROGRAMS_ROOT","LOCAL_OWNER_ROOT","METADATA_REQUIRED","MISSING_COMPLETE_DB","MISSING_COMPLETE_ROOT","MOBILE_BRIDGE_METADATA_REQUIRED","NONEMPTY_CLINICAL_DATA_REFUSED","OIDC_UNIQUE_REQUIRED","ORDINARY_FILE_REQUIRED","OWNER_GOOGLE_CONFIG","PARTIAL_CLINICAL_STATE_REFUSED","PAYLOAD_BYTES_MISMATCH","PAYLOAD_COLLISION","PAYLOAD_COUNT","PAYLOAD_ITEM","PAYLOAD_PATH","PAYLOAD_REPARSE","PAYLOAD_SCHEMA","PENDING_COMMIT_MISMATCH","PENDING_CONSENT_TIME","PENDING_CREDENTIAL_SCOPE_REQUIRED","PENDING_EVIDENCE_SCOPE","PENDING_LOCK_REQUIRED","PENDING_LOCK_SCOPE","PENDING_PROCESS_BUSY","PENDING_R12_METADATA_COUNT","PENDING_RECOVERY_MISMATCH","PLATFORM_KEY_SEPARATION","PLATFORM_RECORD_REQUIRED","PRIVATE_ACL_REFUSED","REFERENCE_DUPLICATE_KEY","REFERENCE_PINS","REFERENCE_SCHEMA","REFERENCE_SCOPE","REVIEW_CHECK_REQUIRED","SETUP_BYTES_MISMATCH","SQLCIPHER_DRIVER_REQUIRED","SQLCIPHER_INTEGRITY","SQLCIPHER_REQUIRED","UNEXPECTED_CLINICAL_DATA_CONTENT","UNEXPECTED_CLINICAL_ROOT_CONTENT","WINDOWS_FROZEN_ONLY","WINDOWS_ONLY","WINDOWS_PRIVATE_ACL_REQUIRED"}
        refusal=str(exc) if type(exc).__name__=="Refused" and str(exc) in allowed_refusals else "NONE"
        print("QA_036_DIAGNOSTIC phase="+PHASE+" category="+(type(exc).__name__ if type(exc).__name__ in allowed else "OtherError")+" op="+LAST_OPERATION+" table="+LAST_TABLE+" sqlite_code="+code+" sqlite_name="+name+" family="+family+" refusal="+refusal,flush=True)
        raise SystemExit(1)
