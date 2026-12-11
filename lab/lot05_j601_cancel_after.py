"""Synthetic AFTER checks: real service, only filesystem faults injected."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

def main():
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
    from backend.core.paths import AppPaths
    from backend.services.guided_restore import GuidedRestoreService as S
    with tempfile.TemporaryDirectory(prefix="dc-j601-after-", dir=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)) as tmp:
        data = Path(tmp)
        untouched = data / "synthetic-active-sentinel"
        untouched.write_bytes(b"active sentinel")
        with patch.object(AppPaths, "get_user_data_dir", return_value=data):
            assert S.runtime_apply_supported() is False
            for n, mode in enumerate(("permission", "silent", "partial"), 1):
                rid = str(n) * 32
                S._write_job({"restore_id": rid, "owner_employer_id": 10, "status": "prepared", "compatible": True})
                directory = S.job_dir(rid)
                staged = directory / "source.upload"
                staged.write_bytes(b"synthetic staging")
                def fail(path, *args, **kwargs):
                    assert Path(path) == directory and not kwargs.get("ignore_errors", False)
                    if mode == "partial":
                        (directory / "job.json").unlink()
                    if mode != "silent":
                        raise PermissionError("synthetic filesystem fault")
                try:
                    S.cancel(rid, owner_employer_id=11)
                except PermissionError:
                    pass
                else:
                    raise AssertionError("CROSS_TENANT")
                assert S.get_job(rid)["status"] == "prepared"
                with patch("backend.services.guided_restore.shutil.rmtree", side_effect=fail):
                    try:
                        S.cancel(rid, owner_employer_id=10)
                    except RuntimeError:
                        pass
                    else:
                        raise AssertionError("FALSE_SUCCESS")
                remaining = S.get_job(rid)
                assert remaining["status"] == "blocked" and remaining["compatible"] is False
                assert remaining["owner_employer_id"] == 10 and staged.read_bytes() == b"synthetic staging"
                print("J601_F03_" + mode.upper() + "_REFUSED_PASS", flush=True)
                S.cancel(rid, owner_employer_id=10)
                assert not directory.exists()
                try:
                    S.cancel(rid, owner_employer_id=10)
                except FileNotFoundError:
                    pass
                else:
                    raise AssertionError("MISSING_JOB")
                print("J601_F03_RETRY_CLEANUP_PASS", flush=True)
            rid = "a" * 32
            S._write_job({"restore_id": rid, "owner_employer_id": 10, "status": "scheduled", "compatible": True})
            try:
                S.cancel(rid, owner_employer_id=10)
            except RuntimeError:
                pass
            else:
                raise AssertionError("SCHEDULED_CANCEL")
            assert S.get_job(rid)["status"] == "scheduled"
            assert untouched.read_bytes() == b"active sentinel"
            assert S.runtime_apply_supported() is False
            print("J601_SCOPE_AND_HOLD_PASS", flush=True)

if __name__ == "__main__":
    main()
