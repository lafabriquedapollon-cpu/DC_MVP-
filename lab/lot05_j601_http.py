"""J601 authenticated product routes on real loopback and SQLCipher, synthetic LAB."""
import os
import time
import shutil
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
import sqlalchemy as sa
from lab.lot05_j24_http import seed, clinical_snapshot, check
from backend.scripts.ci_v15_lot04_j4_http import server, headers
from backend import database
from backend.main import app
from backend.config import settings
from backend.core.paths import AppPaths
from backend.core.runtime_safety import assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
from backend.core.schema_runtime import assert_database_at_current_head
from backend.services.guided_restore import GuidedRestoreService as S

def mark(label):
    print("J601_HTTP_" + label + "_PASS", flush=True)

def main():
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert lab.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert settings.ENVIRONMENT == "e2e_install_rehearsal"
    assert settings.DATABASE_URL == f"sqlite:///{lab / 'fresh-rehearsal.db'}"
    assert assert_runtime_startup_allowed(settings) == REHEARSAL_MIGRATION_ONLY
    assert database.engine.dialect.driver == "pysqlcipher"
    assert_database_at_current_head(database.engine)
    assert lab in AppPaths.get_user_data_dir().resolve().parents
    assert not app.dependency_overrides and S.runtime_apply_supported() is False
    assert not any(os.environ.get(n) for n in ("DC_R27_PAIR_LAB", "DC_R28_PRESERVATION_LAB", "DC_R33_BOUNDARY_LAB"))
    password, stations, expired = seed()
    prefix = "/api/admin/restore"
    with server() as client:
        tokens = {}
        for name in ("owner", "other", "staff"):
            email = f"j24-{name}@example.com"
            tokens[name] = check(client.post("/api/auth/login", data={"username": email, "password": password}), 200, "login").json()["access_token"]
            client.cookies.clear()
        station = stations["j24-owner@example.com"]
        owner = headers(tokens["owner"], station)
        other = headers(tokens["other"], stations["j24-other@example.com"])
        staff = headers(tokens["staff"], station)
        mark("REAL_LOGIN_SQLCIPHER")
        before = clinical_snapshot()
        media_before = before["media"]
        r = check(client.get("/api/admin/export-db", headers=owner), 200, "export")
        blob = r.content
        assert blob and not blob.startswith(b"SQLite format 3")
        backups = AppPaths.get_user_data_dir() / "backups"
        archives = {p.name: sha256(p.read_bytes()).hexdigest() for p in backups.glob("*.enc")}
        assert sha256(blob).hexdigest() in archives.values()
        mark("VERIFIED_ENCRYPTED_EXPORT")
        check(client.post(prefix+"/preflight", headers=owner, files={"backup": ("empty.db.enc", b"")}), 400, "empty")
        mark("EMPTY_REFUSED")
        job = check(client.post(prefix+"/preflight", headers=owner, files={"backup": ("synthetic.db.enc", blob)}), 200, "preflight").json()
        assert job["status"] == "preflight_ready" and job["compatible"] is True
        assert job["restore_media"] is False
        rid = job["restore_id"]
        directory = S.job_dir(rid)
        assert lab in directory.resolve().parents
        url = prefix+"/"+rid
        mark("LEGACY_PREFLIGHT")
        for method, suffix in (("GET", "/status"), ("POST", "/prepare"), ("DELETE", "")):
            for auth, status in ((headers(None, station), 401), (staff, 403), (other, 404)):
                check(client.request(method, url+suffix, headers=auth), status, "RBAC/tenant")
        mark("AUTH_RBAC_TENANT")
        # Avoid timestamp collision with the real export.
        time.sleep(1.2)
        job = check(client.post(url+"/prepare", headers=owner), 200, "prepare").json()
        assert job["status"] == "prepared"
        assert (directory/"rescue"/"prepared-current.db.enc").is_file()
        mark("RESCUE_PREPARED")
        with patch.object(S, "_launch_detached_worker", side_effect=AssertionError("WORKER_MUST_NOT_RUN")) as launch:
            check(client.post(url+"/apply", headers=owner, json={"confirmation": "RESTAURER"}), 409, "hold")
            assert not launch.called
        assert check(client.get(url+"/status", headers=owner), 200, "status").json()["status"] == "prepared"
        mark("APPLY_409_NO_WORKER")
        original = shutil.rmtree
        def fail(path, *args, **kwargs):
            if Path(path) == directory:
                (directory/"job.json").unlink()
                raise PermissionError("synthetic partial cleanup")
            return original(path,*args,**kwargs)
        with patch("backend.services.guided_restore.shutil.rmtree", side_effect=fail):
            check(client.delete(url, headers=owner), 409, "partial cleanup")
        status = check(client.get(url+"/status", headers=owner), 200, "blocked").json()
        assert status["status"] == "blocked" and status["compatible"] is False
        assert directory.exists()
        check(client.delete(url, headers=other), 404, "foreign retry")
        mark("PARTIAL_CANCEL_409_BLOCKED")
        assert check(client.delete(url, headers=owner), 200, "cancel retry").json()["status"] == "cancelled"
        assert not directory.exists()
        check(client.get(url+"/status", headers=owner), 404, "removed")
        mark("CANCEL_CONFIRMED_ABSENCE")
        assert clinical_snapshot() == before and clinical_snapshot()["media"] == media_before
        assert all(sha256((backups/name).read_bytes()).hexdigest() == digest for name,digest in archives.items())
        with database.engine.connect() as conn:
            table = sa.Table("audit_logs", sa.MetaData(), autoload_with=conn)
            actions = conn.execute(sa.select(table.c.action).where(table.c.resource_id == rid)).scalars().all()
            assert actions.count("GUIDED_RESTORE_PREFLIGHT") == 1
            assert actions.count("GUIDED_RESTORE_PREPARED") == 1
            assert actions.count("GUIDED_RESTORE_CANCELLED") == 1
            assert "GUIDED_RESTORE_APPLY_REQUESTED" not in actions
        mark("DB_MEDIA_ARCHIVE_AUDIT_HOLD")
    database.engine.dispose()

if __name__ == "__main__":
    main()
