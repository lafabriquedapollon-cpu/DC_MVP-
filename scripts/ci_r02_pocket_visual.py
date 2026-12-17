"""CI only: real WebKit, exact installed PE, local TLS and no external route."""
import contextlib
import ctypes
import datetime
import http.server
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import ssl
import subprocess
import threading
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from ci_r02_pocket_gateway import running
from ci_r02_backend_rehearsal_probe import pocket_pairing_check

HOST = "digitalcrown.local"
AUTHORITY = HOST + ":8005"


@contextlib.contextmanager
def browser_tls(root, require):
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Digital Crown disposable browser CI")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - datetime.timedelta(minutes=1))
          .not_valid_after(now + datetime.timedelta(minutes=15))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.NameConstraints([x509.DNSName(HOST)], None), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]))
            .issuer_name(ca_name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(minutes=15))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    ca_path, chain_path, key_path = (root / name for name in ("visual-ca.pem", "visual-chain.pem", "visual-key.pem"))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    ca_der = root / "visual-ca.cer"
    ca_der.write_bytes(ca.public_bytes(serialization.Encoding.DER))
    chain_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(str(chain_path), str(key_path))
    thumb = ca.fingerprint(hashes.SHA1()).hex()
    certutil = str(Path(os.environ["SystemRoot"]) / "System32" / "certutil.exe")
    # CurrentUser Root can prompt in unattended Windows sessions. Use the
    # disposable hosted VM's machine store, never a workstation or production.
    require(os.name == "nt" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF") == "refs/heads/qualification/cpv2-02e-iphone-windows-20261214"
            and ctypes.windll.shell32.IsUserAnAdmin(), "POCKET_VISUAL_CA_HOSTED_ADMIN_REQUIRED")

    def store(stage, *args):
        print("R02_POCKET_VISUAL_CA_" + stage + "_BEGIN", flush=True)
        try:
            result = subprocess.run([certutil, "-silent", *args], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=20)
        except subprocess.TimeoutExpired:
            raise RuntimeError("POCKET_VISUAL_CA_" + stage + "_TIMEOUT") from None
        return result.returncode

    require(store("ABSENCE", "-store", "Root", thumb) != 0, "POCKET_VISUAL_CA_ALREADY_PRESENT")
    attempted = False

    def trust():
        nonlocal attempted
        attempted = True
        require(store("INSTALL", "-f", "-addstore", "Root", str(ca_der)) == 0,
                "POCKET_VISUAL_CA_INSTALL_FAILED")
        require(store("VERIFY", "-store", "Root", thumb) == 0, "POCKET_VISUAL_CA_VERIFY_FAILED")
        print("R02_POCKET_VISUAL_CA_INSTALL_PASS", flush=True)

    def untrust():
        nonlocal attempted
        if attempted:
            if store("PRESENT", "-store", "Root", thumb) == 0:
                require(store("REMOVE", "-delstore", "Root", thumb) == 0,
                        "POCKET_VISUAL_CA_REMOVE_FAILED")
            require(store("ABSENCE_AFTER", "-store", "Root", thumb) != 0,
                    "POCKET_VISUAL_CA_RESIDUE")
            attempted = False
            print("R02_POCKET_VISUAL_CA_STORE_CLEANUP_PASS", flush=True)

    try:
        yield tls, ca_path, trust, untrust
    finally:
        try:
            untrust()
        finally:
            for p in (ca_path, ca_der, chain_path, key_path):
                p.unlink(missing_ok=True)
        print("R02_POCKET_VISUAL_CA_CLEANUP_PASS", flush=True)


@contextlib.contextmanager
def restricted_proxy(port):
    # CONNECT only to the fixed test authority, directly to the known loopback
    # socket; no DNS lookups or arbitrary proxy forwarding.
    stats = {"allowed": 0, "denied": 0}
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_CONNECT(self):
            if self.path != AUTHORITY:
                stats["denied"] += 1
                self.send_error(403)
                return
            stats["allowed"] += 1
            with socket.create_connection(("127.0.0.1", port), timeout=5) as target:
                self.send_response(200, "Connection established")
                self.end_headers()
                peers = [self.connection, target]
                while True:
                    ready, _, _ = select.select(peers, [], [], 15)
                    if not ready:
                        return
                    for peer in ready:
                        data = peer.recv(65536)
                        if not data:
                            return
                        (target if peer is self.connection else self.connection).sendall(data)
        def reject(self):
            stats["denied"] += 1
            self.send_error(403)
        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = reject
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, stats
        finally:
            server.shutdown()
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("POCKET_VISUAL_PROXY_CLEANUP_FAILED")


