"""Offline runtime backup qualification; CI-only, never a production entry point.

The real runtime and LAB maintenance process share RuntimeSupervisor's OS lock.
Only the closed set of reviewed, populated synthetic tables is accepted. All
physical columns are inventoried; an empty unreviewed table is not certified.
"""
from __future__ import annotations
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import uuid

from backend.core.paths import AppPaths
from backend.core.runtime_supervisor import RuntimeSupervisor

REVIEWED = {"alembic_version", "users", "patients", "cabinet_configs",
            "clinical_assets", "cephalo_analyses", "panoramic_analyses", "document_archives"}
DIRECT = {("cephalo_analyses", "image_original_path"): "uploads/radios/",
          ("panoramic_analyses", "image_path"): "uploads/panoramic/",
          ("cabinet_configs", "logo_path"): "clinics/",
          ("cabinet_configs", "letterhead_path"): "clinics/",
          ("document_archives", "file_path"): "",
          ("document_archives", "thumbnail_path"): ""}
SPECIAL = {("patients", "photo_url"), ("clinical_assets", "storage_key")}
LIMIT_ROWS = 10000


def guard() -> tuple[Path, Path, Path]:
    if os.name != "posix" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("OFFLINE_LAB_ONLY")
    root = Path(os.environ["DC_LAB_ROOT"])
    if (root.is_symlink() or root.resolve(strict=True).parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            or not root.name.startswith("dc-j41-") or stat.S_IMODE(root.stat().st_mode) != 0o700):
        raise ValueError("OFFLINE_LAB_ROOT")
    root = root.resolve()
    data, media, db = root / "data", root / "rehearsal-media", root / "fresh-rehearsal.db"
    # Guard before importing the real application's database module.
    if (os.environ.get("ENVIRONMENT") != "e2e_install_rehearsal"
            or os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") != "true"
            or os.environ.get("DATABASE_URL") != f"sqlite:///{db}"
            or os.environ.get("MEDIA_ROOT") != str(media)
            or os.environ.get("DIGITALCROWN_USER_DATA_DIR") != str(data)
            or os.environ.get("DIGITALCROWN_RUNTIME_DIR") != str(root / "runtime")):
        raise ValueError("OFFLINE_LAB_CONFIG")
    for p in (data, media, root / "runtime"):
        if p.is_symlink() or not p.is_dir() or stat.S_IMODE(p.stat().st_mode) != 0o700:
            raise ValueError("OFFLINE_LAB_DIRECTORY")
    if AppPaths.get_user_data_dir() != data or AppPaths.get_runtime_dir() != root / "runtime":
        raise ValueError("OFFLINE_LAB_PATH_MISMATCH")
    if db.is_symlink() or not db.is_file() or db.stat().st_nlink != 1:
        raise ValueError("OFFLINE_LAB_DB")
    from backend.core.runtime_safety import is_explicitly_isolated
    if not is_explicitly_isolated(os.environ["DATABASE_URL"]):
        raise ValueError("OFFLINE_LAB_ATTESTATION")
    return root, db, media


@contextmanager
def exclusive(port: int):
    root, db, media = guard()
    supervisor = RuntimeSupervisor(port, runtime_dir=root / "runtime")
    if supervisor.lock_path.is_symlink():
        raise ValueError("OFFLINE_LOCK_SYMLINK")
    lock = supervisor.try_acquire_instance()
    if lock is None:
        raise RuntimeError("OFFLINE_RUNTIME_BUSY")
    with lock:
        yield root, db, media


