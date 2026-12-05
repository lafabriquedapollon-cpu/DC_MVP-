"""J1.17 capture/replay qualification. Only synthetic schema metadata is exported."""
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import zlib

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from backend.core import independent_baseline_candidate as candidate
from lab.lot05_j111_baseline import (
    require_lab, engine_for, manifest, integrity, versions,
    test_candidate_rows, OLD,
)


def denied(call, error, marker=None):
    try:
        call()
    except error as exc:
        if marker is not None:
            assert marker in str(exc), str(exc)
    else:
        raise AssertionError("EXPECTED_REFUSAL")


def main():
    root = require_lab()
    from backend.main import app
    from backend import database, models
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.schema_runtime import assert_database_at_current_head
    assert app is not None
    register_operator_baseline_metadata(models.Base.metadata)
    url = database.engine.url
    with database.engine.connect() as c:
        integrity(c)
        assert versions(c) == [OLD]
        source = manifest(c)
        assert source == candidate.manifest(c)
    raw = json.dumps(source, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(raw).hexdigest() == candidate.MANIFEST_SHA256
    captured = base64.b64encode(zlib.compress(raw, level=9))
    assert candidate.decode_snapshot(captured) == source
    if candidate.SNAPSHOT.exists():
        assert candidate.decode_snapshot(candidate.SNAPSHOT.read_bytes()) == source
        encoded = None
        print("J117_COMMITTED_SNAPSHOT_MATCH_PASS", flush=True)
    else:
        encoded = captured
        # This output is the public-source schema only; no DB file or row data.
        print("J117_SNAPSHOT_CAPTURE_BEGIN", len(captured), hashlib.sha256(captured).hexdigest(), flush=True)
        for i in range(0, len(captured), 2048):
            print(f"J117_SNAPSHOT_CHUNK {i//2048:04d} {captured[i:i+2048].decode('ascii')}", flush=True)
        print("J117_SNAPSHOT_CAPTURE_END", flush=True)

    password = secrets.token_hex(32)
    def initialize(name, **kw):
        return candidate.initialize(name, password, encoded_snapshot=encoded, **kw)

    # Reject altered content before creating or opening a target.
    bad = json.loads(raw)
    bad["ddl"].pop()
    bad_bytes = base64.b64encode(zlib.compress(json.dumps(bad, sort_keys=True, separators=(",", ":")).encode()))
    denied(lambda: candidate.initialize("v1-tampered.db", password, encoded_snapshot=bad_bytes), RuntimeError, "SNAPSHOT_HASH_MISMATCH")
    assert not (root / "v1-tampered.db").exists()
    denied(lambda: initialize("../escape.db"), RuntimeError, "CANDIDATE_ARGUMENT_INVALID")
    assert not (root.parent / "escape.db").exists()
    env = os.environ["ENVIRONMENT"]
    try:
        os.environ["ENVIRONMENT"] = "cabinet"
        denied(lambda: initialize("v1-candidate.db"), RuntimeError, "CANDIDATE_LAB_ONLY")
    finally:
        os.environ["ENVIRONMENT"] = env
    assert not (root / "v1-candidate.db").exists()
    cfg = Config()
    cfg.set_main_option("script_location", str(candidate.ROOT))
    denied(lambda: command.upgrade(cfg, candidate.REVISION), RuntimeError, "CANDIDATE_EXPLICIT_LAB_CONNECTION_REQUIRED")
    print("J117_HASH_PATH_RUNTIME_CLI_DENIAL_PASS", flush=True)

    path = initialize("v1-candidate.db")
    eng = engine_for(url, path, password)
    try:
        with eng.connect() as c:
            integrity(c)
            assert versions(c) == [candidate.REVISION]
            assert candidate.manifest(c) == source
            assert not candidate.DOCUMENT_TABLES.intersection(candidate.manifest(c)["tables"])
            assert c.exec_driver_sql("SELECT COUNT(*) FROM users").scalar_one() == 0
            assert c.exec_driver_sql("SELECT COUNT(*) FROM patients").scalar_one() == 0
        denied(lambda: assert_database_at_current_head(eng), RuntimeError, "schema Alembic non courant")
        assert_database_at_current_head(eng, expected_head=candidate.REVISION)
        test_candidate_rows(eng, models.Base.metadata)
        with eng.connect() as c:
            candidate.verify_schema(c, source)
        print("J117_FROZEN_DDL_REPLAY_NATIVE_PASS", flush=True)
        wrong = engine_for(url, path, secrets.token_hex(32))
        try:
            def wrong_read():
                with wrong.connect() as c:
                    c.exec_driver_sql("SELECT name FROM sqlite_master").all()
            denied(wrong_read, sa.exc.DBAPIError, "not a database")
        finally:
            wrong.dispose()
        def plain_read():
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
                c.execute("SELECT name FROM sqlite_master").fetchall()
        denied(plain_read, sqlite3.DatabaseError)
        for name, statements in (
            ("v1-old.db", ["CREATE TABLE alembic_version(version_num TEXT)", "INSERT INTO alembic_version VALUES ('neo000000033')"]),
            ("v1-unknown.db", ["CREATE TABLE alembic_version(version_num TEXT)", "INSERT INTO alembic_version VALUES ('unknown')"]),
            ("v1-nonempty.db", ["CREATE TABLE sentinel(id INTEGER PRIMARY KEY)", "INSERT INTO sentinel VALUES (1)"]),
        ):
            p = root / name
            e = engine_for(url, p, password)
            try:
                with e.begin() as c:
                    for stmt in statements:
                        c.exec_driver_sql(stmt)
            finally:
                e.dispose()
        (root / "v1-empty.db").touch(exist_ok=False)
        (root / "v1-symlink.db").symlink_to(path)
        for name in ("v1-candidate.db", "v1-old.db", "v1-unknown.db", "v1-nonempty.db", "v1-empty.db", "v1-symlink.db"):
            p = root / name
            before = p.read_bytes()
            denied(lambda: initialize(name), FileExistsError)
            assert p.read_bytes() == before
        print("J117_NO_CLOBBER_PASS existing=6", flush=True)
        denied(lambda: initialize("v1-rollback.db", inject_failure=True), RuntimeError, "CANDIDATE_INJECTED_FAILURE")
        e = engine_for(url, root / "v1-rollback.db", password)
        try:
            with e.connect() as c:
                assert not c.exec_driver_sql("SELECT name FROM sqlite_master").all()
        finally:
            e.dispose()
        print("J117_ROLLBACK_PASS", flush=True)
        with eng.begin() as c:
            c.exec_driver_sql("CREATE INDEX j117_drift_probe ON labs(name)")
            denied(lambda: candidate.verify_schema(c, source), RuntimeError, "CANDIDATE_SCHEMA_DRIFT")
        print("J117_DRIFT_DENIAL_PASS", flush=True)
    finally:
        eng.dispose()
        database.engine.dispose()
    print("J117_SOURCE_CANDIDATE_PASS", flush=True)


if __name__ == "__main__":
    main()
