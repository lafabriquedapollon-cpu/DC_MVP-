"""Exact-source LAB candidate; preserve all unrelated bytes, never print source."""
import os
import subprocess
from pathlib import Path

EXPECTED = "f21a05bb3122a06eb2ea9362b2c3e3227c99af56"

def main():
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
    p = Path("backend/services/guided_restore.py")
    raw = p.read_bytes()
    canonical = subprocess.check_output(["git", "cat-file", "blob", EXPECTED])
    assert raw == canonical or raw.replace(b"\r\n", b"\n") == canonical, "SOURCE_MISMATCH"
    source = canonical.decode("utf-8")
    def replace(old, new, count=1):
        nonlocal source
        assert source.count(old) == count, "PATCH_ANCHOR_MISMATCH"
        source = source.replace(old, new)
    replace("import zipfile\n", "import zipfile\nfrom contextlib import contextmanager\n")
    replace("from typing import Any\n", "from typing import Any\n\nfrom filelock import FileLock, Timeout\n")
    replace("    # Serialize prepare/cancel within the cabinet process; Apply stays HOLD.\n    _mutation_lock = threading.RLock()\n", """    # One stable lock per private data root, never inside a removable job.
    # Apply stays HOLD. Do not unlink the lock file on release.
    _mutation_lock = threading.RLock()
    _mutation_timeout = 90.0

    @classmethod
    @contextmanager
    def _interprocess_mutation_lock(cls):
        path = AppPaths.get_user_data_dir() / "guided-restore.mutation.lock"
        if (path.is_symlink() or getattr(path, "is_junction", lambda: False)()
                or (path.exists() and not path.is_file())):
            raise RuntimeError("Verrou de restauration non vérifié")
        lock = FileLock(str(path), timeout=cls._mutation_timeout, mode=0o600)
        try:
            lock.acquire()
        except (Timeout, OSError) as exc:
            raise RuntimeError("Restauration occupée : opération non effectuée") from exc
        try:
            yield
        finally:
            lock.release()
""")
    replace("        with cls._mutation_lock:\n", "        with cls._mutation_lock, cls._interprocess_mutation_lock():\n", 2)
    assert source.count("return False  # R20: cabinet Apply HOLD until recovery/release qualification") == 1
    compile(source, str(p), "exec")
    p.write_bytes(source.encode("utf-8"))
    assert subprocess.check_output(["git", "diff", "--name-only"], text=True).splitlines() == [p.as_posix()]
    print("J6_MP_PATCHED_BLOB="+subprocess.check_output(["git","hash-object","--no-filters",str(p)],text=True).strip(),flush=True)
    print("J6_MP_EXACT_PATCH_PASS",flush=True)

if __name__ == "__main__":
    main()
