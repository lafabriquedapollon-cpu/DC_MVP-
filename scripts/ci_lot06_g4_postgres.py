"""G4: real PostgreSQL row isolation candidate on actual product tables.

Disposable hosted CI only. No application role provisioning or live migration.
Per-tenant database logins are intentionally fixed, not a caller-set GUC.
The restricted writer supports original media, not derived assets or IAM login.
"""
import os
import pathlib
import secrets
import subprocess
import tempfile
import time
import traceback
from datetime import datetime


def require(condition,label):
    if not condition:
        raise RuntimeError(label)


def docker(*args,env=None):
    result=subprocess.run(["docker",*args],env=env,capture_output=True,text=True,timeout=180)
    require(result.returncode==0,"G4_DOCKER_"+args[0].upper())
    return result.stdout.strip()


def run(root,port,password):
    # Import the genuine product metadata only after establishing rehearsal scope.
    from sqlalchemy import create_engine,select,text
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session
    from backend.models import User,Patient
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_service import create_clinical_asset
    from backend.services.clinical_asset_storage import (
        store_clinical_asset_bytes,read_clinical_asset_bytes)
    from backend.core.runtime_safety import database_target_fingerprint,is_explicitly_isolated
    from cryptography.hazmat.primitives import hashes
    import psycopg2

    def url(user,pw):
        return URL.create("postgresql+psycopg2",username=user,password=pw,
                          host="127.0.0.1",port=port,database="dc_g4_rehearsal")
    admin_url=url("postgres",password)
    os.environ["DATABASE_URL"]=admin_url.render_as_string(hide_password=False)
    os.environ["DIGITALCROWN_ISOLATED_RUNTIME"]="true"
    os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
    require(is_explicitly_isolated(os.environ["DATABASE_URL"]),"G4_ISOLATION")
    admin=create_engine(admin_url,hide_parameters=True,pool_pre_ping=True)
    engines=[]
    count=0
    def check(label,ok):
        nonlocal count
        require(ok,"G4_"+label)
        count+=1
        print("B06_G4_"+label+"_PASS",flush=True)
    def denied(engine,sql,states=("42501",)):
        try:
            with engine.begin() as c:
                c.execute(text(sql))
        except DBAPIError as exc:
            return getattr(exc.orig,"pgcode",None) in states
        return False
    def scalar(engine,sql):
        with engine.connect() as c:
            return c.execute(text(sql)).scalar_one()
    def rows(engine,sql):
        with engine.connect() as c:
            return tuple(c.execute(text(sql)).scalars().all())
    try:
        for _ in range(60):
            try:
                with admin.connect() as c:
                    version=int(c.execute(text("SHOW server_version_num")).scalar_one())
                break
            except DBAPIError:
                time.sleep(1)
        else:
            raise RuntimeError("G4_POSTGRES_NOT_READY")
        check("REAL_POSTGRES18",180000<=version<190000)
        print("B06_G4_SERVER_VERSION_NUM="+str(version),flush=True)
        with admin.begin() as c:
            require(c.execute(text("SELECT current_database()")).scalar_one()=="dc_g4_rehearsal",
                    "G4_DATABASE_NAME")
            require(c.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")).scalar_one()==0,
                    "G4_NOT_FRESH")
            # Only the actual three scoped product tables; no migrations or fake schema.
            User.__table__.create(c)
            Patient.__table__.create(c)
            ClinicalAsset.__table__.create(c)
            for tenant,patient,staff in ((101,1001,111),(202,2002,222)):
                c.execute(User.__table__.insert(),[
                    dict(id=tenant,email=f"owner-{tenant}@example.invalid",hashed_password="synthetic-unused",employer_id=None),
                    dict(id=staff,email=f"staff-{tenant}@example.invalid",hashed_password="synthetic-unused",employer_id=tenant)])
                c.execute(Patient.__table__.insert().values(
                    id=patient,employer_id=tenant,nom="G4-SYNTHETIC",prenom="Fixture",
                    date_naissance=datetime(2000,1,1),sexe="F"))
            c.exec_driver_sql("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            for table in ("users","patients","clinical_assets"):
                c.exec_driver_sql(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
                c.exec_driver_sql(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
            c.exec_driver_sql("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC")
            c.exec_driver_sql("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC")
            grants=",".join(col.name for col in ClinicalAsset.__table__.columns if col.name!="id")
            for tenant,role in ((101,"dc_g4_a"),(202,"dc_g4_b")):
                pw=secrets.token_hex(32)
                # Fixed synthetic identifiers and hex-only ephemeral passwords.
                c.exec_driver_sql(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD %s",(pw,))
                c.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {role}")
                c.exec_driver_sql(f"GRANT SELECT (id,employer_id) ON public.users TO {role}")
                c.exec_driver_sql(f"GRANT SELECT ON public.patients,public.clinical_assets TO {role}")
                c.exec_driver_sql(f"GRANT INSERT ({grants}) ON public.clinical_assets TO {role}")
                c.exec_driver_sql(f"GRANT UPDATE (sha256,byte_size,storage_key,storage_format,stored_at,updated_at) ON public.clinical_assets TO {role}")
                c.exec_driver_sql(f"GRANT USAGE ON SEQUENCE public.clinical_assets_id_seq TO {role}")
                c.exec_driver_sql(f"CREATE POLICY {role}_users ON public.users FOR SELECT TO {role} USING (coalesce(employer_id,id)={tenant})")
                c.exec_driver_sql(f"CREATE POLICY {role}_patients ON public.patients FOR SELECT TO {role} USING (employer_id={tenant})")
                c.exec_driver_sql(f"CREATE POLICY {role}_asset_read ON public.clinical_assets FOR SELECT TO {role} USING (employer_id={tenant})")
                predicate=(f"employer_id={tenant} AND parent_asset_id IS NULL AND source_kind IN ('UPLOAD','IMPORT','DEVICE_CAPTURE') "
                           f"AND EXISTS (SELECT 1 FROM public.patients p WHERE p.id=clinical_assets.patient_id AND p.employer_id={tenant}) "
                           f"AND (created_by IS NULL OR EXISTS (SELECT 1 FROM public.users u WHERE u.id=clinical_assets.created_by AND coalesce(u.employer_id,u.id)={tenant}))")
                c.exec_driver_sql(f"CREATE POLICY {role}_asset_insert ON public.clinical_assets FOR INSERT TO {role} WITH CHECK ({predicate})")
                c.exec_driver_sql(f"CREATE POLICY {role}_asset_update ON public.clinical_assets FOR UPDATE TO {role} USING (employer_id={tenant}) WITH CHECK ({predicate})")
                engines.append(create_engine(url(role,pw),hide_parameters=True,pool_pre_ping=True))
        a,b=engines
        check("FORCED_RLS",scalar(admin,"SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace AND relname IN ('users','patients','clinical_assets') AND relrowsecurity AND relforcerowsecurity")==3)
        data=b"G4 synthetic media only"
        ids=[]
        for engine,tenant,patient,staff,role in ((a,101,1001,111,"dc_g4_a"),(b,202,2002,222,"dc_g4_b")):
            check(role.upper()+"_IDENTITY",scalar(engine,"SELECT current_user")==role and
                  scalar(engine,"SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) FROM pg_roles WHERE rolname=current_user"))
            check(role.upper()+"_UNFILTERED_PATIENTS",rows(engine,"SELECT id FROM patients ORDER BY id")== (patient,))
            check(role.upper()+"_UNFILTERED_USERS",rows(engine,"SELECT id FROM users ORDER BY id")== (tenant,staff))
            check(role.upper()+"_HASH_DENIED",denied(engine,"SELECT hashed_password FROM users"))
            # Real service, real database session, real AES-GCM storage.
            with Session(engine) as db:
                asset=create_clinical_asset(db,employer_id=tenant,patient_id=patient,
                        asset_type="PHOTO",source_kind="UPLOAD",mime_type="image/jpeg")
                store_clinical_asset_bytes(db,employer_id=tenant,patient_id=patient,
                        asset_id=asset.id,content=data,media_root=root/"rehearsal-media")
                aid=asset.id
                db.commit()
            with Session(engine) as db:
                check(role.upper()+"_PRODUCT_STORE",read_clinical_asset_bytes(db,employer_id=tenant,
                        patient_id=patient,asset_id=aid,media_root=root/"rehearsal-media")==data)
            ids.append(aid)
        check("A_UNFILTERED_ASSETS",rows(a,"SELECT id FROM clinical_assets")== (ids[0],))
        check("B_UNFILTERED_ASSETS",rows(b,"SELECT id FROM clinical_assets")== (ids[1],))
        check("CROSS_TENANT_JOIN",rows(a,"SELECT p.id FROM patients p JOIN clinical_assets m ON m.patient_id=p.id")== (1001,))
        check("CROSS_TENANT_INSERT",denied(a,"INSERT INTO clinical_assets(employer_id,patient_id,asset_type,source_kind) VALUES(202,2002,'PHOTO','UPLOAD')"))
        check("CROSS_PATIENT_INSERT",denied(a,"INSERT INTO clinical_assets(employer_id,patient_id,asset_type,source_kind) VALUES(101,2002,'PHOTO','UPLOAD')"))
        check("CROSS_STAFF_INSERT",denied(a,"INSERT INTO clinical_assets(employer_id,patient_id,created_by,asset_type,source_kind) VALUES(101,1001,222,'PHOTO','UPLOAD')"))
        check("CROSS_PARENT_INSERT",denied(a,f"INSERT INTO clinical_assets(employer_id,patient_id,parent_asset_id,asset_type,source_kind) VALUES(101,1001,{ids[1]},'PHOTO','UPLOAD')"))
        check("DERIVED_WITHOUT_PARENT_DENIED",denied(a,"INSERT INTO clinical_assets(employer_id,patient_id,asset_type,source_kind) VALUES(101,1001,'PHOTO','DERIVED')"))
        with a.begin() as c:
            check("CROSS_ASSET_UPDATE_ZERO",c.execute(text(f"UPDATE clinical_assets SET byte_size=99 WHERE id={ids[1]}")).rowcount==0)
        check("REASSIGN_DENIED",denied(a,f"UPDATE clinical_assets SET employer_id=202 WHERE id={ids[0]}"))
        check("PATIENT_WRITE_DENIED",denied(a,"UPDATE patients SET nom='changed'"))
        check("DELETE_DENIED",denied(a,"DELETE FROM clinical_assets"))
        check("TRUNCATE_DENIED",denied(a,"TRUNCATE clinical_assets"))
        check("POLICY_CHANGE_DENIED",denied(a,"ALTER TABLE clinical_assets DISABLE ROW LEVEL SECURITY"))
        check("ROLE_SWITCH_DENIED",denied(a,"SET ROLE dc_g4_b"))
        with a.connect() as c:
            c.execute(text("SET LOCAL app.tenant_id='202'"))
            check("CALLER_GUC_NO_BYPASS",tuple(c.execute(text("SELECT id FROM patients")).scalars())==(1001,))
            c.rollback()
            c.execute(text("SET LOCAL row_security=off"))
            try:
                c.execute(text("SELECT id FROM patients"))
            except DBAPIError as exc:
                check("ROW_SECURITY_OFF_DENIED",getattr(exc.orig,"pgcode",None)=="42501")
            else:
                raise RuntimeError("G4_ROW_SECURITY_OFF")
        a.dispose()
        b.dispose()
        check("RECONNECT_ISOLATION",rows(a,"SELECT id FROM patients")== (1001,) and rows(b,"SELECT id FROM patients")== (2002,))
        check("FINAL_DB_INVARIANT",scalar(admin,"SELECT count(*) FROM clinical_assets")==2 and
              scalar(admin,"SELECT count(DISTINCT storage_key) FROM clinical_assets")==2 and
              scalar(admin,"SELECT count(*) FROM patients")==2)
        print(f"B06_G4_POSTGRES_SCOPED_WRITER_PASS checks={count} runtime_role_integration=false clinical=false",flush=True)
    finally:
        for engine in engines:
            engine.dispose()
        admin.dispose()


def main():
    require(os.name=="posix" and os.getenv("GITHUB_ACTIONS")=="true" and
            os.getenv("RUNNER_ENVIRONMENT")=="github-hosted","G4_HOSTED_ONLY")
    runner=pathlib.Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    password=secrets.token_hex(32)
    name="dc-g4-"+secrets.token_hex(12)
    with tempfile.TemporaryDirectory(prefix="dc-g4-rehearsal-",dir=runner) as tmp:
        root=pathlib.Path(tmp).resolve(strict=True)
        for part in ("home","rehearsal-media"):
            (root/part).mkdir()
        os.environ.update(ENVIRONMENT="e2e_install_rehearsal",HOME=str(root/"home"),
                          MEDIA_ROOT=str(root/"rehearsal-media"),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),
                          TELEMETRY_ENABLED="false",GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",
                          PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        env={**os.environ,"POSTGRES_PASSWORD":password,"POSTGRES_DB":"dc_g4_rehearsal"}
        started=False
        try:
            docker("run","--detach","--rm","--name",name,"-e","POSTGRES_PASSWORD","-e","POSTGRES_DB",
                   "-p","127.0.0.1::5432","postgres:18",env=env)
            started=True
            endpoint=docker("port",name,"5432/tcp")
            require(endpoint.startswith("127.0.0.1:"),"G4_LOOPBACK")
            port=int(endpoint.split(":")[-1])
            run(root,port,password)
        finally:
            if started:
                docker("rm","-f",name)
                print("B06_G4_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Do not dump database credentials, SQL role DDL or environment values.
        print("B06_G4_FAILURE "+type(exc).__name__+" "+str(getattr(getattr(exc,"orig",None),"pgcode","") or ""),flush=True)
        # Report code locations only: no exception text, SQL, locals or environment.
        for frame in traceback.extract_tb(exc.__traceback__)[-8:]:
            print("B06_G4_FRAME", pathlib.Path(frame.filename).name, frame.lineno, flush=True)
        if isinstance(exc,RuntimeError) and str(exc).startswith("G4_"):
            print(str(exc),flush=True)
        raise SystemExit(1) from None
