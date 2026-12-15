"""CI-only external HTTPS transport and email-gated human synthetic rehearsal."""
import hashlib
import contextlib
import http.server
from types import SimpleNamespace
import datetime
import base64
import io
import urllib.parse
import http.client
import json
import os
import queue
import re
import ssl
import subprocess
import threading
import time
import urllib.request
from ci_r02_pocket_gateway import running, exercise_gateway, MAX_RESPONSE

SHA = "d0e5ea55d46d0d28e5b55029f5a960b08751594634eb75e43652aeeb0082bcba"
HOST_PATTERN = re.compile(r"https://([a-z0-9-]{1,63}\.trycloudflare\.com)(?![a-z0-9.-])")
BRANCH = "qualification/cpv2-02e-iphone-windows-20261214"
AUTH_BRANCH = "qualification/cpv2-02e-auth-only-20261215"
AUTH_WINDOW = 300


def callback_diagnostic(line):
    # Upstream cloudflared 2026.12.0 proxy/proxy.go logs authorization
    # errors at WARN. Never emit the raw message or any variable fields.
    low = line.lower()
    if "http request authorization failed before origin selection" not in low:
        return None
    if "authentication state expired" in low:
        return "STATE_EXPIRED"
    if "browser state does not match callback state" in low:
        return "STATE_MISMATCH"
    if "verify authentication-state cookie" in low:
        if "request contains 0 authentication-state cookies" in low:
            return "STATE_COOKIE_MISSING"
        return "STATE_COOKIE_INVALID"
    if "validate callback request" in low or "parse callback form" in low or "callback state is not canonical" in low:
        return "CALLBACK_REQUEST_INVALID"
    return "AUTHORIZATION_OTHER"


def callback_diagnostic_selftest(require):
    prefix = "HTTP request authorization failed before origin selection "
    cases = (
        ("verify authentication-state cookie: request contains 0 authentication-state cookies, expected one", "STATE_COOKIE_MISSING"),
        ("verify authentication-state cookie: malformed authentication-state cookie", "STATE_COOKIE_INVALID"),
        ("authentication state expired", "STATE_EXPIRED"),
        ("browser state does not match callback state", "STATE_MISMATCH"),
        ("parse callback form: synthetic-private-value", "CALLBACK_REQUEST_INVALID"),
        ("synthetic-private-value", "AUTHORIZATION_OTHER"),
    )
    for message, expected in cases:
        require(callback_diagnostic(prefix + message) == expected, "POCKET_AUTH_DIAGNOSTIC_SELFTEST_FAILED")
    require(callback_diagnostic("unrelated synthetic-private-value") is None, "POCKET_AUTH_DIAGNOSTIC_SELFTEST_FAILED")
    print("POCKET_AUTH_DIAGNOSTIC_SELFTEST_PASS", flush=True)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


