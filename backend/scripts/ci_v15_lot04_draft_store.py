"""Synthetic-only direct DDL + real SQLCipher service qualification.

This is NOT a complete Alembic upgrade chain or HTTP/UI/restart certification.
Never stamp the database; the recovered historical head stays unchanged.
"""
import importlib.util
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException

from backend import database, models
from backend.core.schema_runtime import assert_database_at_current_head
from backend.services.document_draft_store_v15 import read_draft, save_draft, TABLE_NAME

assert os.environ["GITHUB_ACTIONS"] == "true"
assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"] == "true"
assert os.environ["ENVIRONMENT"] == "e2e_install_rehearsal"
assert database.engine.dialect.driver == "pysqlcipher"
assert Path(database.engine.url.database).resolve().is_relative_to(Path(os.environ["DC_LAB_ROOT"]).resolve())


def run(pa, pb):
    spec = importlib.util.spec_from_file_location(
        "draft_migration_candidate",
        Path(__file__).resolve().parents[1] / "alembic/versions/neo000000034_document_drafts_v15.py",
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert_database_at_current_head(database.engine)
    with database.engine.begin() as conn:
        assert TABLE_NAME not in sa.inspect(conn).get_table_names()
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
    assert_database_at_current_head(database.engine)
    with database.SessionLocal() as db:
        a = db.query(models.User).filter_by(email="ci-owner@example.com").one()
        b = db.query(models.User).filter_by(email="ci-other@example.com").one()
        aid, bid = a.id, b.id
        assert db.get(models.Patient, pa).employer_id == a.get_employer_id()
        assert db.get(models.Patient, pb).employer_id == b.get_employer_id()
    checks = {}
    kinds = ("ordonnance", "certificat", "devis", "honoraires", "libre")
    initial = {"data": {"text": "CI-SYNTHETIC"}}
    def save(uid, patient, kind, rev, payload):
        with database.SessionLocal() as db:
            return save_draft(db, db.get(models.User, uid), patient, kind, rev, payload)
    def read(uid, patient, kind):
        with database.SessionLocal() as db:
            return read_draft(db, db.get(models.User, uid), patient, kind)
    def denied(call, status):
        try:
            call()
        except HTTPException as exc:
            return exc.status_code == status
        return False
    for kind in kinds:
        first = save(aid, pa, kind, 0, initial)
        checks[kind + "FreshSession"] = read(aid, pa, kind) == first and first["revision"] == 1
        checks[kind + "DuplicateCreateDenied"] = denied(lambda: save(aid, pa, kind, 0, initial), 409)
        updated = save(aid, pa, kind, 1, {"data": {"text": "CI-UPDATED"}})
        checks[kind + "CAS"] = updated["id"] == first["id"] and updated["revision"] == 2 and read(aid, pa, kind) == updated
        checks[kind + "StaleDenied"] = denied(lambda: save(aid, pa, kind, 1, initial), 409) and read(aid, pa, kind) == updated
        checks[kind + "ForeignDenied"] = denied(lambda: read(bid, pa, kind), 404) and denied(lambda: save(bid, pa, kind, 0, initial), 404)
        other = save(bid, pb, kind, 0, initial)
        checks[kind + "SeparateCabinet"] = other["id"] != first["id"] and read(bid, pb, kind) == other
    checks["oversizedDenied"] = denied(lambda: save(aid, pa, "libre", 2, {"data": {"text": "x"*65536}}), 413)
    checks["controlFlagDenied"] = denied(lambda: save(aid, pa, "libre", 2, {"data": {"_replace_archive_id": 1}}), 422)
    checks["unknownKindDenied"] = denied(lambda: save(aid, pa, "echeancier", 0, initial), 422)
    checks["invalidRevisionDenied"] = denied(lambda: save(aid, pa, "libre", -1, initial), 422)
    def race(marker):
        try:
            return save(aid, pa, "libre", 2, {"data": {"text": marker}})
        except HTTPException as exc:
            if exc.status_code == 409:
                return None
            raise
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(race, ("CI-RACE-A", "CI-RACE-B")))
    winners = [r for r in outcomes if r is not None]
    checks["concurrentCAS"] = len(winners) == 1 and read(aid, pa, "libre") == winners[0] and winners[0]["revision"] == 3
    # A revoked permission must not become an implicit draft entitlement.
    with database.SessionLocal() as db:
        actor = models.User(email="ci-draft-secretary@example.com",
            hashed_password=database.pwd_context.hash(os.environ["DC_SYNTH_PASSWORD"]),
            role=models.UserRole.SECRETAIRE, employer_id=aid, is_active=True, is_licensed=True,
            approval_status="approved", nom_complet="CI Synthetic Draft Secretary",
            permissions={"patients": True, "prescriptions": False})
        db.add(actor)
        db.commit()
        sid = actor.id
    checks["permissionDenied"] = denied(lambda: read(sid, pa, "ordonnance"), 403) and denied(lambda: save(sid, pa, "ordonnance", 0, initial), 403)
    checks["actorPrivate"] = read(sid, pa, "certificat") is None
    with database.engine.begin() as conn:
        try:
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
        except RuntimeError as exc:
            checks["nonemptyDowngradeDenied"] = str(exc) == "DRAFT_DOWNGRADE_BLOCKED_NONEMPTY"
        else:
            checks["nonemptyDowngradeDenied"] = False
        checks["rowsPreserved"] = conn.execute(sa.text("SELECT COUNT(*) FROM document_drafts_v15")).scalar_one() == 10
    assert_database_at_current_head(database.engine)
    checks["historicalHeadUnchanged"] = True
    return checks


if __name__ == "__main__":
    args = json.load(__import__("sys").stdin)
    print(json.dumps(run(args["pa"], args["pb"])))
