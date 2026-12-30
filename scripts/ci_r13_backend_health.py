"""R13: actual current-source backend, migration-only, empty DB, one local health GET."""
import asyncio
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def need(ok, label):
    if not ok:
        raise RuntimeError(label)


def ordinary_dir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve(strict=True) == path and not (getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def ordinary_file(path):
    return path.is_file() and not path.is_symlink() and path.resolve(strict=True) == path and stat.S_ISREG(path.stat().st_mode) and path.stat().st_nlink == 1 and not (getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verify_native(native):
    manifest = native/"manifest.json"
    digest = "644da1349c40e6328f91405c2cc501b0733613bda1fe9a0540eaeb95819d7018"
    need(ordinary_file(manifest) and manifest.stat().st_size == 21151, "BACKEND_NATIVE_MANIFEST")
    with manifest.open("rb") as stream:
        raw = stream.read(21152)
    need(len(raw) == 21151 and hashlib.sha256(raw).hexdigest() == digest, "BACKEND_NATIVE_MANIFEST_HASH")
    rows = json.loads(raw)["files"]
    need(len(rows) == 30 and len({row["path"] for row in rows}) == 30, "BACKEND_NATIVE_COUNT")
    expected = {manifest}
    for row in rows:
        path = native/row["path"]
        need(path.is_relative_to(native) and all(ordinary_dir(parent) for parent in path.parents if parent.is_relative_to(native)) and ordinary_file(path) and path.stat().st_size == row["bytes"], "BACKEND_NATIVE_MEMBER")
        with path.open("rb") as stream:
            content = stream.read(row["bytes"]+1)
        need(len(content) == row["bytes"] and hashlib.sha256(content).hexdigest() == row["sha256"], "BACKEND_NATIVE_MEMBER_HASH")
        expected.add(path)
    seen = set()
    for base, dirs, names in os.walk(native, followlinks=False):
        base = Path(base)
        need(ordinary_dir(base) and all(ordinary_dir(base/name) for name in dirs), "BACKEND_NATIVE_PARENT")
        for name in names:
            f = base/name
            need(ordinary_file(f), "BACKEND_NATIVE_FILE")
            seen.add(f)
    need(seen == expected, "BACKEND_NATIVE_EXACT_SET")


def no_weights():
    models = ROOT/"backend"/"ai_models"
    need(not os.path.lexists(models/"panoramic_model.onnx"), "BACKEND_PANORAMIC_WEIGHT_PRESENT")
    if os.path.lexists(models):
        need(ordinary_dir(models), "BACKEND_MODEL_DIR")
        suffixes = {".onnx", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".safetensors", ".h5", ".tflite", ".bin", ".weights", ".pb", ".engine"}
        for base, dirs, files in os.walk(models, followlinks=False):
            base = Path(base)
            need(ordinary_dir(base) and all(ordinary_dir(base/name) for name in dirs), "BACKEND_MODEL_PARENT")
            need(all(ordinary_file(base/name) and (base/name).suffix.lower() not in suffixes for name in files), "BACKEND_MODEL_WEIGHT_PRESENT")


def main():
    need(os.name == "nt" and sys.version_info[:3] == (3, 12, 10), "BACKEND_TARGET")
    need(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "BACKEND_RUNNER")
    need(os.environ.get("GITHUB_REPOSITORY_ID") == "1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID") == "262976758", "BACKEND_REPO")
    need(os.environ.get("GITHUB_REF") == "refs/heads/main" and os.environ.get("GITHUB_SHA") == os.environ.get("DC_EXPECTED_SHA"), "BACKEND_HEAD")
    need(len(sys.argv) == 3, "BACKEND_ARGS")
    runner = Path(os.environ["RUNNER_TEMP"])
    native = Path(sys.argv[1])
    lab = Path(sys.argv[2])
    need(all(p.is_absolute() for p in (runner, native, lab)) and ordinary_dir(native.parent), "BACKEND_RAW_PATHS")
    need(ordinary_dir(runner) and ordinary_dir(native) and ordinary_dir(lab) and native.parent == lab.parent and native.parent.parent == runner and Path(sys.prefix).resolve().is_relative_to(runner), "BACKEND_ISOLATION")
    verify_native(native)
    no_weights()
    need(not any(lab.iterdir()) and not any(os.path.lexists(ROOT / "backend" / x) for x in (".env", ".env.local", "firebase_creds.json")), "BACKEND_LOCAL_CONFIG_REFUSED")
    for name in ("data", "config", "logs", "runtime", "roaming", "local", "home", "tmp"):
        (lab / name).mkdir()
    db = lab / "fresh-rehearsal.db"
    envfile = lab / "runtime.env"
    envfile.write_text("", encoding="utf-8")
    os.environ.update({
        "APPDATA": str(lab/"roaming"), "LOCALAPPDATA": str(lab/"local"), "USERPROFILE": str(lab/"home"),
        "TEMP": str(lab/"tmp"), "TMP": str(lab/"tmp"), "HOME": str(lab/"home"),
        "DIGITALCROWN_USER_DATA_DIR": str(lab/"data"), "DIGITALCROWN_CONFIG_DIR": str(lab/"config"),
        "DIGITALCROWN_LOG_DIR": str(lab/"logs"), "DIGITALCROWN_RUNTIME_DIR": str(lab/"runtime"),
        "DIGITALCROWN_ENV_FILE": str(envfile), "ENVIRONMENT": "e2e_install_rehearsal",
        "DATABASE_URL": f"sqlite:///{db.as_posix()}", "SECRET_KEY": secrets.token_hex(32),
        "CABINET_MASTER_KEY_HEX": secrets.token_hex(32), "DIGITALCROWN_ISOLATED_RUNTIME": "1",
        "DIGITALCROWN_INSTANCE_ID": "r13-empty-rehearsal", "TELEMETRY_ENABLED": "false",
        "SUPERADMIN_EMAIL": "", "PATIENT_COMPANION_RELAY_URL": "", "PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET": "",
        "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "SMTP_HOST": "", "SENTRY_DSN": "",
        "MAGIC": str(native/"share"/"misc"/"magic.mgc"),
    })
    need(not db.exists(), "BACKEND_DB_NOT_FRESH")
    dll = os.add_dll_directory(str(native/"bin"))
    os.environ["PATH"] = str(native/"bin")+os.pathsep+os.environ["PATH"]
    sys.path.insert(0, str(ROOT))
    blocked = []
    port = 0
    def audit(event, args):
        if event == "socket.bind":
            allowed = len(args) == 2 and args[1] == ("127.0.0.1", 0)
        elif event == "socket.connect":
            allowed = len(args) == 2 and port != 0 and args[1] == ("127.0.0.1", port)
        elif event == "socket.getaddrinfo":
            allowed = len(args) >= 2 and args[0] == "127.0.0.1" and args[1] == port
        elif event in {"socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto", "os.system", "os.startfile"}:
            allowed = False
        elif event == "subprocess.Popen":
            # Product version lookup may be refused; never execute a child.
            if isinstance(args[1], (list, tuple)) and list(args[1]) == ["git", "rev-parse", "--short", "HEAD"]:
                raise PermissionError("BACKEND_VERSION_LOOKUP_BLOCKED")
            allowed = False
        else:
            return
        if not allowed:
            blocked.append(event)
            raise PermissionError("BACKEND_EGRESS_OR_PROCESS_REFUSED")
    # Create the event loop before audit: Windows asyncio internally creates its local wakeup socket pair.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    # Audit policy applies before any product import. Native modules are not an OS-level sandbox.
    sys.addaudithook(audit)
    from backend.core.runtime_safety import database_target_fingerprint, assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
    os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"] = database_target_fingerprint(os.environ["DATABASE_URL"])
    from backend.config import settings
    need(settings.ENVIRONMENT == "e2e_install_rehearsal" and settings.DATABASE_URL == os.environ["DATABASE_URL"] and assert_runtime_startup_allowed(settings) == REHEARSAL_MIGRATION_ONLY, "BACKEND_POLICY")
    from backend.main import app
    from backend import models, database
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
    from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
    from sqlalchemy import inspect, text
    import uvicorn
    need(database.engine.dialect.driver == "pysqlcipher" and CURRENT_ALEMBIC_HEAD == "neo000000033", "BACKEND_DRIVER_HEAD")
    register_operator_baseline_metadata(models.Base.metadata)
    with database.engine.begin() as conn:
        need(bool(conn.execute(text("PRAGMA cipher_version")).scalar()), "BACKEND_CIPHER")
        need(bootstrap_empty_sqlite_to_head(conn, models.Base.metadata, [CURRENT_ALEMBIC_HEAD]), "BACKEND_BASELINE")
    def empty_check():
        assert_database_at_current_head(database.engine)
        with database.engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            need(set(models.Base.metadata.tables) <= tables, "BACKEND_TABLES")
            for table in ("users", "patients"):
                need(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0, "BACKEND_NOT_EMPTY")
        return len(tables)
    before = empty_check()
    async def actual_startup():
        nonlocal port
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="on", access_log=False, log_level="warning", timeout_graceful_shutdown=5, proxy_headers=False))
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            listener.listen(8)
            listener.setblocking(False)
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async def ready():
                    while not server.started:
                        need(not task.done(), "BACKEND_STARTUP_FAILED")
                        await asyncio.sleep(0.05)
                await asyncio.wait_for(ready(), 60)
                reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
                try:
                    writer.write(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    async def response():
                        chunks = bytearray()
                        while True:
                            part = await reader.read(8193-len(chunks))
                            if not part:
                                return bytes(chunks)
                            chunks.extend(part)
                            need(len(chunks) <= 8192, "BACKEND_HEALTH_CAP")
                    raw = await asyncio.wait_for(response(), 10)
                    header, sep, body = raw.partition(b"\r\n\r\n")
                    need(sep and header.startswith(b"HTTP/1.1 200 "), "BACKEND_HEALTH_HTTP")
                    need(json.loads(body) == {"status":"ok","db":"ok","instance_id":"r13-empty-rehearsal"}, "BACKEND_HEALTH_JSON")
                finally:
                    writer.close()
                    await writer.wait_closed()
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 15)
            need(not server.started or task.done(), "BACKEND_SHUTDOWN")
    try:
        loop.run_until_complete(actual_startup())
    finally:
        loop.close()
    need(empty_check() == before and not blocked, "BACKEND_POSTCHECK")
    database.engine.dispose()
    need(ordinary_file(db) and db.stat().st_size > 0, "BACKEND_DB_FILE")
    plain = sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)
    try:
        try:
            plain.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError as error:
            need(getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_NOTADB, "BACKEND_PLAINTEXT_UNEXPECTED_ERROR")
        else:
            raise RuntimeError("BACKEND_PLAINTEXT_READABLE")
    finally:
        plain.close()
    dll.close()
    print(f"DC_R13_CURRENT_SOURCE_BACKEND_HEALTH_PASS tables={before} revision={CURRENT_ALEMBIC_HEAD} users=0 patients=0 setup=false clinical=false", flush=True)


if __name__ == "__main__":
    main()
