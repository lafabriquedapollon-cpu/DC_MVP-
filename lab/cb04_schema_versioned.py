"""CB04 real versioned migration LAB: anchored snapshot, not the canonical graph."""
import os, json, secrets, socket, subprocess, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="5520cff064f64e1cb7b46eb777eb1b44c2de8c14"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"lab/cb04_schema_versioned.py","lab/cb04_schema_versions/cb04_deadline_v1_lab.py",".github/workflows/cb04-schema-versioned.yml"}
root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
kind=os.environ["DC_DB_KIND"]
target=os.environ["DATABASE_URL"]
assert kind in {"postgresql","sqlcipher"}
if kind=="postgresql":
    u=urlsplit(target)
    assert (u.scheme,u.hostname,u.port,u.username,u.path)==("postgresql","127.0.0.1",5432,"cb04_lab","/cb04_read_lab")
    assert not u.query and not u.fragment
else:
    assert target=="sqlite:///"+str(root/"race.db") and not (root/"race.db").exists()
assert Path(os.environ["MEDIA_ROOT"]).resolve()==root/"rehearsal-media"
import sqlalchemy as sa
from backend import database,models
from backend.config import settings
from backend.main import app
from backend.security import get_password_hash
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.models_document_provenance_p3 import install_document_provenance_p3
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD,assert_database_at_current_head
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.postgresql_alembic_baseline import bootstrap_empty_postgresql_to_head

import shutil
from datetime import timezone
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.routers.auth import has_permission
from backend.services.bot.lab_deadline_contract_cb04 import UTC_ORIGIN, normalize_explicit_deadline, classify_deadline
from backend.services.bot.daily_lab_cb04 import build_daily_lab

engine=database.engine
assert engine.dialect.name==("postgresql" if kind=="postgresql" else "sqlite")
install_document_provenance_p3()
register_operator_baseline_metadata(models.Base.metadata)
with engine.begin() as c:
    assert not sa.inspect(c).get_table_names()
    if kind=="postgresql":
        assert c.exec_driver_sql("SELECT current_database()").scalar()=="cb04_read_lab"
        assert bootstrap_empty_postgresql_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
        version=c.exec_driver_sql("SHOW server_version").scalar()
    else:
        assert engine.url.drivername=="sqlite+pysqlcipher"
        version=c.exec_driver_sql("PRAGMA cipher_version").scalar()
        assert version
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
assert_database_at_current_head(engine)
if kind=="sqlcipher":assert (root/"race.db").read_bytes()[:16]!=b"SQLite format 3\x00"
print("CB04_DB_READY",kind,CURRENT_ALEMBIC_HEAD,flush=True)
# Preserve a non-secret RED checkpoint if synthetic fixture preparation fails.
(root/"report.json").write_text(json.dumps({
    "harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
    "database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,
    "checks":[],"verdict":"RED","stage":"fixture_preparation"
},indent=2)+"\n")

password=secrets.token_urlsafe(28)
# Reserved documentation domain accepted by EmailStr. Namespace has loopback only;
# no email delivery or external DNS.
from pydantic import TypeAdapter, EmailStr
for label in ("owner","secretary","denied","foreign"):
    email=f"cb04-{label}@example.com"
    assert TypeAdapter(EmailStr).validate_python(email)==email
def seed_user(db,label,role,owner=None,permissions=None):
    u=models.User(email=f"cb04-{label}@example.com",hashed_password=get_password_hash(password),role=role,
        employer_id=owner,nom_complet="Synthetic "+label,is_active=True,is_licensed=True,
        approval_status=models.ApprovalStatus.APPROVED.value)
    if permissions is not None:u.permissions=permissions
    db.add(u);db.flush();return u.id
