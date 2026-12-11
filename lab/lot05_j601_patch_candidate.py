"""Apply only the reviewed J6 backend delta to an immutable LAB checkout.
Never read or print unrelated source lines; preserve the original bytes outside anchors.
"""
import os
import subprocess
from pathlib import Path

def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("ENVIRONMENT") != "e2e_install_rehearsal":
        raise RuntimeError("LAB_ONLY")
    path = Path("backend/services/guided_restore.py")
    blob = subprocess.check_output(["git", "hash-object", str(path)], text=True).strip()
    if blob != "c378bf87ec4ab98dddfe955001718eee6195ec63":
        raise RuntimeError("UNEXPECTED_SOURCE")
    original = path.read_bytes()
    source = original.decode("utf-8")
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise RuntimeError("PATCH_ANCHOR_MISMATCH")
        source = source.replace(old, new, 1)
    replace("class GuidedRestoreService:\n", "class GuidedRestoreService:\n    # Serialize prepare/cancel within the cabinet process; Apply stays HOLD.\n    _mutation_lock = threading.RLock()\n\n")
    replace(
        "    def prepare(cls, restore_id: str, *, owner_employer_id: int | None = None) -> dict[str, Any]:\n        job = cls.get_job(restore_id)",
        "    def prepare(cls, restore_id: str, *, owner_employer_id: int | None = None) -> dict[str, Any]:\n        with cls._mutation_lock:\n            return cls._prepare_locked(restore_id, owner_employer_id=owner_employer_id)\n\n    @classmethod\n    def _prepare_locked(cls, restore_id: str, *, owner_employer_id: int | None = None) -> dict[str, Any]:\n        job = cls.get_job(restore_id)")
    replace(
        '''        job = cls.get_job(restore_id)
        cls._assert_owner(job, owner_employer_id)
        if job.get("status") not in {"preflight_ready", "blocked", "prepared"}:
            raise RuntimeError("Restauration déjà engagée : annulation impossible")
        shutil.rmtree(cls.job_dir(restore_id), ignore_errors=True)''',
        '''        with cls._mutation_lock:
            directory = cls.job_dir(restore_id)

            def checked_directory() -> None:
                directory.lstat()  # Missing jobs retain the existing 404 contract.
                if (directory.is_symlink()
                        or getattr(directory, "is_junction", lambda: False)()
                        or not directory.is_dir()
                        or directory.resolve(strict=True).parent != cls.root().resolve(strict=True)):
                    raise RuntimeError("Répertoire de restauration non vérifié")

            checked_directory()
            job = cls.get_job(restore_id)
            cls._assert_owner(job, owner_employer_id)
            if job.get("status") not in {"preflight_ready", "blocked", "prepared"}:
                raise RuntimeError("Restauration déjà engagée : annulation impossible")
            # Persist the non-applicable state before a potentially partial deletion.
            job.update(status="blocked", compatible=False, updated_at=_utc_now(),
                       message="Annulation en cours ou non confirmée")
            job.setdefault("steps", []).append({"at": _utc_now(), "state": "cancel", "result": "pending"})
            try:
                cls._write_job(job)
                shutil.rmtree(directory)
                try:
                    directory.lstat()
                except FileNotFoundError:
                    return
                raise RuntimeError("Nettoyage de restauration incomplet")
            except (OSError, RuntimeError) as exc:
                # Retain a blocked, tenant-bound receipt when a partial deletion
                # removed job.json but left staging. Never recreate an absent directory.
                try:
                    directory.lstat()
                    checked_directory()
                    cls._write_job(job)
                except (OSError, RuntimeError):
                    pass
                raise RuntimeError("Annulation non confirmée : nettoyage incomplet") from exc''')
    if source.count("return False  # R20: cabinet Apply HOLD until recovery/release qualification") != 1:
        raise RuntimeError("APPLY_GUARD_CHANGED")
    path.write_bytes(source.encode("utf-8"))
    changed = subprocess.check_output(["git", "diff", "--name-only"], text=True).splitlines()
    if changed != [path.as_posix()]:
        raise RuntimeError("UNEXPECTED_DELTA")
    compile(path.read_bytes(), str(path), "exec")
    print("J601_BACKEND_PATCH_EXACT_PASS", flush=True)

if __name__ == "__main__":
    main()
