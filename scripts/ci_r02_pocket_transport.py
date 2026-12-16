"""CI-only external HTTPS transport and email-gated human synthetic rehearsal."""
import hashlib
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
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from ci_r02_pocket_gateway import running, exercise_gateway, MAX_RESPONSE, exact_private_peer

SHA = "d0e5ea55d46d0d28e5b55029f5a960b08751594634eb75e43652aeeb0082bcba"
HOST_PATTERN = re.compile(r"https://([a-z0-9-]{1,63}\.trycloudflare\.com)(?![a-z0-9.-])")
BRANCH = "qualification/cpv2-02e-iphone-windows-20261214"
TAILNET_BRANCH = "qualification/cpv2-02e-tailnet-20261215"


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


def external_transport(upstream, claim, require, binary, root, email=None, issue=None, smoke=False, publisher=None):
    # Only the restricted gateway is exposed, never the installed backend.
    # The public host remains unknown/denied until cloudflared supplies it.
    with running(upstream) as (state, port):
        cf_env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATH") if k in os.environ}
        for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            cf_env[k] = str(root)
        args = [str(binary), "tunnel", "--no-autoupdate", "--protocol", "auto",
                "--loglevel", "info", "--url", "http://127.0.0.1:" + str(port)]
        if email:
            require(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) is not None and issue is not None,
                    "POCKET_QA_EMAIL_INVALID")
            args.extend(["--allowed-mail", email])
        proc = subprocess.Popen(args,
                                env=cf_env, cwd=root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        hosts = queue.Queue(maxsize=1)
        diagnostics = set()
        auth_diagnostics = set()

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

    def __init__(self, token, require):
        self.require = require
        self.token = token
        self.sha = os.environ.get("GITHUB_SHA", "")
        self.run = os.environ.get("GITHUB_RUN_ID", "")
        self.attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
        require(bool(token) and re.fullmatch(r"[0-9a-f]{40}", self.sha)
                and re.fullmatch(r"[0-9]+", self.run)
                and re.fullmatch(r"[0-9]+", self.attempt)
                and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
                and os.environ.get("GITHUB_REF_NAME") == BRANCH,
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


def verify_native_qr(issued, origin, require):
    # Inspect the exact image returned by the installed product API. Never re-encode.
    import cv2
    import numpy
    raw = base64.b64decode(issued['qr_code'].split(',', 1)[1], validate=True)
    img = cv2.imdecode(numpy.frombuffer(raw, dtype=numpy.uint8), cv2.IMREAD_GRAYSCALE)
    require(img is not None and img.ndim == 2 and 0 < img.size <= 4_000_000,
            'POCKET_NATIVE_QR_IMAGE_REFUSED')
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    mode = "DIRECT"
    if not decoded:
        # OpenCV can miss the styled QR's narrow quiet zone depending on mask.
        # Retry only the original pixels, with deterministic padding, sampling,
        # thresholding and rotation. Never synthesize modules or reissue a QR.
        _, binary = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        for source in (img, binary):
            if decoded:
                break
            for factor in (1.0, 0.5, 0.3, 0.7):
                sampled = cv2.resize(source, None, fx=factor, fy=factor,
                                     interpolation=cv2.INTER_NEAREST)
                pad = max(8, int(40 * factor))
                padded = cv2.copyMakeBorder(sampled, pad, pad, pad, pad,
                                           cv2.BORDER_CONSTANT, value=255)
                for rotation in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180,
                                 cv2.ROTATE_90_COUNTERCLOCKWISE):
                    candidate = padded if rotation is None else cv2.rotate(padded, rotation)
                    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(candidate)
                    if decoded:
                        mode = "PIXEL_FALLBACK"
                        break
                if decoded:
                    break
    require(bool(decoded), 'POCKET_NATIVE_QR_PIXELS_UNREADABLE')
    print("POCKET_NATIVE_QR_DECODER_" + mode, flush=True)
    # Validate the first nonempty decoded value, even if it is incorrect.
    # No fallback on a decoded but unauthorized origin or token.
    try:
        url = urllib.parse.urlsplit(decoded)
        q = urllib.parse.parse_qs(url.query, strict_parsing=True)
    except ValueError:
        raise RuntimeError('POCKET_NATIVE_QR_PAYLOAD_MALFORMED') from None
    require(url.scheme == 'https' and 'https://' + url.netloc == origin
            and url.path == '/mobile/onboarding' and not url.fragment
            and set(q) == {'token'} and len(q['token']) == 1
            and re.fullmatch(r'[A-Za-z0-9_-]{1,16}\.[A-Za-z0-9_-]{32}', q['token'][0]) is not None,
            'POCKET_NATIVE_HTTPS_QR_DECODE_REFUSED')
    require(issued['lan_url'] == origin and issued['contains_patient_data'] is False,
            'POCKET_NATIVE_HTTPS_ORIGIN_REFUSED')
    print('POCKET_INSTALLED_NATIVE_HTTPS_QR_PASS', flush=True)
    return q['token'][0]


def native_gateway_preflight(upstream, env, issued, origin, require, private_ip=None):
    """Real installed QR claim via public-trust TLS; shielded node self-test only."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    url = urllib.parse.urlsplit(origin)
    require(url.port == 8005 and url.hostname == env["CABINET_HOST"]
            and env["DIGITALCROWN_WEBAUTHN_ORIGIN"] == origin,
            "POCKET_NATIVE_GATEWAY_ORIGIN_REFUSED")
    native_token = verify_native_qr(issued, origin, require)
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962,
                                            serialization.PublicFormat.UncompressedPoint).hex()
    claim = {"token": native_token, "client_public_key_hex": public}
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.minimum_version = ssl.TLSVersion.TLSv1_2
    server_tls.load_cert_chain(env["DIGITALCROWN_TLS_CERT_FILE"], env["DIGITALCROWN_TLS_KEY_FILE"])
    client_tls = ssl.create_default_context()
    client_tls.minimum_version = ssl.TLSVersion.TLSv1_2

    with running(upstream, server_tls, bind_port=8005, private_ip=private_ip) as (state, port):
        state.host = url.netloc
        state.origin = origin
        state.native_token = native_token
        # Connect directly to the selected local interface while validating the
        # original DNS SNI and certificate chain. No DNS override or open tailnet.
        class NativeConnection(http.client.HTTPSConnection):
            def connect(self):
                raw = socket.create_connection((private_ip or "127.0.0.1", port),
                                               timeout=self.timeout,
                                               source_address=(private_ip, 0) if private_ip else None)
                try:
                    self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                except BaseException:
                    raw.close()
                    raise

        bad = NativeConnection("wrong.invalid", port, context=client_tls, timeout=5)
        try:
            bad.connect()
        except ssl.SSLCertVerificationError:
            pass
        else:
            raise RuntimeError("POCKET_NATIVE_GATEWAY_WRONG_SNI_ACCEPTED")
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
                body = json.dumps(data).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn = NativeConnection(url.hostname, port, context=client_tls, timeout=12)
            try:
                conn.request(method, path, body=body, headers=headers)
                res = conn.getresponse()
                raw = res.read(MAX_RESPONSE + 1)
                require(len(raw) <= MAX_RESPONSE, "POCKET_NATIVE_GATEWAY_RESPONSE_LIMIT")
                return res.status, res.getheader("Set-Cookie", ""), raw
            finally:
                conn.close()

        exercise_gateway(state, request, claim, require, native_pin=issued["token_code"],
                         check_rate_limit=private_ip is not None)
        print("POCKET_NATIVE_GATEWAY_PRIVATE_SELF_TLS_PASS" if private_ip else
              "POCKET_NATIVE_GATEWAY_PUBLIC_TRUST_LOOPBACK_PASS", flush=True)
    print("POCKET_NATIVE_GATEWAY_PRIVATE_CLEANUP_PASS" if private_ip else
          "POCKET_NATIVE_GATEWAY_CLEANUP_PASS", flush=True)


def authorized_human_peer(raw, context, bind_ip, require):
    """Absent or stale approval never opens the node. Do not log its values."""
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        raise RuntimeError("POCKET_R46_AUTH_FORMAT_REFUSED") from None
    require(isinstance(value, dict) and set(value) == {"sha", "run", "attempt", "peer"}
            and all(isinstance(v, str) for v in value.values()), "POCKET_R46_AUTH_FORMAT_REFUSED")
    expected = (context.get("GITHUB_SHA"), context.get("GITHUB_RUN_ID"),
                context.get("GITHUB_RUN_ATTEMPT"))
    if (value["sha"], value["run"], value["attempt"]) != expected:
        return None
    require(re.fullmatch(r"[0-9a-f]{40}", value["sha"]) is not None
            and re.fullmatch(r"[0-9]+", value["run"]) is not None
            and re.fullmatch(r"[0-9]+", value["attempt"]) is not None
            and int(value["attempt"]) >= 2
            and context.get("GITHUB_EVENT_NAME") == "push", "POCKET_R46_AUTH_CONTEXT_REFUSED")
    return exact_private_peer(bind_ip, value["peer"])


def check_human_authorization_contract(require):
    context = {"GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "42",
               "GITHUB_RUN_ATTEMPT": "2", "GITHUB_EVENT_NAME": "push"}
    value = {"sha": "a" * 40, "run": "42", "attempt": "2", "peer": "100.64.0.2"}
    require(authorized_human_peer("", context, "100.64.0.1", require) is None,
            "POCKET_R46_AUTH_DEFAULT_FAILED")
    require(authorized_human_peer(json.dumps(value), context, "100.64.0.1", require)
            == "100.64.0.2", "POCKET_R46_AUTH_EXACT_FAILED")
    for key, replacement in (("sha", "b" * 40), ("run", "43"), ("attempt", "3")):
        require(authorized_human_peer(json.dumps(dict(value, **{key: replacement})),
                                      context, "100.64.0.1", require) is None,
                "POCKET_R46_AUTH_STALE_FAILED")
    for bad in (dict(value, peer="0.0.0.0"), dict(value, peer="100.64.0.1"),
                dict(value, peer="100.64.0.0/10")):
        try:
            authorized_human_peer(json.dumps(bad), context, "100.64.0.1", require)
        except RuntimeError:
            continue
        raise RuntimeError("POCKET_R46_AUTH_PEER_REFUSAL_FAILED")
    print("POCKET_R46_RUN_AUTHORIZATION_CONTRACT_PASS", flush=True)


def tailscale_status_reader(require):
    ts = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
    require(ts.is_file(), "POCKET_R46_TAILSCALE_MISSING")

    def read_json(*args):
        p = subprocess.run([str(ts), *args], capture_output=True, timeout=15, check=False)
        require(p.returncode == 0, "POCKET_R46_TAILSCALE_QUERY_FAILED")
        try:
            value = json.loads(p.stdout)
        except (ValueError, UnicodeError):
            raise RuntimeError("POCKET_R46_TAILSCALE_QUERY_FORMAT") from None
        require(isinstance(value, dict), "POCKET_R46_TAILSCALE_QUERY_FORMAT")
        return value
    return ts, read_json


def check_node_identity(status, bind_ip, require):
    """Separate fixed diagnostics; never print IPs, names or raw status."""
    own = status.get("Self")
    require(isinstance(own, dict), "POCKET_R47_SELF_FORMAT_REFUSED")
    checks = (
        ("BACKEND", status.get("BackendState") == "Running"),
        ("SELF_ONLINE", own.get("Online") is True),
        ("SELF_TAG", own.get("Tags") == ["tag:dc-pocket-qa"]),
        ("SELF_IPV4", isinstance(own.get("TailscaleIPs"), list)
         and bind_ip in own["TailscaleIPs"]),
    )
    for name, ok in checks:
        print("POCKET_R47_" + name + ("_PASS" if ok else "_FAIL"), flush=True)
    for name, ok in checks:
        require(ok, "POCKET_R47_" + name + "_REFUSED")
    peers = status.get("Peer")
    if peers is None:
        print("POCKET_R47_PEER_MAP_NULL", flush=True)
        return {}
    require(isinstance(peers, dict), "POCKET_R47_PEER_MAP_FORMAT_REFUSED")
    print("POCKET_R47_PEER_MAP_" + ("PRESENT" if peers else "EMPTY"), flush=True)
    return peers


def check_iphone_identity(peers, peer_ip, require):
    candidates = [p for p in peers.values() if isinstance(p, dict)
                  and isinstance(p.get("TailscaleIPs"), list) and peer_ip in p["TailscaleIPs"]]
    require(len(candidates) == 1, "POCKET_R47_IPHONE_NOT_UNIQUE_OR_VISIBLE")
    peer = candidates[0]
    require(peer.get("Online") is True, "POCKET_R47_IPHONE_OFFLINE")
    require(str(peer.get("OS", "")).lower() == "ios", "POCKET_R47_IPHONE_OS_REFUSED")
    require(not peer.get("Tags"), "POCKET_R47_IPHONE_TAG_REFUSED")
    print("POCKET_R47_IPHONE_IDENTITY_PASS", flush=True)


def private_human_window(upstream, env, origin, bind_ip, peer_ip, process, issue, require):
    """Only an exact authorized rerun may enter here; no public relay."""
    from ci_r02_pocket_gateway import check_private_peer_contract, check_private_human_contract
    check_private_peer_contract()
    check_private_human_contract()
    ts, read_json = tailscale_status_reader(require)

    def shields(enabled):
        p = subprocess.run([str(ts), "set", "--shields-up=" + ("true" if enabled else "false")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        require(p.returncode == 0, "POCKET_R46_SHIELDS_CHANGE_FAILED")
        require(read_json("debug", "prefs").get("ShieldsUp") is enabled,
                "POCKET_R46_SHIELDS_STATE_REFUSED")

    require(read_json("debug", "prefs").get("ShieldsUp") is True,
            "POCKET_R46_INITIAL_SHIELDS_REFUSED")
    peers = check_node_identity(read_json("status", "--json", "--peers=true"), bind_ip, require)
    check_iphone_identity(peers, peer_ip, require)
    url = urllib.parse.urlsplit(origin)
    require(url.port == 8005 and url.hostname == env["CABINET_HOST"]
            and env["DIGITALCROWN_WEBAUTHN_ORIGIN"] == origin, "POCKET_R46_ORIGIN_REFUSED")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(env["DIGITALCROWN_TLS_CERT_FILE"], env["DIGITALCROWN_TLS_KEY_FILE"])

    def native_issuer():
        issued = issue()
        token = verify_native_qr(issued, origin, require)
        return issued["token_code"], issued["qr_code"], token

    with running(upstream, tls, bind_port=8005, private_ip=bind_ip, private_peer=peer_ip) as (state, _):
        state.host = url.netloc
        state.origin = origin
        state.issuer = native_issuer
        state.deadline = time.monotonic() + 900
        try:
            shields(False)
            print("POCKET_R46_PRIVATE_WINDOW_OPEN_900S", flush=True)
            while time.monotonic() < state.deadline:
                require(process.poll() is None, "POCKET_R46_BACKEND_EXIT")
                time.sleep(1)
            with state.lock:
                claimed, agenda = state.human_claimed, state.human_agenda
        finally:
            state.deadline = 0
            shields(True)
            print("POCKET_R46_PRIVATE_WINDOW_SHIELDED", flush=True)
    print("POCKET_R46_PRIVATE_WINDOW_CLEANUP_PASS", flush=True)
    require(claimed and agenda, "POCKET_R46_IPHONE_CLAIM_AGENDA_NOT_OBSERVED")
    print("POCKET_R46_PRIVATE_PEER_CLAIM_AGENDA_PASS", flush=True)


def exercise_installed(exe, env, root, lab, require, status_token='', native_origin=None, human_auth=''):
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF_NAME") == (TAILNET_BRANCH if native_origin else BRANCH)
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "POCKET_TRANSPORT_CI_ONLY")
    binary = lab / "cloudflared.exe"
    if native_origin:
        require(re.fullmatch(r"https://dc-pocket-qa-[0-9]+-[0-9]+\.[a-z0-9-]+\.ts\.net:8005", native_origin) is not None,
                "POCKET_NATIVE_ORIGIN_REFUSED")
        require(env.get("DIGITALCROWN_ENABLE_HTTPS") == "true" and env.get("CABINET_PORT") == "8005"
                and "https://" + env.get("CABINET_HOST", "") + ":8005" == native_origin,
                "POCKET_NATIVE_ORIGIN_ENV_REFUSED")
    else:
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
                if native_origin:
                    # R38 already qualified native loopback on its own fresh runtime.
                    # Run one full native campaign per synthetic DB/backend: both
                    # gateway interfaces share the product's loopback rate bucket.
                    # Do not reset, bypass or raise the five-attempt limit.
                    private_ip = os.environ.get("DC_POCKET_NATIVE_IPV4", "")
                    require(bool(private_ip), "POCKET_NATIVE_PRIVATE_IP_REQUIRED")
                    check_human_authorization_contract(require)
                    peer = authorized_human_peer(human_auth, os.environ, private_ip, require)
                    if peer is None:
                        _, read_status = tailscale_status_reader(require)
                        check_node_identity(read_status("status", "--json", "--peers=true"), private_ip, require)
                        require(read_status("debug", "prefs").get("ShieldsUp") is True,
                                "POCKET_R47_PREFLIGHT_SHIELDS_REFUSED")
                        print("POCKET_R47_SHIELDED_DIAGNOSTIC_PASS", flush=True)
                        issued = pocket_pairing_check(8008, password=env["DC_SYNTH_PASSWORD"],
                                                     issue_only=True, expected_origin=native_origin)
                        native_gateway_preflight(8008, env, issued, native_origin, require,
                                                 private_ip=private_ip)
                        del issued
                        print("POCKET_R46_HUMAN_WINDOW_NOT_AUTHORIZED", flush=True)
                    else:
                        # Fresh native DB, no automated claims consuming the user's PIN budget.
                        private_human_window(8008, env, native_origin, private_ip, peer, process,
                            lambda: pocket_pairing_check(8008, password=env["DC_SYNTH_PASSWORD"],
                                                        issue_only=True, expected_origin=native_origin),
                            require)
                elif email:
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
            # Publish only exact, fixed diagnostics from the real serving PE, even
            # on failure. Never print the raw process log or response contents.
            if native_origin:
                for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                    if re.fullmatch(
                        r"(?:R02_BACKEND_POCKET_NATIVE_CHILD_[A-Z_]+|POCKET_NATIVE_SERVER_[A-Z_]+) (?:MATCH|MISMATCH)"
                        r"|POCKET_NATIVE_SERVER_(?:BEFORE_LEGACY_ERROR|AFTER_LEGACY_ERROR|RESPONSE_PARSE_ERROR|RESPONSE_NOT_OBSERVED)"
                        r"|R02_BACKEND_PROBE_FAIL type=[A-Za-z_]+ module=[A-Za-z_.]+ marker=POCKET_NATIVE_CHILD_[A-Z_]+",
                        line,
                    ):
                        print(line, flush=True)
    observed = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for marker in ("R02_BACKEND_PYTHON_EGRESS_DENIED_PASS", "R02_BACKEND_SQLCIPHER_PERSISTENCE_PASS",
                   "R02_BACKEND_FROZEN_POCKET-SERVE_PASS"):
        require(marker in observed, "POCKET_INSTALLED_PROOF_MISSING")
        print(marker, flush=True)
    log.unlink()
    print("R02_INSTALLER_POCKET_NATIVE_ORIGIN_CLEANUP_PASS" if native_origin else "R02_INSTALLER_POCKET_PUBLIC_TRANSPORT_CLEANUP_PASS", flush=True)

if __name__ == "__main__":
    import sys
    import tempfile
    from pathlib import Path

    def require(ok, marker):
        if not ok:
            raise RuntimeError(marker)

    require(len(sys.argv) == 2 and os.name == "nt"
            and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF_NAME") == BRANCH
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "POCKET_EDGE_PREFLIGHT_CI_ONLY")
    callback_diagnostic_selftest(require)
    binary = Path(sys.argv[1]).resolve(strict=True)
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == SHA, "POCKET_TUNNEL_BINARY_REFUSED")
    email = os.environ.get("DC_POCKET_QA_EMAIL", "").strip()
    require(bool(email), "POCKET_HUMAN_EMAIL_NOT_CONFIGURED")
    # No real backend, no DB, no PIN, no human window, no origin proxying.
    # Any attempt to reach a credential route is recorded and fails preflight.
    with tempfile.TemporaryDirectory(prefix="pocket-edge-smoke-", dir=os.environ["RUNNER_TEMP"]) as temp:
        external_transport(1, None, require, binary, Path(temp), email=email,
                           issue=lambda: require(False, "POCKET_EDGE_SMOKE_ISSUANCE_FORBIDDEN"), smoke=True)
    print("POCKET_EDGE_ISOLATED_CLEANUP_PASS", flush=True)