@contextlib.contextmanager
def running_auth_only():
    """No PE, database, PIN, gateway session, upstream or application access."""
    state = SimpleNamespace(host="", origin="", deadline=0, credential_route_hits=0,
                            authenticated=threading.Event(), lock=threading.Lock())

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def respond(self):
            with state.lock:
                state.credential_route_hits += 1
            ok = (self.command == "GET" and self.path == "/_pocket/entry"
                  and self.headers.get_all("Host") == [state.host]
                  and not self.headers.get_all("Transfer-Encoding")
                  and not self.headers.get_all("Upgrade")
                  and self.headers.get_all("Content-Length", []) in ([], ["0"])
                  and time.monotonic() < state.deadline)
            body = (b"<!doctype html><html lang='fr'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Digital Crown - test auth</title><h1>Authentification reussie</h1><p>Test isole, aucune donnee clinique ni appairage.</p></html>"
                    if ok else b"Denied")
            self.send_response(200 if ok else 403)
            self.send_header("Content-Type", "text/html; charset=utf-8" if ok else "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            if ok:
                state.authenticated.set()

        do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = do_DELETE = do_PATCH = do_CONNECT = do_TRACE = respond

    class Server(http.server.ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass

    server = Server(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, server.server_port
    finally:
        state.deadline = 0
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("POCKET_AUTH_ONLY_SERVER_CLEANUP_FAILED")


def external_transport(upstream, claim, require, binary, root, email=None, issue=None, smoke=False, publisher=None, auth_only=False):
    # Only the restricted gateway is exposed, never the installed backend.
    # The public host remains unknown/denied until cloudflared supplies it.
    require(not auth_only or (email and not smoke and upstream == 1 and issue is None and publisher is not None),
            "POCKET_AUTH_ONLY_CONTRACT")
    with (running_auth_only() if auth_only else running(upstream)) as (state, port):
        cf_env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATH") if k in os.environ}
        for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            cf_env[k] = str(root)
        args = [str(binary), "tunnel", "--no-autoupdate", "--protocol", "auto",
                "--loglevel", "info", "--url", "http://127.0.0.1:" + str(port)]
        if email:
            require(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) is not None and (auth_only or issue is not None),
                    "POCKET_QA_EMAIL_INVALID")
            args.extend(["--allowed-mail", email])
        proc = subprocess.Popen(args,
                                env=cf_env, cwd=root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        hosts = queue.Queue(maxsize=1)
        diagnostics = set()
        auth_diagnostics = set()
        auth_failure = threading.Event()

        def read():
            banner = False
            for line in proc.stdout:
                if "quick Tunnel has been created! Visit it at" in line:
                    banner = True
                match = HOST_PATTERN.search(line)
                if banner and match and match.group(1) != "login.trycloudflare.com" and hosts.empty():
                    banner = False
                    try:
                        hosts.put_nowait(match.group(1))
                    except queue.Full:
                        pass
                low = line.lower()
                auth_reason = callback_diagnostic(line)
                if auth_reason is not None and auth_reason not in auth_diagnostics:
                    auth_diagnostics.add(auth_reason)
                    print("POCKET_AUTH_DIAGNOSTIC " + auth_reason, flush=True)
                    auth_failure.set()
                for label, words in {"DNS": ("no such host", "lookup", "dns"),
                                     "TIMEOUT": ("timeout", "deadline exceeded"),
                                     "CONNECT": ("connection refused", "connectex", "failed to connect"),
                                     "API": ("failed to request", "quick tunnel", "trycloudflare"),
                                     "CONFIG": ("config.yml", "config.yaml", "unknown flag"),
                                     "TLS": ("certificate", "tls handshake"),
                                     "RATE": ("429", "rate limit")}.items():
                    if any(word in low for word in words):
                        diagnostics.add(label)
                # Never forward cloudflared output, endpoint or credentials.
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        published = False
        try:
            deadline = time.monotonic() + 120
            while True:
                try:
                    host = hosts.get(timeout=2)
                    break
                except queue.Empty:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        print("POCKET_TUNNEL_DIAGNOSTIC " + (" ".join(sorted(diagnostics)) or "NO_CLASSIFIED_LOG"), flush=True)
                        raise RuntimeError("POCKET_TUNNEL_HOST_TIMEOUT") from None
            require(proc.poll() is None, "POCKET_TUNNEL_EARLY_EXIT")
            state.host = host
            state.origin = "https://" + host
            tls = ssl.create_default_context()
            tls.minimum_version = ssl.TLSVersion.TLSv1_2

            def request(method, path, data=None, cookie=None, origin=state.origin, host=state.host, bearer=None, headers_out=False):
                headers = {"Host": host}
                if origin is not None:
                    headers["Origin"] = origin
                if cookie is not None:
                    headers["Cookie"] = cookie
                if bearer:
                    headers["Authorization"] = "Bearer " + bearer
                body = None
                if data is not None:
                    body = json.dumps(data).encode()
                    headers["Content-Type"] = "application/json"
                conn = http.client.HTTPSConnection(state.host, context=tls, timeout=10)
                try:
                    conn.request(method, path, body=body, headers=headers)
                    res = conn.getresponse()
                    raw = res.read(MAX_RESPONSE + 1)
                    if headers_out:
                        return res.status, res.getheader("Location", ""), raw, res.getheader("Set-Cookie", "")
                    return res.status, res.getheader("Set-Cookie", ""), raw
                finally:
                    conn.close()

            def auth_challenge(method, path, data=None):
                status, location, raw, cookie = request(method, path, data=data,
                                                origin=state.origin if method == "POST" else None,
                                                headers_out=True)
                # Exact cloudflared 2026.12.0 quicktunnelauth/handler.go
                # and state.go contracts. No redirects followed or OTP sent.
                if method == "POST":
                    ok = status == 401 and raw.strip() == b"Unauthorized" and not location
                else:
                    u = urllib.parse.urlsplit(location)
                    q = urllib.parse.parse_qs(u.query)
                    state_param = q.get("state", [])
                    ok = (status == 302 and u.scheme == "https"
                          and u.netloc == "login.trycloudflare.com" and u.path == "/authorize"
                          and not u.fragment and set(q) == {"hostname", "state"}
                          and q.get("hostname") == [state.host]
                          and len(state_param) == 1
                          and re.fullmatch(r"[A-Za-z0-9_-]{43}", state_param[0]) is not None
                          and cookie.startswith("__Secure-cloudflared-qt-auth-state-" + state_param[0] + "=")
                          and all(x in cookie.lower() for x in
                              ("secure", "httponly", "samesite=none", "path=/.cloudflared/qt-auth/callback")))
                # No URL, response content, cookie or auth-state disclosure.
                print("POCKET_EDGE_CHECK method=" + method + " status=" + str(status)
                      + " contract=" + ("PASS" if ok else "NOT_READY"), flush=True)
                return ok

            for _ in range(20):
                try:
                    if email:
                        if auth_challenge("GET", "/_pocket/entry"):
                            break
                    else:
                        status, _, _ = request("GET", "/_pocket/entry", origin=None)
                        if status == 200:
                            break
                except (OSError, http.client.HTTPException) as exc:
                    print("POCKET_EDGE_RETRY type=" + type(exc).__name__, flush=True)
                time.sleep(2)
            else:
                raise RuntimeError("POCKET_PUBLIC_HTTPS_NOT_READY")
            if email:
                # Verify the actual externally reachable edge protects every
                # credential-producing path BEFORE any native PIN is issued.
                require(auth_challenge("GET", "/_pocket/qr")
                        and auth_challenge("POST", "/_pocket/issue", {})
                        and auth_challenge("POST", "/_pocket/admit", {}),
                        "POCKET_EMAIL_EDGE_GATE_NOT_PROVEN")
                require(state.credential_route_hits == 0, "POCKET_EDGE_ORIGIN_BYPASS")
                if smoke:
                    print("POCKET_EDGE_ISOLATED_PREFLIGHT_PASS", flush=True)
                    return
                if auth_only:
                    require(not auth_failure.is_set(), "POCKET_AUTH_ONLY_PREFLIGHT_DIAGNOSTIC")
                    state.deadline = time.monotonic() + AUTH_WINDOW
                    published = True
                    publisher.publish(state.origin, AUTH_WINDOW)
                    print("POCKET_AUTH_ONLY_OPEN", flush=True)
                    failure_at = None
                    while time.monotonic() < state.deadline and proc.poll() is None:
                        if state.authenticated.wait(timeout=0.25):
                            print("POCKET_AUTH_ONLY_POSITIVE_PASS", flush=True)
                            # Let the browser finish receiving the static success page.
                            time.sleep(3)
                            return
                        if auth_failure.is_set() and failure_at is None:
                            failure_at = time.monotonic()
                        if failure_at is not None and time.monotonic() - failure_at >= 12:
                            raise RuntimeError("POCKET_AUTH_ONLY_CALLBACK_REJECTED")
                    require(proc.poll() is None, "POCKET_TUNNEL_EARLY_EXIT")
                    raise RuntimeError("POCKET_AUTH_ONLY_NO_POSITIVE_PROOF")
                state.issuer = lambda: native_qr(issue(), state.origin, require)
                state.deadline = time.monotonic() + 1800
                require(publisher is not None, "POCKET_LIVE_PUBLISHER_REQUIRED")
                state.human = True
                print("POCKET_EMAIL_EDGE_UNAUTHENTICATED_DENIAL_PASS", flush=True)
                published = True # Also revoke both contexts if only one initial POST succeeded.
                publisher.publish(state.origin, 1800)
                print("POCKET_IPHONE_PWA_URL=" + state.origin + "/_pocket/entry", flush=True)
                print("POCKET_IPHONE_QR_PIN_URL=" + state.origin + "/_pocket/qr", flush=True)
                while time.monotonic() < state.deadline and proc.poll() is None:
                    time.sleep(1)
                require(proc.poll() is None, "POCKET_TUNNEL_EARLY_EXIT")
                print("POCKET_HUMAN_WINDOW_FINISHED", flush=True)
            else:
                require(claim is not None, "POCKET_MACHINE_CLAIM_REQUIRED")
                exercise_gateway(state, request, claim, require, check_host=False)
                print("R02_BACKEND_POCKET_PUBLIC_HTTPS_AUTOMATED_PASS", flush=True)
        finally:
            state.deadline = 0
            stop(proc)
            reader.join(timeout=10)
            require(proc.poll() is not None and not reader.is_alive(), "POCKET_TUNNEL_CLEANUP_FAILED")
            if published:
                publisher.close()
    print("R02_BACKEND_POCKET_TUNNEL_PROCESS_CLEANUP_PASS", flush=True)


def native_qr(issued, origin, require):
    # The native desktop emits both credentials for the same DB pairing.
    # Re-encode its decoded token with the authorized external origin only.
    import cv2
    import numpy
    import qrcode
    raw = base64.b64decode(issued["qr_code"].split(",", 1)[1], validate=True)
    img = cv2.imdecode(numpy.frombuffer(raw, dtype=numpy.uint8), cv2.IMREAD_GRAYSCALE)
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    url = urllib.parse.urlsplit(decoded)
    q = urllib.parse.parse_qs(url.query, strict_parsing=True)
    require(url.scheme == "http" and url.netloc == "127.0.0.1:8008"
            and url.path == "/mobile/onboarding" and set(q) == {"token"}
            and len(q["token"]) == 1, "POCKET_NATIVE_QR_DECODE")
    token = q["token"][0]
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,16}\.[A-Za-z0-9_-]{32}", token) is not None,
            "POCKET_NATIVE_QR_TOKEN_CONTRACT")
    external = origin + "/mobile/onboarding?token=" + token
    buf = io.BytesIO()
    qrcode.make(external).save(buf, format="PNG")
    return issued["token_code"], "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), token


class LiveLinks:
    """Publish only non-credential, email-gated URLs via exact-commit statuses.
    No arbitrary URL input, no redirects, no response bodies or token in logs.
    The two statuses describe the QA link relay, not iPhone qualification.
    """
    PATHS = {"pwa": "/_pocket/entry", "qr-pin": "/_pocket/qr"}

    def __init__(self, token, require, auth_only=False):
        self.PATHS = {"auth-test": "/_pocket/entry"} if auth_only else type(self).PATHS
        expected_branch = AUTH_BRANCH if auth_only else BRANCH
        self.require = require
        self.token = token
        self.sha = os.environ.get("GITHUB_SHA", "")
        self.run = os.environ.get("GITHUB_RUN_ID", "")
        self.attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
        require(bool(token) and re.fullmatch(r"[0-9a-f]{40}", self.sha)
                and re.fullmatch(r"[0-9]+", self.run)
                and re.fullmatch(r"[0-9]+", self.attempt)
                and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
                and os.environ.get("GITHUB_REF_NAME") == expected_branch,
                "POCKET_LIVE_STATUS_CONTEXT_REFUSED")
        self.run_url = "https://github.com/lafabriquedapollon-cpu/DC_MVP-/actions/runs/" + self.run

    def post(self, kind, state, target, description):
        self.require(kind in self.PATHS and state in {"pending", "success"} and len(description) <= 140,
                     "POCKET_LIVE_STATUS_PAYLOAD_REFUSED")
        if state == "pending":
            parsed = urllib.parse.urlsplit(target)
            self.require(parsed.scheme == "https" and parsed.netloc != "login.trycloudflare.com"
                         and re.fullmatch(r"[a-z0-9-]{1,63}\.trycloudflare\.com", parsed.netloc)
                         and parsed.path == self.PATHS[kind] and not parsed.query and not parsed.fragment,
                         "POCKET_LIVE_STATUS_URL_REFUSED")
        else:
            self.require(target == self.run_url, "POCKET_LIVE_STATUS_CLOSE_URL_REFUSED")
        body = json.dumps({"state": state, "target_url": target,
                           "context": "pocket-lab/link-" + kind, "description": description}).encode("ascii")
        conn = http.client.HTTPSConnection("api.github.com", context=ssl.create_default_context(), timeout=10)
        try:
            conn.request("POST", "/repos/lafabriquedapollon-cpu/DC_MVP-/statuses/" + self.sha,
                         body=body, headers={"Authorization": "Bearer " + self.token,
                                             "Content-Type": "application/json",
                                             "Accept": "application/vnd.github+json",
                                             "X-GitHub-Api-Version": "2022-11-28",
                                             "User-Agent": "DigitalCrown-Pocket-QA"})
            res = conn.getresponse()
            status = res.status
            res.read(65536)
        except (OSError, http.client.HTTPException):
            raise RuntimeError("POCKET_LIVE_STATUS_TRANSPORT_FAILED") from None
        finally:
            conn.close()
        self.require(status == 201, "POCKET_LIVE_STATUS_HTTP_" + str(status))

    def publish(self, origin, duration):
        expiry = (datetime.datetime.now(datetime.timezone.utc)
                  + datetime.timedelta(seconds=duration - 5)).strftime("%H:%M UTC")
        for kind, path in self.PATHS.items():
            self.post(kind, "pending", origin + path,
                      "OPEN email-gated synthetic QA until " + expiry + " | attempt " + self.attempt)
        print("POCKET_LIVE_LINKS_STATUS_PUBLISHED_PASS", flush=True)

    def close(self):
        failed = False
        for kind in self.PATHS:
            try:
                self.post(kind, "success", self.run_url,
                          "CLOSED - expired QA link, not iPhone proof | attempt " + self.attempt)
            except Exception:
                failed = True
        self.require(not failed, "POCKET_LIVE_STATUS_CLOSE_FAILED")
        print("POCKET_LIVE_LINKS_STATUS_CLOSED_PASS", flush=True)


def exercise_installed(exe, env, root, lab, require, status_token=''):
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF_NAME") == BRANCH
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "POCKET_TRANSPORT_CI_ONLY")
    binary = lab / "cloudflared.exe"
    require(binary.is_file() and not binary.is_symlink()
            and hashlib.sha256(binary.read_bytes()).hexdigest() == SHA, "POCKET_TUNNEL_BINARY_REFUSED")
    from ci_r02_backend_rehearsal_probe import pocket_pairing_check
    log = root / "transport-probe.log"
    # Backend remains subject to the unchanged loopback-only network audit hook.
    with log.open("xb") as output:
        process = subprocess.Popen([str(exe), "pocket-serve"], env=env, cwd=root,
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(90):
                require(process.poll() is None, "POCKET_INSTALLED_EARLY_EXIT")
                try:
                    with opener.open("http://127.0.0.1:8008/health", timeout=1) as res:
                        status = json.load(res)
                    if status.get("instance_id") == env["DIGITALCROWN_INSTANCE_ID"]:
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("POCKET_INSTALLED_START_TIMEOUT")
            try:
                email = os.environ.get("DC_POCKET_QA_EMAIL", "").strip()
                if email:
                    publisher = LiveLinks(status_token, require)
                    external_transport(8008, None, require, binary, root, email=email, publisher=publisher,
                        issue=lambda: pocket_pairing_check(8008, password=env["DC_SYNTH_PASSWORD"], issue_only=True))
                else:
                    print("POCKET_HUMAN_EMAIL_NOT_CONFIGURED", flush=True)
                    pocket_pairing_check(8008, consumer=lambda u,c,r: external_transport(u,c,r,binary,root),
                                         password=env["DC_SYNTH_PASSWORD"])
            except Exception as exc:
                # Exception text may contain endpoint/credentials. Only safe fixed markers.
                marker = str(exc)
                if re.fullmatch(r"(?:POCKET|GATEWAY)_[A-Z0-9_]+", marker):
                    raise RuntimeError(marker) from None
                raise RuntimeError("POCKET_TRANSPORT_FAILED_" + type(exc).__name__) from None
            (root / "stop-pocket-serve").touch(exist_ok=False)
            require(process.wait(timeout=30) == 0, "POCKET_INSTALLED_EXIT_FAILED")
        finally:
            stop(process)
    observed = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for marker in ("R02_BACKEND_PYTHON_EGRESS_DENIED_PASS", "R02_BACKEND_SQLCIPHER_PERSISTENCE_PASS",
                   "R02_BACKEND_FROZEN_POCKET-SERVE_PASS"):
        require(marker in observed, "POCKET_INSTALLED_PROOF_MISSING")
        print(marker, flush=True)
    log.unlink()
    print("R02_INSTALLER_POCKET_PUBLIC_TRANSPORT_CLEANUP_PASS", flush=True)

if __name__ == "__main__":
    import sys
    import tempfile
    from pathlib import Path

    def require(ok, marker):
        if not ok:
            raise RuntimeError(marker)

    auth_only = len(sys.argv) == 3 and sys.argv[2] == "--auth-only"
    expected_branch = AUTH_BRANCH if auth_only else BRANCH
    require((len(sys.argv) == 2 or auth_only) and os.name == "nt"
            and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF_NAME") == expected_branch
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "POCKET_EDGE_PREFLIGHT_CI_ONLY")
    callback_diagnostic_selftest(require)
    binary = Path(sys.argv[1]).resolve(strict=True)
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == SHA, "POCKET_TUNNEL_BINARY_REFUSED")
    email = os.environ.get("DC_POCKET_QA_EMAIL", "").strip()
    require(bool(email), "POCKET_HUMAN_EMAIL_NOT_CONFIGURED")
    if auth_only:
        token = os.environ.pop("DC_POCKET_STATUS_TOKEN", "")
        with tempfile.TemporaryDirectory(prefix="pocket-auth-only-", dir=os.environ["RUNNER_TEMP"]) as temp:
            try:
                external_transport(1, None, require, binary, Path(temp), email=email,
                                   publisher=LiveLinks(token, require, auth_only=True), auth_only=True)
            except Exception as exc:
                marker = str(exc)
                if re.fullmatch(r"POCKET_[A-Z0-9_]+", marker):
                    raise RuntimeError(marker) from None
                raise RuntimeError("POCKET_AUTH_ONLY_FAILED_" + type(exc).__name__) from None
        print("POCKET_AUTH_ONLY_CLEANUP_PASS", flush=True)
        sys.exit(0)
    # No real backend, no DB, no PIN, no human window, no origin proxying.
    # Any attempt to reach a credential route is recorded and fails preflight.
    with tempfile.TemporaryDirectory(prefix="pocket-edge-smoke-", dir=os.environ["RUNNER_TEMP"]) as temp:
        external_transport(1, None, require, binary, Path(temp), email=email,
                           issue=lambda: require(False, "POCKET_EDGE_SMOKE_ISSUANCE_FORBIDDEN"), smoke=True)
    print("POCKET_EDGE_ISOLATED_CLEANUP_PASS", flush=True)
