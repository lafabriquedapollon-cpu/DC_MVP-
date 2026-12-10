"""Authenticated R33 staging for synthetic restore LAB only.

No route, job scheduling, key provisioning, runtime Apply or boot.
"""
from contextlib import contextmanager
import hmac
import os
from pathlib import Path
import re
import shutil
import zipfile

from backend.core.key_material import sqlcipher_passphrase
from backend.services import backup_pair_lab as pair
from backend.services import guided_restore_archive as archive


def _same(path, expected):
    pair._regular(path)
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("J501_EXPECTED_HASH")
    if not hmac.compare_digest(archive._sha256(path), expected):
        raise ValueError("J501_POINT_HASH")


@contextmanager
def verified_components(root, *, cabinet_id, pair_id, pair_sha256, material):
    root = Path(root)
    if (os.environ.get("ENVIRONMENT") != "e2e_install_rehearsal"
            or os.environ.get("DC_LAB_ROOT") != str(root)
            or not root.name.startswith(("dc-j41-r22-r28-r30-c-final-target-",
                                         "dc-j41-win-r22-r28-r30-c-final-target-"))):
        raise ValueError("J501_LAB_ONLY")
    data = pair._guard(root)
    cabinet_id, pair_id = pair._identity(cabinet_id), pair._identity(pair_id)
    key_path = data / "backup.key"
    pair._regular(key_path)
    if (not hmac.compare_digest(key_path.read_bytes(), material.backup_key)
            or not hmac.compare_digest(sqlcipher_passphrase(), material.sqlcipher_passphrase)
            or not hmac.compare_digest(os.environ.get("CABINET_MASTER_KEY_HEX", ""), material.master_hex)):
        raise ValueError("J501_RECOVERY_MATERIAL")
    source = data / "backups" / f"pair-{pair_id}.zip"
    _same(source, pair_sha256)
    with pair._scratch_directory(prefix=".j501-staging-", dir=data / "backups") as tmp:
        stage = Path(tmp)
        original = stage / "source.upload"
        with source.open("rb") as src, original.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024**2)
        _same(original, pair_sha256)
        manifest = pair._verify(original, stage, cabinet_id, pair_id, material.sqlcipher_passphrase)
        pair._unpack(original, stage)
        hashes = {"manifest.enc": archive._sha256(stage / "manifest.enc"),
                  "database.enc": manifest["database_sha256"], "media.enc": manifest["media_sha256"]}
        for name, expected in hashes.items():
            _same(stage / name, expected)
        plain = stage / "preflight.db"
        try:
            archive._decrypt_backup_key(stage / "database.enc", plain)
            _same(plain, manifest["snapshot_sha256"])
            archive._validate_database_file(plain, "pysqlcipher")
            # R33 permits a genuinely empty media ZIP. The authenticated pair
            # verifier above checked names, hashes, references and inventory.
            # Keep the generic legacy validator strict.
            media_zip = stage / ".inspect-media.zip"
            try:
                archive._decrypt_streaming_media_archive(stage / "media.enc", media_zip)
                with zipfile.ZipFile(media_zip) as z:
                    infos = z.infolist()
                    if infos or manifest["inventory"]:
                        archive._validate_zip_infos(infos, max_entries=archive.MAX_MEDIA_ARCHIVE_ENTRIES)
                    if len(infos) != len(manifest["inventory"]) or any(i.is_dir() for i in infos):
                        raise ValueError("J501_MEDIA_COUNT")
            finally:
                if media_zip.exists():
                    media_zip.unlink()
        finally:
            if plain.exists():
                plain.unlink()
        _same(original, pair_sha256)
        _same(source, pair_sha256)
        if os.name == "nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        yield stage, manifest
        if os.name == "nt":
            assert_private_tree(root)
        _same(source, pair_sha256)
        _same(original, pair_sha256)
        for name, expected in hashes.items():
            _same(stage / name, expected)
