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


def worker_context(directory, restore_id):
    """Strictly the existing R21 synthetic root, never an active cabinet."""
    from backend.services.offline_restore_human_lab import env_paths
    from backend.services.guided_restore import GuidedRestoreService
    root, case, data, target, runtime, media = env_paths()
    if (not root.name.startswith(("dc-r21-j501-", "dc-j41-win-r21-j501-"))
            or not re.fullmatch(r"[a-f0-9]{32}", restore_id)
            or directory != data / "guided-restore" / restore_id
            or directory.resolve(strict=True) != directory
            or GuidedRestoreService.runtime_apply_supported()):
        raise ValueError("J501_WORKER_CONTEXT")
    return data, target, media


def verify_worker_pair(directory, job):
    """Authenticate original bytes again; no trust in job hashes alone."""
    worker_context(directory, job["restore_id"])
    metadata = job["r33_pair"]
    if set(metadata) != {"cabinet_id", "pair_id", "pair_sha256", "manifest_sha256"}:
        raise ValueError("J501_JOB_METADATA")
    source = directory / "source.upload"
    _same(source, metadata["pair_sha256"])
    if job["source_sha256"] != metadata["pair_sha256"]:
        raise ValueError("J501_JOB_POINT")
    manifest = pair._verify(source, directory, pair._identity(metadata["cabinet_id"]),
                            pair._identity(metadata["pair_id"]), sqlcipher_passphrase())
    _same(directory / "manifest.enc", metadata["manifest_sha256"])
    with pair._scratch_directory(prefix=".j501-worker-verify-", dir=directory) as tmp:
        scratch = Path(tmp)
        pair._unpack(source, scratch)
        _same(scratch / "manifest.enc", metadata["manifest_sha256"])
        for name, field in (("database.enc", "database_sha256"), ("media.enc", "media_sha256")):
            if job[field] != manifest[field]:
                raise ValueError("J501_JOB_COMPONENT")
            _same(directory / name, manifest[field])
            _same(scratch / name, manifest[field])
    return manifest


def prepare_worker_job(directory, *, restore_id, cabinet_id, pair_id, pair_sha256, expected_manifest):
    """Build an explicitly LAB-only scheduled record after independent verification.
    
    This is not production prepare or human authorization. The caller must bind
    the returned digest separately before the native worker may run.
    """
    from backend.services.guided_restore import GuidedRestoreService
    from backend.services.offline_restore_human_lab import no_sidecars
    from backend.core.restore_provenance import active_lock_paths, entry_exists
    data, target, media = worker_context(directory, restore_id)
    no_sidecars(target)
    if any(entry_exists(p) for p in (*active_lock_paths(target), directory / "job.json",
                                      directory / "rescue", data / ".dc-r21-binding.json")):
        raise ValueError("J501_PREPARE_EXISTS")
    pair._regular(target)
    vault = data / "license_vault.bin"
    if vault.exists():
        pair._regular(vault)
    job = {"restore_id": restore_id, "status": "scheduled", "compatible": True,
           "active_driver": "pysqlcipher", "target_db_path": str(target), "restore_media": True,
           "source_sha256": pair_sha256, "database_sha256": expected_manifest["database_sha256"],
           "media_sha256": expected_manifest["media_sha256"],
           "r33_pair": {"cabinet_id": cabinet_id, "pair_id": pair_id,
                        "pair_sha256": pair_sha256, "manifest_sha256": archive._sha256(directory / "manifest.enc")},
           "prepared_db_sha256": archive._sha256(target),
           "prepared_vault_sha256": archive._sha256(vault) if vault.exists() else None,
           "prepared_media_digest": archive._directory_digest(media), "steps": []}
    if verify_worker_pair(directory, job) != expected_manifest:
        raise ValueError("J501_PREPARE_MANIFEST")
    archive._validate_database_file(target, "pysqlcipher", require_referential_integrity=False)
    if archive._sha256(target) != job["prepared_db_sha256"]:
        raise ValueError("J501_PREPARE_DB_CHANGED")
    GuidedRestoreService._write_job(job)
    return archive._sha256(directory / "job.json")


def extract_worker_media(source, destination, manifest):
    """Only called for authenticated R33 after the R21 LAB worker guard.
    Reuse the strict pair extractor (including empty authenticated inventory).
    """
    directory = source.parent
    worker_context(directory, directory.name)
    _same(source, manifest["media_sha256"])
    if os.path.lexists(destination):
        raise ValueError("J501_MEDIA_DESTINATION")
    with pair._scratch_directory(prefix=".j501-worker-media-", dir=directory) as tmp:
        extracted = pair._recover_media(source, Path(tmp), manifest["inventory"])
        os.replace(extracted, destination)