with database.SessionLocal() as db:
    assert db.query(models.User).count()==db.query(models.Patient).count()==0
    owner_id=seed_user(db,"owner",models.UserRole.DENTISTE)
    secretary_id=seed_user(db,"secretary",models.UserRole.SECRETAIRE,owner_id,{"agenda":True,"patients":False})
    denied_id=seed_user(db,"denied",models.UserRole.SECRETAIRE,owner_id,{"agenda":False,"patients":True,"accounting":True})
    foreign_id=seed_user(db,"foreign",models.UserRole.DENTISTE)
    day=datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)).date()
    start=datetime.combine(day,datetime.min.time())
    def patient(owner,n,deleted=False):
        row=models.Patient(numero_dossier="CB04-"+n,nom="SYNTHETIC_PRIVATE",prenom=n,sexe="F",
                           date_naissance=datetime(1990,1,1),employer_id=owner,
                           deleted_at=start if deleted else None)
        db.add(row);db.flush();return row.id
    pa=patient(owner_id,"A");pb=patient(foreign_id,"B");pd=patient(owner_id,"DELETED",True)
    def act(p,owner):
        row=models.Acte(patient_id=p,praticien_id=owner,montant=100,
            type_acte=models.ActeType.SOIN,libelle="SYNTHETIC_PRIVATE")
        db.add(row);db.flush();return row.id
    aa=act(pa,owner_id);ab=act(pb,foreign_id);ad=act(pd,owner_id)
    def lab(owner,label):
        row=models.Lab(employer_id=owner,name="Synthetic "+label)
        db.add(row);db.flush();return row.id
    la=lab(owner_id,"A");lb=lab(foreign_id,"B")
    def legacy(p,a,l,status,deadline):
        return db.execute(models.LabJob.__table__.insert().values(
            patient_id=p,act_id=a,lab_id=l,status=status,deadline=deadline,
            type="SYNTHETIC_PRIVATE",material="SYNTHETIC_PRIVATE",is_remake=False
        )).inserted_primary_key[0]
    S=models.LabJobStatus
    legacy_a=legacy(pa,aa,la,S.SENT,datetime(2026,12,10,9))
    legacy_b=legacy(pb,ab,lb,S.SENT,datetime(2026,12,10,9))
    legacy_deleted=legacy(pd,ad,la,S.SENT,datetime(2026,12,10,9))
    db.commit()

report={"harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        "database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,
        "scope":"LAB_ONLY_VERSIONED_CANDIDATE_033_ANCHOR_NOT_CANONICAL","checks":[],"verdict":"RED"}
def checkpoint():
    temp=root/"report.next.json"
    temp.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    temp.replace(root/"report.json")
def need(ok,label):
    report["checks"].append({"label":label,"pass":bool(ok)})
    checkpoint()
    if not ok: raise AssertionError(label)
    print("CB04_SCHEMA_PASS",kind,label,flush=True)
def refuse(fn,label):
    try:
        fn()
    except (PermissionError,ValueError):
        need(True,label)
    else:
        need(False,label)

J,P,A,L,U=models.LabJob,models.Patient,models.Acte,models.Lab,models.User
ZONE=ZoneInfo("Africa/Casablanca")
NOW=datetime(2026,12,10,11,tzinfo=timezone.utc)
COL="deadline_utc_v1"
verified=sa.literal_column("lab_jobs."+COL,type_=sa.DateTime())
def job_rows(bind, include_provenance=True):
    cols=list(J.__table__.c)
    if include_provenance: cols.append(verified.label(COL))
    with bind.connect() as conn:
        return [dict(r) for r in conn.execute(sa.select(*cols).order_by(J.id)).mappings()]