def _id(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("OFFLINE_SCHEMA_IDENTIFIER")
    return '"' + name + '"'


def _sidecars(db):
    if any(os.path.lexists(str(db) + s) for s in ("-wal", "-shm", "-journal")):
        raise ValueError("OFFLINE_DB_SIDECARS")


def _conn(db, key):
    from sqlcipher3 import dbapi2 as sqlcipher
    # A read-only WAL connection can leave newly created -wal/-shm files
    # behind. The LAB owns the exclusive runtime lock and rejects preexisting
    # sidecars. Open an existing file without CREATE, then forbid SQL writes;
    # the last read/write-capable handle performs normal WAL cleanup.
    conn = sqlcipher.connect(db.as_uri() + "?mode=rw", uri=True, timeout=0)
    try:
        conn.execute("PRAGMA key = '" + key.replace("'", "''") + "'")
        conn.execute("PRAGMA query_only=ON")
        if conn.execute("PRAGMA query_only").fetchone() != (1,):
            raise RuntimeError("OFFLINE_QUERY_ONLY_UNAVAILABLE")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return conn
    except BaseException:
        conn.close()
        raise


def _digest_row(row):
    # Preserve type boundaries and binary bytes; never print row content.
    values = [[type(v).__name__, v.hex() if isinstance(v, bytes) else v] for v in row]
    return hashlib.sha256(json.dumps(values, ensure_ascii=True, allow_nan=False,
                                    separators=(",", ":")).encode()).hexdigest()


def inventory(db, key, *, check_scope=True):
    schema, rows = {}, {}
    with closing(_conn(db, key)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("OFFLINE_DB_INTEGRITY")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("OFFLINE_DB_FK")
        objects = conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_master "
                               "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
        for typ, name, table, ddl in objects:
            if typ not in ("table", "index", "trigger", "view"):
                raise ValueError("OFFLINE_SCHEMA_OBJECT")
            schema[typ + ":" + name] = [table, ddl]
            if typ != "table":
                continue
            cols = conn.execute("PRAGMA table_xinfo(" + _id(name) + ")").fetchall()
            schema[typ + ":" + name].append(cols)
            count = conn.execute("SELECT count(*) FROM " + _id(name)).fetchone()[0]
            if check_scope and count and name not in REVIEWED:
                raise ValueError("OFFLINE_UNREVIEWED_POPULATED_TABLE:" + name)
            if count > LIMIT_ROWS:
                raise ValueError("OFFLINE_ROW_LIMIT")
            rows[name] = sorted(_digest_row(row) for row in conn.execute("SELECT * FROM " + _id(name)))
    return schema, rows


def _reference_path(value, prefix):
    from backend.services import backup_pair_lab as pair
    if not isinstance(value, str):
        raise ValueError("OFFLINE_REFERENCE_TYPE")
    if prefix == "uploads/radios/" or prefix == "uploads/panoramic/":
        sub = prefix.removeprefix("uploads/")
        if value.startswith("/static/uploads/"):
            value = value.removeprefix("/static/uploads/")
        elif value.startswith("static/uploads/"):
            value = value.removeprefix("static/uploads/")
        if not value.startswith(sub):
            raise ValueError("OFFLINE_LEGACY_REFERENCE")
        value = "uploads/" + value
    elif prefix == "":
        if os.environ.get("DC_R33_BASE_ARCHIVE_LAB")=="1" and value.startswith("legacy-archives/"):
            from backend.services.backup_base_archive_lab import mapped
            return mapped(value)
        if value.startswith("static/"):
            value = value.removeprefix("static/")
        else:
            raise ValueError("OFFLINE_LEGACY_REFERENCE")
        if not value.startswith(("documents/", "archives/")):
            raise ValueError("OFFLINE_LEGACY_REFERENCE")
    elif not value.startswith(prefix):
        raise ValueError("OFFLINE_LEGACY_REFERENCE")
    return pair._safe_name(value)


def _reviewed_semantics(conn):
    """Bounded LAB invariants for the already reviewed eight tables.
    Known clinical reference rules only; no authorization or clinical interpretation.
    """
    assets = {}
    for id_, tenant, patient, parent, key, fmt, stored in conn.execute(
            "SELECT id,employer_id,patient_id,parent_asset_id,storage_key,storage_format,stored_at FROM clinical_assets"):
        if len(assets) >= LIMIT_ROWS:
            raise ValueError("OFFLINE_ROW_LIMIT")
        if (key is None) != (fmt is None) or (key is None) != (stored is None):
            raise ValueError("OFFLINE_ASSET_STORAGE_STATE")
        assets[id_] = (tenant, patient, parent)
    for tenant, patient, parent in assets.values():
        if parent is not None and (parent not in assets or assets[parent][:2] != (tenant, patient)):
            raise ValueError("OFFLINE_ASSET_PARENT_BINDING")
    # Explicit conservative LAB policy: lineage must be acyclic.
    complete = set()
    for id_ in assets:
        visited = set()
        current = id_
        while current is not None and current not in complete:
            if current in visited:
                raise ValueError("OFFLINE_ASSET_PARENT_CYCLE")
            visited.add(current)
            current = assets[current][2]
        complete.update(visited)
    def analysis_patient(ref, patient):
        if type(ref) is not int or ref <= 0:
            raise ValueError("OFFLINE_DOCUMENT_JSON_REFERENCE")
        row = conn.execute("SELECT patient_id FROM cephalo_analyses WHERE id=?", (ref,)).fetchone()
        if row != (patient,):
            raise ValueError("OFFLINE_DOCUMENT_ANALYSIS_BINDING")
    for patient, analysis, raw in conn.execute(
            "SELECT patient_id,analysis_id,clinical_data FROM document_archives"):
        if analysis is not None:
            analysis_patient(analysis, patient)
        if raw is not None:
            try:
                obj = json.loads(raw)
            except (TypeError, ValueError):
                raise ValueError("OFFLINE_DOCUMENT_JSON") from None
            if isinstance(obj, dict) and obj.get("cephalo_analysis_id") is not None:
                ref = obj["cephalo_analysis_id"]
                analysis_patient(ref, patient)
                if analysis is not None and analysis != ref:
                    raise ValueError("OFFLINE_DOCUMENT_REFERENCE_CONFLICT")


def references(db, media, key):
    from backend.services import backup_pair_lab as pair
    from backend.services import clinical_asset_storage as storage
    files = pair._inventory(media)
    counts = {}
    with closing(_conn(db, key)) as conn:
        _reviewed_semantics(conn)
        for (table, column), prefix in DIRECT.items():
            total = 0
            for (value,) in conn.execute("SELECT " + _id(column) + " FROM " + _id(table) +
                                         " WHERE " + _id(column) + " IS NOT NULL"):
                if value == "":
                    raise ValueError("OFFLINE_EMPTY_REFERENCE")
                rel = _reference_path(value, prefix)
                if rel not in files:
                    raise ValueError("OFFLINE_MISSING_REFERENCE")
                total += 1
            counts[table + "." + column] = total
        for path, digest, size in conn.execute("SELECT file_path,file_hash,file_size FROM document_archives"):
            rel = _reference_path(path, "")
            if files[rel] != [size, digest]:
                raise ValueError("OFFLINE_DOCUMENT_HASH")
        for id_, tenant, url in conn.execute("SELECT id,employer_id,photo_url FROM patients WHERE photo_url IS NOT NULL"):
            if url != f"/api/patients/{id_}/photo":
                raise ValueError("OFFLINE_PROFILE_URL")
            n = conn.execute("SELECT count(*) FROM clinical_assets WHERE patient_id=? AND employer_id=? "
                             "AND asset_type='PHOTO' AND source_ref='PATIENT_PROFILE_PHOTO' "
                             "AND storage_key IS NOT NULL AND stored_at IS NOT NULL", (id_, tenant)).fetchone()[0]
            if not n:
                raise ValueError("OFFLINE_PROFILE_ASSET")
            counts["patients.photo_url"] = counts.get("patients.photo_url", 0) + 1
    counts["clinical_assets.storage_key"] = pair._verify_refs(db, media, key)
    # A metadata-only asset is not a verified file. Preserve the DB metadata but
    # do not accept a populated unknown attachment table in this qualification.
    return counts, files


def backup(port, schema_expected, cabinet_id):
    """Produce a private LAB recovery point only after real source and restored
    schema/row/reference equality. No production success/health status written."""
    with exclusive(port) as (root, db, media):
        from backend.services import backup_pair_lab as pair
        from backend.services.backup_recovery_lab import create_envelope
        from backend.core.key_material import sqlcipher_passphrase
        from backend.core.media_paths import get_media_root
        import secrets
        if get_media_root() != media:
            raise ValueError("OFFLINE_MEDIA_ROOT_MISMATCH")
        key = sqlcipher_passphrase()
        _sidecars(db)
        original_hash = pair.archive._sha256(db)
        schema, rows = inventory(db, key)
        if schema != schema_expected:
            raise ValueError("OFFLINE_SCHEMA_DRIFT")
        refs, files = references(db, media, key)
        _sidecars(db)
        # Staging uses the prior exact LAB pair engine unchanged; the real
        # rehearsal's database/media roots are distinct and never overwritten.
        data = root / "data"
        stage_db, stage_media = data / "cabinet.db", data / "media"
        if os.path.lexists(stage_db) or os.path.lexists(stage_media):
            raise ValueError("OFFLINE_STAGE_EXISTS")
        (data / "backups").mkdir(mode=0o700, exist_ok=True)
        stage_media.mkdir(mode=0o700)
        try:
            shutil.copyfile(db, stage_db)
            for name in files:
                dest = stage_media / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(media / name, dest)
            if pair._inventory(stage_media) != files or pair.archive._sha256(stage_db) != original_hash:
                raise ValueError("OFFLINE_STAGE_MISMATCH")
            point = str(uuid.uuid4())
            result = pair.build_pair(root, cabinet_id=cabinet_id, pair_id=point, passphrase=key)
            target = data / "backups" / ("pair-" + point + ".zip")
            with TemporaryDirectory(prefix=".offline-oracle-", dir=root) as tmp:
                scratch = Path(tmp)
                pair._unpack(target, scratch)
                restored = scratch / "restored.db"
                restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch / "database.enc").read_bytes()))
                manifest = pair.verify_pair(root, cabinet_id=cabinet_id, pair_id=point, passphrase=key)
                recovered = pair._recover_media(scratch / "media.enc", scratch, manifest["inventory"])
                if inventory(restored, key) != (schema, rows):
                    raise ValueError("OFFLINE_RESTORED_SCHEMA_OR_ROWS")
                if references(restored, recovered, key) != (refs, files):
                    raise ValueError("OFFLINE_RESTORED_REFERENCES")
            if (pair.archive._sha256(db) != original_hash or pair._inventory(media) != files):
                raise ValueError("OFFLINE_SOURCE_CHANGED")
            _sidecars(db)
            # Independent private transfer and recovery envelope. Never upload.
            with TemporaryDirectory(prefix="dc-j43b-", dir=os.environ["RUNNER_TEMP"]) as t:
                transfer = Path(t)
                copy = transfer / target.name
                shutil.copyfile(target, copy)
                copy.chmod(0o600)
                receipt = create_envelope(root, transfer, cabinet_id=cabinet_id, pair_id=point,
                                          pair_sha256=result["sha256"], passphrase=key,
                                          recovery_code=secrets.token_hex(32))
                if receipt["status"] != "LAB_RECOVERY_ENVELOPE_VERIFIED":
                    raise ValueError("OFFLINE_RECOVERY_ENVELOPE")
            return {"status": "OFFLINE_RUNTIME_LAB_VERIFIED", "cabinet_backup_verified": False,
                    "tables": len(rows), "columns": sum(len(v[2]) for k,v in schema.items() if k.startswith("table:")),
                    "reference_counts": refs, "files": len(files)}
        finally:
            stage_db.unlink(missing_ok=True)
            for suffix in ("-wal","-shm","-journal"):
                Path(str(stage_db)+suffix).unlink(missing_ok=True)
            shutil.rmtree(stage_media)
