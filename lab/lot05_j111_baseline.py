"""J1.11 isolated proof only. Not a release revision or a cabinet command."""
import hashlib
import json
import os
import secrets
import sqlite3
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.pool import NullPool

REV = "dc_lab_baseline_0001"
OLD = "neo000000033"
DOCUMENT_TABLES = {
    "document_drafts_v15", "document_validation_v15",
    "document_validation_context_epochs_v15", "document_issue_receipts_v15",
    "document_issue_receipt_keys_v15",
}


def require_lab():
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
    assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true"
    root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    assert root.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert root.name.startswith("dc-j111.")
    assert os.environ["DATABASE_URL"] == f"sqlite:///{root / 'fresh-rehearsal.db'}"
    assert len(list(Path("/sys/class/net").iterdir())) == 1
    return root


def engine_for(url, path, password=None):
    target = url.set(database=str(path))
    if password is not None:
        target = target.set(password=password)
    eng = sa.create_engine(target, poolclass=NullPool, hide_parameters=True)
    @sa.event.listens_for(eng, "connect")
    def foreign_keys(dbapi, _):
        dbapi.execute("PRAGMA foreign_keys=ON")
    return eng


# Only the six observed SQLAlchemy to_metadata tables have unordered
# table-level constraints. Preserve every column and complete constraint text.
ORDER_VARIANT_TABLES = frozenset({
    "station_print_claim_events", "station_print_configurations",
    "station_print_device_evidence", "station_print_held_claims",
    "station_print_printer_drafts", "station_print_uncertain_reviews",
})


def canonical_table_ddl(name, sql):
    if name not in ORDER_VARIANT_TABLES:
        return sql
    lines = sql.splitlines()
    assert lines[0] == f"CREATE TABLE {name} (" and lines[-1] == ")"
    body = lines[1:-1]
    assert all(line.startswith("\t") for line in body)
    # Split only compiler-emitted, single-line declarations. The observed
    # trailing commas are delimiters; commas inside expressions remain intact.
    declarations = [line.rstrip().removesuffix(",") for line in body]
    assert all(line.endswith(",") for line in (x.rstrip() for x in body[:-1]))
    assert not body[-1].rstrip().endswith(",")
    def movable(line):
        return line.startswith(("\tCONSTRAINT ", "\tFOREIGN KEY("))
    first = next((i for i, line in enumerate(declarations) if movable(line)), len(declarations))
    assert all(movable(line) for line in declarations[first:])
    assert all(not movable(line) for line in declarations[:first])
    # Primary key stays in place. Do not sort columns, composite key members,
    # expressions, triggers, or any executable index DDL.
    return "\n".join([lines[0], ", \n".join(declarations[:first] + sorted(declarations[first:])), lines[-1]])


def canonical_fk(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row[0], []).append(list(row[1:]))
    return sorted((sorted(group, key=lambda r: r[0]) for group in groups.values()),
                  key=lambda group: json.dumps(group, separators=(",", ":")))


def canonical_index(row, detail):
    # PRAGMA index_list seq is enumeration, not column order. index_xinfo
    # seqno, uniqueness, origin, partial flag, name and full DDL are retained.
    return [list(row[1:]), [list(r) for r in detail]]


