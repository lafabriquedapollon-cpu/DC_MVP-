"""FUE J4-A durable D5 document receipts on real SQLCipher.

Synthetic fixtures only. Runs only against the explicitly attested isolated LAB DB.
No route, renderer, file write, or archive creation is exercised.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from uuid import uuid4

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException

from backend import database, models
from backend.services import document_issue_receipts_v15 as receipts


assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true"
assert database.engine.dialect.driver == "pysqlcipher"
LAB_ROOT = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert Path(database.engine.url.database).resolve() == LAB_ROOT / "fresh-rehearsal.db"


def _apply_migration(name):
    path = Path("backend/alembic/versions") / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with database.engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            module.upgrade()


def _install_candidate_schema():
    with database.engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert not sa.inspect(connection).has_table("document_drafts_v15")
    for name in (
        "neo000000034_document_drafts_v15",
        "neo000000035_document_validation_v15",
        "neo000000036_document_issue_receipts_v15",
    ):
        _apply_migration(name)
    with database.engine.connect() as connection:
        assert sa.inspect(connection).has_table(receipts.TABLE_NAME)
        assert sa.inspect(connection).has_table(receipts.KEY_TABLE_NAME)
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


def _make_user(db, email, employer_id=None):
    user = models.User(
        email=email, hashed_password="synthetic-not-a-login",
        role=models.UserRole.DENTISTE, is_active=True,
        approval_status=models.ApprovalStatus.APPROVED.value,
        is_licensed=True, employer_id=employer_id,
    )
    db.add(user)
    db.flush()
    return user


def _make_patient(db, employer_id, suffix):
    patient = models.Patient(
        nom="SYNTHETIC", prenom=suffix,
        date_naissance=datetime(2000, 1, 1), sexe="M",
        employer_id=employer_id,
    )
    db.add(patient)
    db.flush()
    return patient


def _make_station(db, employer_id, suffix, revoked=False):
    station = models.WorkstationMode(
        id=str(uuid4()), employer_id=employer_id,
        token_hash=sha256(("token-" + suffix + str(uuid4())).encode()).hexdigest(),
        display_name="LAB-" + suffix,
        revoked_at=datetime.now(timezone.utc).replace(tzinfo=None) if revoked else None,
    )
    db.add(station)
    db.flush()
    return station


def _make_proof(db, actor, patient, version=1, kind="libre"):
    drafts = sa.Table("document_drafts_v15", sa.MetaData(), autoload_with=db.connection())
    proof_table = sa.Table("document_validation_v15", sa.MetaData(), autoload_with=db.connection())
    payload = json.dumps({"data": {"synthetic": True, "version": version}},
                         sort_keys=True, separators=(",", ":"))
    draft_hash = sha256(payload.encode()).hexdigest()
    old = db.execute(sa.select(drafts).where(
        drafts.c.employer_id == actor.get_employer_id(),
        drafts.c.actor_id == actor.id, drafts.c.patient_id == patient.id,
        drafts.c.kind == kind,
    )).mappings().one_or_none()
    if old is None:
        draft_id = str(uuid4())
        db.execute(drafts.insert().values(
            id=draft_id, employer_id=actor.get_employer_id(), actor_id=actor.id,
            patient_id=patient.id, kind=kind, revision=version,
            payload_json=payload, payload_sha256=draft_hash,
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
    else:
        draft_id = old["id"]
        db.execute(drafts.update().where(drafts.c.id == draft_id).values(
            revision=version, payload_json=payload, payload_sha256=draft_hash,
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
    proof_id = str(uuid4())
    pdf = b"%PDF-1.4\n% synthetic D4 proof fixture\n"
    pdf_hash = sha256(pdf).hexdigest()
    now = int(time.time())
    db.execute(proof_table.insert().values(
        id=proof_id, draft_id=draft_id, employer_id=actor.get_employer_id(),
        actor_id=actor.id, author_id=actor.id, patient_id=patient.id, kind=kind,
        revision=version, draft_sha256=draft_hash,
        request_sha256=sha256(("request-" + proof_id).encode()).hexdigest(),
        context_sha256=sha256(("context-" + proof_id).encode()).hexdigest(),
        preview_path="cycle-previews-v1/preview-lab/2026/12/synthetic.pdf",
        preview_sha256=pdf_hash, preview_size=len(pdf), expires_at=now + 3600,
        confirmed_at=now,
    ))
    return proof_id, pdf_hash, len(pdf), now


def _expect_http(status, fn):
    try:
        fn()
    except HTTPException as exc:
        assert exc.status_code == status, (exc.status_code, status, exc.detail)
    else:
        raise AssertionError("expected HTTP %s rejection" % status)


def _reserve(actor_id, station_id, patient_id, proof_id, version, intent, key):
    with database.SessionLocal() as db:
        actor = db.get(models.User, actor_id)
        return receipts.reserve_document_intent(
            db, actor, station_id, patient_id, "libre", proof_id, version, intent, key,
        )


def _table_snapshot(db, names):
    out = {}
    inspector = sa.inspect(db.connection())
    for name in names:
        if not inspector.has_table(name):
            continue
        table = sa.Table(name, sa.MetaData(), autoload_with=db.connection())
        rows = [json.dumps(dict(row), sort_keys=True, default=str)
                for row in db.execute(sa.select(table)).mappings()]
        out[name] = sha256("\n".join(sorted(rows)).encode()).hexdigest()
    return out


def _main():
    _install_candidate_schema()
    now = int(time.time())
    with database.SessionLocal() as db:
        owner = _make_user(db, "j4a-owner-a@example.test")
        actor = _make_user(db, "j4a-practitioner-a@example.test", owner.id)
        other_actor = _make_user(db, "j4a-practitioner-b@example.test", owner.id)
        owner_b = _make_user(db, "j4a-owner-b@example.test")
        patient1 = _make_patient(db, owner.id, "PATIENT-A")
        patient2 = _make_patient(db, owner.id, "PATIENT-B")
        patient3 = _make_patient(db, owner.id, "PATIENT-C")
        patient4 = _make_patient(db, owner.id, "PATIENT-D")
        patient5 = _make_patient(db, owner.id, "PATIENT-E")
        patient_b = _make_patient(db, owner_b.id, "PATIENT-F")
        station1 = _make_station(db, owner.id, "A-1")
        station2 = _make_station(db, owner.id, "A-2")
        station_revoked = _make_station(db, owner.id, "A-REVOKED", revoked=True)
        station_b = _make_station(db, owner_b.id, "B-1")
        ids = dict(owner=owner.id, actor=actor.id, other_actor=other_actor.id,
                   owner_b=owner_b.id, patient1=patient1.id, patient2=patient2.id,
                   patient3=patient3.id, patient4=patient4.id, patient5=patient5.id,
                   patient_b=patient_b.id, station1=station1.id, station2=station2.id,
                   station_revoked=station_revoked.id, station_b=station_b.id)
        proofs = {}
        for label, who, patient in (
            ("p1", actor, patient1), ("p2", actor, patient2), ("p3", actor, patient3),
            ("p4", actor, patient4), ("p5", actor, patient5),
            ("p1b", other_actor, patient1), ("pb", owner_b, patient_b),
        ):
            proofs[label] = _make_proof(db, who, patient)
        db.commit()

    # Baseline business tables have only synthetic fixture rows. Registry calls
    # below may change only the two receipt tables.
    business_tables = ("document_archives", "actes", "payments", "installment_plans",
                       "installments", "appointments")
    with database.SessionLocal() as db:
        business_before = _table_snapshot(db, business_tables)
        assert db.query(models.DocumentArchive).count() == 0
        db.rollback()

    intent1 = str(uuid4())
    first = _reserve(ids["actor"], ids["station1"], ids["patient1"], proofs["p1"][0], 1, intent1, "j4a-key-p1-a")
    same_key = _reserve(ids["actor"], ids["station1"], ids["patient1"], proofs["p1"][0], 1, intent1, "j4a-key-p1-a")
    new_key = _reserve(ids["actor"], ids["station1"], ids["patient1"], proofs["p1"][0], 1, intent1, "j4a-key-p1-b")
    assert first["created"] and not same_key["created"] and not new_key["created"]
    assert first["receipt_id"] == same_key["receipt_id"] == new_key["receipt_id"]
    assert {first["status"], same_key["status"], new_key["status"]} == {"PROCESSING"}
    print("J4A_DOUBLE_CLICK_AND_NEW_KEY_PASS", flush=True)

    _expect_http(409, lambda: _reserve(
        ids["actor"], ids["station1"], ids["patient1"], proofs["p1"][0], 1,
        str(uuid4()), "j4a-key-p1-a",
    ))
    _expect_http(409, lambda: _reserve(
        ids["actor"], ids["station1"], ids["patient1"], proofs["p1"][0], 1,
        str(uuid4()), "j4a-key-p1-c",
    ))
    print("J4A_KEY_INTENT_AND_VERSION_UNIQUENESS_PASS", flush=True)

    _expect_http(409, lambda: _reserve(
        ids["actor"], ids["station2"], ids["patient1"], proofs["p1"][0], 1,
        intent1, "j4a-key-other-device",
    ))
    with database.SessionLocal() as db:
        actor_b = db.get(models.User, ids["other_actor"])
        _expect_http(404, lambda: receipts.read_receipt(
            db, actor_b, ids["station2"], ids["patient1"], first["receipt_id"],
        ))
    _expect_http(409, lambda: _reserve(
        ids["other_actor"], ids["station2"], ids["patient1"], proofs["p1b"][0], 1,
        intent1, "j4a-key-other-actor",
    ))
    print("J4A_ACTOR_AND_DEVICE_ISOLATION_PASS", flush=True)

    # A separate cabinet can reserve its own proof, but cannot read or replay A's.
    b_intent = str(uuid4())
    b_receipt = _reserve(ids["owner_b"], ids["station_b"], ids["patient_b"],
                         proofs["pb"][0], 1, b_intent, "j4a-key-cabinet-b")
    assert b_receipt["created"] and b_receipt["receipt_id"] != first["receipt_id"]
    _expect_http(409, lambda: _reserve(
        ids["owner_b"], ids["station_b"], ids["patient_b"], proofs["pb"][0], 1,
        intent1, "j4a-key-cross-cabinet",
    ))
    with database.SessionLocal() as db:
        owner_b = db.get(models.User, ids["owner_b"])
        _expect_http(404, lambda: receipts.read_receipt(
            db, owner_b, ids["station_b"], ids["patient_b"], first["receipt_id"],
        ))
    print("J4A_CABINET_ISOLATION_PASS", flush=True)

    # An ambiguous outcome is explicitly moved to a manual hold. Replays never
    # create a second receipt or invoke any archive path.
    review_intent = str(uuid4())
    review = _reserve(ids["actor"], ids["station1"], ids["patient3"], proofs["p3"][0], 1,
                      review_intent, "j4a-key-review")
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        held = receipts.mark_review_required(db, actor, review["receipt_id"], "UNKNOWN_OUTCOME")
        assert held["status"] == "REVIEW_REQUIRED"
    held_replay = _reserve(ids["actor"], ids["station1"], ids["patient3"], proofs["p3"][0], 1,
                           review_intent, "j4a-key-review-next")
    assert held_replay["receipt_id"] == review["receipt_id"] and held_replay["status"] == "REVIEW_REQUIRED"
    print("J4A_REVIEW_REQUIRED_NO_REPLAY_PASS", flush=True)

    # Real concurrency: two independent SQLCipher connections reserve the same
    # intent simultaneously with separate keys. Exactly one wins execution right.
    race_intent = str(uuid4())
    barrier = threading.Barrier(2)
    def racer(key):
        with database.SessionLocal() as db:
            raw_connection = db.connection().connection.driver_connection
            connection_marker = id(raw_connection)
            worker_actor = db.get(models.User, ids["actor"])
            barrier.wait(timeout=10)
            result = receipts.reserve_document_intent(
                db, worker_actor, ids["station1"], ids["patient4"], "libre",
                proofs["p4"][0], 1, race_intent, key,
            )
            return connection_marker, result
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(racer, "j4a-race-key-one")
        b = pool.submit(racer, "j4a-race-key-two")
        race_results = (a.result(timeout=30), b.result(timeout=30))
    assert race_results[0][0] != race_results[1][0]
    assert {x[1]["receipt_id"] for x in race_results}.__len__() == 1
    assert sum(1 for _, result in race_results if result["created"]) == 1
    assert all(result["status"] == "PROCESSING" for _, result in race_results)
    print("J4A_TWO_CONNECTION_RACE_PASS", flush=True)

    with database.SessionLocal() as db:
        key_table = sa.Table(receipts.KEY_TABLE_NAME, sa.MetaData(), autoload_with=db.connection())
        alias_count = db.execute(sa.select(sa.func.count()).select_from(key_table).where(
            key_table.c.receipt_id == first["receipt_id"],
        )).scalar_one()
        race_count = db.execute(sa.select(sa.func.count()).select_from(key_table).where(
            key_table.c.receipt_id == race_results[0][1]["receipt_id"],
        )).scalar_one()
        assert alias_count == 2 and race_count == 2
        assert db.query(models.DocumentArchive).count() == 0
        business_after = _table_snapshot(db, business_tables)
        assert business_after == business_before
        db.rollback()
    print("J4A_NO_ARCHIVE_OR_BUSINESS_EFFECT_PASS", flush=True)

    # Existing archive fixture is inserted by the harness only. Completion links
    # it in the same transaction and the service itself never creates it.
    complete_intent = str(uuid4())
    pending = _reserve(ids["actor"], ids["station1"], ids["patient5"], proofs["p5"][0], 1,
                       complete_intent, "j4a-key-complete")
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        archive = models.DocumentArchive(
            patient_id=ids["patient5"], uploaded_by_id=ids["actor"],
            document_type=models.DocumentType.DOCUMENT_LIBRE,
            filename="synthetic.pdf", original_filename="synthetic.pdf",
            document_group_id=str(uuid4()), version_number=1, is_latest_version=True,
            file_hash=proofs["p5"][1], file_size=proofs["p5"][2],
            file_path="static/documents/lab-synthetic-no-file.pdf",
            status=models.DocumentStatus.ACTIF, is_accounted=False,
            payment_status=models.PaiementStatut.EN_ATTENTE,
        )
        db.add(archive)
        db.flush()
        archive_id = archive.id
        before_complete = _table_snapshot(db, business_tables)
        completed = receipts.complete_with_existing_archive(
            db, actor, ids["station1"], ids["patient5"], pending["receipt_id"],
            archive_id, now=proofs["p5"][3] + 1,
        )
        assert completed["status"] == "COMPLETED"
        db.commit()
        after_complete = _table_snapshot(db, business_tables)
        assert before_complete == after_complete
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        replay = receipts.complete_with_existing_archive(
            db, actor, ids["station1"], ids["patient5"], pending["receipt_id"],
            archive_id, now=proofs["p5"][3] + 1,
        )
        assert replay["status"] == "COMPLETED"
        _expect_http(409, lambda: receipts.complete_with_existing_archive(
            db, actor, ids["station1"], ids["patient3"], review["receipt_id"],
            archive_id, now=proofs["p3"][3] + 1,
        ))
        db.rollback()
    print("J4A_COMPLETED_LINK_EXISTING_ARCHIVE_PASS", flush=True)

    # Revocation blocks both reservation and readback from that station.
    with database.SessionLocal() as db:
        revoked_station = db.get(models.WorkstationMode, ids["station1"])
        revoked_station.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
    _expect_http(403, lambda: _reserve(
        ids["actor"], ids["station1"], ids["patient2"], proofs["p2"][0], 1,
        str(uuid4()), "j4a-revoked-station-key",
    ))
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        _expect_http(403, lambda: receipts.read_receipt(
            db, actor, ids["station1"], ids["patient1"], first["receipt_id"],
        ))
    print("J4A_WORKSTATION_REVOCATION_PASS", flush=True)

    # Durable identity and allowed state transitions are enforced below the API.
    with database.SessionLocal() as db:
        t = sa.Table(receipts.TABLE_NAME, sa.MetaData(), autoload_with=db.connection())
        try:
            db.execute(t.update().where(t.c.id == first["receipt_id"]).values(intent_id=str(uuid4())))
            db.commit()
            raise AssertionError("immutable receipt identity changed")
        except sa.exc.DatabaseError:
            db.rollback()
        try:
            db.execute(t.update().where(t.c.id == pending["receipt_id"]).values(archive_group_id="mutated"))
            db.commit()
            raise AssertionError("completed receipt link changed")
        except sa.exc.DatabaseError:
            db.rollback()
        try:
            db.execute(t.update().where(t.c.id == pending["receipt_id"]).values(status="PROCESSING"))
            db.commit()
            raise AssertionError("terminal receipt state regressed")
        except sa.exc.DatabaseError:
            db.rollback()
        try:
            db.execute(t.delete().where(t.c.id == first["receipt_id"]))
            db.commit()
            raise AssertionError("receipt ledger row deleted")
        except sa.exc.DatabaseError:
            db.rollback()
        fk = db.connection().exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        assert fk == []
        integrity = db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one()
        assert integrity == "ok"
        receipt_count = db.execute(sa.select(sa.func.count()).select_from(t)).scalar_one()
        assert receipt_count == 5, receipt_count
        db.rollback()
    database.engine.dispose()
    child_env = os.environ.copy()
    child_env["J4A_EXPECTED_RECEIPT_COUNT"] = str(receipt_count)
    completed_process = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--verify-restart"],
        cwd=Path.cwd(), env=child_env, check=True, capture_output=True, text=True, timeout=30,
    )
    assert "J4A_SQLCIPHER_PROCESS_REOPEN_PASS" in completed_process.stdout
    print("J4A_SQLCIPHER_RESTART_PERSISTENCE_INTEGRITY_PASS", flush=True)


def _verify_restart():
    assert database.engine.dialect.driver == "pysqlcipher"
    with database.engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        t = sa.Table(receipts.TABLE_NAME, sa.MetaData(), autoload_with=connection)
        count = connection.execute(sa.select(sa.func.count()).select_from(t)).scalar_one()
        assert count == int(os.environ["J4A_EXPECTED_RECEIPT_COUNT"])
        statuses = dict(connection.execute(sa.select(t.c.status, sa.func.count())
             .group_by(t.c.status)).all())
        assert statuses == {"COMPLETED": 1, "PROCESSING": 3, "REVIEW_REQUIRED": 1}
        assert connection.exec_driver_sql("PRAGMA cipher_version").scalar_one()
    print("J4A_SQLCIPHER_PROCESS_REOPEN_PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[-1:] == ["--verify-restart"]:
        _verify_restart()
    else:
        _main()
