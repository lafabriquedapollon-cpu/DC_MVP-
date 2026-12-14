"""Loopback-only Pocket gateway candidate for the installed synthetic CI probe.
No tunnel or live session is opened by this module. Never import in product runtime.
"""
import contextlib
import hashlib
import hmac
import http.client
import http.server
import json
import re
import secrets
import threading
import time
import urllib.parse

MAX_BODY = 16384
MAX_RESPONSE = 16 * 1024 * 1024
COOKIE = "__Host-dc-pocket-lab"
ORIGIN = "https://pocket.invalid"
HOST = "pocket.invalid"
READ = {"/mobile/onboarding", "/mobile/dashboard", "/manifest.json",
        "/pwa-sw.js", "/push-sw.js", "/build-manifest.json"}
API_GET = {"/api/mobile/ping", "/api/mobile/appointments"}
API_POST = {"/api/mobile/claim-token", "/api/mobile/bridge-destination",
            "/api/mobile/resource-bridge-destination"}
ASSET = re.compile(r"/assets/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,180}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def allowed(method, target):
    # No encoded paths, traversal, absolute URLs, duplicate slash, fragments.
    path, sep, query = target.partition("?")
    if not path.startswith("/") or "//" in path or "%" in path or "\\" in path:
        return False
    if any(part in {".", ".."} for part in path.split("/")) or "#" in target:
        return False
    if method == "POST":
        return not sep and path in API_POST
    if method != "GET":
        return False
    if path == "/api/mobile/appointments":
        try:
            q = urllib.parse.parse_qs(query, strict_parsing=True, max_num_fields=2)
        except ValueError:
            return False
        return set(q) == {"start_date", "end_date"} and all(
            len(v) == 1 and DATE.fullmatch(v[0]) for v in q.values())
    if path == "/mobile/dashboard" and sep:
        return query in {"tab=agenda", "tab=today"}
    return not sep and (path in READ or path in API_GET or bool(ASSET.fullmatch(path)))


class Gateway:
    def __init__(self, upstream):
        if not isinstance(upstream, int) or not 1 <= upstream <= 65535:
            raise ValueError("GATEWAY_UPSTREAM_PORT")
        self.upstream = upstream
        self.capability = secrets.token_urlsafe(32)
        self.cap_hash = hashlib.sha256(self.capability.encode()).digest()
        self.session = secrets.token_urlsafe(32)
        self.session_hash = hashlib.sha256(self.session.encode()).digest()
        self.deadline = time.monotonic() + 300
        self.admitted = False
        self.claim_attempts = 0
        self.lock = threading.Lock()

    @staticmethod
    def matches(value, digest):
        return isinstance(value, str) and len(value) <= 128 and hmac.compare_digest(
            hashlib.sha256(value.encode()).digest(), digest)

    def handler(self):
        state = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass  # Never log target, cookies, tokens or backend bodies.

            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def reply(self, status, body=b"", content_type="text/plain", cookie=None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def dispatch(self):
                if (self.headers.get_all("Host") != [HOST]
                        or self.headers.get_all("Transfer-Encoding")
                        or self.headers.get_all("Upgrade")
                        or time.monotonic() >= state.deadline):
                    return self.reply(403)
                origin = self.headers.get_all("Origin", [])
                if origin not in ([], [ORIGIN]) or (self.command == "POST" and origin != [ORIGIN]):
                    return self.reply(403)
                lengths = self.headers.get_all("Content-Length", [])
                if self.command == "POST":
                    if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0])
                            or not 0 < int(lengths[0]) <= MAX_BODY
                            or self.headers.get_all("Content-Type") != ["application/json"]):
                        return self.reply(400)
                    body = self.rfile.read(int(lengths[0]))
                    if len(body) != int(lengths[0]):
                        return self.reply(400)
                    try:
                        parsed = json.loads(body)
                    except (ValueError, UnicodeError):
                        return self.reply(400)
                    if not isinstance(parsed, dict):
                        return self.reply(400)
                else:
                    if lengths not in ([], ["0"]):
                        return self.reply(400)
                    body = None
                if self.command == "POST" and self.path == "/_pocket/admit":
                    with state.lock:
                        if (state.admitted or set(parsed) != {"capability"}
                                or not state.matches(parsed["capability"], state.cap_hash)):
                            return self.reply(403)
                        state.admitted = True
                    return self.reply(204, cookie=COOKIE + "=" + state.session
                                      + "; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=300")
                cookies = self.headers.get_all("Cookie", [])
                prefix = COOKIE + "="
                parts = [x.strip() for x in cookies[0].split(";")] if len(cookies) == 1 else []
                matches = [x[len(prefix):] for x in parts if x.startswith(prefix)]
                if (not state.admitted or len(matches) != 1
                        or not state.matches(matches[0], state.session_hash)):
                    return self.reply(403)
                if not allowed(self.command, self.path):
                    return self.reply(404)
                if self.path == "/api/mobile/claim-token":
                    with state.lock:
                        state.claim_attempts += 1
                        if state.claim_attempts > 8:
                            return self.reply(429)
                    if (set(parsed) - {"token", "client_public_key_hex"}
                            or not isinstance(parsed.get("token"), str)
                            or not re.fullmatch(r"[0-9]{6}", parsed["token"])):
                        return self.reply(400)
                headers = {"Accept": "application/json, text/html, */*",
                           "Origin": "http://127.0.0.1:" + str(state.upstream)}
                if body is not None:
                    headers["Content-Type"] = "application/json"
                auth = self.headers.get_all("Authorization", [])
                # Protected Pocket calls must carry a bearer before proxying.
                # Backend Header(...) reports missing headers as 422, so enforce
                # a deliberate 401 here; the backend still validates identity.
                protected = self.path.partition("?")[0] in {
                    "/api/mobile/appointments", "/api/mobile/bridge-destination",
                    "/api/mobile/resource-bridge-destination"}
                if protected and not auth:
                    return self.reply(401)
                if auth:
                    if (len(auth) != 1 or not self.path.startswith("/api/mobile/")
                            or not re.fullmatch(r"Bearer [A-Za-z0-9_.-]{1,8192}", auth[0])):
                        return self.reply(400)
                    headers["Authorization"] = auth[0]
                conn = http.client.HTTPConnection("127.0.0.1", state.upstream, timeout=8)
                try:
                    conn.request(self.command, self.path, body=body, headers=headers)
                    res = conn.getresponse()
                    if 300 <= res.status < 400 or res.getheader("Content-Encoding", "identity") != "identity":
                        return self.reply(502)
                    data = res.read(MAX_RESPONSE + 1)
                    if len(data) > MAX_RESPONSE:
                        return self.reply(502)
                    ctype = res.getheader("Content-Type", "application/octet-stream")
                    if "\r" in ctype or "\n" in ctype:
                        return self.reply(502)
                    return self.reply(res.status, data, ctype)
                except (OSError, http.client.HTTPException):
                    return self.reply(502)
                finally:
                    conn.close()

            def do_GET(self):
                self.dispatch()

            def do_POST(self):
                self.dispatch()

            def reject(self):
                self.reply(405)

            do_HEAD = do_OPTIONS = do_PUT = do_PATCH = do_DELETE = do_CONNECT = do_TRACE = reject

        return Handler


