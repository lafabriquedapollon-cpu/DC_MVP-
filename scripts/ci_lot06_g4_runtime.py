"""G4 runtime: actual profile-photo routes, real IAM and disposable PostgreSQL 18.
No product provisioning, migrations on existing DB, or cabinet activation.
"""
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import ExitStack
from datetime import datetime

from scripts.ci_lot06_g4_postgres import docker, require

DB = "dc_g4_profile_rehearsal"
FLAG = "DC_G4_PROFILE_REHEARSAL"


def check(label, value):
    require(value, "G4_RUNTIME_" + label)
    print("G4_RUNTIME_" + label + "_PASS", flush=True)


def guard():
    require(os.name == "posix" and os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "G4_RUNTIME_HOSTED_ONLY")


def serve():
    guard()
    from backend.main import app
    from backend.services.g4_profile_runtime import ProfileWriterBindings
    import uvicorn
    urls = {int(k): v for k, v in json.loads(os.environ.pop("DC_G4_WRITER_URLS")).items()}
    bindings = None
    transfer_engine = None
    if os.getenv("DC_B06_REVIEW_REHEARSAL") == "1":
        from backend.services.imaging_acquisition_review_rebuild import ReviewQueue
        queue = ReviewQueue(os.environ["DC_B06_ROOT"], *json.loads(os.environ["DC_B06_SCOPE"]))
        queue._read()  # no automatic reseed on restart
        app.state.b06_review_queue = queue
        if os.getenv("DC_G4_BIND") == "1":
            from sqlalchemy import create_engine
            from sqlalchemy.pool import NullPool
            transfer_engine = create_engine(os.environ.pop("DC_B06_WRITER_URL"), poolclass=NullPool, hide_parameters=True)
            app.state.b06_synthetic_writer = transfer_engine
    if os.getenv("DC_G4_BIND") == "1":
        bindings = ProfileWriterBindings(urls)
        app.state.g4_profile_writers = bindings
    try:
        uvicorn.run(app, host="127.0.0.1", port=8008, lifespan="off",
                    access_log=False, log_level="warning", proxy_headers=False)
    finally:
        if bindings:
            bindings.dispose()
        if transfer_engine:
            transfer_engine.dispose()


