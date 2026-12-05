"""J1.17 source-only candidate. No startup hook, no cabinet activation.

This lineage has no historical parent. The SQL snapshot is content-locked to
the independently qualified J1.16 manifest. Never derive DDL from live ORM.
The only executable entry point is deliberately synthetic CI-only.
"""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import zlib

REVISION = "dc_baseline_v1_candidate"
SOURCE_REVISION = "neo000000033"
SOURCE_COMMIT = "32e8bd7a39e0f0f72d32b10ab2ce94382c44db0b"
MANIFEST_SHA256 = "7326e6dbf73220b4278c886d08cc406169aa7b5b20b9f6b71b691176ffd2cc7f"
TABLE_COUNT = 129
OBJECT_COUNT = 650
MAX_SNAPSHOT_BYTES = 2_000_000
ROOT = Path(__file__).resolve().parents[1] / "alembic_candidate_v1"
SNAPSHOT = ROOT / "schema_manifest.json.zlib.b64"
_CANDIDATE_NAMES = frozenset({"v1-candidate.db","v1-rollback.db","v1-old.db","v1-unknown.db","v1-nonempty.db","v1-symlink.db","v1-empty.db","v1-tampered.db"})
DOCUMENT_TABLES = frozenset({"document_drafts_v15","document_validation_v15","document_validation_context_epochs_v15","document_issue_receipts_v15","document_issue_receipt_keys_v15"})

ORDER_VARIANT_TABLES = frozenset({
    "station_print_claim_events", "station_print_configurations",
    "station_print_device_evidence", "station_print_held_claims",
    "station_print_printer_drafts", "station_print_uncertain_reviews",
})


def canonical_table_ddl(name, sql):
    if name not in ORDER_VARIANT_TABLES:
        return sql
    lines = sql.splitlines()
    if lines[0] != f"CREATE TABLE {name} (" or lines[-1] != ")":
        raise RuntimeError("UNRECOGNIZED_TABLE_DDL")
    body = lines[1:-1]
    if not all(line.startswith("\t") for line in body):
        raise RuntimeError("UNRECOGNIZED_TABLE_DECLARATION")
    # Split only compiler-emitted, single-line declarations. The observed
    # trailing commas are delimiters; commas inside expressions remain intact.
    declarations = [line.rstrip().removesuffix(",") for line in body]
    if not body or not all(line.endswith(",") for line in (x.rstrip() for x in body[:-1])) or body[-1].rstrip().endswith(","):
        raise RuntimeError("UNRECOGNIZED_TABLE_DELIMITERS")
    def movable(line):
        return line.startswith(("\tCONSTRAINT ", "\tFOREIGN KEY("))
    first = next((i for i, line in enumerate(declarations) if movable(line)), len(declarations))
    if not all(movable(line) for line in declarations[first:]):
        raise RuntimeError("UNRECOGNIZED_CONSTRAINT_ORDER")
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



def _require(condition, code):
    if not condition:
        raise RuntimeError(code)


def decode_snapshot(encoded: bytes):
    _require(isinstance(encoded, bytes) and 0 < len(encoded) <= MAX_SNAPSHOT_BYTES, "SNAPSHOT_SIZE_INVALID")
    packed = base64.b64decode(encoded.strip(), validate=True)
    stream = zlib.decompressobj()
    raw = stream.decompress(packed, MAX_SNAPSHOT_BYTES + 1)
    _require(len(raw) <= MAX_SNAPSHOT_BYTES and stream.eof and not stream.unused_data and not stream.unconsumed_tail, "SNAPSHOT_COMPRESSION_INVALID")
    _require(hashlib.sha256(raw).hexdigest() == MANIFEST_SHA256, "SNAPSHOT_HASH_MISMATCH")
    data = json.loads(raw)
    _require(json.dumps(data, sort_keys=True, separators=(",", ":")).encode() == raw, "SNAPSHOT_NOT_CANONICAL")
    _require(set(data) == {"ddl", "tables"} and len(data["tables"]) == TABLE_COUNT and len(data["ddl"]) == OBJECT_COUNT, "SNAPSHOT_COVERAGE_MISMATCH")
    _require(not DOCUMENT_TABLES.intersection(data["tables"]), "DOCUMENT_CANDIDATE_NOT_IN_BASELINE")
    _require("alembic_version" not in data["tables"], "HISTORICAL_STAMP_FORBIDDEN")
    keys = {(r[0], r[1]) for r in data["ddl"]}
    _require(len(keys) == OBJECT_COUNT, "DUPLICATE_SCHEMA_OBJECT")
    _require(all(r[0] in {"table","index","view","trigger"} and isinstance(r[3], str) and r[3].lstrip().upper().startswith("CREATE ") for r in data["ddl"]), "UNEXPECTED_DDL")
    return data