def test_canonicalization():
    name = "station_print_claim_events"
    prefix = f"CREATE TABLE {name} (\n\tid INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n"
    one = "\tCONSTRAINT ck CHECK (id > 0)"
    two = "\tFOREIGN KEY(id) REFERENCES users (id) ON DELETE RESTRICT"
    a = prefix + one + ", \n" + two + "\n)"
    b = prefix + two + ", \n" + one + "\n)"
    assert canonical_table_ddl(name, a) == canonical_table_ddl(name, b)
    assert canonical_table_ddl(name, a) != canonical_table_ddl(name, b.replace("id > 0", "id >= 0"))
    assert canonical_table_ddl(name, a) != canonical_table_ddl(name, b.replace("RESTRICT", "CASCADE"))
    assert canonical_table_ddl(name, a) != canonical_table_ddl(name, prefix + one + "\n)")
    assert canonical_table_ddl(name, a) != canonical_table_ddl(name, a.replace("INTEGER", "TEXT"))
    fk = [[0,0,"a","x","id","NO ACTION","RESTRICT","NONE"],
          [0,1,"a","y","z","NO ACTION","RESTRICT","NONE"],
          [1,0,"b","z","id","NO ACTION","CASCADE","NONE"]]
    assert canonical_fk(fk) == canonical_fk([[7,*r[1:]] if r[0]==0 else [2,*r[1:]] for r in reversed(fk)])
    altered = [r[:] for r in fk]
    altered[1][1] = 0
    assert canonical_fk(fk) != canonical_fk(altered)
    altered = [r[:] for r in fk]
    altered[1][0] = 3
    assert canonical_fk(fk) != canonical_fk(altered)
    detail = [[0,0,"id",0,"BINARY",1]]
    assert canonical_index([0,"ix",1,"c",0],detail) == canonical_index([8,"ix",1,"c",0],detail)
    assert canonical_index([0,"ix",1,"c",0],detail) != canonical_index([0,"ix",0,"c",0],detail)
    assert canonical_index([0,"ix",1,"c",0],detail) != canonical_index([0,"ix",1,"c",1],detail)
    assert canonical_index([0,"ix",1,"c",0],detail) != canonical_index([0,"ix",1,"c",0],[[0,0,"id",1,"BINARY",1]])
    print("LAB_CANONICALIZATION_NEGATIVE_PASS", flush=True)


def manifest(c):
    # Preserve literal DDL (including expression indexes and trigger bodies).
    # Version table is compared separately: Alembic and legacy helper use
    # different constraint names. Internal SQLite objects are not product DDL.
    rows = c.exec_driver_sql(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE tbl_name != 'alembic_version' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY type,name"
    ).all()
    result = {"ddl": [[kind, name, table, canonical_table_ddl(name, sql) if kind == "table" else sql]
                      for kind, name, table, sql in rows], "tables": {}}
    def quote(name):
        return '"' + name.replace('"', '""') + '"'
    for kind, name, _, _ in rows:
        if kind != "table":
            continue
        t = quote(name)
        indexes = c.exec_driver_sql(f"PRAGMA index_list({t})").all()
        result["tables"][name] = {
            "columns": [list(r) for r in c.exec_driver_sql(f"PRAGMA table_xinfo({t})")],
            "foreign_keys": canonical_fk(c.exec_driver_sql(f"PRAGMA foreign_key_list({t})").all()),
            "indexes": [
                canonical_index(i, c.exec_driver_sql(f"PRAGMA index_xinfo({quote(i[1])})").all())
                for i in sorted(indexes, key=lambda i: i[1])
            ],
        }
    return result


