"""Windows CI only. Actual new revision functions on an isolated stamped R12 database.
No token issuance, clinical admission, browser, PE, Setup or provider calls.
"""
import importlib.util,os,sys,sqlite3,secrets,tempfile
from pathlib import Path
def need(ok,code):
    if not ok:raise RuntimeError(code)
def load_revision(path):
    spec=importlib.util.spec_from_file_location(path.stem,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
def exercise(repo,source,native):
    sys.path.insert(0,str(repo/"scripts"))
    import ci_r02_backend_rehearsal_probe as p
    root,db=p.checked_root()
    need(db.is_file() and p.ordinary(db),"FIXTURE_DB_REQUIRED")
    p.verify(native)
    p.verify_single_ffi(False)
    win=Path(os.environ["SystemRoot"]).resolve(strict=True)
    dlls=native/"bin"
    os.environ["PATH"]=os.pathsep.join(map(str,(dlls,win/"System32",win)))
    sys.path.insert(0,str(source))
    sys.addaudithook(p.network_guard)
    with os.add_dll_directory(str(dlls)):
        from types import SimpleNamespace
        from backend.core.runtime_safety import REHEARSAL_MIGRATION_ONLY,assert_runtime_startup_allowed,database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        need(assert_runtime_startup_allowed(SimpleNamespace(ENVIRONMENT=os.environ["ENVIRONMENT"],DATABASE_URL=os.environ["DATABASE_URL"]))==REHEARSAL_MIGRATION_ONLY,"BOOT_POLICY")
        from backend import database
        from sqlalchemy import text,inspect
        from sqlalchemy.exc import IntegrityError
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        e=database.engine
        need(e.dialect.driver=="pysqlcipher","SQLCIPHER_DRIVER")
        folder=Path(__file__).resolve().parent
        a,b=[load_revision(folder/name) for name in ("migration034.py","migration035.py")]
        need(a.down_revision=="neo000000033" and b.down_revision==a.revision,"REVISION_LINK")
        with e.connect() as c:
            need(c.execute(text("PRAGMA cipher_version")).scalar(),"CIPHER")
            need(c.execute(text("PRAGMA foreign_keys")).scalar()==1,"FK")
            need(c.execute(text("SELECT version_num FROM alembic_version")).scalars().all()==["neo000000033"],"BASELINE_STAMP")
            legacy=c.execute(text("SELECT * FROM users")).all()
            tables=set(inspect(c).get_table_names())
            need(len(legacy)==1 and c.execute(text("SELECT COUNT(*) FROM patients")).scalar()==0,"SYNTHETIC_BASELINE")
            c.rollback()
            def apply(module,method):
                with c.begin():
                    with Operations.context(MigrationContext.configure(c)):
                        getattr(module,method)()
            apply(a,"upgrade");apply(b,"upgrade")
            need(set(inspect(c).get_table_names())==tables|{"oidc_owner_onboarding_intents","oidc_clinical_relation_reviews"},"EXACT_NEW_TABLES")
            need(c.execute(text("SELECT * FROM users")).all()==legacy,"LEGACY_DRIFT")
            c.rollback()
            apply(b,"downgrade");apply(a,"downgrade")
            need(set(inspect(c).get_table_names())==tables,"EMPTY_ROLLBACK")
            c.rollback()
            apply(a,"upgrade");apply(b,"upgrade")
            with c.begin():
                c.execute(text("INSERT INTO oidc_owner_onboarding_intents(intent_id,installation_id,oidc_issuer,oidc_subject,installation_reference,consent_version,consent_at) VALUES('fixture-intent','fixture-install','fixture-issuer','fixture-sub','fixture-ref','v1','2026-12-28')"))
            for statement in ("UPDATE oidc_owner_onboarding_intents SET status=\'active\'", "INSERT INTO oidc_clinical_relation_reviews(intent_id,cabinet_id,practitioner_id) VALUES(\'fixture-intent\',\'missing-cabinet\',999999)"):
                try:
                    with c.begin():c.execute(text(statement))
                except IntegrityError:pass
                else:raise RuntimeError("INVALID_AUTHORITY_ROW_ACCEPTED")
            try:apply(a,"downgrade")
            except RuntimeError:pass
            else:raise RuntimeError("HISTORY_DOWNGRADE_ALLOWED")
            need(c.execute(text("SELECT status FROM oidc_owner_onboarding_intents")).scalar()=="pending_review","PENDING_HISTORY")
            need(c.execute(text("SELECT * FROM users")).all()==legacy,"LEGACY_DRIFT")
            need(c.execute(text("SELECT version_num FROM alembic_version")).scalars().all()==["neo000000033"],"UNEXPECTED_STAMP")
            need(c.execute(text("PRAGMA integrity_check")).scalar()=="ok" and not c.execute(text("PRAGMA foreign_key_check")).all(),"INTEGRITY")
        e.dispose()
        print("QA_ACTUAL_ALEMBIC_DDL_034_035_PASS BASELINE_STAMP_UNCHANGED NO_HISTORIC_CHAIN",flush=True)
        sys.path.insert(0,str(repo/"qa/r12-local-owner"))
        sys.path.insert(0,str(folder))
        from platform_first_start_store_candidate import initialize,open_store,TABLES
        from platform_first_start_controller_candidate import Config,status,Refused
        with tempfile.TemporaryDirectory(prefix="DigitalCrown-Platform-QA-",dir=root) as directory:
            path=Path(directory)
            key=secrets.token_hex(32)
            initialize(path,key)
            with open_store(path,key) as pstore:
                need(pstore.execute("PRAGMA cipher_version").fetchone()[0],"PLATFORM_CIPHER")
                need({r[0] for r in pstore.execute("SELECT name FROM sqlite_master WHERE type='table'")}==TABLES,"PLATFORM_TABLES")
                need(pstore.execute("SELECT COUNT(*) FROM dc_local_cabinet_intent").fetchone()==(0,),"INTENT_NOT_EMPTY")
                cfg=Config("fixture-install","fixture-audience","fixture-only@gmail.com","http://127.0.0.1:8765/platform-first-start/google/callback")
                try:status(pstore,cfg,"fixture-not-authorized")
                except Refused:pass
                else:raise RuntimeError("EMPTY_OWNER_SESSION_ACCEPTED")
            try:
                with sqlite3.connect(path/"platform_owner.db") as plain:
                    plain.execute("SELECT name FROM sqlite_master").fetchall()
            except sqlite3.DatabaseError:pass
            else:raise RuntimeError("PLATFORM_PLAINTEXT_ACCEPTED")
            print("QA_FRESH_PLATFORM_SQLCIPHER_SCHEMA_PASS NO_IDENTITY_OR_GRANT",flush=True)
if __name__=="__main__":
    need(len(sys.argv)==4,"SCOPE_ARGS")
    exercise(*(Path(x).resolve(strict=True) for x in sys.argv[1:]))
