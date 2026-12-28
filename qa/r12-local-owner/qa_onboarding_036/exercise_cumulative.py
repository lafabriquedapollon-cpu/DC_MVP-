"""Synthetic-only source QA. Never creates external approval or real login/session."""
import os,sys,sqlite3,secrets,re
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from dataclasses import replace
PHASE="ENTRY"
LAST_OPERATION="NONE"
LAST_TABLE="NONE"
def need(ok,code):
    if not ok:raise RuntimeError(code)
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
        from backend.core.oidc_fresh_clinical_bootstrap import FRESH_HEAD,_verify_schema,_review_pending,provision_pending_cabinet
        from backend.core.oidc_pending_practitioner_candidate import PendingOnboardingContext,stage_pending_practitioner
        from local_owner_admission_common import Refused
        from platform_pending_first_start_ui_candidate import production_app
        from digitalcrown_pending_owner_entry import main as actual_entry
        from sqlalchemy import inspect,text,event
        from sqlalchemy.exc import IntegrityError
        need(database.engine.dialect.driver=="pysqlcipher" and Path(database.engine.url.database).resolve()==db,"SQLCIPHER_DRIVER")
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
        print("QA_036_DIAGNOSTIC phase="+PHASE+" category="+(type(exc).__name__ if type(exc).__name__ in allowed else "OtherError")+" op="+LAST_OPERATION+" table="+LAST_TABLE+" sqlite_code="+code+" sqlite_name="+name+" family="+family,flush=True)
        raise SystemExit(1)