def _lab_root():
    _require(__debug__, "OPTIMIZED_RUNTIME_FORBIDDEN")
    _require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal" and os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true", "CANDIDATE_LAB_ONLY")
    root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    _require(root.parent == runner and root.name.startswith("dc-j111."), "CANDIDATE_LAB_PATH_INVALID")
    info = root.stat()
    _require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700, "CANDIDATE_LAB_NOT_PRIVATE")
    _require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"}, "CANDIDATE_NETWORK_NOT_ISOLATED")
    _require(os.environ["DATABASE_URL"] == f"sqlite:///{root / 'fresh-rehearsal.db'}", "CANDIDATE_REFERENCE_TARGET_INVALID")
    return root


def _check_connection(c, path):
    _require(c.dialect.name == "sqlite" and c.dialect.driver == "pysqlcipher", "NATIVE_SQLCIPHER_REQUIRED")
    _require(Path(c.engine.url.database).resolve(strict=True) == path and path.parent == _lab_root(), "CANDIDATE_TARGET_MISMATCH")
    _require(bool(c.exec_driver_sql("PRAGMA cipher_version").scalar()), "NATIVE_SQLCIPHER_REQUIRED")
    _require(c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1, "FOREIGN_KEYS_REQUIRED")


def verify_schema(c, expected):
    _require(digest(manifest(c)) == MANIFEST_SHA256 and manifest(c) == expected, "CANDIDATE_SCHEMA_DRIFT")
    _require(c.exec_driver_sql("PRAGMA integrity_check").scalars().all() == ["ok"], "CANDIDATE_INTEGRITY_FAILURE")
    _require(not c.exec_driver_sql("PRAGMA foreign_key_check").all(), "CANDIDATE_FK_FAILURE")


def _materialize(c, path, snapshot):
    _check_connection(c, path)
    _require(not c.exec_driver_sql("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' AND name!='alembic_version'").all(), "CANDIDATE_NONEMPTY")
    _require(not c.exec_driver_sql("SELECT version_num FROM alembic_version").all(), "CANDIDATE_EXISTING_REVISION")
    # No create_all, model imports, old revisions, or dynamic DDL.
    for kind in ("table", "index", "view", "trigger"):
        for row in snapshot["ddl"]:
            if row[0] == kind:
                c.exec_driver_sql(row[3])
    verify_schema(c, snapshot)


def initialize(name: str, password: str, *, encoded_snapshot: bytes | None = None, inject_failure: bool = False):
    """CI-only exclusive creation; every existing path is refused before open."""
    root = _lab_root()
    _require(name in _CANDIDATE_NAMES and isinstance(password,str) and len(password) >= 32, "CANDIDATE_ARGUMENT_INVALID")
    if encoded_snapshot is None:
        encoded_snapshot = SNAPSHOT.read_bytes()
    snapshot = decode_snapshot(encoded_snapshot)
    path = root / name
    # Exclusivity includes empty files, symlinks, historical and unknown DBs.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2
    url = sa.URL.create("sqlite+pysqlcipher", password=password, database=str(path))
    engine = sa.create_engine(url, module=dbapi2, poolclass=NullPool, hide_parameters=True)
    @sa.event.listens_for(engine, "connect")
    def foreign_keys(dbapi, _):
        dbapi.execute("PRAGMA foreign_keys=ON")
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT))
    scripts = ScriptDirectory.from_config(cfg)
    _require(scripts.get_heads() == [REVISION] and scripts.get_base() == REVISION, "CANDIDATE_GRAPH_INVALID")
    try:
        with engine.connect() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                _check_connection(c, path)
                def materialize(conn):
                    _require(conn is c, "CANDIDATE_CONNECTION_MISMATCH")
                    _materialize(conn, path, snapshot)
                    if inject_failure:
                        raise RuntimeError("CANDIDATE_INJECTED_FAILURE")
                cfg.attributes.update(connection=c, materialize=materialize)
                command.upgrade(cfg, REVISION)
                _require(c.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all() == [REVISION], "CANDIDATE_VERSION_INVALID")
                verify_schema(c, snapshot)
                c.commit()
            except BaseException:
                c.rollback()
                raise
    finally:
        cfg.attributes.clear()
        engine.dispose()
    return path