def digest(m):
    return hashlib.sha256(json.dumps(m, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def explain_difference(label, expected, actual):
    # Only schema declarations, no rows, database URLs or key material.
    left = {(r[0], r[1]): r for r in expected["ddl"]}
    right = {(r[0], r[1]): r for r in actual["ddl"]}
    print(label, "EXPECTED_HASH", digest(expected), "ACTUAL_HASH", digest(actual), flush=True)
    print(label, "MISSING", sorted(left.keys() - right.keys()), "EXTRA", sorted(right.keys() - left.keys()), flush=True)
    changed = sorted(k for k in left.keys() & right.keys() if left[k] != right[k])
    print(label, "CHANGED_DDL", changed, flush=True)
    for k in changed[:12]:
        print(label, "DDL_BEFORE", k, json.dumps(left[k]), flush=True)
        print(label, "DDL_AFTER", k, json.dumps(right[k]), flush=True)
    for name in sorted(expected["tables"].keys() & actual["tables"].keys()):
        fields = [f for f in expected["tables"][name] if expected["tables"][name][f] != actual["tables"][name][f]]
        if fields:
            print(label, "CHANGED_PRAGMA", name, fields, flush=True)
            for f in fields:
                if f in {"foreign_keys", "indexes"}:
                    print(label, "PRAGMA_BEFORE", name, f, json.dumps(expected["tables"][name][f]), flush=True)
                    print(label, "PRAGMA_AFTER", name, f, json.dumps(actual["tables"][name][f]), flush=True)


def versions(c):
    return c.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all()


def integrity(c):
    assert c.exec_driver_sql("PRAGMA cipher_version").scalar()
    assert c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    assert c.exec_driver_sql("PRAGMA integrity_check").scalars().all() == ["ok"]
    assert not c.exec_driver_sql("PRAGMA foreign_key_check").all()


def config_for(root):
    # A genuinely independent Alembic root, kept outside the production tree.
    scripts = root / "independent-alembic"
    (scripts / "versions").mkdir(parents=True, exist_ok=False)
    (scripts / "env.py").write_text(
        "from alembic import context\n"
        "c = context.config.attributes['connection']\n"
        "context.configure(connection=c, transactional_ddl=True)\n"
        "with context.begin_transaction():\n"
        "    context.run_migrations()\n", encoding="utf-8")
    (scripts / "versions" / "lab_root.py").write_text(
        "from alembic import op, context\n"
        f"revision = {REV!r}\n"
        "down_revision = None\nbranch_labels = None\ndepends_on = None\n"
        "def upgrade():\n"
        "    context.config.attributes['materialize'](op.get_bind())\n"
        "def downgrade():\n"
        "    raise RuntimeError('LAB_DOWNGRADE_FORBIDDEN')\n", encoding="utf-8")
    cfg = Config()
    cfg.set_main_option("script_location", str(scripts))
    assert ScriptDirectory.from_config(cfg).get_heads() == [REV]
    return cfg


def initialize(root, url, name, cfg, metadata, fail=False):
    # Exclusive creation. No path parameter outside the synthetic root.
    assert name in {"candidate.db", "rollback.db", "unknown.db", "nonempty.db", "symlink.db"}
    path = root / name
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    eng = engine_for(url, path)
    from backend.core.print_audit_ddl import install_append_only_print_audit_guards
    from backend.core.appointment_revision_ddl import (
        install_appointment_revision_guard, install_appointment_overlap_index,
    )
    def materialize(c):
        assert c.dialect.driver == "pysqlcipher"
        assert not c.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table' AND name!='alembic_version'").all()
        metadata.create_all(c, checkfirst=False)
        install_append_only_print_audit_guards(c)
        install_appointment_revision_guard(c)
        install_appointment_overlap_index(c)
        if fail:
            raise RuntimeError("LAB_INJECTED_FAILURE")
    try:
        with eng.connect() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            cfg.attributes.update(connection=c, materialize=materialize)
            try:
                command.upgrade(cfg, "head")
                assert versions(c) == [REV]
                integrity(c)
                c.commit()
            except BaseException:
                c.rollback()
                raise
    finally:
        cfg.attributes.clear()
        eng.dispose()
    return path


def rejects_existing(root, url, name, cfg, metadata):
    path = root / name
    before = path.read_bytes()
    try:
        initialize(root, url, name, cfg, metadata)
    except FileExistsError:
        pass
    else:
        raise AssertionError("EXISTING_PATH_ACCEPTED")
    assert path.read_bytes() == before


def expect_integrity_error(c, stmt, marker):
    try:
        with c.begin_nested():
            c.execute(stmt)
    except sa.exc.IntegrityError as exc:
        assert marker.lower() in str(exc.orig).lower()
    else:
        raise AssertionError("EXPECTED_CONSTRAINT_REJECTION")


def test_candidate_rows(eng, metadata):
    from datetime import datetime, timezone
    from backend.core.print_audit_ddl import PROTECTED_PRINT_AUDITS
    t = metadata.tables
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with eng.begin() as c:
        for owner in (1, 2):
            c.execute(t["users"].insert().values(
                id=owner, email=f"lab-{owner}@example.invalid",
                hashed_password="INVALID-NOT-A-PASSWORD-HASH",
                is_active=False, is_licensed=False, is_archived=True, is_suspended=True))
        labs = t["labs"]
        for owner in (1, 2):
            c.execute(labs.insert().values(name="SYNTHETIC-LAB", employer_id=owner))
        expect_integrity_error(c, labs.insert().values(name="SYNTHETIC-LAB", employer_id=1), "unique")
        expect_integrity_error(c, labs.insert().values(name="INVALID-FK", employer_id=999), "foreign key")
        printer = "CI-SYNTHETIC-NOT-A-DEVICE"
        delivery = hashlib.sha256(b"synthetic-delivery").hexdigest()
        evidence = hashlib.sha256(b"synthetic-evidence").hexdigest()
        c.execute(t["station_print_printer_drafts"].insert().values(
            tenant_id=1, printer_id=printer, location="reception", station_id=None,
            revision=1, updated_by=1, updated_at=now))
        c.execute(t["station_print_held_claims"].insert().values(
            tenant_id=1, delivery_key=delivery, first_printer_id=printer,
            state="uncertain", revision=1, created_at=now, updated_at=now))
        fixtures = {
            "station_print_config_audit": dict(tenant_id=1, revision=1, actor_user_id=1, mode="disabled", changed_at=now),
            "station_print_claim_events": dict(tenant_id=1, delivery_key=delivery, revision=1, transition="held_reserved", created_at=now),
            "station_print_device_evidence": dict(tenant_id=1, printer_id=printer, evidence_sha256=evidence, recorded_by=1, status="pending_field_verification", recorded_at=now),
            "station_print_uncertain_reviews": dict(tenant_id=1, delivery_key=delivery, reviewed_by=1, finding="investigating", evidence_sha256=evidence, recorded_at=now),
        }
        assert set(fixtures) == set(PROTECTED_PRINT_AUDITS)
        for name, vals in fixtures.items():
            c.execute(t[name].insert().values(**vals))
        integrity(c)
    with eng.begin() as c:
        for name in PROTECTED_PRINT_AUDITS:
            table = t[name]
            before = c.execute(table.select()).all()
            assert len(before) == 1
            key = next(iter(table.primary_key.columns))
            expect_integrity_error(c, table.update().values({key.name:key}), "DC_PRINT_AUDIT_APPEND_ONLY")
            expect_integrity_error(c, table.delete(), "DC_PRINT_AUDIT_APPEND_ONLY")
            assert c.execute(table.select()).all() == before
        assert c.execute(sa.select(sa.func.count()).select_from(t["labs"])).scalar() == 2
        assert c.execute(sa.select(sa.func.count()).select_from(t["patients"])).scalar() == 0
        integrity(c)
    print("LAB_TENANT_UNIQUE_FK_PASS; LAB_AUDIT_MUTATIONS_DENIED=8")


def main():
    root = require_lab()
    test_canonicalization()
    from backend.main import app
    from backend import database, models
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.schema_runtime import assert_database_at_current_head
    assert app is not None
    assert database.engine.dialect.driver == "pysqlcipher"
    assert Path(database.engine.url.database).resolve() == root / "fresh-rehearsal.db"
    metadata = models.Base.metadata
    register_operator_baseline_metadata(metadata)
    url = database.engine.url
    with database.engine.connect() as c:
        integrity(c)
        assert versions(c) == [OLD]
        reference = manifest(c)
    assert not DOCUMENT_TABLES & set(reference["tables"])
    # Rebuild the existing helper's baseline with the same in-memory metadata.
    # Keep the independent-process reference comparison as a separate hard gate.
    from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
    same_path = root / "same-process-reference.db"
    fd = os.open(same_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    same_engine = engine_for(url, same_path)
    try:
        with same_engine.begin() as c:
            assert bootstrap_empty_sqlite_to_head(c, metadata, [OLD])
            integrity(c)
            assert versions(c) == [OLD]
        with same_engine.connect() as c:
            same_reference = manifest(c)
    finally:
        same_engine.dispose()
    cross_process_exact = reference == same_reference
    if not cross_process_exact:
        explain_difference("CROSS_PROCESS_REFERENCE_DIFF", reference, same_reference)
    cfg = config_for(root)
    path = initialize(root, url, "candidate.db", cfg, metadata)
    eng = engine_for(url, path)
    try:
        with eng.connect() as c:
            integrity(c)
            assert versions(c) == [REV]
            actual = manifest(c)
            if actual != reference:
                explain_difference("CANDIDATE_CROSS_PROCESS_DIFF", reference, actual)
            if actual != same_reference:
                explain_difference("CANDIDATE_SAME_PROCESS_DIFF", same_reference, actual)
            assert actual == same_reference, "SOURCE_LOCKED_SAME_PROCESS_SCHEMA_MISMATCH"
            cross_process_exact = cross_process_exact and actual == reference
            reference = same_reference
            assert set(actual["tables"]) == set(metadata.tables)
        print(f"LAB_SAME_PROCESS_SCHEMA_EQUIVALENCE_PASS tables={len(actual['tables'])} objects={len(actual['ddl'])} sha256={digest(actual)}")
        # Candidate must remain rejected by the unmodified production schema gate.
        try:
            assert_database_at_current_head(eng)
        except RuntimeError as exc:
            assert "schema Alembic non courant" in str(exc)
        else:
            raise AssertionError("LAB_LINEAGE_ACCEPTED_BY_RUNTIME_GATE")
        assert_database_at_current_head(eng, expected_head=REV)
        print("LAB_LINEAGE_SEPARATION_PASS")
        test_candidate_rows(eng, metadata)
        with eng.connect() as c:
            integrity(c)
            assert manifest(c) == reference
        rejects_existing(root, url, "candidate.db", cfg, metadata)
        wrong = engine_for(url, path, secrets.token_hex(32))
        try:
            try:
                with wrong.connect() as c:
                    c.exec_driver_sql("SELECT name FROM sqlite_master").all()
            except sa.exc.DBAPIError as exc:
                assert "not a database" in str(exc.orig).lower()
            else:
                raise AssertionError("WRONG_KEY_ACCEPTED")
        finally:
            wrong.dispose()
        try:
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
                c.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError:
            pass
        else:
            raise AssertionError("PLAINTEXT_READ_ACCEPTED")
        print("LAB_NATIVE_ENCRYPTION_REOPEN_WRONG_KEY_PASS")
        for name, statement in (
            ("unknown.db", "CREATE TABLE alembic_version(version_num TEXT); INSERT INTO alembic_version VALUES ('unknown')"),
            ("nonempty.db", "CREATE TABLE sentinel(id INTEGER PRIMARY KEY); INSERT INTO sentinel VALUES (1)"),
        ):
            p = root / name
            assert not p.exists()
            e = engine_for(url, p)
            try:
                with e.begin() as c:
                    for stmt in statement.split(";"):
                        c.exec_driver_sql(stmt)
            finally:
                e.dispose()
            rejects_existing(root, url, name, cfg, metadata)
        (root / "symlink.db").symlink_to(path)
        rejects_existing(root, url, "symlink.db", cfg, metadata)
        print("LAB_NO_CLOBBER_PASS existing=4")
        try:
            initialize(root, url, "rollback.db", cfg, metadata, fail=True)
        except RuntimeError as exc:
            assert str(exc) == "LAB_INJECTED_FAILURE"
        else:
            raise AssertionError("INJECTED_FAILURE_NOT_RAISED")
        e = engine_for(url, root / "rollback.db")
        try:
            with e.connect() as c:
                assert not c.exec_driver_sql("SELECT name FROM sqlite_master").all()
        finally:
            e.dispose()
        print("LAB_TRANSACTION_ROLLBACK_PASS")
        with eng.begin() as c:
            c.exec_driver_sql("CREATE INDEX lab_drift_probe ON labs(name)")
            assert digest(manifest(c)) != digest(reference)
        print("LAB_SCHEMA_DRIFT_DETECTED_PASS")
    finally:
        eng.dispose()
        database.engine.dispose()
    assert cross_process_exact, "CROSS_PROCESS_SCHEMA_EQUIVALENCE_UNRESOLVED"
    print("LAB_CROSS_PROCESS_CANONICAL_SCHEMA_EQUIVALENCE_PASS")
    print("J111_NATIVE_PROTOTYPE_PASS")


if __name__ == "__main__":
    main()