def hash_rows(rows):
    return hashlib.sha256(json.dumps(rows,default=str,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def scope(db,actor_id,read=False):
    actor=db.get(U,actor_id)
    if actor is None or not actor.is_active or not has_permission(actor,"patients"):
        raise PermissionError("Patients permission required")
    if read and not has_permission(actor,"agenda"):
        raise PermissionError("Agenda permission required")
    owner=actor.get_employer_id()
    if type(owner) is not int or owner<=0:
        raise PermissionError("Invalid scope")
    return owner
def create_verified(db,actor_id,patient_id,act_id,lab_id,deadline):
    """Prototype server-only writer. Caller transaction owns commit/rollback.
    The client cannot supply a provenance field. Both values written atomically.
    """
    owner=scope(db,actor_id)
    value=normalize_explicit_deadline(deadline)
    valid=db.execute(sa.select(P.id).join(A,A.patient_id==P.id)
        .join(U,U.id==A.praticien_id).where(P.id==patient_id,P.employer_id==owner,
        P.deleted_at.is_(None),A.id==act_id,sa.or_(U.id==owner,U.employer_id==owner))).scalar_one_or_none()
    if valid is None: raise PermissionError("Invalid relation")
    if lab_id is not None and db.execute(sa.select(L.id).where(
            L.id==lab_id,L.employer_id==owner)).scalar_one_or_none() is None:
        raise PermissionError("Invalid lab")
    job_id=db.execute(J.__table__.insert().values(
        patient_id=patient_id,act_id=act_id,lab_id=lab_id,
        deadline=value,status=S.PRESCRIPTION,type="SYNTHETIC_PRIVATE",
        material="SYNTHETIC_PRIVATE",is_remake=False)).inserted_primary_key[0]
    changed=db.execute(sa.text("UPDATE lab_jobs SET deadline_utc_v1=:v WHERE id=:i")
        .bindparams(sa.bindparam("v",type_=sa.DateTime()),sa.bindparam("i",type_=sa.Integer())),
        {"v":value,"i":job_id})
    if changed.rowcount!=1: raise RuntimeError("Provenance write missing")
    return job_id
def read_counts(db,actor_id):
    owner=scope(db,actor_id,read=True)
    # Same relation predicate as the qualified J2-C aggregate; validation and
    # classification now share one statement snapshot, not two READ COMMITTED reads.
    valid=sa.and_(A.id.is_not(None),A.patient_id==P.id,U.id.is_not(None),
        sa.or_(U.id==owner,U.employer_id==owner),
        sa.or_(J.lab_id.is_(None),sa.and_(L.id.is_not(None),L.employer_id==owner)))
    result={k:0 for k in ("unverified","not_applicable","overdue","due_today","upcoming")}
    statement=(sa.select(J.deadline,verified,J.status,sa.case((valid,0),else_=1).label("invalid"))
        .select_from(J).join(P,P.id==J.patient_id).outerjoin(A,A.id==J.act_id)
        .outerjoin(U,U.id==A.praticien_id).outerjoin(L,L.id==J.lab_id)
        .where(P.employer_id==owner,P.deleted_at.is_(None),J.status!=S.DELIVERED))
    with db.no_autoflush:
        rows=db.execute(statement).all()
    for stored,proof,status,invalid in rows:
        if invalid or not isinstance(status,S) or status==S.DELIVERED:
            raise ValueError("Inconsistent lab work")
        origin=UTC_ORIGIN if proof is not None and stored==proof else None
        result[classify_deadline(stored=stored,origin=origin,status=status.value,now=NOW,cabinet_zone=ZONE)]+=1
    return result
def new(actor=owner_id,patient_id=pa,act_id=aa,lab_id=la,deadline="2026-12-10T11:00:00Z"):
    with database.SessionLocal.begin() as db:
        return create_verified(db,actor,patient_id,act_id,lab_id,deadline)
def counts(actor=owner_id):
    with database.SessionLocal() as db: return read_counts(db,actor)
def row_map(bind=engine):
    return {r["id"]:r for r in job_rows(bind)}
def stored_equal(row,expected):
    return row["deadline"]==row[COL]==expected and row[COL].tzinfo is None

# This temporary ScriptDirectory contains ONLY the genuine operator snapshot anchor
# and the proposed revision. The missing canonical historical graph is not reconstructed.
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext

PARENT = "neo000000033"
CANDIDATE = "cb04_deadline_v1_lab"
assert CURRENT_ALEMBIC_HEAD == PARENT
script_root=root/"cb04-candidate-graph"
versions=script_root/"versions"
versions.mkdir(parents=True)
(versions/"snapshot_anchor.py").write_text('revision="neo000000033"\ndown_revision=None\nbranch_labels=None\ndepends_on=None\ndef upgrade(): raise RuntimeError("ANCHOR_NOT_A_HISTORICAL_MIGRATION")\ndef downgrade(): raise RuntimeError("ANCHOR_DOWNGRADE_FORBIDDEN")\n')
(script_root/"env.py").write_text('from alembic import context\ncfg=context.config\nconn=cfg.attributes.get("connection")\nif conn is None or cfg.attributes.get("cb04_schema_lab") is not True: raise RuntimeError("CB04_EXPLICIT_LAB_CONNECTION_REQUIRED")\ncontext.configure(connection=conn,transactional_ddl=True)\nwith context.begin_transaction(): context.run_migrations()\n')
revision_file=Path("lab/cb04_schema_versions/cb04_deadline_v1_lab.py")
shutil.copyfile(revision_file,versions/revision_file.name)
report["migrationSha256"]=hashlib.sha256(revision_file.read_bytes()).hexdigest()

def cfg_for(conn=None):
    cfg=Config()
    cfg.set_main_option("script_location",str(script_root))
    cfg.attributes["cb04_schema_lab"]=True
    if conn is not None: cfg.attributes["connection"]=conn
    return cfg

def current(bind):
    with bind.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()

def has_proof(bind):
    return COL in {c["name"] for c in sa.inspect(bind).get_columns("lab_jobs")}

def migrate(bind, target=CANDIDATE, downgrade=False):
    # Force a real SQLite transaction before DDL; the driver otherwise may
    # autocommit ALTER TABLE when no prior DML has begun a transaction.
    with bind.begin() as conn:
        if bind.dialect.name=="sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        cfg=cfg_for(conn)
        if downgrade: command.downgrade(cfg,target)
        else: command.upgrade(cfg,target)

def refuses_gate(bind, expected, label):
    try: assert_database_at_current_head(bind,expected)
    except RuntimeError: need(True,label)
    else: need(False,label)

def table_counts(bind):
    with bind.connect() as conn:
        names=sorted(set(sa.inspect(conn).get_table_names())-{"alembic_version"})
        preparer=conn.dialect.identifier_preparer
        return {n:conn.exec_driver_sql("SELECT COUNT(*) FROM "+preparer.quote(n)).scalar_one() for n in names}

def collision(bind, install):
    with bind.begin() as conn:
        if kind=="postgresql":
            if install:
                conn.exec_driver_sql("CREATE FUNCTION cb04_d3_invalidate_deadline() RETURNS trigger LANGUAGE plpgsql AS $ BEGIN RETURN NEW; END; $")
            else:
                conn.exec_driver_sql("DROP FUNCTION cb04_d3_invalidate_deadline()")
        else:
            if install:
                conn.exec_driver_sql("CREATE TRIGGER cb04_d3_invalidate_deadline AFTER UPDATE OF deadline ON lab_jobs BEGIN SELECT 1; END")
            else:
                conn.exec_driver_sql("DROP TRIGGER cb04_d3_invalidate_deadline")

def fresh_install():
    if kind=="postgresql":
        subprocess.run(["createdb","cb04_schema_fresh"],check=True)
        fresh=sa.create_engine(engine.url.set(database="cb04_schema_fresh"),poolclass=sa.pool.NullPool)
    else:
        fresh_path=root/"schema-fresh.db"
        assert not fresh_path.exists()
        fresh=sa.create_engine(engine.url.set(database=str(fresh_path)),poolclass=sa.pool.NullPool)
        @sa.event.listens_for(fresh,"connect")
        def enable_fk(dbapi_connection, _):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
    try:
        with fresh.begin() as conn:
            need(not sa.inspect(conn).get_table_names(),"FRESH_DB_EMPTY")
            if kind=="sqlite":
                raise AssertionError("Unexpected kind")
            if kind=="postgresql":
                need(bootstrap_empty_postgresql_to_head(conn,models.Base.metadata,[PARENT]),"FRESH_OPERATOR_BASELINE")
            else:
                need(bool(conn.exec_driver_sql("PRAGMA cipher_version").scalar()),"FRESH_SQLCIPHER_NATIVE")
                need(bootstrap_empty_sqlite_to_head(conn,models.Base.metadata,[PARENT]),"FRESH_OPERATOR_BASELINE")
        assert_database_at_current_head(fresh,PARENT)
        need(current(fresh)==PARENT and not has_proof(fresh),"FRESH_ANCHOR_033")
        migrate(fresh)
        assert_database_at_current_head(fresh,CANDIDATE)
        need(current(fresh)==CANDIDATE and has_proof(fresh),"FRESH_VERSIONED_HEAD")
        with fresh.connect() as conn:
            need(conn.exec_driver_sql("SELECT COUNT(*) FROM lab_jobs").scalar_one()==0,"FRESH_NO_JOB_DATA")
            if kind=="sqlcipher":
                need(conn.exec_driver_sql("PRAGMA foreign_key_check").fetchone() is None,"FRESH_FK_INTEGRITY")
        if kind=="sqlcipher":
            need((root/"schema-fresh.db").read_bytes()[:16]!=b"SQLite format 3\\x00","FRESH_ENCRYPTED")
    finally:
        fresh.dispose()

try:
    checkpoint()
    before=job_rows(engine,False)
    need(COL not in {x["name"] for x in sa.inspect(engine).get_columns("lab_jobs")},"BASE_SCHEMA_UNCHANGED")
    graph=ScriptDirectory.from_config(cfg_for())
    need(graph.get_current_head()==CANDIDATE and graph.get_revision(CANDIDATE).down_revision==PARENT,"ISOLATED_VERSION_GRAPH")
    need(current(engine)==PARENT,"PRE_UPGRADE_STAMP_033")
    refuses_gate(engine,CANDIDATE,"PRE_UPGRADE_NEW_GATE_REFUSES")
    counts_before=table_counts(engine)
    # Force a real DDL error after ADD COLUMN; transaction must preserve old stamp/data.
    collision(engine,True)
    try:
        try: migrate(engine)
        except sa.exc.DBAPIError: need(True,"REAL_DDL_COLLISION_REFUSED")
        else: need(False,"REAL_DDL_COLLISION_REFUSED")
        need(current(engine)==PARENT and not has_proof(engine),"FAILED_UPGRADE_ATOMIC_SCHEMA_STAMP")
        need(job_rows(engine,False)==before and table_counts(engine)==counts_before,"FAILED_UPGRADE_PRESERVES_ROWS")
    finally:
        collision(engine,False)
    migrate(engine)
    assert_database_at_current_head(engine,CANDIDATE)
    need(current(engine)==CANDIDATE,"VERSIONED_HEAD_PERSISTED")
    refuses_gate(engine,PARENT,"OLD_GATE_REFUSES_CANDIDATE")
    need(table_counts(engine)==counts_before,"UPGRADE_PRESERVES_TABLE_COUNTS")
    migrate(engine)
    need(current(engine)==CANDIDATE and job_rows(engine,False)==before,"UPGRADE_HEAD_NOOP")
    report["candidateHead"]=CANDIDATE
    fresh_install()
    col=next(x for x in sa.inspect(engine).get_columns("lab_jobs") if x["name"]==COL)
    need(col["nullable"] and not getattr(col["type"],"timezone",False),"PROVENANCE_NULLABLE_UTC_STORAGE")
    need(job_rows(engine,False)==before and all(r[COL] is None for r in job_rows(engine)),"LEGACY_NO_BACKFILL_NO_CHANGE")
    need(counts()=={"unverified":1,"not_applicable":0,"overdue":0,"due_today":0,"upcoming":0},"LEGACY_UNVERIFIED_ONLY")
    need(counts(foreign_id)["unverified"]==1,"FOREIGN_LEGACY_ISOLATION")
    ids={}
    for label,value in {"utc":"2026-12-10T11:00:00Z","offset":"2026-12-10T12:00:00+01:00",
                        "past":"2026-12-10T11:00:00+01:00","future":"2026-12-12T11:00:00Z"}.items():
        ids[label]=new(deadline=value)
    rows=row_map()
    need(stored_equal(rows[ids["utc"]],datetime(2026,12,10,11)),"UTC_ATOMIC_PERSISTENCE")
    need(stored_equal(rows[ids["offset"]],datetime(2026,12,10,11)),"OFFSET_SAME_INSTANT")
    need(stored_equal(rows[ids["past"]],datetime(2026,12,10,10)),"OFFSET_DIFFERENT_INSTANT")
    need(stored_equal(rows[ids["future"]],datetime(2026,12,12,11)),"FUTURE_PERSISTENCE")
    need(counts()=={"unverified":1,"not_applicable":0,"overdue":1,"due_today":2,"upcoming":1},"AGGREGATE_EXACT_COUNTS")
    need(counts(foreign_id)=={"unverified":1,"not_applicable":0,"overdue":0,"due_today":0,"upcoming":0},"FOREIGN_VERIFIED_NOT_VISIBLE")
    prior=hash_rows(job_rows(engine))
    refuse(lambda:new(deadline="2026-12-10T11:00:00"),"NAIVE_REJECTED")
    refuse(lambda:new(deadline="2026-02-30T11:00:00Z"),"INVALID_DATE_REJECTED")
    refuse(lambda:new(actor=foreign_id),"FOREIGN_PATIENT_REJECTED")
    refuse(lambda:new(act_id=ab),"FOREIGN_ACT_REJECTED")
    refuse(lambda:new(lab_id=lb),"FOREIGN_LAB_REJECTED")
    refuse(lambda:new(patient_id=pd,act_id=ad),"DELETED_PATIENT_REJECTED")
    refuse(lambda:new(actor=secretary_id),"NO_PATIENT_PERMISSION_REJECTED")
    refuse(lambda:counts(denied_id),"NO_AGENDA_PERMISSION_REJECTED")
    need(hash_rows(job_rows(engine))==prior,"REFUSALS_NO_WRITES")
    with database.SessionLocal() as db:
        create_verified(db,owner_id,pa,aa,la,"2026-12-10T11:00:00Z")
        db.rollback()
    need(hash_rows(job_rows(engine))==prior,"ROLLBACK_ATOMIC")
    # Simulate a legacy writer changing the date, but not the proof.
    with database.SessionLocal.begin() as db:
        db.execute(J.__table__.update().where(J.id==ids["past"]).values(deadline=datetime(2026,12,9,10)))
    need(counts()["overdue"]==0 and counts()["unverified"]==2,"DRIFT_FAIL_CLOSED")
    need(row_map()[ids["past"]][COL] is None,"DRIFT_PROVENANCE_INVALIDATED")
    with database.SessionLocal.begin() as db:
        db.execute(J.__table__.update().where(J.id==ids["past"]).values(deadline=datetime(2026,12,10,10)))
    need(row_map()[ids["past"]][COL] is None and counts()["overdue"]==0 and counts()["unverified"]==2,
         "LEGACY_REVERSION_DOES_NOT_REVERIFY")
    # Rollback of an actual change rolls back the invalidation as well.
    with database.SessionLocal() as db:
        db.execute(J.__table__.update().where(J.id==ids["future"]).values(deadline=datetime(2026,12,13,11)))
        db.rollback()
    need(stored_equal(row_map()[ids["future"]],datetime(2026,12,12,11)),"INVALIDATION_ROLLBACK_ATOMIC")
    # FK-valid cross-cabinet relation must reject entire snapshot, not silently count.
    with database.SessionLocal.begin() as db:
        db.execute(J.__table__.update().where(J.id==ids["future"]).values(lab_id=lb))
    try:
        refuse(lambda:counts(),"INCONSISTENT_RELATION_REFUSES_WHOLE_PROJECTION")
    finally:
        with database.SessionLocal.begin() as db:
            db.execute(J.__table__.update().where(J.id==ids["future"]).values(lab_id=la))
    need(counts()["upcoming"]==1,"RELATION_RESTORE")
    # Writer commits after the one projection SELECT has executed, before the
    # consumer processes its result. WAL/PG allow the independent write.
    from sqlalchemy import event
    projection_statements=[]
    committed=[]
    def race_after_execute(conn,cursor,statement,parameters,context,executemany):
        if not statement.lstrip().upper().startswith("SELECT") or "deadline_utc_v1" not in statement:
            return
        projection_statements.append(statement)
        if len(projection_statements)!=1: return
        with database.SessionLocal.begin() as other:
            other.execute(J.__table__.update().where(J.id==ids["future"]).values(lab_id=lb))
        committed.append(True)
    event.listen(engine,"after_cursor_execute",race_after_execute)
    try:
        observed=counts()
    finally:
        event.remove(engine,"after_cursor_execute",race_after_execute)
    need(len(projection_statements)==1 and committed==[True],"ONE_SNAPSHOT_CONCURRENT_WRITER_COMMITTED")
    try:
        need(observed["upcoming"]==1,"CONCURRENT_READ_CONSISTENT_PRECOMMIT_SNAPSHOT")
        refuse(lambda:counts(),"NEXT_READ_REFUSES_POSTCOMMIT_CORRUPTION")
    finally:
        with database.SessionLocal.begin() as db:
            db.execute(J.__table__.update().where(J.id==ids["future"]).values(lab_id=la))
    need(counts()["upcoming"]==1,"CONCURRENT_FIXTURE_RESTORED")
    with database.SessionLocal.begin() as db:
        db.execute(J.__table__.update().where(J.id==ids["utc"]).values(status=S.READY))
        db.execute(J.__table__.update().where(J.id==ids["offset"]).values(status=S.DELIVERED))
    expected={"unverified":2,"not_applicable":1,"overdue":0,"due_today":0,"upcoming":1}
    need(counts()==expected,"READY_DELIVERED_EXCLUDED_FROM_ALERTS")
    # Legacy insert through the unchanged original model leaves proof NULL.
    with database.SessionLocal.begin() as db:
        old=legacy(pa,aa,la,S.PRESCRIPTION,datetime(2026,12,10,9))
    expected["unverified"]+=1
    need(row_map()[old][COL] is None and counts()==expected,"OLD_WRITER_REMAINS_UNVERIFIED")
    before_restart=hash_rows(job_rows(engine))
    try: migrate(engine,PARENT,downgrade=True)
    except RuntimeError as exc: need(str(exc)=="CB04_LOSSY_DOWNGRADE_FORBIDDEN","LOSSY_DOWNGRADE_REFUSED")
    else: need(False,"LOSSY_DOWNGRADE_REFUSED")
    need(current(engine)==CANDIDATE and hash_rows(job_rows(engine))==before_restart,"REFUSED_DOWNGRADE_PRESERVES_PROOF")
    engine.dispose()
    need(hash_rows(job_rows(engine))==before_restart and counts()==expected,"REOPEN_DURABLE")
    assert_database_at_current_head(engine,CANDIDATE)
    need(current(engine)==CANDIDATE,"REOPEN_VERSIONED_HEAD")
    need(all(row_map()[r["id"]][COL] is None for r in before),"ORIGINAL_LEGACY_STILL_UNVERIFIED")
    # Independent native backup/restore to a second disposable target; no data
    # or backup file is uploaded, only the report of proof and hashes.
    if kind=="postgresql":
        dump=root/"deadline-restore.dump"
        subprocess.run(["pg_dump","--format=custom","--no-owner","--no-acl","--file",str(dump),"cb04_read_lab"],check=True)
        subprocess.run(["createdb","cb04_deadline_restore"],check=True)
        subprocess.run(["pg_restore","--exit-on-error","--no-owner","--no-acl","--dbname=cb04_deadline_restore",str(dump)],check=True)
        restored=sa.create_engine(engine.url.set(database="cb04_deadline_restore"),poolclass=sa.pool.NullPool)
        with restored.connect() as conn:
            need(conn.exec_driver_sql("SELECT current_database()").scalar()=="cb04_deadline_restore","RESTORE_TARGET_ISOLATED")
    else:
        # No active writers. Checkpoint, close every connection, then copy the
        # encrypted DB file only when no nonempty WAL/journal remains.
        with engine.connect() as conn:
            wal=conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()
            need(wal[0]==0,"SQLCIPHER_CHECKPOINT")
        engine.dispose()
        original=root/"race.db"
        for suffix in ("-wal","-journal"):
            side=Path(str(original)+suffix)
            need(not side.exists() or side.stat().st_size==0,"SQLCIPHER_DRAINED_"+suffix)
        dump=root/"deadline-restore.db"
        shutil.copyfile(original,dump)
        need(dump.read_bytes()[:16]!=b"SQLite format 3\x00","RESTORE_ENCRYPTED")
        restored=sa.create_engine(engine.url.set(database=str(dump)),poolclass=sa.pool.NullPool)
        with restored.connect() as conn:
            need(Path(next(r[2] for r in conn.exec_driver_sql("PRAGMA database_list") if r[1]=="main")).resolve()==dump,
                 "RESTORE_TARGET_ISOLATED")
            need(bool(conn.exec_driver_sql("PRAGMA cipher_version").scalar()) and
                 conn.exec_driver_sql("PRAGMA foreign_key_check").fetchone() is None,"RESTORE_CIPHER_FK")
    report["backupSha256"]=hashlib.sha256(dump.read_bytes()).hexdigest()
    try:
        assert_database_at_current_head(restored,CANDIDATE)
        need(current(restored)==CANDIDATE,"RESTORE_VERSIONED_HEAD")
        need(hash_rows(job_rows(restored))==before_restart,"RESTORE_EXACT_ROWS")
        with Session(restored) as db:
            need(read_counts(db,owner_id)==expected,"RESTORE_CLASSIFICATION")
            need(read_counts(db,foreign_id)["unverified"]==1,"RESTORE_FOREIGN_ISOLATION")
        with Session(restored) as db:
            db.execute(J.__table__.update().where(J.id==ids["future"]).values(deadline=datetime(2026,12,13,11)))
            db.commit()
        with Session(restored) as db:
            db.execute(J.__table__.update().where(J.id==ids["future"]).values(deadline=datetime(2026,12,12,11)))
            db.commit()
            changed=read_counts(db,owner_id)
            need(changed["unverified"]==expected["unverified"]+1 and changed["upcoming"]==0,
                 "RESTORED_INVALIDATION_GUARD_SURVIVES")
    finally:
        restored.dispose()
    need(hash_rows(job_rows(engine))==before_restart,"SOURCE_UNCHANGED_AFTER_RESTORE")
    assert len({x["label"] for x in report["checks"]})==len(report["checks"])
    report["verdict"]="GREEN"
finally:
    engine.dispose()
    checkpoint()
