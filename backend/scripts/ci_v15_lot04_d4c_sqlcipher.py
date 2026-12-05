"""D4-C isolated service integration, real SQLCipher, no HTTP or issuance."""
import importlib.util
import os
from pathlib import Path
from datetime import datetime
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4
import time
import fitz
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from backend import database, models
from backend.core.schema_runtime import assert_database_at_current_head
from backend.services import document_validation_v15 as v
from backend.services.document_draft_store_v15 import save_draft
from backend.services.premium_document_headers import register_document_fonts

assert os.environ["GITHUB_ACTIONS"] == "true"
assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"] == "true"
assert os.environ["ENVIRONMENT"] == "e2e_install_rehearsal"
root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert database.engine.dialect.driver == "pysqlcipher"
assert Path(database.engine.url.database).resolve() == root / "fresh-rehearsal.db"
assert_database_at_current_head(database.engine)
with database.engine.begin() as conn:
    assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
    assert not sa.inspect(conn).has_table(v.TABLE_NAME)
    for name in ("neo000000034_document_drafts_v15", "neo000000035_document_validation_v15"):
        spec = importlib.util.spec_from_file_location(name, Path("backend/alembic/versions") / (name+".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()
assert_database_at_current_head(database.engine)
register_document_fonts(SimpleNamespace(font_path=str(Path("backend/static/assets/fonts/Outfit-Regular.ttf").resolve())))
docs = root / "d4c-docs"
relative = "cycle-previews-v1/preview-test/2026/12/fixture.pdf"
path = docs / relative
path.parent.mkdir(parents=True)
raw = Path(os.environ["DC_SYNTHETIC_PREVIEW"]).read_bytes()
assert sha256(raw).hexdigest() == "73e5e28aa4f16bd9c5cf2fd112ccd2555eb119332c66b1f776072f126fcf6018"
jti = str(uuid4())
kind = "libre"
payload = {"data":dict(editor_schema="libre-v1",title="Synthetic",content="Synthetic only",custom_patient="",custom_date="",doc_date="2026-12-03",hide_patient_header=False,page_size="A4",alignment="left")}
with database.SessionLocal() as db:
    a = db.query(models.User).filter_by(email="ci-owner@example.com").one()
    b = db.query(models.User).filter_by(email="ci-other@example.com").one()
    assert db.query(models.Patient).count() == 0
    p = models.Patient(nom="CI-SYNTHETIC",prenom="D4C",date_naissance=datetime(2000,1,1),sexe="M",employer_id=a.id)
    db.add(p)
    db.commit()
    aid,bid,pid = a.id,b.id,p.id
    row = save_draft(db,a,pid,kind,0,payload)
    revision = row["revision"]

def proof(content, expired=False):
    path.write_bytes(content)
    with database.SessionLocal() as db:
        a = db.get(models.User, aid)
        row, req, context = v.current(db,a,pid,kind,aid,jti)
        uid = str(uuid4())
        h = sha256(content).hexdigest()
        db.execute(v.table(db).insert().values(id=uid,draft_id=row["id"],
            employer_id=a.get_employer_id(),actor_id=aid,author_id=aid,patient_id=pid,kind=kind,
            revision=row["revision"],draft_sha256=row["payload_sha256"],
            request_sha256=v.digest(req.model_dump(mode="json")),context_sha256=context,
            preview_path=relative,preview_sha256=h,preview_size=len(content),
            expires_at=int(time.time())+(-1 if expired else 300)))
        db.commit()
    return uid,h

def confirm(pair, actor=aid, session=jti):
    with database.SessionLocal() as db:
        return v.confirm(db,db.get(models.User,actor),pid,kind,pair[0],revision,pair[1],docs,session)

def persisted(pair):
    with database.SessionLocal() as db:
        t=v.table(db)
        return db.execute(sa.select(t.c.confirmed_at).where(t.c.id==pair[0])).scalar_one()

def deny(pair, status, **kwargs):
    try:
        confirm(pair, **kwargs)
    except HTTPException as exc:
        assert exc.status_code == status, (exc.status_code,status,exc.detail)
    else:
        raise AssertionError("accepted negative")
    assert persisted(pair) is None

good = proof(raw)
result = confirm(good)
assert result["issuance_authorized"] is False and result["confirmed_at"] == persisted(good)
print("D4C_SQLCIPHER_CONFIRM_PERSISTENCE_PASS",flush=True)
try:
    confirm(good)
except HTTPException as exc:
    assert exc.status_code==409
else:
    raise AssertionError("replay accepted")
assert persisted(good)==result["confirmed_at"]
print("D4C_SQLCIPHER_REPLAY_PASS",flush=True)
pair = proof(raw,expired=True)
deny(pair,409)
print("D4C_SQLCIPHER_EXPIRY_PASS",flush=True)
pair=proof(raw)
deny(pair,404,actor=bid)
deny(pair,409,session=str(uuid4()))
print("D4C_SQLCIPHER_SCOPE_SESSION_PASS",flush=True)
path.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
deny(pair,409)
print("D4C_SQLCIPHER_MUTATION_PASS",flush=True)
with fitz.open() as doc:
    doc.new_page()
    encrypted=doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256,owner_pw="synthetic-owner",user_pw="")
pair=proof(encrypted)
# Legacy parser accepts this exact file; the new guard must reject after UPDATE.
assert v.pdf_bytes(docs,relative)==(pair[1],len(encrypted))
deny(pair,409)
print("D4C_SQLCIPHER_GUARD_ROLLBACK_PASS",flush=True)
pair=proof(raw)
with database.SessionLocal() as db:
    updated=dict(payload["data"],content="Changed synthetic")
    save_draft(db,db.get(models.User,aid),pid,kind,revision,{"data":updated})
deny(pair,409)
print("D4C_SQLCIPHER_STALE_DRAFT_PASS",flush=True)
database.engine.dispose()
with database.SessionLocal() as db:
    assert db.query(models.DocumentArchive).count()==0
    assert db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
assert persisted(good)==result["confirmed_at"]
assert (root/"fresh-rehearsal.db").read_bytes()[:16]!=b"SQLite format 3\x00"
print("D4C_SQLCIPHER_REOPEN_INTEGRITY_NO_ARCHIVE_PASS",flush=True)