def exercise_visual(port, password, root, require):
    require(os.name == "nt" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REF_NAME") == "qualification/cpv2-02e-iphone-windows-20261214",
            "POCKET_VISUAL_CI_ONLY")
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    tools = Path(os.environ["DC_POCKET_BROWSER_TOOLS"]).resolve(strict=True)
    evidence = Path(os.environ["DC_POCKET_VISUAL_EVIDENCE"]).resolve(strict=True)
    require(tools.parent == runner and re.fullmatch(r"dc-pocket-webkit-[a-f0-9]{32}", tools.name)
            and evidence == tools / "evidence" and not any(evidence.iterdir()),
            "POCKET_VISUAL_PATH_REFUSED")
    script = Path(__file__).resolve().parents[1] / "frontend/scripts/ci-r02-pocket-visual.mjs"
    node = shutil.which("node")
    require(node is not None and script.is_file(), "POCKET_VISUAL_NODE_MISSING")
    # Do not pass Actions tokens, app credentials or arbitrary inherited env.
    child = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP",
             "USERPROFILE", "LOCALAPPDATA", "APPDATA", "ProgramFiles", "ProgramFiles(x86)") if k in os.environ}
    child["PLAYWRIGHT_BROWSERS_PATH"] = str(tools / "browsers")
    child["DC_POCKET_BROWSER_TOOLS"] = str(tools)
    child["DC_POCKET_VISUAL_EVIDENCE"] = str(evidence)
    child["GITHUB_SHA"] = os.environ["GITHUB_SHA"]
    def invoke(payload, extra=None):
        proc = subprocess.run([node, str(script)], input=json.dumps(payload), text=True,
                              env={**child, **(extra or {})}, cwd=root, capture_output=True, timeout=240)
        for line in proc.stdout.splitlines():
            if re.fullmatch(r"R02_POCKET_VISUAL_[A-Z0-9_]+", line):
                print(line, flush=True)
        require(proc.returncode == 0, "POCKET_VISUAL_BROWSER_FAILED")
    with browser_tls(root, require) as (tls, ca_path, trust, untrust):
        with running(port, tls, visual=True) as (state, gateway_port), restricted_proxy(gateway_port) as (proxy, stats):
            base = {"proxy": "http://127.0.0.1:" + str(proxy), "origin": "https://" + AUTHORITY}
            invoke({**base, "mode": "untrusted"})
            trust()
            bundle = {"SSL_CERT_FILE": str(ca_path), "CURL_CA_BUNDLE": str(ca_path)}
            invoke({**base, "mode": "trusted"}, bundle)
            issued = pocket_pairing_check(port, password=password, issue_only=True)
            invoke({**base, "mode": "paired", "capability": state.capability,
                    "pin": issued["token_code"], "userId": issued["target_user_id"]},
                   bundle)
            require(stats["allowed"] > 0 and stats["denied"] == 1, "POCKET_VISUAL_PROXY_BOUNDARY")
            require(state.admitted and state.claim_attempts == 1, "POCKET_VISUAL_NATIVE_CLAIM_COUNT")
            untrust()
            invoke({**base, "mode": "untrusted"})
            print("R02_POCKET_VISUAL_TLS_REVOCATION_PASS", flush=True)
    expected = {"report.json"} | {f"{screen}-{width}.png" for screen in ("onboarding", "today", "agenda")
                                  for width in (390, 430)}
    require({p.name for p in evidence.iterdir()} == expected, "POCKET_VISUAL_EVIDENCE_SET")
    report = json.loads((evidence / "report.json").read_text(encoding="utf-8"))
    require(report["head"] == os.environ["GITHUB_SHA"] and report["status"] == "PASS"
            and report["externalRequests"] == 0, "POCKET_VISUAL_REPORT_INVALID")
    for name in expected - {"report.json"}:
        require((evidence / name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "POCKET_VISUAL_PNG_INVALID")
    print("R02_POCKET_VISUAL_EVIDENCE_PASS", flush=True)
