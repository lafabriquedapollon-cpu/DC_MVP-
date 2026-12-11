"""J6-F03 synthetic runtime diagnostic. Inject only the filesystem failure."""
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("ENVIRONMENT") != "e2e_install_rehearsal":
        raise RuntimeError("LAB_ONLY")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    from backend.services.guided_restore import GuidedRestoreService as S
    from backend.core.paths import AppPaths
    with tempfile.TemporaryDirectory(prefix="dc-j601-", dir=root) as tmp:
        data = Path(tmp)
        with patch.object(AppPaths, "get_user_data_dir", return_value=data):
            rid = "a" * 32
            job = {"restore_id": rid, "owner_employer_id": 10, "status": "prepared", "compatible": True}
            S._write_job(job)
            directory = S.job_dir(rid)
            staged = directory / "source.upload"
            staged.write_bytes(b"synthetic staging")
            assert S.runtime_apply_supported() is False
            try:
                S.cancel(rid, owner_employer_id=11)
            except PermissionError:
                pass
            else:
                raise AssertionError("CROSS_TENANT_CANCEL")
            original = shutil.rmtree
            calls = []
            def fail(path, *args, **kwargs):
                assert Path(path) == directory
                calls.append(kwargs.get("ignore_errors", False))
                if not kwargs.get("ignore_errors", False):
                    raise PermissionError("synthetic filesystem failure")
            with patch("backend.services.guided_restore.shutil.rmtree", side_effect=fail):
                S.cancel(rid, owner_employer_id=10)
            assert calls == [True] and staged.read_bytes() == b"synthetic staging"
            assert S.get_job(rid) == job
            print("J601_F03_REPRODUCED", flush=True)
            S.cancel(rid, owner_employer_id=10)
            assert not directory.exists()
            print("J601_NOMINAL_CANCEL_PASS", flush=True)

if __name__ == "__main__":
    main()