def provision(admin, url, password):
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session
    from backend import models
    from backend.models_document_layout import attach_document_layout_columns
    from backend.models_media_core import ClinicalAsset
    # Register the actual read-only practitioner context table before creating the disposable baseline.
    from backend.models_clinic_p2 import PatientPractitionerAssignment
    from backend.models_document_provenance_p3 import install_document_provenance_p3
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.postgresql_alembic_baseline import bootstrap_empty_postgresql_to_head
    from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
    from backend.security import get_password_hash
    # Match the additive ORM registration performed by backend.database.
    attach_document_layout_columns()
    install_document_provenance_p3()
    register_operator_baseline_metadata(models.Base.metadata)
    with admin.begin() as c:
        check("POSTGRES18", 180000 <= int(c.exec_driver_sql("SHOW server_version_num").scalar_one()) < 190000)
        require(c.exec_driver_sql("SELECT current_database()").scalar_one() == DB
                and not inspect(c).get_table_names(), "G4_RUNTIME_FRESH_DB")
        check("BASELINE", bootstrap_empty_postgresql_to_head(c, models.Base.metadata, [CURRENT_ALEMBIC_HEAD]))
        check("LAYOUT_SCHEMA", "content_offset_y" in {col["name"] for col in inspect(c).get_columns("cabinet_configs")})
        check("B06_PRACTITIONER_SCHEMA", inspect(c).has_table(PatientPractitionerAssignment.__tablename__))
    assert_database_at_current_head(admin)
    with Session(admin) as db:
        owners = []
        patients = []
        for label in ("a", "b"):
            owner = models.User(email=f"g4-{label}@example.com", hashed_password=get_password_hash(password),
                                role=models.UserRole.DENTISTE, is_active=True, is_licensed=True,
                                nom_complet="G4 Synthetic", approval_status=models.ApprovalStatus.APPROVED.value)
            db.add(owner); db.flush()
            owners.append(owner.id)
            p = models.Patient(employer_id=owner.id, numero_dossier="B06-TEST-"+label, nom="CI-SYNTHETIC", prenom="Fixture",
                               date_naissance=datetime(2000,1,1), sexe="F")
            db.add(p); db.flush(); patients.append(p.id)
            db.add(models.DossierClinique(patient_id=p.id))
            db.add(models.CabinetConfig(owner_id=owner.id, nom_cabinet="Synthetic G4",
                                        nom_praticien="Synthetic", is_initialized=True))
        db.add(models.User(email="g4-restricted@example.com", hashed_password=get_password_hash(password),
                           role=models.UserRole.SECRETAIRE, employer_id=owners[0],
                           is_active=True, is_licensed=True, permissions={"patients": False},
                           approval_status=models.ApprovalStatus.APPROVED.value))
        db.commit()
    iam_pw = secrets.token_hex(32)
    role_urls = {}
    with admin.begin() as c:
        def newrole(role, pw):
            c.exec_driver_sql(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD %s", (pw,))
            c.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {role}")
        c.exec_driver_sql("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        c.exec_driver_sql("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC")
        c.exec_driver_sql("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC")
        newrole("dc_g4_iam", iam_pw)
        # Existing auth and read-only Desktop bootstrap use this distinct role.
        # It has no direct clinical_assets access or membership in either writer.
        c.exec_driver_sql("GRANT SELECT ON ALL TABLES IN SCHEMA public TO dc_g4_iam")
        c.exec_driver_sql("REVOKE ALL ON clinical_assets FROM dc_g4_iam")
        c.exec_driver_sql("GRANT INSERT,UPDATE ON audit_logs,workstation_modes,workstation_security_policies,workstation_pairing_codes,revoked_tokens TO dc_g4_iam")
        c.exec_driver_sql("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO dc_g4_iam")
        for table in ("users","patients","clinical_assets","audit_logs"):
            c.exec_driver_sql(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            c.exec_driver_sql(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for table in ("users","patients","audit_logs"):
            c.exec_driver_sql(f"CREATE POLICY g4_iam_read ON {table} FOR SELECT TO dc_g4_iam USING (true)")
        c.exec_driver_sql("CREATE POLICY g4_iam_audit ON audit_logs FOR INSERT TO dc_g4_iam WITH CHECK (true)")
        # Enforce parent tenant/patient even if a restricted writer executes direct SQL.
        # Additive constraints only on this disposable baseline, not product migrations.
        c.exec_driver_sql("ALTER TABLE clinical_assets ADD CONSTRAINT g4_parent_scope_key UNIQUE (id,employer_id,patient_id)")
        c.exec_driver_sql("ALTER TABLE clinical_assets ADD CONSTRAINT g4_parent_scope_fk FOREIGN KEY (parent_asset_id,employer_id,patient_id) REFERENCES clinical_assets(id,employer_id,patient_id)")
        cols = ",".join(col.name for col in ClinicalAsset.__table__.columns if col.name != "id")
        for idx,tenant in enumerate(owners):
            role = ("dc_g4_profile_a","dc_g4_profile_b")[idx]
            pw = secrets.token_hex(32); newrole(role,pw)
            role_urls[tenant] = url(role,pw)
            c.exec_driver_sql(f"GRANT SELECT (id,employer_id) ON users TO {role}")
            c.exec_driver_sql(f"GRANT SELECT ON patients,clinical_assets TO {role}")
            c.exec_driver_sql(f"GRANT UPDATE (photo_url) ON patients TO {role}")
            c.exec_driver_sql(f"GRANT INSERT ({cols}) ON clinical_assets TO {role}")
            c.exec_driver_sql(f"GRANT UPDATE (sha256,byte_size,storage_key,storage_format,stored_at,updated_at) ON clinical_assets TO {role}")
            c.exec_driver_sql(f"GRANT INSERT ON audit_logs TO {role}")
            c.exec_driver_sql(f"GRANT SELECT (id,timestamp) ON audit_logs TO {role}")
            c.exec_driver_sql(f"GRANT USAGE ON SEQUENCE clinical_assets_id_seq,audit_logs_id_seq TO {role}")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_users ON users FOR SELECT TO {role} USING (coalesce(employer_id,id)={tenant})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_patients ON patients FOR SELECT TO {role} USING (employer_id={tenant})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_photo ON patients FOR UPDATE TO {role} USING (employer_id={tenant}) WITH CHECK (employer_id={tenant} AND (photo_url IS NULL OR photo_url='/api/patients/'||id||'/photo'))")
            shape = "(asset_type='PHOTO' AND ((source_kind='UPLOAD' AND source_ref='PATIENT_PROFILE_PHOTO' AND parent_asset_id IS NULL) OR (source_kind='DERIVED' AND source_ref='C3_THUMBNAIL_V1' AND parent_asset_id IS NOT NULL)))"
            own = f"employer_id={tenant} AND {shape}"
            predicate = (own + f" AND created_by IS NOT NULL AND EXISTS (SELECT 1 FROM users u WHERE u.id=clinical_assets.created_by AND coalesce(u.employer_id,u.id)={tenant})"
                         + f" AND EXISTS (SELECT 1 FROM patients p WHERE p.id=clinical_assets.patient_id AND p.employer_id={tenant} AND p.deleted_at IS NULL)")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_asset_read ON clinical_assets FOR SELECT TO {role} USING ({own})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_asset_insert ON clinical_assets FOR INSERT TO {role} WITH CHECK ({predicate})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_asset_update ON clinical_assets FOR UPDATE TO {role} USING ({own}) WITH CHECK ({predicate})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_audit_read ON audit_logs FOR SELECT TO {role} USING (employer_id={tenant})")
            c.exec_driver_sql(f"CREATE POLICY g4_{idx}_audit_insert ON audit_logs FOR INSERT TO {role} WITH CHECK (employer_id={tenant} AND action IN ('PATIENT_PROFILE_PHOTO_REPLACED','PATIENT_PROFILE_PHOTO_REMOVED') AND resource_type='Patient' AND EXISTS (SELECT 1 FROM users u WHERE u.id=audit_logs.user_id AND coalesce(u.employer_id,u.id)={tenant}))")
        # Separate role restricted to the one synthetic patient and actor.
        role="dc_b06_synthetic_writer"
        pw=secrets.token_hex(32);newrole(role,pw)
        tenant,patient=owners[0],patients[0]
        c.exec_driver_sql(f"GRANT SELECT (id,employer_id) ON users TO {role}")
        c.exec_driver_sql(f"GRANT SELECT ON patients,clinical_assets TO {role}")
        c.exec_driver_sql(f"GRANT INSERT ({cols}) ON clinical_assets TO {role}")
        c.exec_driver_sql(f"GRANT UPDATE (sha256,byte_size,storage_key,storage_format,stored_at,updated_at) ON clinical_assets TO {role}")
        c.exec_driver_sql(f"GRANT INSERT ON audit_logs TO {role}")
        c.exec_driver_sql(f"GRANT SELECT (id,timestamp,action,employer_id,user_id,resource_type,resource_id) ON audit_logs TO {role}")
        c.exec_driver_sql(f"GRANT USAGE ON SEQUENCE clinical_assets_id_seq,audit_logs_id_seq TO {role}")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_users ON users FOR SELECT TO {role} USING (id={tenant})")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_patient ON patients FOR SELECT TO {role} USING (id={patient} AND employer_id={tenant} AND deleted_at IS NULL)")
        own=(f"employer_id={tenant} AND patient_id={patient} AND created_by={tenant} "
             "AND asset_type='RADIOGRAPH' AND source_kind='IMPORT' AND parent_asset_id IS NULL "
             "AND source_ref ~ '^B06_SYNTHETIC_REVIEW:[0-9a-f]{32}$'")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_read ON clinical_assets FOR SELECT TO {role} USING ({own})")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_insert ON clinical_assets FOR INSERT TO {role} WITH CHECK ({own})")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_update ON clinical_assets FOR UPDATE TO {role} USING ({own}) WITH CHECK ({own})")
        audit=(f"employer_id={tenant} AND user_id={tenant} AND action='B06_SYNTHETIC_MEDIA_STORED' "
               "AND resource_type='ClinicalAsset'")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_audit_read ON audit_logs FOR SELECT TO {role} USING ({audit})")
        c.exec_driver_sql(f"CREATE POLICY b06_writer_audit_insert ON audit_logs FOR INSERT TO {role} WITH CHECK ({audit})")
        c.exec_driver_sql("CREATE UNIQUE INDEX b06_synthetic_capture_unique ON clinical_assets(employer_id,patient_id,source_ref) WHERE source_kind='IMPORT' AND asset_type='RADIOGRAPH' AND source_ref ~ '^B06_SYNTHETIC_REVIEW:[0-9a-f]{32}$'")
    return owners,patients,url("dc_g4_iam",iam_pw),role_urls,url(role,pw)


def run(root, port, admin_pw):
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    from PIL import Image
    import httpx
    def url(role,pw):
        return URL.create("postgresql+psycopg2",username=role,password=pw,host="127.0.0.1",port=port,database=DB)
    admin_url = url("postgres",admin_pw)
    os.environ["DATABASE_URL"] = admin_url.render_as_string(hide_password=False)
    from backend.core.runtime_safety import database_target_fingerprint
    os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"] = database_target_fingerprint(os.environ["DATABASE_URL"])
    admin = create_engine(admin_url, hide_parameters=True, pool_pre_ping=True)
    password = secrets.token_urlsafe(24)
    owners,patients,iam_url,urls,transfer_url = provision(admin,url,password)
    env = dict(os.environ, DATABASE_URL=iam_url.render_as_string(hide_password=False),
               DC_G4_WRITER_URLS=json.dumps({k:v.render_as_string(hide_password=False) for k,v in urls.items()}),
               DC_SYNTH_PASSWORD=password)
    env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"] = database_target_fingerprint(env["DATABASE_URL"])
    from backend.services.imaging_acquisition_review_rebuild import ReviewQueue, fixture_png
    os.environ["DC_B06_REVIEW_REHEARSAL"] = "1"
    scope = (owners[0], patients[0], owners[0])
    queue = ReviewQueue(root, *scope)
    # Real filesystem handoff, same product queue, synthetic bytes only.
    from backend.services.clinical_asset_storage import _atomic_write
    ready = root/"b06-synthetic.png.ready"
    partial = root/"b06-synthetic.png.part"
    raw = fixture_png()
    _atomic_write(partial, raw)
    check("B06_COLLECT_PARTIAL_IGNORED", queue.collect_ready()=="WAITING" and not queue.path.exists())
    def reject_ready(label):
        try:
            queue.collect_ready()
        except (ValueError, OSError):
            check("B06_COLLECT_"+label, not queue.path.exists())
        else:
            raise RuntimeError("G4_RUNTIME_B06_COLLECT_ACCEPTED_"+label)
    _atomic_write(ready, b"not a generated capture")
    reject_ready("INVALID_REFUSED")
    check("B06_COLLECT_INVALID_RETAINED",ready.read_bytes()==b"not a generated capture")
    # Only the harness removes its own negative fixtures in this disposable root.
    ready.unlink()
    _atomic_write(ready,b"x"*8193)
    reject_ready("OVERSIZE_REFUSED")
    ready.unlink()
    ready.symlink_to(partial)
    reject_ready("SYMLINK_REFUSED")
    ready.unlink()
    os.mkfifo(ready,0o600)
    reject_ready("FIFO_REFUSED")
    ready.unlink()
    os.link(partial,ready)
    reject_ready("HARDLINK_REFUSED")
    ready.unlink()
    os.replace(partial,ready)
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    check("B06_COLLECT_READY",queue.collect_ready()=="COLLECTED" and ready.read_bytes()==raw)
    original=queue.path.read_bytes()
    check("B06_COLLECT_DUPLICATE",queue.collect_ready()=="DUPLICATE" and queue.path.read_bytes()==original)
    check("B06_COLLECT_RESTART_DUPLICATE",ReviewQueue(root,*scope).collect_ready()=="DUPLICATE" and queue.path.read_bytes()==original)
    env.update(DC_B06_REVIEW_REHEARSAL="1", DC_B06_ROOT=str(root), DC_B06_SCOPE=json.dumps(scope), DC_B06_WRITER_URL=transfer_url.render_as_string(hide_password=False))
    def child(bind=True):
        child_env = dict(env,DC_G4_BIND="1" if bind else "0")
        log = (root/"api.log").open("wb")
        proc = subprocess.Popen([sys.executable,"-B","-m","scripts.ci_lot06_g4_runtime","--serve"],
                                env=child_env,stdout=log,stderr=log)
        log.close()
        try:
            for _ in range(120):
                require(proc.poll() is None,"G4_RUNTIME_API_EXIT")
                try:
                    with socket.create_connection(("127.0.0.1",8008),timeout=.5):
                        return proc
                except OSError:
                    time.sleep(.5)
            raise RuntimeError("G4_RUNTIME_API_START")
        except BaseException:
            stop(proc); raise
    def stop(proc):
        if proc is not None:
            proc.terminate()
            try: proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=10)
    def new_client():
        return httpx.Client(base_url="http://127.0.0.1:8008",trust_env=False,timeout=30)
    def login(c,label,enroll=True):
        r=c.post("/api/auth/login",data={"username":f"g4-{label}@example.com","password":password})
        check("LOGIN_"+label.upper(),r.status_code==200)
        c.headers["Authorization"]="Bearer "+r.json()["access_token"]
        if enroll:
            r=c.post("/api/workstation/enroll",json={"accountPassword":password})
            if r.status_code != 200 or not c.cookies.get("dc_workstation"):
                print("G4_RUNTIME_ENROLL_STATUS", r.status_code, "cookie_present", bool(c.cookies.get("dc_workstation")), flush=True)
                # Bounded diagnostic only; never print a response body, SQL or credentials.
                import re
                for code in sorted(set(re.findall(r"psycopg2\.errors\.([A-Za-z]+)", (root/"api.log").read_text(errors="replace")))):
                    print("G4_RUNTIME_DB_ERROR_TYPE", code, flush=True)
            check("ENROLL_"+label.upper(),r.status_code==200 and bool(c.cookies.get("dc_workstation")))
    def path(p):return f"/api/patients/{p}/photo"
    def image(color):
        out=io.BytesIO();Image.new("RGB",(96,96),color).save(out,format="PNG");return out.getvalue()
    red,blue,green=image("red"),image("blue"),image("green")
    (root/"green.png").write_bytes(green)
    def upload(c,p,raw):
        return c.post(path(p),files={"file":("synthetic.png",raw,"image/png")})
    def get(c,p):return c.get(path(p))
    def denied(engine,sql,states=("42501",)):
        try:
            with engine.begin() as c:c.exec_driver_sql(sql)
        except DBAPIError as exc:return getattr(exc.orig,"pgcode",None) in states
        return False
    def snapshot():
        with admin.connect() as c:
            return tuple(c.exec_driver_sql("SELECT id,employer_id,patient_id,created_by,parent_asset_id,source_kind,sha256,storage_key FROM clinical_assets ORDER BY id").all())
    proc=None; vite=None; engines=[]
    try:
        proc=child()
        with ExitStack() as stack:
            a,b,r,anon=(stack.enter_context(new_client()) for _ in range(4))
            login(a,"a");login(b,"b");login(r,"restricted",False)
            r.cookies.set("dc_workstation",a.cookies.get("dc_workstation"))
            pa,pb=patients
            check("ANON",get(anon,pa).status_code==401)
            check("RBAC",get(r,pa).status_code==403 and upload(r,pa,red).status_code==403)
            check("EMPTY",get(a,pa).status_code==404)
            x,y=upload(a,pa,red),upload(b,pb,blue)
            check("HTTP_WRITES",x.status_code==200 and y.status_code==200)
            aa,bb=x.json()["asset_id"],y.json()["asset_id"]
            old,other=get(a,pa),get(b,pb)
            check("HTTP_READS",old.status_code==other.status_code==200 and old.content!=other.content
                  and "no-store" in old.headers.get("cache-control",""))
            before=snapshot()
            check("HTTP_CROSS_TENANT",get(a,pb).status_code==403 and upload(a,pb,green).status_code==403
                  and a.delete(path(pb)).status_code==403 and get(b,pa).status_code==403)
            check("INVALID_ROLLBACK",upload(a,pa,b"invalid").status_code==422 and snapshot()==before
                  and get(a,pa).content==old.content)
            check("CROSS_INVARIANT",get(b,pb).content==other.content and snapshot()==before)
            for idx,tenant in enumerate(owners):
                e=create_engine(urls[tenant],hide_parameters=True);engines.append(e)
                with e.connect() as c:
                    check("SQL_ROLE_"+str(idx),c.exec_driver_sql("SELECT current_user").scalar_one()==urls[tenant].username)
                    check("SQL_PATIENT_"+str(idx),tuple(c.exec_driver_sql("SELECT id FROM patients").scalars())==(patients[idx],))
                    check("SQL_ASSET_"+str(idx),len(list(c.exec_driver_sql("SELECT id FROM clinical_assets")))==2)
                    check("SQL_ACTOR_"+str(idx),set(c.exec_driver_sql("SELECT created_by FROM clinical_assets").scalars())=={tenant})
                check("SQL_HASH_DENIED_"+str(idx),denied(e,"SELECT hashed_password FROM users"))
                check("SQL_OTHER_PATIENT_"+str(idx),denied(e,"UPDATE patients SET nom='forbidden'"))
                foreign=owners[1-idx]; fp=patients[1-idx]
                check("SQL_CROSS_INSERT_"+str(idx),denied(e,f"INSERT INTO clinical_assets(employer_id,patient_id,asset_type,source_kind,source_ref,created_by) VALUES({foreign},{fp},'PHOTO','UPLOAD','PATIENT_PROFILE_PHOTO',{foreign})"))
                check("SQL_CROSS_PARENT_"+str(idx),denied(e,f"INSERT INTO clinical_assets(employer_id,patient_id,asset_type,source_kind,source_ref,created_by,parent_asset_id) VALUES({tenant},{patients[idx]},'PHOTO','DERIVED','C3_THUMBNAIL_V1',{tenant},{(bb,aa)[idx]})",("23503","42501")))
            iam=create_engine(iam_url,hide_parameters=True);engines.append(iam)
            check("IAM_NO_MEDIA",denied(iam,"SELECT id FROM clinical_assets") and denied(iam,"UPDATE clinical_assets SET byte_size=1"))
            check("IAM_NO_ROLE_SWITCH",denied(iam,"SET ROLE dc_g4_profile_a"))
            with admin.connect() as c:
                check("AUDIT_COMMITTED",c.exec_driver_sql("SELECT count(*) FROM audit_logs WHERE action='PATIENT_PROFILE_PHOTO_REPLACED'").scalar_one()==2)
            # Inject a genuine database audit failure; no false success or partial row.
            with admin.begin() as c:c.exec_driver_sql("REVOKE INSERT ON audit_logs FROM dc_g4_profile_a")
            try:
                check("AUDIT_FAILURE_CLOSED",upload(a,pa,green).status_code==503 and snapshot()==before and get(a,pa).content==old.content)
            finally:
                with admin.begin() as c:c.exec_driver_sql("GRANT INSERT ON audit_logs TO dc_g4_profile_a")
            stop(proc);proc=child(False)
            check("NO_BINDING_NO_FALLBACK",get(a,pa).status_code==503 and upload(a,pa,green).status_code==503 and snapshot()==before)
            stop(proc);proc=child()
            check("RESTART_PERSISTENCE",get(a,pa).content==old.content and get(b,pb).content==other.content)
            # B06: actual IAM and persistent synthetic queue, no clinical grant.
            review_path = f"/api/imaging/acquisition/synthetic-review/{pa}"
            check("B06_ANON", anon.get(review_path).status_code == 401)
            check("B06_RBAC", r.get(review_path).status_code == 403)
            check("B06_TENANT", b.get(review_path).status_code == 403)
            check("B06_HUB_DENIED", a.get(review_path).status_code == 423)
            # Enrolment alone leaves default_experience=None. Use real owner PIN/mode APIs.
            pin = str(secrets.randbelow(900000) + 100000)
            check("B06_PIN_SETUP", a.post("/api/workstation/owner-pin", json={"accountPassword":password,"newPin":pin}).status_code == 200)
            mode = a.post("/api/workstation/mode", json={"mode":"cabinet","ownerPin":pin})
            check("B06_CABINET_MODE", mode.status_code == 200 and mode.json()["defaultExperience"] == "cabinet")
            state = a.get("/api/workstation/bootstrap")
            check("B06_CABINET_READBACK", state.status_code == 200 and state.json()["defaultExperience"] == "cabinet")
            practitioner = a.get(f"/api/patients/{pa}/practitioner")
            check("B06_PRACTITIONER_HTTP", practitioner.status_code == 200 and practitioner.json() == {"patient_id":pa,"practitioner":None})
            check("B06_PRACTITIONER_CROSS_TENANT", b.get(f"/api/patients/{pa}/practitioner").status_code == 403)
            pending = a.get(review_path)
            if pending.status_code != 200:
                # Only emit status and a known symbolic error, never response data.
                detail = pending.json().get("detail") if pending.headers.get("content-type","").startswith("application/json") else None
                print("G4_RUNTIME_B06_PENDING_STATUS", pending.status_code, detail if isinstance(detail,str) and detail in {"B06_REVIEW_UNAVAILABLE","B06_REVIEW_PERMISSION","B06_REVIEW_SCOPE","B06_REVIEW_STATION","B06_REVIEW_SESSION","B06_REVIEW_PATIENT"} else "OTHER", flush=True)
            check("B06_PENDING", pending.status_code == 200 and pending.json()["status"] == "PENDING")
            p = pending.json()
            check("B06_NO_CLINICAL", p["clinical_enabled"] is False and p["server_confirmed"] is False)
            preview_path = review_path + "/preview"
            check("B06_BAD_CHALLENGE", a.get(preview_path, headers={"X-DC-Review-Challenge": "0"*64}).status_code == 409)
            early = dict(challenge=p["challenge"], capture=p["capture"], sha256=p["sha256"], numero_dossier="B06-TEST-a", date_naissance="2000-01-01", confirmed=True)
            check("B06_NO_PREVIEW_NO_REVIEW", a.post(review_path,json=early).status_code == 503)
            preview = a.get(preview_path, headers={"X-DC-Review-Challenge": p["challenge"]})
            import hashlib
            check("B06_BYTES", preview.status_code == 200 and hashlib.sha256(preview.content).hexdigest() == p["sha256"])
            bad = dict(challenge=p["challenge"], capture=p["capture"], sha256=p["sha256"], numero_dossier="WRONG", date_naissance="2000-01-01", confirmed=True)
            check("B06_WRONG_ID", a.post(review_path,json=bad).status_code == 409)
            check("B06_NO_CHECK", a.post(review_path,json={**early,"confirmed":False}).status_code == 409)
            check("B06_WRONG_HASH", a.post(review_path,json={**early,"sha256":"0"*64}).status_code == 503)
            check("B06_FORBIDDEN_CONTEXT", a.post(review_path,json={**early,"tenant":owners[0]}).status_code == 422)
            check("B06_NO_ASSET_WRITE", snapshot() == before)
            transfer_engine=create_engine(transfer_url,hide_parameters=True);engines.append(transfer_engine)
            try:queue.transfer_reviewed_synthetic(transfer_engine)
            except ValueError as exc:check("B06_TRANSFER_BEFORE_REVIEW_DENIED",str(exc)=="B06_TRANSFER_NOT_REVIEWED" and snapshot()==before)
            else:raise RuntimeError("G4_RUNTIME_B06_TRANSFER_EARLY_ACCEPTED")
            transfer_path=review_path+"/transfer"
            payload={"capture":p["capture"],"sha256":p["sha256"]}
            check("B06_TRANSFER_HTTP_ANON",anon.post(transfer_path,json=payload).status_code==401)
            check("B06_TRANSFER_HTTP_TENANT",b.post(transfer_path,json=payload).status_code==403)
            check("B06_TRANSFER_HTTP_RBAC",r.post(transfer_path,json=payload).status_code==403)
            check("B06_TRANSFER_HTTP_EARLY",a.post(transfer_path,json=payload).status_code==409 and snapshot()==before)
            # Real built Desktop editor, independent browser login/enrollment and crop.
            browser_env=dict(os.environ,DC_SYNTH_PASSWORD=password,DC_B06_SYNTH_PIN=pin,DC_G4_PATIENT=str(pa),
                             DC_G4_FOREIGN_PATIENT=str(pb),DC_G4_ROOT=str(root))
            vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","preview","--outDir","dist-rehearsal","--host","127.0.0.1","--port","5173","--strictPort"],cwd="frontend",env=browser_env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            # Verify the UI's actual failed transfer before permitting its retry.
            pretransfer=snapshot()
            with admin.begin() as c:c.exec_driver_sql("REVOKE INSERT ON audit_logs FROM dc_b06_synthetic_writer")
            browser_proc=None
            try:
                browser_proc=subprocess.Popen(["node","frontend/scripts/ci-lot06-g4-profile.mjs"],env=browser_env)
                deadline=time.monotonic()+120
                while not (root/"b06-ui-transfer-refused").exists():
                    require(browser_proc.poll() is None and time.monotonic()<deadline,"G4_RUNTIME_B06_UI_REFUSAL_MISSING")
                    time.sleep(.1)
                check("B06_TRANSFER_AUDIT_ROLLBACK",snapshot()==pretransfer)
                with admin.begin() as c:
                    check("B06_TRANSFER_NO_FALSE_AUDIT",c.exec_driver_sql("SELECT count(*) FROM audit_logs WHERE action='B06_SYNTHETIC_MEDIA_STORED'").scalar_one()==0)
                    c.exec_driver_sql("GRANT INSERT ON audit_logs TO dc_b06_synthetic_writer")
                _atomic_write(root/"b06-ui-transfer-retry",b"retry")
                require(browser_proc.wait(timeout=120)==0,"G4_RUNTIME_B06_UI_TRANSFER_FAILED")
            finally:
                if browser_proc is not None and browser_proc.poll() is None:stop(browser_proc)
                with admin.begin() as c:c.exec_driver_sql("GRANT INSERT ON audit_logs TO dc_b06_synthetic_writer")
            after_browser=snapshot()
            imports=[x for x in after_browser if x[5]=="IMPORT"]
            check("B06_TRANSFER_SINGLE_ASSET",len(imports)==1 and set(pretransfer).issubset(set(after_browser)))
            check("B06_TRANSFER_HTTP_OTHER_SESSION",a.post(transfer_path,json=payload).status_code==409)
            check("B06_TRANSFER_HTTP_CONTEXT_FORBIDDEN",a.post(transfer_path,json={**payload,"tenant":owners[0]}).status_code==422)
            check("DESKTOP_HTTP_READBACK",get(a,pa).status_code==200 and get(a,pa).content!=old.content and get(b,pb).content==other.content)
            after_review = a.get(review_path)
            check("B06_REVIEW_READBACK", after_review.status_code == 200 and after_review.json()["status"] == "SYNTHETIC_REVIEWED" and after_review.json()["server_confirmed"] is False)
            check("B06_REPLAY", a.post(review_path,json={**bad,"numero_dossier":"B06-TEST-a"}).status_code == 503)
            check("B06_ENCRYPTED_QUEUE", (root/"b06-review.bin").read_bytes().startswith(b"DCM1") and b"SYNTHETIC_REVIEW_ONLY" not in (root/"b06-review.bin").read_bytes())
            stop(proc);proc=child()
            check("B06_RESTART", a.get(review_path).json() == after_review.json())
            check("B06_RESTART_PREVIEW_DENIED", a.get(preview_path,headers={"X-DC-Review-Challenge":p["challenge"]}).status_code == 409)
            stop(proc);proc=None
            encrypted=(root/"b06-review.bin").read_bytes()
            from backend.services.clinical_asset_storage import _atomic_write
            try:
                _atomic_write(root/"b06-review.bin",encrypted[:-1]+bytes([encrypted[-1]^1]))
                try:queue._read()
                except Exception:check("B06_TAMPER_REFUSED",True)
                else:raise RuntimeError("G4_RUNTIME_B06_TAMPER_ACCEPTED")
            finally:_atomic_write(root/"b06-review.bin",encrypted)
            proc=child()
            check("B06_RESTORE_READBACK",a.get(review_path).json()==after_review.json())
            check("B06_COLLECT_REVIEW_PRESERVED",queue.collect_ready()=="DUPLICATE" and queue.path.read_bytes()==encrypted and ready.read_bytes()==raw)
            print("B06_SYNTHETIC_REVIEW_ONLY_PASS clinical=false server_confirmed=false",flush=True)
            check("B06_TRANSFER_ROLE_NO_PROFILE_WRITE",denied(transfer_engine,"UPDATE patients SET photo_url=NULL"))
            check("B06_TRANSFER_ROLE_NO_DELETE",denied(transfer_engine,"DELETE FROM clinical_assets"))
            check("B06_TRANSFER_ROLE_NO_OTHER_PATIENT",denied(transfer_engine,f"INSERT INTO clinical_assets(employer_id,patient_id,created_by,asset_type,source_kind,source_ref) VALUES({owners[1]},{pb},{owners[1]},'RADIOGRAPH','IMPORT','B06_SYNTHETIC_REVIEW:'||repeat('a',32))"))
            pretransfer=snapshot()
            receipt=queue.transfer_reviewed_synthetic(transfer_engine)
            check("B06_TRANSFER_RECEIPT",receipt["status"]=="SYNTHETIC_MEDIA_STORED" and receipt["clinical_enabled"] is False and receipt["server_confirmed"] is False and receipt["sha256"]==p["sha256"])
            posttransfer=snapshot()
            check("B06_TRANSFER_ALREADY_COMMITTED",posttransfer==pretransfer and receipt["asset_id"]==imports[0][0])
            check("B06_TRANSFER_RETRY",queue.transfer_reviewed_synthetic(transfer_engine)==receipt and snapshot()==posttransfer)
            check("B06_TRANSFER_RESTART_READBACK",ReviewQueue(root,*scope).transfer_reviewed_synthetic(transfer_engine)==receipt and snapshot()==posttransfer)
            check("B06_TRANSFER_QUEUE_RETAINED",queue.path.read_bytes()==encrypted and ready.read_bytes()==raw)
            print("B06_SYNTHETIC_MEDIA_FUE_I_PASS clinical=false server_confirmed=false",flush=True)
            check("DELETE",a.delete(path(pa)).status_code==204 and get(a,pa).status_code==404 and get(b,pb).content==other.content)
            # Canonical logout contract: HTTP 204, not 200. Test persistence
            # independently of cookie clearing and the process-local blacklist.
            from jose import jwt
            refresh_token=a.cookies.get("refresh_token")
            access_token=a.headers["Authorization"].split(" ",1)[1]
            check("LOGOUT_TOKENS_PRESENT",bool(refresh_token and access_token))
            jtis={jwt.get_unverified_claims(t)["jti"] for t in (access_token,refresh_token)}
            check("LOGOUT_DISTINCT_JTIS",len(jtis)==2)
            result=a.post("/api/auth/logout",json={"refresh_token":refresh_token})
            print("G4_RUNTIME_LOGOUT_STATUS",result.status_code,flush=True)
            check("LOGOUT_204",result.status_code==204 and not result.content)
            with admin.connect() as c:
                stored=set(c.execute(text("SELECT jti FROM revoked_tokens WHERE jti IN (:a,:b)"),
                                     dict(zip(("a","b"),sorted(jtis)))).scalars())
                check("REVOKE_DURABLE",stored==jtis)
            check("REVOKE",get(a,pa).status_code==401 and upload(a,pa,green).status_code==401)
            stop(proc);proc=child()
            check("B06_TRANSFER_REVOKED",a.post(transfer_path,json=payload).status_code==401)
            check("REVOKE_RESTART",get(a,pa).status_code==401 and upload(a,pa,green).status_code==401
                  and get(b,pb).content==other.content)
            with admin.connect() as c:
                check("FINAL_AUDIT",c.exec_driver_sql("SELECT count(*) FROM audit_logs WHERE action='PATIENT_PROFILE_PHOTO_REPLACED'").scalar_one()==3
                      and c.exec_driver_sql("SELECT count(*) FROM audit_logs WHERE action='PATIENT_PROFILE_PHOTO_REMOVED'").scalar_one()==1)
            check("ENCRYPTED_MEDIA",any(p.is_file() for p in (root/"rehearsal-media").rglob("*")))
        print("G4_RUNTIME_PROFILE_FUE_G_PASS clinical=false cabinet=false",flush=True)
    finally:
        stop(vite);stop(proc)
        for e in engines:e.dispose()
        admin.dispose()


def main():
    guard()
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    name="dc-g4-profile-"+secrets.token_hex(10)
    password=secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="dc-g4-profile-rehearsal-",dir=runner) as tmp:
        root=Path(tmp)
        for d in ("home","rehearsal-media","data","runtime","config"): (root/d).mkdir()
        os.environ.update(ENVIRONMENT="e2e_install_rehearsal",HOME=str(root/"home"),
                          DIGITALCROWN_USER_DATA_DIR=str(root/"data"),DIGITALCROWN_CONFIG_DIR=str(root/"config"),
                          DIGITALCROWN_RUNTIME_DIR=str(root/"runtime"),MEDIA_ROOT=str(root/"rehearsal-media"),
                          DIGITALCROWN_ISOLATED_RUNTIME="true",SECRET_KEY=secrets.token_hex(32),
                          CABINET_MASTER_KEY_HEX=secrets.token_hex(32),MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),
                          ALLOWED_ORIGINS="http://127.0.0.1:5173",TELEMETRY_ENABLED="false",
                          GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",
                          PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        os.environ[FLAG]="1"
        started=False
        try:
            docker("run","--detach","--rm","--name",name,"-e","POSTGRES_PASSWORD","-e","POSTGRES_DB",
                   "-p","127.0.0.1::5432","postgres:18",
                   env=dict(os.environ,POSTGRES_PASSWORD=password,POSTGRES_DB=DB))
            started=True
            endpoint=docker("port",name,"5432/tcp")
            require(endpoint.startswith("127.0.0.1:"),"G4_RUNTIME_LOOPBACK")
            # Wait for the actual DB to accept connections before metadata bootstrap.
            import psycopg2
            port=int(endpoint.split(":")[-1])
            for _ in range(60):
                try:
                    with psycopg2.connect(host="127.0.0.1",port=port,dbname=DB,user="postgres",password=password,connect_timeout=2) as c: pass
                    c.close();break
                except psycopg2.Error:time.sleep(1)
            else:raise RuntimeError("G4_RUNTIME_DB_START")
            run(root,port,password)
        finally:
            if started:docker("rm","-f",name)
            print("G4_RUNTIME_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    try:
        if sys.argv[1:]==["--serve"]:serve()
        else:main()
    except Exception as exc:
        print("G4_RUNTIME_FAILURE",type(exc).__name__,flush=True)
        for frame in traceback.extract_tb(exc.__traceback__)[-8:]:
            print("G4_RUNTIME_FRAME",Path(frame.filename).name,frame.lineno,flush=True)
        if isinstance(exc,RuntimeError) and str(exc).startswith("G4_"):print(str(exc),flush=True)
        raise SystemExit(1) from None
