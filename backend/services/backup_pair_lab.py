"""J4.3-A: offline synthetic recovery-point candidate, not a scheduled backup.
No route, scheduler, production apply or recovery-key provisioning policy.
The LAB owns the only writers. A SQLite reserved write lock and stable media
inventory add refusal checks, not a proof of global runtime quiescence.
"""
from __future__ import annotations
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import uuid
import zipfile

from backend.core.paths import AppPaths
from backend.services.backup_service import BackupService
from backend.services import guided_restore_archive as archive
from backend.services import clinical_asset_storage as storage
from sqlcipher3 import dbapi2 as sqlcipher

FORMAT = "digital-crown-pair-lab-v1"
MAX_BYTES = 512 * 1024**2
MAX_FILES = 10000
MEMBERS = {"manifest.enc", "database.enc", "media.enc"}


def _guard(root: Path) -> Path:
    if os.name == "nt":
        from backend.services.windows_pair_acl_lab import guard_pair
        return guard_pair(root)
    if os.name != "posix" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("PAIR_LAB_ONLY")
    base = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root = Path(root)
    if root.is_symlink() or root.resolve(strict=True).parent != base:
        raise ValueError("PAIR_LAB_ROOT")
    if not root.name.startswith("dc-j41-") or stat.S_IMODE(root.stat().st_mode) != 0o700:
        raise ValueError("PAIR_LAB_ROOT")
    root = root.resolve(strict=True)
    data = root / "data"
    if Path(AppPaths.get_user_data_dir()) != data:
        raise ValueError("PAIR_LAB_CONFIG")
    for directory in (data, data / "media", data / "backups"):
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("PAIR_LAB_DIRECTORY")
    return data


def _scratch_directory(*, prefix: str, dir: Path):
    if os.name == "nt":
        from backend.services.windows_pair_acl_lab import private_tempdir
        return private_tempdir(prefix=prefix, dir=dir)
    return TemporaryDirectory(prefix=prefix, dir=dir)


def _identity(value: str) -> str:
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("PAIR_IDENTITY")
    return value


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _safe_name(name: str) -> str:
    p = PurePosixPath(name)
    if (not name or p.is_absolute() or p.as_posix() != name or
            any(part in ("", ".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+", part)
                or part.endswith(".") for part in p.parts)):
        raise ValueError("PAIR_MEDIA_PATH")
    if os.name == "nt":
        from pathlib import PureWindowsPath
        if any(PureWindowsPath(part).is_reserved() for part in p.parts):
            raise ValueError("PAIR_MEDIA_PATH")
    return name


def _regular(path: Path) -> None:
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("PAIR_NONREGULAR_INPUT")


def _inventory(root: Path) -> dict:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("PAIR_MEDIA_ROOT")
    result = {}
    total = 0
    names = set()
    for path in sorted(root.rglob("*")):
        name = _safe_name(path.relative_to(root).as_posix())
        folded = name.casefold()
        if folded in names or path.is_symlink():
            raise ValueError("PAIR_MEDIA_ALIAS")
        names.add(folded)
        if path.is_dir():
            continue
        _regular(path)
        size = path.stat().st_size
        total += size
        if len(result) >= MAX_FILES or total > MAX_BYTES:
            raise ValueError("PAIR_LAB_LIMIT")
        result[name] = [size, archive._sha256(path)]
    return result


def _unpack(source: Path, scratch: Path) -> None:
    # Only the exact three opaque members; no path extraction or legacy fallback.
    with zipfile.ZipFile(source) as z:
        infos = z.infolist()
        if len(infos) != 3 or {i.filename for i in infos} != MEMBERS:
            raise ValueError("PAIR_MEMBERS")
        if any(i.compress_type != zipfile.ZIP_STORED or i.is_dir() or
               ((i.external_attr >> 16) & 0o170000) not in (0, stat.S_IFREG)
               for i in infos) or sum(i.file_size for i in infos) > 3 * MAX_BYTES:
            raise ValueError("PAIR_ARCHIVE_LIMIT")
        for info in infos:
            with z.open(info) as src, (scratch / info.filename).open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1024**2)


