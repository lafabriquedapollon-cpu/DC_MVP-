"""Loopback-only Pocket gateway candidate for the installed synthetic CI probe.
No tunnel or live session is opened by this module. Never import in product runtime.
"""
import contextlib
import html
import datetime
import ipaddress
import ssl
import tempfile
from pathlib import Path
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
ENTRY = b"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest.json"><title>Pocket - recette synthetique</title>
<script src="/_pocket/entry.js" defer></script></head><body>
<main><h1>Crown Pocket - recette synthetique</h1>
<p>Sur iPhone, ajoutez cette page a l'ecran d'accueil puis ouvrez-la depuis son icone avant de saisir le code d'acces.</p>
<form id="admission"><label for="capability">Code d'acces temporaire</label>
<input id="capability" type="password" autocomplete="off" required maxlength="128">
<button type="submit">Continuer</button></form><p id="status" role="status"></p>
</main></body></html>"""
ENTRY_JS = b"""document.getElementById('admission').addEventListener('submit',async (e)=>{
 e.preventDefault();const f=document.getElementById('capability'),s=document.getElementById('status');
 if (/iPhone|iPad|iPod/.test(navigator.userAgent) && !navigator.standalone &&
     !matchMedia('(display-mode: standalone)').matches) {
   s.textContent="Ouvrez Pocket depuis l'ecran d'accueil.";return;
 }
 const capability=f.value;f.value='';try {
 const r=await fetch('/_pocket/admit',{method:'POST',credentials:'same-origin',
 headers:{'Content-Type':'application/json'},body:JSON.stringify({capability})});
 if(r.status!==204){s.textContent='Acces refuse ou expire.';return;}
 location.replace('/mobile/onboarding');
 }catch{ s.textContent='Connexion indisponible.'; }
});"""
ENTRY_MANIFEST = json.dumps({"name":"Crown Pocket - recette synthetique",
 "short_name":"Pocket LAB","start_url":"/_pocket/entry","scope":"/",
 "display":"standalone","lang":"fr"}).encode("utf-8")
QR_ENTRY = b"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Appairage Crown Pocket LAB</title><script src="/_pocket/qr.js" defer></script></head><body><h1>Appairage Crown Pocket - recette synthetique</h1><p>Ouvrez Pocket depuis son icone iPhone avant de generer le PIN. Celui-ci expire apres 5 minutes.</p><button id="issue">Generer le QR et le PIN natifs</button><p id="status" role="status"></p><h2 id="pin"></h2><img id="qr" alt="QR appairage Pocket" hidden><p><a href="/_pocket/entry">Ouvrir la PWA</a></p></body></html>"""
QR_JS = b"""document.getElementById('issue').addEventListener('click',async()=>{const b=document.getElementById('issue'),s=document.getElementById('status');b.disabled=true;try{const r=await fetch('/_pocket/issue',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}' });if(!r.ok){s.textContent='Session indisponible ou expiree.';return;}const j=await r.json();document.getElementById('pin').textContent=j.pin;const q=document.getElementById('qr');q.src=j.qr;q.hidden=false;s.textContent='PIN natif valable 300 secondes. Saisissez-le dans Pocket.';}catch{s.textContent='Connexion indisponible.';}});"""
ENTRY_CSP = "default-src 'none'; script-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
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
        self.host = HOST
        self.origin = ORIGIN
        self.capability = secrets.token_urlsafe(32)
        self.cap_hash = hashlib.sha256(self.capability.encode()).digest()
        self.session = secrets.token_urlsafe(32)
        self.session_hash = hashlib.sha256(self.session.encode()).digest()
        self.deadline = time.monotonic() + 300
        self.admitted = False
        self.claim_attempts = 0
        self.credential_route_hits = 0
        self.human = False
        self.private_human = False
        self.human_claimed = False
        self.human_agenda = False
        self.admission_attempts = 0
        self.issuer = None
        self.issued = None
        self.native_token = None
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

            def reply(self, status, body=b"", content_type="text/plain", cookie=None, csp=None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                if csp:
                    self.send_header("Content-Security-Policy", csp)
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def authenticated(self):
                cookies = self.headers.get_all("Cookie", [])
                prefix = COOKIE + "="
                parts = [x.strip() for x in cookies[0].split(";")] if len(cookies) == 1 else []
                matches = [x[len(prefix):] for x in parts if x.startswith(prefix)]
                return (state.admitted and len(matches) == 1
                        and state.matches(matches[0], state.session_hash))

            def dispatch(self):
                if self.path.partition("?")[0] in {"/_pocket/entry", "/_pocket/qr", "/_pocket/issue", "/_pocket/admit"}:
                    with state.lock:
                        state.credential_route_hits += 1
                if (self.headers.get_all("Host") != [state.host]
                        or self.headers.get_all("Transfer-Encoding")
                        or self.headers.get_all("Upgrade")
                        or time.monotonic() >= state.deadline):
                    return self.reply(403)
                origin = self.headers.get_all("Origin", [])
                if origin not in ([], [state.origin]) or (self.command == "POST" and origin != [state.origin]):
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
                if self.command == "GET" and self.path == "/_pocket/entry":
                    page = ENTRY
                    if state.human:
                        # Cloudflare email edge, or the exact Tailscale peer checked before TLS.
                        page = page.replace(b'id="capability"', b'id="capability" value="' +
                                            html.escape(state.capability).encode("ascii") + b'"')
                    return self.reply(200, page, "text/html; charset=utf-8", csp=ENTRY_CSP)
                if state.human and self.command == "GET" and self.path == "/_pocket/qr":
                    if state.private_human and not self.authenticated():
                        return self.reply(403)
                    page = QR_ENTRY
                    if state.private_human:
                        page = page.replace(b'href="/_pocket/entry"', b'href="/mobile/onboarding"')
                    return self.reply(200, page, "text/html; charset=utf-8",
                                      csp=ENTRY_CSP + "; img-src data:")
                if state.human and self.command == "GET" and self.path == "/_pocket/qr.js":
                    return self.reply(200, QR_JS, "application/javascript")
                if state.human and self.command == "POST" and self.path == "/_pocket/issue":
                    if state.private_human and not self.authenticated():
                        return self.reply(403)
                    if parsed != {}:
                        return self.reply(400)
                    with state.lock:
                        if state.issued is not None or not state.admitted or state.issuer is None:
                            return self.reply(409)
                        try:
                            pin, qr, token = state.issuer()
                            state.issued = time.monotonic()
                            state.native_token = token
                        except Exception:
                            # Never log exception bodies or a credential.
                            return self.reply(503)
                    return self.reply(200, json.dumps({"pin": pin, "qr": qr}).encode("ascii"),
                                      "application/json")
                if self.command == "GET" and self.path == "/_pocket/entry.js":
                    script = ENTRY_JS
                    if state.private_human:
                        script = script.replace(b"location.replace('/mobile/onboarding')", b"location.replace('/_pocket/qr')")
                    return self.reply(200, script, "application/javascript")
                if self.command == "GET" and self.path == "/manifest.json":
                    return self.reply(200, ENTRY_MANIFEST, "application/manifest+json")
                if self.command == "POST" and self.path == "/_pocket/admit":
                    with state.lock:
                        if state.private_human:
                            state.admission_attempts += 1
                            if state.admission_attempts > 5:
                                return self.reply(429)
                        if (state.admitted or set(parsed) != {"capability"}
                                or not state.matches(parsed["capability"], state.cap_hash)):
                            return self.reply(403)
                        state.admitted = True
                    return self.reply(204, cookie=COOKIE + "=" + state.session
                                      + "; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=" + ("1800" if state.human else "300"))
                if not self.authenticated():
                    return self.reply(403)
                native_qr = (self.command == "GET" and
                             state.native_token is not None and
                             self.path == "/mobile/onboarding?token=" + state.native_token)
                if not allowed(self.command, self.path) and not native_qr:
                    return self.reply(404)
                if self.path == "/api/mobile/claim-token":
                    with state.lock:
                        state.claim_attempts += 1
                        if state.claim_attempts > 8:
                            return self.reply(429)
                    if (set(parsed) - {"token", "client_public_key_hex"}
                            or not isinstance(parsed.get("token"), str)
                            or not (re.fullmatch(r"[0-9]{6}", parsed["token"])
                                    or (state.native_token is not None
                                        and hmac.compare_digest(parsed["token"], state.native_token)))):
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
                    if state.human and self.path == "/api/mobile/claim-token" and res.status == 200:
                        with state.lock:
                            state.human_claimed = True
                        print("R02_BACKEND_POCKET_HUMAN_NATIVE_CLAIM_PASS", flush=True)
                    if (state.private_human and self.command == "GET"
                            and self.path.partition("?")[0] == "/api/mobile/appointments"
                            and res.status == 200 and state.human_claimed):
                        with state.lock:
                            state.human_agenda = True
                        print("POCKET_R46_PRIVATE_HUMAN_AGENDA_PASS", flush=True)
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
def ephemeral_tls():
    # The private key is generated in the disposable runner only, never logged,
    # committed or uploaded. Trust the exact short-lived self-signed certificate
    # solely in this test client, not the OS/iPhone trust store.
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    with tempfile.TemporaryDirectory(prefix="pocket-tls-") as root:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Pocket CI loopback")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(minutes=1))
                .not_valid_after(now + datetime.timedelta(minutes=10))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        cert_path, key_path = Path(root) / "cert.pem", Path(root) / "key.pem"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.minimum_version = ssl.TLSVersion.TLSv1_2
        server.load_cert_chain(str(cert_path), str(key_path))
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.minimum_version = ssl.TLSVersion.TLSv1_2
        client.load_verify_locations(cafile=str(cert_path))
        yield server, client


def exact_private_peer(bind_ip, peer_ip=None):
    """Validate canonical CGNAT IPv4; never accept a subnet or wildcard."""
    def checked(value):
        try:
            address = ipaddress.ip_address(value)
        except (ValueError, TypeError):
            raise RuntimeError("GATEWAY_PRIVATE_PEER_REFUSED") from None
        if (not isinstance(value, str) or address.version != 4
                or address not in ipaddress.ip_network("100.64.0.0/10")
                or str(address) != value):
            raise RuntimeError("GATEWAY_PRIVATE_PEER_REFUSED")
        return value
    bind_ip = checked(bind_ip)
    if peer_ip is None:
        return bind_ip
    peer_ip = checked(peer_ip)
    if peer_ip == bind_ip:
        raise RuntimeError("GATEWAY_PRIVATE_PEER_REFUSED")
    return peer_ip


def check_private_peer_contract():
    """Deterministic predicate proof, not a remote ingress test."""
    bind, peer = "100.64.0.1", "100.64.0.2"
    if exact_private_peer(bind) != bind or exact_private_peer(bind, peer) != peer:
        raise RuntimeError("GATEWAY_PRIVATE_PEER_CONTRACT_FAILED")
    for value in (bind, "", "0.0.0.0", "127.0.0.1", "192.0.2.1", "100.64.0.0/10", "::1", "100.64.0.2 "):
        try:
            exact_private_peer(bind, value)
        except RuntimeError:
            continue
        raise RuntimeError("GATEWAY_PRIVATE_PEER_CONTRACT_FAILED")
    print("POCKET_R45_PRIVATE_PEER_CONTRACT_PASS", flush=True)


def check_private_human_contract():
    """Exercise the actual handler over verified local TLS with a fake issuer.
    This is a handler contract test, not evidence of real iPhone or native PIN.
    No backend request is expected and no external interface is bound.
    """
    def expect(ok):
        if not ok:
            raise RuntimeError("GATEWAY_PRIVATE_HUMAN_CONTRACT_FAILED")

    with ephemeral_tls() as (server_tls, client_tls), running(1, server_tls) as (state, port):
        # Explicitly synthetic private mode, only inside this loopback test.
        state.human = True
        state.private_human = True
        calls = []
        def issue():
            calls.append(1)
            return "123456", "data:image/png;base64,TEST", "synthetic-only-token"
        state.issuer = issue

        def req(method, path, body=None, cookie=None, origin=None, host=None):
            headers = {"Host": state.host if host is None else host,
                       "Origin": state.origin if origin is None else origin}
            if cookie is not None:
                headers["Cookie"] = cookie
            if body is not None:
                body = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn = http.client.HTTPSConnection("127.0.0.1", port, context=client_tls, timeout=5)
            try:
                conn.request(method, path, body=body, headers=headers)
                res = conn.getresponse()
                return res.status, res.getheader("Set-Cookie", ""), res.read()
            finally:
                conn.close()

        expect(req("GET", "/_pocket/entry")[0] == 200)
        expect(b"location.replace('/_pocket/qr')" in req("GET", "/_pocket/entry.js")[2])
        expect(req("GET", "/_pocket/qr")[0] == 403)
        expect(req("POST", "/_pocket/issue", {})[0] == 403 and not calls)
        expect(req("POST", "/_pocket/admit", {"capability": state.capability}, host="wrong.invalid")[0] == 403)
        expect(req("POST", "/_pocket/admit", {"capability": state.capability}, origin="https://wrong.invalid")[0] == 403)
        expect(req("POST", "/_pocket/admit", {"capability": "invalid"})[0] == 403)
        status, cookie, _ = req("POST", "/_pocket/admit", {"capability": state.capability})
        expect(status == 204 and "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie)
        cookie = cookie.split(";", 1)[0]
        expect(req("POST", "/_pocket/admit", {"capability": state.capability})[0] == 403)
        expect(req("POST", "/_pocket/issue", {}, cookie="wrong=invalid")[0] == 403 and not calls)
        expect(req("GET", "/_pocket/qr", cookie=cookie)[0] == 200)
        status, _, raw = req("POST", "/_pocket/issue", {}, cookie=cookie)
        expect(status == 200 and json.loads(raw)["pin"] == "123456" and len(calls) == 1)
        expect(req("POST", "/_pocket/issue", {}, cookie=cookie)[0] == 409 and len(calls) == 1)
        expect(req("GET", "/api/patients", cookie=cookie)[0] == 404)
        expect(req("GET", "/api/mobile/appointments?start_date=2026-01-01&end_date=2026-01-01", cookie=cookie)[0] == 401)
        expect(req("POST", "/_pocket/admit", {"capability": "invalid"})[0] == 403)
        expect(req("POST", "/_pocket/admit", {"capability": "invalid"})[0] == 403)
        expect(req("POST", "/_pocket/admit", {"capability": "invalid"})[0] == 429)
        state.deadline = 0
        expect(req("GET", "/_pocket/qr", cookie=cookie)[0] == 403)
    print("POCKET_R45_PRIVATE_HUMAN_HANDLER_CONTRACT_PASS", flush=True)


@contextlib.contextmanager
def running(upstream, tls=None, bind_port=0, private_ip=None, private_peer=None):
    state = Gateway(upstream)
    server_class = http.server.ThreadingHTTPServer
    bind_host = "127.0.0.1"
    if private_peer is not None and private_ip is None:
        raise RuntimeError("GATEWAY_PRIVATE_BIND_REFUSED")
    if private_ip is not None:
        # Default remains the shielded self-test. Explicit private peer mode is
        # staged for a separately gated human campaign; never enables ingress itself.
        check_private_peer_contract()
        if private_peer is None:
            check_private_human_contract()
        accepted_ip = exact_private_peer(private_ip, private_peer)
        address = ipaddress.ip_address(private_ip)
        if (tls is None or bind_port != 8005 or address.version != 4
                or address not in ipaddress.ip_network("100.64.0.0/10")
                or str(address) != private_ip):
            raise RuntimeError("GATEWAY_PRIVATE_BIND_REFUSED")
        bind_host = private_ip
        if private_peer is not None:
            state.human = True
            state.private_human = True

        class PrivateServer(http.server.ThreadingHTTPServer):
            def verify_request(self, request, client_address):
                return client_address[0] == accepted_ip

            def process_request_thread(self, request, client_address):
                try:
                    request.settimeout(5)
                    secure = tls.wrap_socket(request, server_side=True)
                except (OSError, ssl.SSLError):
                    request.close()
                    return
                super().process_request_thread(secure, client_address)

            def handle_error(self, request, client_address):
                pass  # Never publish a request, peer address, or raw exception.

        server_class = PrivateServer
    with server_class((bind_host, bind_port), state.handler()) as server:
        if tls is not None:
            state.host = bind_host + ":" + str(server.server_address[1])
            state.origin = "https://" + state.host
            if private_ip is None:
                server.socket = tls.wrap_socket(server.socket, server_side=True)
            else:
                if not (server.verify_request(None, (accepted_ip, 1))
                        and (private_peer is None or not server.verify_request(None, (private_ip, 1)))
                        and not server.verify_request(None, ("127.0.0.1", 1))
                        and not server.verify_request(None, ("192.0.2.1", 1))):
                    raise RuntimeError("GATEWAY_PRIVATE_PEER_PREDICATE_FAILED")
                print("POCKET_NATIVE_PRIVATE_PEER_PREDICATE_PASS", flush=True)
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
    """Real installed backend over verified local TLS; public trust/iOS not tested."""
    with ephemeral_tls() as (server_tls, client_tls), running(upstream, server_tls) as (state, port):
        untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        bad = http.client.HTTPSConnection("127.0.0.1", port, context=untrusted, timeout=5)
        try:
            bad.connect()
        except ssl.SSLCertVerificationError:
            pass
        else:
            raise RuntimeError("GATEWAY_UNTRUSTED_TLS_ACCEPTED")
        finally:
            bad.close()

        def request(method, path, data=None, cookie=None, origin=state.origin, host=state.host, bearer=None):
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
            conn = http.client.HTTPSConnection("127.0.0.1", port, context=client_tls, timeout=12)
            try:
                conn.request(method, path, body=body, headers=headers)
                res = conn.getresponse()
                return res.status, res.getheader("Set-Cookie", ""), res.read(MAX_RESPONSE)
            finally:
                conn.close()

        exercise_gateway(state, request, claim, require)
    print("R02_BACKEND_POCKET_GATEWAY_TLS_PREFLIGHT_PASS", flush=True)
    print("R02_BACKEND_POCKET_GATEWAY_LOOPBACK_PREFLIGHT_PASS", flush=True)


def exercise_gateway(state, request, claim, require, check_host=True, native_pin=None, check_rate_limit=False):
    code, _, entry = request("GET", "/_pocket/entry", origin=None)
    require(code == 200 and b'id="admission"' in entry and
            state.capability.encode() not in entry, "GATEWAY_ENTRY_PUBLIC_SHELL")
    code, _, script = request("GET", "/_pocket/entry.js", origin=None)
    require(code == 200 and b"navigator.standalone" in script and
            state.capability.encode() not in script, "GATEWAY_ENTRY_SCRIPT")
    code, _, manifest = request("GET", "/manifest.json", origin=None)
    require(code == 200 and json.loads(manifest)["start_url"] == "/_pocket/entry",
            "GATEWAY_PWA_START_URL")
    admission = {"capability": state.capability}
    require(request("GET", "/mobile/onboarding")[0] == 403, "GATEWAY_ANON_DENIAL")
    require(request("POST", "/_pocket/admit", admission, origin="https://other.invalid")[0] == 403,
            "GATEWAY_CROSS_ORIGIN_DENIAL")
    require(request("POST", "/_pocket/admit", {"capability": "wrong"})[0] == 403,
            "GATEWAY_CAPABILITY_DENIAL")
    if check_host:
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
    if native_pin is not None:
        require(state.native_token == claim["token"], "GATEWAY_NATIVE_QR_CONTRACT")
        qr_path = "/mobile/onboarding?token=" + state.native_token
        require(request("GET", qr_path, origin=None)[0] == 403, "GATEWAY_NATIVE_QR_ANON_DENIAL")
        code, _, html = request("GET", qr_path, cookie=cookie, origin=None)
        require(code == 200 and b'id="root"' in html, "GATEWAY_NATIVE_QR_REAL_FRONTEND")
        require(request("GET", qr_path + "x", cookie=cookie, origin=None)[0] == 404,
                "GATEWAY_NATIVE_QR_WRONG_TOKEN_DENIAL")
    require(request("POST", "/api/mobile/claim-token", {"token": claim["token"]}, cookie=cookie)[0] == 400,
            "GATEWAY_ECDH_REQUIRED")
    code, _, raw = request("POST", "/api/mobile/claim-token", claim, cookie=cookie)
    require(code == 200, "GATEWAY_NATIVE_CLAIM_FAILED_" + str(code))
    paired = json.loads(raw)
    require(all(isinstance(paired.get(k), str) and paired[k] for k in
                ("access_token", "refresh_token", "device_id", "server_public_key_hex",
                 "encrypted_master_key_hex")), "GATEWAY_NATIVE_CLAIM_CONTRACT")
    status, _, agenda_body = request("GET", agenda, cookie=cookie, bearer=paired["access_token"])
    require(status == 200 and bool(agenda_body), "GATEWAY_NATIVE_AGENDA_AUTH_" + str(status))
    require(request("POST", "/api/mobile/claim-token", claim, cookie=cookie)[0] == 404,
            "GATEWAY_NATIVE_PIN_REPLAY")
    if native_pin is not None:
        require(request("POST", "/api/mobile/claim-token",
                        {**claim, "token": native_pin}, cookie=cookie)[0] == 404,
                "GATEWAY_NATIVE_QR_PIN_SHARED_ONE_SHOT")
        print("POCKET_NATIVE_GATEWAY_QR_CLAIM_AGENDA_REPLAY_PASS", flush=True)
    if check_rate_limit:
        # Four claim calls above (missing ECDH, success, QR replay, PIN replay)
        # use the same upstream source and budget. Verify the fifth and sixth
        # against the real backend without resetting its persisted counter.
        require(native_pin is not None, "GATEWAY_RATE_LIMIT_TEST_REQUIRES_NATIVE_QR")
        require(request("POST", "/api/mobile/claim-token", claim, cookie=cookie)[0] == 404,
                "GATEWAY_FIFTH_CLAIM_REPLAY_DENIAL")
        require(request("POST", "/api/mobile/claim-token", claim, cookie=cookie)[0] == 429,
                "GATEWAY_SIXTH_CLAIM_RATE_LIMIT_REFUSED")
        print("POCKET_NATIVE_GATEWAY_RATE_LIMIT_429_PASS", flush=True)
    state.deadline = 0
    require(request("GET", "/mobile/onboarding", cookie=cookie)[0] == 403, "GATEWAY_EXPIRY_DENIAL")
