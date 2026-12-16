"""CI-only actual backend startup rehearsal; never a cabinet launcher."""
import asyncio
import json
import hashlib
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import urllib.request
import urllib.error
from types import SimpleNamespace

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_r02_relocated_native_probe import verify, verify_single_ffi, module_paths


def require(ok, marker):
    if not ok:
        raise RuntimeError(marker)


def ordinary(path):
    return not path.is_symlink() and not (
        getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def checked_root():
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true", "WINDOWS_CI_ONLY")
    require(os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal", "REHEARSAL_ONLY")
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root = Path(os.environ["DC_LAB_ROOT"])
    require(root.is_absolute() and root.parent.resolve(strict=True) == runner
            and root.name.startswith("dc-backend-rehearsal-") and root.is_dir()
            and ordinary(root), "INVALID_LAB")
    for key in ("DIGITALCROWN_USER_DATA_DIR", "DIGITALCROWN_CONFIG_DIR",
                "DIGITALCROWN_LOG_DIR", "DIGITALCROWN_RUNTIME_DIR", "MEDIA_ROOT",
                "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        path = Path(os.environ[key])
        expected = root / "rehearsal-media" if key == "MEDIA_ROOT" and os.environ.get("DC_RESTORE_LAB") == "true" else root
        require(path == expected and ordinary(path), "INVALID_ISOLATED_PATH " + key)
    env = root / "empty-rehearsal.env"
    require(Path(os.environ["DIGITALCROWN_ENV_FILE"]) == env and env.is_file()
            and ordinary(env) and env.stat().st_size == 0, "INVALID_ENV_FILE")
    db = root / "fresh-rehearsal.db"
    require(os.environ["DATABASE_URL"] == f"sqlite:///{db}"
            and (not db.exists() or (db.is_file() and ordinary(db))), "INVALID_DB_TARGET")
    require(os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true", "ISOLATION_REQUIRED")
    return root, db


def network_guard(event, args):
    # Python-layer guard, not an OS network sandbox. No external DNS, sockets,
    # or child processes; the only service is the disposable loopback listener.
    if event in {"socket.connect", "socket.bind"}:
        address = args[1]
        if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
            raise PermissionError("REHEARSAL_NONLOOPBACK_REFUSED")
    elif event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex"}:
        if args[0] not in {"127.0.0.1", "::1", "localhost", None}:
            raise PermissionError("REHEARSAL_DNS_REFUSED")
    elif event in {"subprocess.Popen", "os.system", "os.startfile", "os.spawn"}:
        # Only the installed restore LAB controller can spawn its exact own PE
        # with one of two fixed health stages, never an arbitrary command.
        if (event == "subprocess.Popen" and getattr(sys, "frozen", False)
                and os.environ.get("DC_RESTORE_LAB") == "true"
                and sys.argv[1:] == ["restore-lab"]
                and args[0] == sys.executable
                and args[1] in {subprocess.list2cmdline([sys.executable, stage])
                                for stage in ("restore-health", "restore-fail-health")}
                and args[2] == os.environ["DC_LAB_ROOT"]):
            return
        # The real Windows platform PID check uses tasklist. Permit only the
        # exact filter for the child already launched by this LAB controller.
        if (event == "subprocess.Popen" and getattr(sys, "frozen", False)
                and os.environ.get("DC_RESTORE_LAB") == "true"
                and sys.argv[1:] == ["restore-lab"]):
            pid = os.environ.get("DC_RESTORE_PARENT_PID", "")
            system = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
            if (pid.isascii() and pid.isdigit() and int(pid) > 0
                    and args[0] == str(system)
                    and args[1] == subprocess.list2cmdline(
                        [str(system), "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
                    and args[2] == os.environ["DC_LAB_ROOT"] and args[3] is None):
                return
        raise PermissionError("REHEARSAL_PROCESS_REFUSED")


def check_network_guard():
    with socket.socket() as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except PermissionError as exc:
            require(str(exc) == "REHEARSAL_NONLOOPBACK_REFUSED", "UNEXPECTED_NETWORK_DENIAL")
        else:
            raise RuntimeError("NETWORK_GUARD_NOT_ENFORCED")
    print("R02_BACKEND_PYTHON_EGRESS_DENIED_PASS", flush=True)


def observed_imports(source):
    roots = (Path(sys.prefix).resolve(), source.resolve())
    names = []
    for name, module in tuple(sys.modules.items()):
        spec = getattr(module, "__spec__", None)
        origin = getattr(spec, "origin", None)
        if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name)
                or getattr(spec, "name", None) != name
                or not isinstance(origin, str) or not Path(origin).is_absolute()):
            continue
        if any(Path(origin).resolve().is_relative_to(root) for root in roots):
            names.append(name)
    return sorted(set(names))


def http(port, path, expected=200):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
            code, payload = response.status, response.read(65536)
    except urllib.error.HTTPError as exc:
        code, payload = exc.code, exc.read(65536)
    require(code == expected, "UNEXPECTED_HTTP_STATUS " + str(code))
    return json.loads(payload)



def pocket_pairing_check(port, consumer=None, password=None, issue_only=False, expected_origin=None):
    """Real installed PE, disposable owner, no external route or secret output."""
    import base64
    import urllib.parse
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    origin = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(path, expected=200, body=None, bearer=None, form=False):
        headers = {"Origin": origin, "Accept": "application/json"}
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        if body is not None:
            headers["Content-Type"] = ("application/x-www-form-urlencoded"
                                       if form else "application/json")
            body = (urllib.parse.urlencode(body).encode("ascii") if form
                    else json.dumps(body).encode("utf-8"))
        req = urllib.request.Request(origin + path, data=body, headers=headers)
        try:
            with opener.open(req, timeout=15) as response:
                status, raw = response.status, response.read(2 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read(65536)
        require(status == expected, "POCKET_HTTP_STATUS_" + str(status))
        return json.loads(raw) if status == 200 else None

    login = call("/api/auth/login", body={"username": "ci-owner@example.com",
                    "password": password if password is not None else os.environ["DC_SYNTH_PASSWORD"]}, form=True)
    owner = login["access_token"]
    me = call("/api/auth/me", bearer=owner)
    topology = None
    if expected_origin is not None:
        require(issue_only and os.environ.get("GITHUB_REF_NAME") == "qualification/cpv2-02e-tailnet-20261215",
                "POCKET_NATIVE_ORIGIN_CI_ONLY")

        def report_origin(label, value):
            # Fixed categories only: never print a host, QR, token or response body.
            try:
                actual = urllib.parse.urlsplit(value) if isinstance(value, str) else None
                expected = urllib.parse.urlsplit(expected_origin)
                fields = (
                    ("PRESENT", actual is not None and bool(value)),
                    ("SCHEME", actual is not None and actual.scheme == expected.scheme),
                    ("HOST", actual is not None and actual.hostname == expected.hostname),
                    ("PORT", actual is not None and actual.port == expected.port),
                    ("SHAPE", actual is not None and not (actual.username or actual.password
                                                         or actual.path or actual.query or actual.fragment)),
                    ("EXACT", value == expected_origin),
                )
            except ValueError:
                print("POCKET_NATIVE_" + label + "_MALFORMED", flush=True)
                return
            print("POCKET_NATIVE_" + label + " " + " ".join(
                name + "=" + ("MATCH" if ok else "MISMATCH") for name, ok in fields), flush=True)

        # Existing product endpoint: observes the installed server, not the parent env.
        topology = call("/api/health/topology", bearer=owner)
        report_origin("TOPOLOGY", topology.get("connectionUrl"))
        print("POCKET_NATIVE_TOPOLOGY_FLAGS " + " ".join(
            name + "=" + ("MATCH" if topology.get(field) == expected else "MISMATCH")
            for name, field, expected in (
                ("ENV", "environment", "e2e_install_rehearsal"),
                ("SCHEME", "scheme", "https"),
                ("PORT", "port", 8005),
                ("TLS", "tlsEnabled", True),
                ("TLS_READY", "tlsReady", True),
                ("LAN", "lanExposed", True),
            )), flush=True)
    options = call("/api/mobile/bridge-options", bearer=owner)
    require(any(x["id"] == me["id"] and
                any(d["id"] == "agenda" for d in x["destinations"])
                for x in options["targets"]), "POCKET_OWNER_TARGET_NOT_ALLOWED")
    body = {"target_user_id": me["id"], "destination": "agenda"}
    issued = call("/api/mobile/bridge-pairing", body=body, bearer=owner)
    pin = issued["token_code"]
    qr = issued["qr_code"]
    require(re.fullmatch(r"[0-9]{6}", pin), "POCKET_ISSUE_PIN_FORMAT")
    require(issued["expires_in"] == 300, "POCKET_ISSUE_TTL")
    require(issued["target_user_id"] == me["id"], "POCKET_ISSUE_TARGET")
    require(issued["contains_patient_data"] is False, "POCKET_ISSUE_PRIVACY")
    if expected_origin is not None:
        report_origin("ISSUED", issued.get("lan_url"))
    require(issued["lan_url"] == (expected_origin or origin), "POCKET_ISSUE_ORIGIN")
    if expected_origin is not None:
        require(topology.get("connectionUrl") == expected_origin
                and topology.get("tlsEnabled") is True and topology.get("tlsReady") is True,
                "POCKET_NATIVE_TOPOLOGY_ORIGIN_CONTRACT")
    require(qr.startswith("data:image/png;base64,") and
            base64.b64decode(qr.split(",", 1)[1], validate=True).startswith(b"\x89PNG\r\n\x1a\n"),
            "POCKET_QR_PNG_INVALID")
    print("R02_BACKEND_POCKET_REAL_PIN_QR_TTL_PASS", flush=True)
    if expected_origin is not None:
        require(issue_only and os.environ.get("GITHUB_REF_NAME") == "qualification/cpv2-02e-tailnet-20261215", "POCKET_NATIVE_ORIGIN_CI_ONLY")
    if issue_only:
        require(consumer is None and password is not None and port == 8008, "POCKET_ISSUE_PARENT_ONLY")
        return issued
    call("/api/mobile/claim-token", expected=400, body={"token": pin})
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962,
                                            serialization.PublicFormat.UncompressedPoint).hex()
    claim = {"token": pin, "client_public_key_hex": public}
    # Reuse the real native PIN and claim through the restrictive loopback gateway.
    from ci_r02_pocket_gateway import preflight
    (consumer or preflight)(port, claim, require)
    print("R02_BACKEND_POCKET_ECDH_ONE_SHOT_PASS", flush=True)
    # No credentials, QR, raw body, access token, or capability in logs/artifacts.


async def exercise_http(app, desktop=False, stop_file=None, pocket=False, external=False):
    import uvicorn
    from backend.services.panoramic_service import panoramic_engine
    served_app = app
    if external and os.environ.get("DIGITALCROWN_ENABLE_HTTPS") == "true":
        # Observe the exact HTTP exchange in the installed CI process, not a second
        # fixture or a parent-side reconstruction. Forward ASGI messages unchanged.
        from backend.routers import mobile, mobile_legacy
        from backend.services import mobile_biometric
        from backend.core.cabinet_topology import resolve_cabinet_network

        expected = resolve_cabinet_network().base_url

        def mark(label, value):
            print("POCKET_NATIVE_SERVER_" + label + " " +
                  ("MATCH" if value else "MISMATCH"), flush=True)

        def authorities(label):
            mark(label + "_ENV", os.environ.get("DIGITALCROWN_WEBAUTHN_ORIGIN") == expected)
            mark(label + "_SERVICE", mobile_biometric.WEBAUTHN_ORIGIN == expected)
            try:
                mark(label + "_LEGACY", mobile_legacy.get_lan_base_url() == expected)
            except Exception:
                print("POCKET_NATIVE_SERVER_" + label + "_LEGACY_ERROR", flush=True)

        async def observed_app(scope, receive, send):
            if (scope.get("type"), scope.get("method"), scope.get("path")) != (
                    "http", "POST", "/api/mobile/bridge-pairing"):
                return await app(scope, receive, send)
            authorities("BEFORE")
            body = bytearray()
            overflow = False
            status = None

            async def observed_send(message):
                nonlocal overflow, status
                if message["type"] == "http.response.start":
                    status = message["status"]
                elif message["type"] == "http.response.body":
                    chunk = message.get("body", b"")
                    if not overflow and len(body) + len(chunk) <= 2 * 1024 * 1024:
                        body.extend(chunk)
                    else:
                        overflow = True
                        body.clear()
                await send(message)

            try:
                await app(scope, receive, observed_send)
                authorities("AFTER")
                mark("HANDLER", scope.get("endpoint") is mobile.create_mobile_bridge_pairing)
                if status == 200 and not overflow:
                    try:
                        value = json.loads(body).get("lan_url")
                        mark("RESPONSE", value == expected)
                        mark("DEFAULT_ORIGIN", value == "https://digitalcrown.local:8005")
                    except (ValueError, AttributeError, TypeError):
                        print("POCKET_NATIVE_SERVER_RESPONSE_PARSE_ERROR", flush=True)
                else:
                    print("POCKET_NATIVE_SERVER_RESPONSE_NOT_OBSERVED", flush=True)
            finally:
                body.clear()

        served_app = observed_app
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 8008 if desktop or pocket else 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(served_app, host="127.0.0.1", port=port,
                                               lifespan="on", loop="asyncio",
                                               http="h11", ws="websockets",
                                               timeout_graceful_shutdown=5,
                                               log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            for _ in range(300):
                if task.done():
                    await task
                    raise RuntimeError("BACKEND_STARTUP_EXITED")
                if server.started:
                    break
                await asyncio.sleep(0.1)
            require(server.started, "BACKEND_STARTUP_TIMEOUT")
            require(not panoramic_engine.is_ready and panoramic_engine.session is None,
                    "UNEXPECTED_CLINICAL_MODEL")
            health = await asyncio.to_thread(http, port, "/health")
            require(health == {"status": "ok", "db": "ok",
                               "instance_id": os.environ["DIGITALCROWN_INSTANCE_ID"]}, "ROOT_HEALTH_MISMATCH")
            api = await asyncio.to_thread(http, port, "/api/health")
            require(api["status"] == "ok" and api["database"] == "ok"
                    and api["environment"] == "e2e_install_rehearsal", "API_HEALTH_MISMATCH")
            require((await asyncio.to_thread(http, port, "/api/health/db"))["status"] == "ok",
                    "DB_HEALTH_MISMATCH")
            require((await asyncio.to_thread(http, port, "/api/health/storage"))["status"] == "ok",
                    "STORAGE_HEALTH_MISMATCH")
            # Non-authenticated clinical read must be denied, not an empty successful response.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def denied():
                try:
                    opener.open(f"http://127.0.0.1:{port}/api/patients/", timeout=5).close()
                except urllib.error.HTTPError as exc:
                    return exc.code in (401, 403)
                return False
            require(await asyncio.to_thread(denied), "UNAUTHENTICATED_PATIENT_READ_NOT_DENIED")
            print("R02_BACKEND_LOOPBACK_HEALTH_AUTH_DENIAL_PASS", flush=True)
            if os.environ.get("DC_INSTALLER_REHEARSAL") == "true":
                def installed_assets():
                    with opener.open(f"http://127.0.0.1:{port}/login", timeout=5) as response:
                        require(response.headers.get_content_type()=="text/html" and b'id="root"' in response.read(),
                                "INSTALLED_LOGIN_HTML_INVALID")
                    manifest = http(port, "/build-manifest.json")
                    require(manifest["commit"] == os.environ["DC_DESKTOP_HEAD"]
                            and manifest["mode"] == "rehearsal", "INSTALLED_FRONTEND_HEAD_INVALID")
                    with opener.open(f"http://127.0.0.1:{port}/pwa-sw.js", timeout=5) as response:
                        require("javascript" in response.headers.get_content_type()
                                and b"push-sw.js" in response.read(), "INSTALLED_SW_INVALID")
                await asyncio.to_thread(installed_assets)
                from backend.services import medication_dict
                meta = medication_dict.catalog_metadata()
                require(meta["sources"][0]["record_count"] == 0 and not meta["sources"][0]["available"]
                        and not meta["sources"][0]["current_marketing_status_verified"]
                        and medication_dict.search_regulatory_presentations("SYNTHETIC") == [],
                        "INSTALLED_UNAPPROVED_AMMPS_EXPOSED")
                print("R02_INSTALLER_SERVED_FRONTEND_AMMPS_DENIAL_PASS", flush=True)
            if pocket and not external:
                await asyncio.to_thread(pocket_pairing_check, port)
            if desktop or external:
                require(stop_file is not None and not stop_file.exists(), "STALE_STOP_FILE")
                print("R02_DESKTOP_LOOPBACK_READY", flush=True)
                for _ in range(20000 if external else 3600):
                    if stop_file.is_file():
                        require(ordinary(stop_file) and stop_file.stat().st_size == 0,
                                "INVALID_STOP_FILE")
                        break
                    if task.done():
                        raise RuntimeError("DESKTOP_SERVER_EARLY_EXIT")
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("DESKTOP_RUN_TIMEOUT")
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=12)
        require(task.done() and not task.cancelled(), "BACKEND_SHUTDOWN_FAILED")
        print("R02_BACKEND_GRACEFUL_SHUTDOWN_PASS", flush=True)


def main():
    root, db = checked_root()
    frozen = bool(getattr(sys, "frozen", False))
    require(len(sys.argv) == (2 if frozen else 4), "INVALID_ARGUMENTS")
    stage = sys.argv[1]
    desktop = stage in {"desktop-init", "desktop-serve", "desktop-restart"}
    pocket = stage in {"pocket-check", "pocket-serve"} and frozen and os.environ.get("DC_POCKET_CHECK") == "true" and os.environ.get("DC_INSTALLER_REHEARSAL") == "true"
    external = pocket and stage == "pocket-serve"
    if external:
        require(os.environ.get("DC_POCKET_TRANSPORT_CI") == "true", "POCKET_TRANSPORT_CI_REQUIRED")
    restore = stage in {"restore-lab", "restore-health", "restore-fail-health"}
    require(stage in {"init", "serve", "restart"} or pocket or (desktop and frozen)
            or (restore and frozen and os.environ.get("DC_RESTORE_LAB") == "true"
                and os.environ.get("DC_INSTALLER_REHEARSAL") == "true"), "INVALID_STAGE")
    if restore:
        require(os.environ.get("DC_RESTORE_SCENARIO") in {"success", "rollback"}, "INVALID_RESTORE_SCENARIO")
    initial = stage in {"init", "desktop-init"}
    require((initial and not db.exists()) or (not initial and db.is_file()), "INVALID_DB_STATE")
    source = Path(sys._MEIPASS) if frozen else Path(sys.argv[2]).resolve(strict=True)
    native = Path(sys.executable).parent / "native" if frozen else Path(sys.argv[3]).resolve(strict=True)
    require(source.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
            and native.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()), "INVALID_CODE_ROOT")
    require(not (source / "backend" / ".env").exists()
            and not (source / "backend" / ".env.local").exists(), "PRIVATE_ENV_REFUSED")
    require(not (source / "backend" / "ai_models").exists(), "MODEL_DIRECTORY_REFUSED")
    if desktop or os.environ.get("DC_INSTALLER_REHEARSAL") == "true":
        require(frozen, "INSTALLER_FROZEN_REQUIRED")
        dist = source / "frontend" / "dist"
        manifest = json.loads((source / "desktop-assets.json").read_text(encoding="utf-8"))
        require(manifest["sha"] == os.environ["DC_DESKTOP_HEAD"], "FRONTEND_HEAD_MISMATCH")
        expected = manifest["files"]
        actual = {p.relative_to(dist).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in dist.rglob("*") if p.is_file() and ordinary(p)}
        require(actual == expected and "index.html" in actual and "pwa-sw.js" in actual,
                "FRONTEND_ASSET_SET_MISMATCH")
        print("R02_DESKTOP_ASSET_INTEGRITY_PASS", flush=True)
    listed = verify(native)
    verify_single_ffi(frozen)
    win = Path(os.environ["SystemRoot"]).resolve(strict=True)
    dlls = native / "bin"
    os.environ["PATH"] = os.pathsep.join(map(str, (dlls, win / "System32", win)))
    os.environ["MAGIC"] = str(native / "share" / "misc" / "magic.mgc")
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(dlls)
    if not frozen:
        sys.path.insert(0, str(source))
    sys.addaudithook(network_guard)
    check_network_guard()
    with os.add_dll_directory(str(dlls)):
        from backend.core.runtime_safety import (
            REHEARSAL_MIGRATION_ONLY, assert_runtime_startup_allowed, database_target_fingerprint,
        )
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"] = database_target_fingerprint(os.environ["DATABASE_URL"])
        require(assert_runtime_startup_allowed(SimpleNamespace(
            ENVIRONMENT=os.environ["ENVIRONMENT"], DATABASE_URL=os.environ["DATABASE_URL"]
        )) == REHEARSAL_MIGRATION_ONLY, "BOOT_POLICY_FAILED")
        # Check the actual frozen process, not the parent harness configuration.
        # This executes before any fixture is seeded or pairing token is issued.
        native_qa = (frozen and os.environ.get("DC_POCKET_TRANSPORT_CI") == "true"
                     and os.environ.get("DIGITALCROWN_ENABLE_HTTPS") == "true")
        if native_qa:
            from backend.core.cabinet_topology import resolve_cabinet_network
            native_network = resolve_cabinet_network()
            native_expected = native_network.base_url
            require(re.fullmatch(r"dc-pocket-qa-[0-9]+-[0-9]+\.[a-z0-9-]+\.ts\.net",
                                 native_network.host) is not None, "POCKET_NATIVE_CHILD_HOST_REFUSED")
            print("R02_BACKEND_POCKET_NATIVE_CHILD_ENV_RP " +
                  ("MATCH" if os.environ.get("DIGITALCROWN_WEBAUTHN_RP_ID") == native_network.host else "MISMATCH"),
                  flush=True)
            print("R02_BACKEND_POCKET_NATIVE_CHILD_ENV_ORIGIN " +
                  ("MATCH" if os.environ.get("DIGITALCROWN_WEBAUTHN_ORIGIN") == native_expected else "MISMATCH"),
                  flush=True)
        from backend.main import app
        if native_qa:
            from backend.services import mobile_biometric
            from backend.routers import mobile, mobile_legacy, mobile_passkey
            handlers = [r.endpoint for r in app.routes
                        if getattr(r, "path", None) == "/api/mobile/bridge-pairing"
                        and "POST" in (getattr(r, "methods", None) or set())]
            checks = (
                ("ENV_RP", os.environ.get("DIGITALCROWN_WEBAUTHN_RP_ID") == native_network.host),
                ("ENV_ORIGIN", os.environ.get("DIGITALCROWN_WEBAUTHN_ORIGIN") == native_expected),
                ("SERVICE_RP", mobile_biometric.WEBAUTHN_RP_ID == native_network.host),
                ("SERVICE_ORIGIN", mobile_biometric.WEBAUTHN_ORIGIN == native_expected),
                ("ROUTER_ORIGIN", mobile_passkey.WEBAUTHN_ORIGIN == native_expected),
                ("LEGACY_URL", mobile_legacy.get_lan_base_url() == native_expected),
                ("EXPORTED_URL", mobile.get_lan_base_url() == native_expected),
                ("HANDLER", handlers == [mobile.create_mobile_bridge_pairing]),
            )
            for label, ok in checks:
                print("R02_BACKEND_POCKET_NATIVE_CHILD_" + label + " " +
                      ("MATCH" if ok else "MISMATCH"), flush=True)
            require(all(ok for _, ok in checks), "POCKET_NATIVE_CHILD_AUTHORITY_MISMATCH")
        if os.environ.get("DC_POCKET_LEGACY_MDNS_CHECK") == "true":
            require(frozen and initial and desktop and not native_qa
                    and os.environ.get("DC_INSTALLER_REHEARSAL") == "true"
                    and os.environ.get("DIGITALCROWN_ENABLE_HTTPS") == "true"
                    and "DIGITALCROWN_WEBAUTHN_ORIGIN" not in os.environ
                    and "DIGITALCROWN_WEBAUTHN_RP_ID" not in os.environ,
                    "LEGACY_MDNS_ISOLATION_REFUSED")
            from backend.routers import mobile_legacy, mobile_passkey
            from backend.services import mobile_biometric, mobile_mdns
            expected = "https://digitalcrown.local:8005"
            require(mobile_biometric.WEBAUTHN_RP_ID == "digitalcrown.local"
                    and mobile_biometric.WEBAUTHN_ORIGIN == expected
                    and mobile_passkey.WEBAUTHN_ORIGIN == expected
                    and mobile_mdns.STABLE_HTTPS_ORIGIN == expected,
                    "LEGACY_MDNS_DEFAULT_AUTHORITY_REFUSED")
            require(mobile_legacy.get_lan_base_url() == expected
                    and mobile_legacy.get_lan_frontend_url() == expected,
                    "LEGACY_MDNS_BEFORE_STARTUP_REFUSED")
            # Exercise the exact registered callback. The unchanged egress audit
            # guard refuses external IP discovery; no multicast is published.
            require(mobile_mdns.start_mdns_if_secure in mobile_passkey.router.on_startup
                    and mobile_mdns._detect_lan_ip() is None,
                    "LEGACY_MDNS_STARTUP_CONTRACT_REFUSED")
            mobile_mdns.start_mdns_if_secure()
            require(mobile_legacy.get_lan_base_url() == expected
                    and mobile_legacy.get_lan_frontend_url() == expected
                    and mobile_mdns._zeroconf is None and not mobile_mdns._starting,
                    "LEGACY_MDNS_AFTER_STARTUP_REFUSED")
            print("R02_BACKEND_POCKET_LEGACY_MDNS_AUTHORITY_PASS", flush=True)
        from backend import database, models
        from backend.core.schema_runtime import assert_database_at_current_head
        from sqlalchemy import text
        require(database.engine.dialect.driver == "pysqlcipher", "SQLCIPHER_FALLBACK_REFUSED")
        print("R02_BACKEND_REAL_FASTAPI_IMPORT_PASS", flush=True)
        if os.environ.get("DC_INSTALLER_REHEARSAL") == "true":
            from backend.core.media_paths import get_imaging_root
            imaging = get_imaging_root().resolve(strict=True)
            require(imaging == Path(os.environ["MEDIA_ROOT"]) / "uploads" and ordinary(imaging),
                    "INSTALLED_MEDIA_ROOT_NOT_ISOLATED")
            sentinel = imaging / "ci-install-rehearsal-sentinel.bin"
            if initial:
                with sentinel.open("xb") as handle:
                    handle.write(b"synthetic media persistence")
            require(sentinel.is_file() and ordinary(sentinel)
                    and sentinel.read_bytes() == b"synthetic media persistence",
                    "INSTALLED_MEDIA_PERSISTENCE_FAILED")
            print("R02_INSTALLER_MEDIA_PERSISTENCE_PASS", flush=True)
        if restore:
            from backend.core.schema_runtime import assert_database_at_current_head
            assert_database_at_current_head(database.engine)
            if stage == "restore-fail-health":
                database.engine.dispose()
                print("J5_03E_INJECTED_STARTUP_FAILURE", flush=True)
                return
            if stage == "restore-health":
                asyncio.run(exercise_http(app, desktop=True, stop_file=root / "stop-restore-health"))
                database.engine.dispose()
                print("J5_03E_REAL_RESTART_HEALTH_PASS", flush=True)
                return
            from ci_j5_03e_installed_restore import exercise_restore
            exercise_restore(root, db)
            return
        if initial:
            from backend.scripts.ci_fresh_backend_rehearsal import main as baseline
            baseline()
            if desktop:
                from backend.scripts.ci_desktop_integration import main as fixture
                old = sys.argv[:]
                try:
                    sys.argv = [old[0], "seed"]
                    fixture()
                finally:
                    sys.argv = old
            else:
                with database.engine.begin() as conn:
                    conn.execute(models.Base.metadata.tables["users"].insert().values(
                        id=1, email="ci-frozen-fixture@example.invalid",
                        hashed_password="INVALID-NOT-A-PASSWORD-HASH",
                        is_active=False, is_licensed=False, is_archived=True, is_suspended=True,
                    ))
        else:
            assert_database_at_current_head(database.engine)
            asyncio.run(exercise_http(app, desktop=desktop, stop_file=root / ("stop-" + stage), pocket=pocket, external=external))
            if desktop:
                from backend.scripts.ci_desktop_integration import main as fixture
                old = sys.argv[:]
                try:
                    sys.argv = [old[0], "verify"]
                    fixture()
                finally:
                    sys.argv = old
        with database.engine.connect() as conn:
            require(bool(conn.execute(text("PRAGMA cipher_version")).scalar()), "CIPHER_MISSING")
            require(conn.execute(text("PRAGMA foreign_keys")).scalar() == 1, "FK_DISABLED")
            require(conn.execute(text("PRAGMA integrity_check")).scalar() == "ok", "DB_INTEGRITY_FAILED")
            require(not conn.execute(text("PRAGMA foreign_key_check")).all(), "FK_INTEGRITY_FAILED")
            if desktop or pocket:
                require(conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 3
                        and conn.execute(text("SELECT COUNT(*) FROM patients")).scalar() == (0 if initial or pocket else 1),
                        "DESKTOP_SYNTHETIC_PERSISTENCE_FAILED")
            else:
                require(conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1
                        and conn.execute(text("SELECT COUNT(*) FROM users WHERE email='ci-frozen-fixture@example.invalid'")).scalar() == 1
                        and conn.execute(text("SELECT COUNT(*) FROM patients")).scalar() == 0,
                        "SYNTHETIC_PERSISTENCE_FAILED")
        database.engine.dispose()
        try:
            with sqlite3.connect(db) as plain:
                plain.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError:
            pass
        else:
            raise RuntimeError("PLAINTEXT_ACCEPTED")
        verify_single_ffi(frozen)
        loaded = module_paths()
        msys = Path(r"C:\msys64").resolve()
        require(not any(p.is_relative_to(msys) or "\\git\\" in str(p).lower() for p in loaded),
                "EXTERNAL_NATIVE_DLL")
        require(not any("bin/" + p.name.lower() in listed and p.parent != dlls for p in loaded),
                "NATIVE_DLL_COLLISION")
        print("R02_BACKEND_SQLCIPHER_PERSISTENCE_PASS", flush=True)
    if not frozen:
        print("R02_BACKEND_OBSERVED_IMPORTS=" + json.dumps(observed_imports(source)), flush=True)
    print("R02_BACKEND_" + ("FROZEN" if frozen else "SOURCE") + "_" + stage.upper() + "_PASS", flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as exc:
        name = getattr(exc, "name", "")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name):
            name = "unidentified"
        marker = str(exc)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]+(?: [A-Za-z0-9_.+-]+)?", marker):
            marker = "unidentified"
        if getattr(sys, "frozen", False) and os.environ.get("DC_RESTORE_LAB") == "true":
            import traceback
            # Log only allowlisted source basenames/line numbers, never paths,
            # raw exception strings, SQL, environment or fixture values.
            allowed = {"ci_r02_backend_rehearsal_probe.py", "ci_j5_03e_installed_restore.py",
                       "guided_restore.py", "guided_restore_worker.py", "cabinet_bundle.py",
                       "backup_service.py", "guided_restore_archive.py", "portability_license_rebind.py",
                       "platform.py", "subprocess.py", "database.py", "schema_runtime.py"}
            for frame in traceback.extract_tb(exc.__traceback__):
                file = Path(frame.filename).name
                if file in allowed:
                    print(f"J5_03E_SAFE_FRAME file={file} line={frame.lineno}", flush=True)
        print(f"R02_BACKEND_PROBE_FAIL type={type(exc).__name__} module={name} marker={marker}", flush=True)
        raise SystemExit(1) from None
