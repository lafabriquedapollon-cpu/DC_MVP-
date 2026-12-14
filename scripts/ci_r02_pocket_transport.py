"""CI-only external HTTPS transport and email-gated human synthetic rehearsal."""
import hashlib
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


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def external_transport(upstream, claim, require, binary, root, email=None, issue=None):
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

        def read():
            for line in proc.stdout:
                match = HOST_PATTERN.search(line)
                if match and hosts.empty():
                    try:
                        hosts.put_nowait(match.group(1))
                    except queue.Full:
                        pass
                low = line.lower()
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
                        return res.status, res.getheader("Location", ""), raw
                    return res.status, res.getheader("Set-Cookie", ""), raw
                finally:
                    conn.close()

            def auth_challenge(method, path, data=None):
                status, location, raw = request(method, path, data=data,
                                                origin=state.origin if method == "POST" else None,
                                                headers_out=True)
                if status in (301, 302, 303, 307, 308):
                    u = urllib.parse.urlsplit(urllib.parse.urljoin(state.origin, location))
                    return (u.scheme == "https" and
                            (u.hostname == state.host or (u.hostname or "").endswith(".cloudflareaccess.com"))
                            and any(x in u.path.lower() for x in ("auth", "access", "login", "verify")))
                lower = raw[:200000].lower()
                return (status in (200, 401, 403) and b"cloudflare" in lower and b"email" in lower
                        and any(x in lower for x in (b"one-time", b"verification code", b"sign in", b"pin"))
                        and b'id="admission"' not in lower and b'id="issue"' not in lower)

            for _ in range(20):
                try:
                    if email:
                        if auth_challenge("GET", "/_pocket/entry"):
                            break
                    else:
                        status, _, _ = request("GET", "/_pocket/entry", origin=None)
                        if status == 200:
                            break
                except (OSError, http.client.HTTPException):
                    pass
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
                state.issuer = lambda: native_qr(issue(), state.origin, require)
                state.deadline = time.monotonic() + 1800
                state.human = True
                print("POCKET_EMAIL_EDGE_UNAUTHENTICATED_DENIAL_PASS", flush=True)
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


def exercise_installed(exe, env, root, lab, require):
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
                    external_transport(8008, None, require, binary, root, email=email,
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