@contextlib.contextmanager
def running(upstream):
    state = Gateway(upstream)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), state.handler()) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield state, server.server_address[1]
        finally:
            state.deadline = 0
            server.shutdown()
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("GATEWAY_CLEANUP_FAILED")


def preflight(upstream, claim, require):
    """Exercise the real installed backend via loopback HTTP; TLS NOT tested."""
    with running(upstream) as (state, port):
        def request(method, path, data=None, cookie=None, origin=ORIGIN, host=HOST, bearer=None):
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
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
            try:
                conn.request(method, path, body=body, headers=headers)
                res = conn.getresponse()
                return res.status, res.getheader("Set-Cookie", ""), res.read(MAX_RESPONSE)
            finally:
                conn.close()

        admission = {"capability": state.capability}
        require(request("GET", "/mobile/onboarding")[0] == 403, "GATEWAY_ANON_DENIAL")
        require(request("POST", "/_pocket/admit", admission, origin="https://other.invalid")[0] == 403,
                "GATEWAY_CROSS_ORIGIN_DENIAL")
        require(request("POST", "/_pocket/admit", {"capability": "wrong"})[0] == 403,
                "GATEWAY_CAPABILITY_DENIAL")
        require(request("POST", "/_pocket/admit", admission, host="other.invalid")[0] == 403,
                "GATEWAY_HOST_DENIAL")
        code, header, _ = request("POST", "/_pocket/admit", admission)
        require(code == 204 and header.startswith(COOKIE + "=") and all(
            x in header for x in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/")), "GATEWAY_ADMISSION")
        cookie = header.split(";", 1)[0]
        require(request("POST", "/_pocket/admit", admission)[0] == 403, "GATEWAY_ADMISSION_REPLAY")
        for target in ("/api/auth/login", "/api/mobile/bridge-pairing", "/api/patients/",
                       "/api/mobile/patients", "/api/mobile/stock/items", "/api/static/archives/1",
                       "/docs", "/mobile/superadmin", "/assets/../index.html", "/api%2fmobile/ping"):
            require(request("GET", target, cookie=cookie)[0] == 404, "GATEWAY_PATH_DENIAL")
        require(request("POST", "/api/auth/login", {}, cookie=cookie)[0] == 404, "GATEWAY_OWNER_DENIAL")
        require(request("PATCH", "/api/mobile/appointments/1/status", cookie=cookie)[0] == 405,
                "GATEWAY_MUTATION_DENIAL")
        require(request("GET", "/mobile/onboarding", cookie=cookie + "x")[0] == 403, "GATEWAY_COOKIE_DENIAL")
        agenda = "/api/mobile/appointments?start_date=2026-12-14&end_date=2026-12-14"
        status = request("GET", agenda, cookie=cookie)[0]
        require(status == 401, "GATEWAY_MISSING_BEARER_DENIAL_" + str(status))
        status = request("GET", agenda, cookie=cookie, bearer="invalid.synthetic.token")[0]
        require(status == 401, "GATEWAY_BACKEND_INVALID_BEARER_DENIAL_" + str(status))
        for destination in ("/api/mobile/bridge-destination", "/api/mobile/resource-bridge-destination"):
            require(request("POST", destination, {}, cookie=cookie)[0] == 401,
                    "GATEWAY_DESTINATION_MISSING_BEARER_DENIAL")
        code, _, html = request("GET", "/mobile/onboarding", cookie=cookie, origin=None)
        require(code == 200 and b'id="root"' in html, "GATEWAY_REAL_FRONTEND")
        require(request("POST", "/api/mobile/claim-token", {"token": claim["token"]}, cookie=cookie)[0] == 400,
                "GATEWAY_ECDH_REQUIRED")
        code, _, raw = request("POST", "/api/mobile/claim-token", claim, cookie=cookie)
        require(code == 200, "GATEWAY_NATIVE_CLAIM_FAILED")
        paired = json.loads(raw)
        require(all(isinstance(paired.get(k), str) and paired[k] for k in
                    ("access_token", "refresh_token", "device_id", "server_public_key_hex",
                     "encrypted_master_key_hex")), "GATEWAY_NATIVE_CLAIM_CONTRACT")
        status, _, agenda_body = request("GET", agenda, cookie=cookie, bearer=paired["access_token"])
        require(status == 200 and bool(agenda_body), "GATEWAY_NATIVE_AGENDA_AUTH_" + str(status))
        require(request("POST", "/api/mobile/claim-token", claim, cookie=cookie)[0] == 404,
                "GATEWAY_NATIVE_PIN_REPLAY")
        state.deadline = 0
        require(request("GET", "/mobile/onboarding", cookie=cookie)[0] == 403, "GATEWAY_EXPIRY_DENIAL")
    print("R02_BACKEND_POCKET_GATEWAY_LOOPBACK_PREFLIGHT_PASS", flush=True)