def _recover_media(source: Path, scratch: Path, expected: dict) -> Path:
    plain = scratch / "media.zip"
    archive._decrypt_streaming_media_archive(source, plain)
    output = scratch / "restored-media"
    if os.name == "nt":
        from backend.services.windows_pair_acl_lab import mkdir_private_child
        mkdir_private_child(scratch, output.name)
    else:
        output.mkdir(mode=0o700)
    with zipfile.ZipFile(plain) as z:
        infos = z.infolist()
        names = [_safe_name(i.filename) for i in infos]
        if (len(infos) > MAX_FILES or len(set(n.casefold() for n in names)) != len(names)
                or set(names) != set(expected)
                or sum(i.file_size for i in infos) > MAX_BYTES
                or any(i.compress_type != zipfile.ZIP_STORED or i.is_dir() or
                       ((i.external_attr >> 16) & 0o170000) not in (0, stat.S_IFREG)
                       for i in infos)):
            raise ValueError("PAIR_MEDIA_MEMBERS")
        for info in infos:
            target = output / info.filename
            if os.name == "nt":
                # The attested scratch root inherits the existing single-SID ACL.
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=1024**2)
            else:
                # Never inherit a permissive umask or archive mode bits.
                # mkdir(parents=True, mode=0700) does NOT apply mode to
                # intermediate directories, so create each component explicitly.
                directory = output
                for component in target.relative_to(output).parts[:-1]:
                    directory = directory / component
                    directory.mkdir(mode=0o700, exist_ok=True)
                    mode = directory.lstat().st_mode
                    if not stat.S_ISDIR(mode) or stat.S_IMODE(mode) != 0o700:
                        raise ValueError("PAIR_MEDIA_PRIVATE_DIR")
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             getattr(os, "O_NOFOLLOW", 0), 0o600)
                with os.fdopen(fd, "wb") as dst, z.open(info) as src:
                    if stat.S_IMODE(os.fstat(dst.fileno()).st_mode) != 0o600:
                        raise ValueError("PAIR_MEDIA_PRIVATE_FILE")
                    shutil.copyfileobj(src, dst, length=1024**2)
    if _inventory(output) != expected:
        raise ValueError("PAIR_MEDIA_CONTENT")
    return output


def _open_db(path: Path, passphrase: str):
    conn = sqlcipher.connect(str(path), timeout=0)
    try:
        safe = passphrase.replace("'", "''")
        conn.execute(f"PRAGMA key = '{safe}'")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return conn
    except BaseException:
        conn.close()
        raise


