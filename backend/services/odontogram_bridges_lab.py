"""B3 candidate, explicit synthetic LAB only. Not mounted in product routing."""
import os
from pathlib import Path
from sqlalchemy import text
from fastapi import HTTPException
from backend import database, models
from backend.routers.auth import has_permission, is_archived_team_member
from backend.utils.access_control import assert_patient_access
from backend.schemas.odontogram_bridges import BridgeSnapshotV1, BridgeUpdateV1

TABLE = "patient_odontogram_bridges_v1"
TRIGGER = "bridge_v1_guard_dentition"

def guard():
    if (os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("ENVIRONMENT") != "e2e_install_rehearsal"
        or os.getenv("DIGITALCROWN_ISOLATED_RUNTIME") != "true"
        or database.engine.dialect.driver != "pysqlcipher"):
        raise RuntimeError("B3 candidate requires isolated SQLCipher LAB")
    root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    if (not root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
        or Path(database.engine.url.database).resolve() != root / "fresh-rehearsal.db"):
        raise RuntimeError("B3 candidate DB target denied")

def _begin(db):
    guard()
    c = db.connection()
    c.exec_driver_sql("BEGIN IMMEDIATE")
    if not c.exec_driver_sql("PRAGMA cipher_version").scalar_one() or c.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
        raise RuntimeError("B3 SQLCipher/FK unavailable")
    return c

def install_schema():
    guard()
    with database.SessionLocal() as db:
        c = _begin(db)
        c.exec_driver_sql("""CREATE TABLE patient_odontogram_bridges_v1 (
            patient_id INTEGER PRIMARY KEY REFERENCES patient_odontograms(patient_id) ON DELETE RESTRICT,
            revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 2147483647),
            snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json) AND json_type(snapshot_json, '$.groups') IS 'array'),
            updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.exec_driver_sql("""CREATE TRIGGER bridge_v1_guard_dentition
            BEFORE UPDATE OF dentition_type ON patient_odontograms
            WHEN NEW.dentition_type != 'ADULT' AND EXISTS (
                SELECT 1 FROM patient_odontogram_bridges_v1
                WHERE patient_id=OLD.patient_id AND json_array_length(snapshot_json,'$.groups') > 0
            ) BEGIN SELECT RAISE(ABORT,'bridge_v1_dentition_conflict'); END""")
        for op in ("INSERT", "UPDATE"):
            c.exec_driver_sql(f"""CREATE TRIGGER bridge_v1_guard_{op.lower()}
                BEFORE {op} ON patient_odontogram_bridges_v1
                WHEN json_array_length(NEW.snapshot_json,'$.groups') > 0
                AND NOT EXISTS (SELECT 1 FROM patient_odontograms
                    WHERE patient_id=NEW.patient_id AND dentition_type='ADULT')
                BEGIN SELECT RAISE(ABORT,'bridge_v1_dentition_conflict'); END""")
        db.commit()

def uninstall_empty_schema():
    """Only disposable empty LAB. Never discard recorded snapshots/revisions."""
    with database.SessionLocal() as db:
        c = _begin(db)
        if c.exec_driver_sql("SELECT count(*) FROM patient_odontogram_bridges_v1").scalar_one():
            raise RuntimeError("B3 rollback refused: persisted bridge history")
        for name in (TRIGGER, "bridge_v1_guard_insert", "bridge_v1_guard_update"):
            c.exec_driver_sql("DROP TRIGGER " + name)
        c.exec_driver_sql("DROP TABLE " + TABLE)
        db.commit()

def _authorize(db, actor_id, patient_id):
    actor = db.get(models.User, actor_id)
    if (actor is None or not actor.is_active or is_archived_team_member(actor)
        or (actor.employer_id is not None and actor.approval_status != "approved")
        or not has_permission(actor, "clinical")):
        raise HTTPException(403, "clinical_access_denied")
    assert_patient_access(patient_id, actor, db)
    patient = db.get(models.Patient, patient_id)
    if patient.deleted_at is not None:
        raise HTTPException(404, "patient_unavailable")
    return actor

def _adult(db, patient_id):
    kind = db.execute(text("SELECT dentition_type FROM patient_odontograms WHERE patient_id=:p"), {"p": patient_id}).scalar_one_or_none()
    if kind != "ADULT":
        raise HTTPException(409, "bridge_requires_recorded_adult_dentition")

def _read(db, patient_id):
    row = db.execute(text("SELECT revision,snapshot_json,updated_by FROM patient_odontogram_bridges_v1 WHERE patient_id=:p"), {"p":patient_id}).mappings().one_or_none()
    if row is None:
        return None
    return {"revision":row["revision"], "snapshot":BridgeSnapshotV1.model_validate_json(row["snapshot_json"]).model_dump(mode="json"), "updated_by":row["updated_by"]}

def read(actor_id, patient_id):
    with database.SessionLocal() as db:
        _begin(db)
        _authorize(db, actor_id, patient_id)
        _adult(db, patient_id)
        return _read(db, patient_id)

def _stage(db, actor_id, patient_id, payload):
    _begin(db)
    actor = _authorize(db, actor_id, patient_id)
    _adult(db, patient_id)
    payload = BridgeUpdateV1.model_validate(payload.model_dump() if isinstance(payload, BridgeUpdateV1) else payload)
    snapshot = BridgeSnapshotV1.model_validate(payload.model_dump(exclude={"expected_revision"}))
    args = {"p":patient_id, "actor":actor.id, "r":payload.expected_revision, "s":snapshot.model_dump_json()}
    if payload.expected_revision == 0:
        result = db.execute(text("INSERT INTO patient_odontogram_bridges_v1 (patient_id,revision,snapshot_json,updated_by) VALUES (:p,1,:s,:actor) ON CONFLICT(patient_id) DO NOTHING"), args)
    else:
        result = db.execute(text("UPDATE patient_odontogram_bridges_v1 SET revision=revision+1,snapshot_json=:s,updated_by=:actor,updated_at=CURRENT_TIMESTAMP WHERE patient_id=:p AND revision=:r"), args)
    if result.rowcount != 1:
        raise HTTPException(409, "bridge_revision_conflict")
    return _read(db, patient_id)

def write(actor_id, patient_id, payload):
    with database.SessionLocal() as db:
        result = _stage(db, actor_id, patient_id, payload)
        db.commit()
        return result
