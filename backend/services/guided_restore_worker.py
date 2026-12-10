from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from backend.core.media_paths import get_media_root
from backend.core.paths import AppPaths
from backend.core.platform import get_platform_adapter
from backend.services.guided_restore import GuidedRestoreService, _utc_now
from backend.services.guided_restore_archive import (
    _decrypt_backup_key,
    _directory_digest,
    _extract_encrypted_media,
    _validate_database_file,
)


class GuidedRestoreWorker:
    @staticmethod
    def _pid_alive(pid: int) -> bool:
        return get_platform_adapter().is_process_alive(pid)

    @classmethod
    def _wait_parent_exit(cls, pid: int, timeout: float = 20.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not cls._pid_alive(pid):
                return
            time.sleep(0.25)
        raise RuntimeError("Le processus applicatif ne s'est pas arrêté à temps")

    @staticmethod
    def _db_target(job: dict[str, Any]) -> Path:
        configured = str(job.get("target_db_path") or "").strip()
        if configured:
            return Path(configured)
        return AppPaths.get_user_data_dir() / "clinical_vault.db"

    @staticmethod
    def _rescue_database(target: Path, rescue_dir: Path) -> list[str]:
        rescue_dir.mkdir(parents=True, exist_ok=True)
        rescued: list[str] = []
        for suffix in ("", "-wal"):
            source = Path(str(target) + suffix)
            if source.exists():
                destination = rescue_dir / ("clinical_vault.db" + suffix)
                shutil.copy2(source, destination)
                rescued.append(destination.name)
        if not rescued:
            raise RuntimeError("Base active introuvable : secours impossible")
        return rescued

    @staticmethod
    def _verify_database_rescue(rescue_dir: Path, driver: str) -> None:
        source = rescue_dir / "clinical_vault.db"
        if not source.exists():
            raise RuntimeError("Secours DB introuvable")
        # A rescue must preserve the pre-restore state, not silently repair it.
        _validate_database_file(source, driver, require_referential_integrity=False)

    @staticmethod
    def _restore_database_from_rescue(target: Path, rescue_dir: Path) -> None:
        for suffix in ("", "-wal", "-shm"):
            current = Path(str(target) + suffix)
            if current.exists():
                current.unlink()
        source = rescue_dir / "clinical_vault.db"
        if not source.exists():
            raise RuntimeError("Secours DB introuvable")
        for suffix in ("", "-wal"):
            candidate = rescue_dir / ("clinical_vault.db" + suffix)
            if candidate.exists():
                shutil.copy2(candidate, Path(str(target) + suffix))

    @staticmethod
    def _apply_database(source_enc: Path, target: Path, driver: str) -> None:
        temp = target.parent / f".guided-restore-{uuid.uuid4().hex}.db"
        try:
            _decrypt_backup_key(source_enc, temp)
            _validate_database_file(temp, driver)
            for suffix in ("-wal", "-shm"):
                stale = Path(str(target) + suffix)
                if stale.exists():
                    stale.unlink()
            os.replace(temp, target)
        finally:
            if temp.exists():
                temp.unlink()

    @classmethod
    def apply_database_quarantined(cls, source_enc: Path, target: Path, driver: str) -> None:
        """Offline candidate primitive; caller owns rescue and exclusive lease.

        No boot, licence rebind or unlock. Not yet wired into run(), whose
        automatic restart/rollback protocol needs separate qualification.
        """
        from backend.core.restore_provenance import arm_active_restore
        arm_active_restore(target)
        cls._apply_database(source_enc, target, driver)

    @staticmethod
    def _apply_media(
        source_enc: Path,
        media_root: Path,
        rescue_media: Path,
        expected_current_digest: dict[str, Any] | None,
        *, r33_manifest: dict[str, Any] | None = None,
    ) -> None:
        prepared = media_root.parent / f".guided-restore-media-{uuid.uuid4().hex}"
        if prepared.exists():
            shutil.rmtree(prepared)
        if r33_manifest is None:
            _extract_encrypted_media(source_enc, prepared)
        else:
            from backend.services.guided_restore_pair_lab import extract_worker_media
            extract_worker_media(source_enc, prepared, r33_manifest)
        if rescue_media.exists():
            shutil.rmtree(rescue_media)
        if media_root.exists():
            if expected_current_digest is not None and _directory_digest(media_root) != expected_current_digest:
                shutil.rmtree(prepared, ignore_errors=True)
                raise RuntimeError("Médias modifiés depuis la préparation : restauration annulée")
            os.replace(media_root, rescue_media)
            if expected_current_digest is not None and _directory_digest(rescue_media) != expected_current_digest:
                os.replace(rescue_media, media_root)
                shutil.rmtree(prepared, ignore_errors=True)
                raise RuntimeError("Secours média non vérifiable : restauration annulée")
        elif expected_current_digest and int(expected_current_digest.get("files", 0)) > 0:
            shutil.rmtree(prepared, ignore_errors=True)
            raise RuntimeError("Médias actuels introuvables depuis la préparation")
        try:
            os.replace(prepared, media_root)
        except Exception:
            if rescue_media.exists() and not media_root.exists():
                os.replace(rescue_media, media_root)
            raise
        finally:
            if prepared.exists():
                shutil.rmtree(prepared, ignore_errors=True)

    @staticmethod
    def _rollback_media(media_root: Path, rescue_media: Path) -> None:
        if not rescue_media.exists():
            return
        failed = media_root.parent / f".guided-restore-failed-media-{uuid.uuid4().hex}"
        if media_root.exists():
            os.replace(media_root, failed)
        os.replace(rescue_media, media_root)
        shutil.rmtree(failed, ignore_errors=True)

    @staticmethod
    def _rescue_license_vault(vault_path: Path, rescue_vault: Path) -> bool:
        rescue_vault.parent.mkdir(parents=True, exist_ok=True)
        rescue_vault.unlink(missing_ok=True)
        if not vault_path.exists():
            return False
        shutil.copy2(vault_path, rescue_vault)
        return True

    @staticmethod
    def _restore_license_vault(
        vault_path: Path,
        rescue_vault: Path,
        existed_before_restore: bool,
    ) -> None:
        vault_path.unlink(missing_ok=True)
        if not existed_before_restore:
            return
        if not rescue_vault.exists():
            raise RuntimeError("Secours du coffre licence introuvable")
        vault_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rescue_vault, vault_path)

    @staticmethod
    def _launch_app(executable: str):
        env = os.environ.copy()
        env["DIGITALCROWN_RESTORE_RESTART"] = "1"
        return subprocess.Popen(
            [executable], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, env=env,
        )

    @staticmethod
    def _smoke_check(timeout: float = 60.0) -> bool:
        port = int(os.environ.get("CABINET_PORT", "8005"))
        deadline = time.monotonic() + timeout
        url = f"http://127.0.0.1:{port}/health"
        while time.monotonic() < deadline:
            try:
                with urlopen(url, timeout=2) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                    if response.status == 200 and payload.get("status") == "ok" and payload.get("db") == "ok":
                        return True
            except Exception:
                pass
            time.sleep(1.0)
        return False

    @classmethod
    def run(cls, restore_id: str, parent_pid: int, executable: str | None = None) -> int:
        """R20 offline candidate. Real cabinet Apply remains on HOLD.

        No release, runtime restart, license rebind or network call. The LAB
        boundary is deliberately narrower than a future packaged recovery flow.
        """
        from backend.core.runtime_safety import is_explicitly_isolated
        from backend.core.runtime_supervisor import RuntimeSupervisor
        from backend.core.restore_provenance import (
            active_lock_paths, arm_active_restore, assert_not_restore_staging, entry_exists,
        )
        from backend.services.guided_restore_archive import _sha256
        from backend.services.portability_license_rebind import is_portable_restore_archive
        if (os.environ.get("GITHUB_ACTIONS") != "true"
                or os.environ.get("ENVIRONMENT") != "e2e_install_rehearsal"
                or getattr(sys,"frozen",False)):
            return 3
        try:
            root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
            if root.parent!=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True):
                return 3
            data=Path(os.environ["DIGITALCROWN_USER_DATA_DIR"])
            case=data.parent
            target=data/"clinical_vault.db"
            runtime=case/"runtime"
            media=case/"rehearsal-media"
            if (root not in case.resolve(strict=True).parents
                    or case.name not in {"r20-success","r20-rollback","r20-crash","r20-busy","r20-tamper","r20-portable"}
                    or data!=case/"data"
                    or any(p.resolve(strict=True)!=p or p.is_symlink() for p in (case,data,runtime,media,target))
                    or os.environ.get("DIGITALCROWN_RUNTIME_DIR")!=str(runtime)
                    or os.environ.get("MEDIA_ROOT")!=str(media)
                    or os.environ.get("DATABASE_URL")!=f"sqlite:///{target}"
                    or not is_explicitly_isolated(os.environ["DATABASE_URL"])
                    or os.environ.get("PATIENT_COMPANION_RELAY_URL")
                    or os.environ.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET")):
                return 3
            if os.name=="nt":
                from backend.services.windows_pair_acl_lab import assert_private_tree
                assert_private_tree(root)
            else:
                import stat
                if any(stat.S_IMODE(p.stat().st_mode)!=0o700 for p in (root,case,data,runtime,media)):
                    return 3
            cls._wait_parent_exit(parent_pid)
            supervisor=RuntimeSupervisor(8765,runtime_dir=runtime)
            if supervisor.lock_path.is_symlink():
                return 3
            lease=supervisor.try_acquire_instance()
            if lease is None:
                return 3
        except Exception:
            return 3

        with lease:
            job=None
            armed=False
            try:
                if AppPaths.get_user_data_dir()!=data or AppPaths.get_runtime_dir()!=runtime or get_media_root()!=media:
                    return 3
                job=GuidedRestoreService.get_job(restore_id)
                directory=GuidedRestoreService.job_dir(restore_id)
                if (job.get("restore_id")!=restore_id or job.get("status")!="scheduled"
                        or job.get("compatible") is not True
                        or job.get("active_driver")!="pysqlcipher"
                        or job.get("target_db_path")!=str(target)
                        or job.get("restore_media") is not True
                        or directory.resolve(strict=True)!=directory):
                    return 3
                rescue=directory/"rescue"
                db_rescue=rescue/"db"
                media_before=rescue/"media-before"
                media_live=rescue/"media-live"
                vault=data/"license_vault.bin"
                vault_rescue=rescue/"license_vault.bin"

                def update(state,**extra):
                    job.update(status=state,updated_at=_utc_now(),**extra)
                    job.setdefault("steps",[]).append({"at":job["updated_at"],"state":state,"result":"hold"})
                    GuidedRestoreService._write_job(job)

                assert_not_restore_staging(os.environ["DATABASE_URL"])
                GuidedRestoreService._verify_staged_job(job)
                r33_manifest = None
                if root.name.startswith(("dc-r21-j501-", "dc-j41-win-r21-j501-")):
                    from backend.services.guided_restore_pair_lab import verify_worker_pair
                    if _sha256(directory/"job.json") != os.environ.get("DC_J501_APPROVED_JOB_SHA256"):
                        return 3
                    r33_manifest = verify_worker_pair(directory, job)
                elif "r33_pair" in job:
                    return 3
                if is_portable_restore_archive(directory/"source.upload"):
                    update("blocked",message="Portable restore rebind not qualified")
                    return 3
                if any(entry_exists(p) for p in (db_rescue,media_before,media_live,vault_rescue)):
                    return 3
                if any(entry_exists(Path(str(target)+s)) for s in ("-wal","-shm","-journal")):
                    return 3
                old_hash=_sha256(target)
                old_media=_directory_digest(media)
                if old_media!=job.get("prepared_media_digest"):
                    return 3
                if r33_manifest is not None and (old_hash!=job.get("prepared_db_sha256")
                        or (_sha256(vault) if vault.exists() else None)!=job.get("prepared_vault_sha256")):
                    return 3
                if cls._rescue_database(target,db_rescue)!=["clinical_vault.db"]:
                    return 3
                cls._verify_database_rescue(db_rescue,"pysqlcipher")
                if _sha256(db_rescue/"clinical_vault.db")!=old_hash:
                    return 3
                shutil.copytree(media,media_before)
                if _directory_digest(media_before)!=old_media:
                    return 3
                vault_present=cls._rescue_license_vault(vault,vault_rescue)
                vault_hash=_sha256(vault) if vault_present else None
                if vault_present and _sha256(vault_rescue)!=vault_hash:
                    return 3
                GuidedRestoreService._verify_staged_job(job)
                if r33_manifest is not None and verify_worker_pair(directory,job)!=r33_manifest:
                    return 3
                update("rescue_verified",rescue_db_sha256=old_hash,rescue_media_digest=old_media,
                       rescue_vault_sha256=vault_hash,smoke_check="not_run",rollback="not_needed")
                if os.name=="nt" and root.name.startswith("dc-j41-win-r21-"):
                    arm_active_restore(target,private_r21_lab_root=root)
                else:
                    arm_active_restore(target)
                armed=True
                # R21 candidate binds the verified rescues before any active swap.
                # The original R20 campaign remains unchanged outside the R21 LAB.
                if root.name.startswith(("dc-r21-", "dc-j41-win-r21-")):
                    from backend.services.offline_restore_human_lab import bind_recovery
                    bind_recovery(root, target, media, directory, job)
                update("applying_quarantined")
                cls._apply_database(directory/"database.enc",target,"pysqlcipher")
                update("database_swapped")
                if r33_manifest is None:
                    cls._apply_media(directory/"media.enc",media,media_live,old_media)
                else:
                    cls._apply_media(directory/"media.enc",media,media_live,old_media,r33_manifest=r33_manifest)
                if (_directory_digest(media_before)!=old_media
                        or _directory_digest(media_live)!=old_media
                        or (_sha256(vault) if vault.exists() else None)!=vault_hash
                        or _sha256(db_rescue/"clinical_vault.db")!=old_hash
                        or (vault_present and _sha256(vault_rescue)!=vault_hash)):
                    raise RuntimeError("RESTORE_RESCUE_OR_VAULT_CHANGED")
                update("recovery_required",message="Restore quarantined; human recovery required")
                return 4
            except Exception:
                if not armed:
                    # Partial arm, if any, remains deny-only; no destructive retry.
                    return 3
                try:
                    update("rolling_back_quarantined")
                    cls._restore_database_from_rescue(target,db_rescue)
                    cls._rollback_media(media,media_live)
                    # Vault was never mutated; do not overwrite it.
                    if (_sha256(target)!=old_hash or _directory_digest(media)!=old_media
                            or _directory_digest(media_before)!=old_media
                            or (_sha256(vault) if vault.exists() else None)!=vault_hash
                            or not all(entry_exists(p) for p in active_lock_paths(target))):
                        raise RuntimeError("RESTORE_ROLLBACK_NOT_EXACT")
                    update("rollback_recovery_required",rollback="passed",
                           message="Rollback verified; quarantine retained")
                    return 2
                except Exception:
                    try:
                        update("recovery_failed",rollback="failed",message="Offline recovery required")
                    except Exception:
                        pass
                    return 3


guided_restore_service = GuidedRestoreService()