def _verify_refs(path: Path, media: Path, passphrase: str) -> int:
    BackupService._verify_sqlcipher_file(path, passphrase)
    with closing(_open_db(path, passphrase)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "patients", "clinical_assets"} <= tables:
            raise ValueError("PAIR_SCHEMA")
        rows = db.execute(
            "SELECT a.employer_id,a.storage_key,a.storage_format,a.sha256,a.byte_size,"
            "p.employer_id FROM clinical_assets a JOIN patients p ON a.patient_id=p.id"
        ).fetchall()
        if len(rows) != db.execute("SELECT count(*) FROM clinical_assets").fetchone()[0]:
            raise ValueError("PAIR_ORPHAN")
        count = 0
        for tenant, key, fmt, digest, size, owner in rows:
            if tenant != owner:
                raise ValueError("PAIR_TENANT")
            if key is None and fmt is None:
                continue  # C1 metadata only; no physical binding claimed.
            if (fmt != "AESGCM_V1" or not isinstance(digest, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", digest) or not isinstance(size, int)
                    or size <= 0 or key != storage._storage_key(tenant, digest)):
                raise ValueError("PAIR_MEDIA_BINDING")
            target = media / _safe_name(key)
            storage._read_verified_path(target, employer_id=tenant, digest=digest, byte_size=size)
            count += 1
        return count


def _verify(source: Path, parent: Path, cabinet_id: str, pair_id: str, passphrase: str) -> dict:
    with _scratch_directory(prefix=".pair-check-", dir=parent) as tmp:
        scratch = Path(tmp)
        _unpack(source, scratch)
        cipher = BackupService._load_existing_key()
        token = cipher.decrypt((scratch / "manifest.enc").read_bytes())
        manifest = json.loads(token)
        if token != _canonical(manifest) or set(manifest) != {
            "format", "cabinet", "pair", "database_sha256", "media_sha256", "inventory",
            "snapshot_sha256", "bound_assets"
        } or (manifest["format"], manifest["cabinet"], manifest["pair"]) != (FORMAT, cabinet_id, pair_id):
            raise ValueError("PAIR_MANIFEST_IDENTITY")
        for name, field in (("database.enc", "database_sha256"), ("media.enc", "media_sha256")):
            if archive._sha256(scratch / name) != manifest[field]:
                raise ValueError("PAIR_COMPONENT_MISMATCH")
        db = scratch / "restored.db"
        with db.open("xb") as out:
            out.write(cipher.decrypt((scratch / "database.enc").read_bytes()))
        if archive._sha256(db) != manifest["snapshot_sha256"]:
            raise ValueError("PAIR_DB_CONTENT")
        media = _recover_media(scratch / "media.enc", scratch, manifest["inventory"])
        if _verify_refs(db, media, passphrase) != manifest["bound_assets"]:
            raise ValueError("PAIR_REFERENCE_COUNT")
        return manifest


def verify_pair(root: Path, *, cabinet_id: str, pair_id: str, passphrase: str) -> dict:
    data = _guard(root)
    cabinet_id, pair_id = _identity(cabinet_id), _identity(pair_id)
    target = data / "backups" / f"pair-{pair_id}.zip"
    if target.is_symlink() or not target.is_file():
        raise ValueError("PAIR_NOT_FOUND")
    return _verify(target, data / "backups", cabinet_id, pair_id, passphrase)


def build_pair(root: Path, *, cabinet_id: str, pair_id: str, passphrase: str) -> dict:
    data = _guard(root)
    cabinet_id, pair_id = _identity(cabinet_id), _identity(pair_id)
    backups, media = data / "backups", data / "media"
    source = data / "cabinet.db"
    _regular(source)
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("PAIR_LAB_LIMIT")
    target = backups / f"pair-{pair_id}.zip"
    if os.path.lexists(target):
        raise FileExistsError("PAIR_POINT_EXISTS")
    # Provision before scratch exists: J4.2 correctly refuses a missing key
    # when the backups directory already contains recovery material.
    cipher = BackupService._get_or_create_key()
    # All plaintext staging is in a private temporary directory; LAB only.
    with _scratch_directory(prefix=".pair-build-", dir=backups) as tmp, closing(_open_db(source, passphrase)) as lock:
        scratch = Path(tmp)
        lock.execute("BEGIN IMMEDIATE")  # refuse concurrent SQLite writer
        try:
            before = _inventory(media)
            snapshot = scratch / "snapshot.db"
            BackupService._export_sqlcipher_snapshot(source, snapshot, passphrase)
            db_enc = scratch / "database.enc"
            BackupService._encrypt_file_atomic(snapshot, db_enc, cipher)
            with zipfile.ZipFile(scratch / "media.zip", "x", compression=zipfile.ZIP_STORED) as z:
                for name in before:
                    z.write(media / name, name)
            media_enc = scratch / "media.enc"
            archive._encrypt_streaming_media_archive(scratch / "media.zip", media_enc)
            if _inventory(media) != before:
                raise ValueError("PAIR_SOURCE_CHANGED")
            count = _verify_refs(snapshot, media, passphrase)
            manifest = {"format": FORMAT, "cabinet": cabinet_id, "pair": pair_id,
                        "database_sha256": archive._sha256(db_enc),
                        "media_sha256": archive._sha256(media_enc),
                        "snapshot_sha256": archive._sha256(snapshot),
                        "inventory": before, "bound_assets": count}
            token = scratch / "manifest.enc"
            token.write_bytes(cipher.encrypt(_canonical(manifest)))
            staged = scratch / "point.zip"
            with zipfile.ZipFile(staged, "x", compression=zipfile.ZIP_STORED) as z:
                for name in sorted(MEMBERS):
                    z.write(scratch / name, name)
            os.chmod(staged, 0o600)
            if _verify(staged, backups, cabinet_id, pair_id, passphrase) != manifest:
                raise ValueError("PAIR_PREPUBLICATION_MISMATCH")
            if _inventory(media) != before:
                raise ValueError("PAIR_SOURCE_CHANGED")
            digest = archive._sha256(staged)
            with staged.open("r+b" if os.name == "nt" else "rb") as fd:
                os.fsync(fd.fileno())
            os.link(staged, target)  # atomic, no-clobber; no replacement fallback
            if os.name == "nt":
                staged.unlink()
                _regular(target)
            # Only success after final bytes and native recovery are rechecked.
            if (_verify(target, backups, cabinet_id, pair_id, passphrase) != manifest
                    or archive._sha256(target) != digest):
                raise ValueError("PAIR_PUBLICATION_MISMATCH")
            if os.name == "nt":
                # File flush and authenticated readback are proven separately
                # from directory-entry durability. Never claim POSIX fsync
                # equivalence, power-loss safety or cabinet backup status.
                with target.open("r+b") as published:
                    os.fsync(published.fileno())
                status = "LAB_PAIR_WINDOWS_READBACK_VERIFIED"
            else:
                fd = os.open(backups, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
                status = "LAB_PAIR_VERIFIED"
            return {"status": status, "pair": pair_id, "sha256": digest,
                    "bound_assets": count, "files": len(before), "cabinet_backup_verified": False}
        finally:
            lock.rollback()
