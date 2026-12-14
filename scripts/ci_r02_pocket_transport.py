"""CI-only external HTTPS transport rehearsal; no human session, no credential delivery."""
import hashlib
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


def external_transport(upstream, claim, require, binary, root):
    # Only the restricted gateway is exposed, never the installed backend.
    # The public host remains unknown/denied until cloudflared supplies it.
    with running(upstream) as (state, port):
        cf_env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATH") if k in os.environ}
        for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            cf_env[k] = str(root)
        proc = subprocess.Popen([str(binary), "tunnel", "--no-autoupdate", "--protocol", "http2",
                                 "--url", "http://127.0.0.1:" + str(port)],
                                env=cf_env, cwd=root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        hosts = queue.Queue(maxsize=1)

        def read():
            for line in proc.stdout:
                match = HOST_PATTERN.search(line)
                if match and hosts.empty():
                    try:
                        hosts.put_nowait(match.group(1))
                    except queue.Full:
                        pass
                # Never forward cloudflared output, endpoint or credentials.
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            try:
                host = hosts.get(timeout=60)
            except queue.Empty:
                raise RuntimeError("POCKET_TUNNEL_HOST_TIMEOUT") from None
            require(proc.poll() is None, "POCKET_TUNNEL_EARLY_EXIT")
            state.host = host
            state.origin = "https://" + host
            tls = ssl.create_default_context()
            tls.minimum_version = ssl.TLSVersion.TLSv1_2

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
                conn = http.client.HTTPSConnection(state.host, context=tls, timeout=10)
                try:
                    conn.request(method, path, body=body, headers=headers)
                    res = conn.getresponse()
                    return res.status, res.getheader("Set-Cookie", ""), res.read(MAX_RESPONSE + 1)
                finally:
                    conn.close()

            for _ in range(15):
                try:
                    status, _, _ = request("GET", "/_pocket/entry", origin=None)
                    if status == 200:
                        break
                except (OSError, http.client.HTTPException):
                    pass
                time.sleep(2)
            else:
                raise RuntimeError("POCKET_PUBLIC_HTTPS_NOT_READY")
            exercise_gateway(state, request, claim, require, check_host=False)
            print("R02_BACKEND_POCKET_PUBLIC_HTTPS_AUTOMATED_PASS", flush=True)
        finally:
            state.deadline = 0
            stop(proc)
            reader.join(timeout=10)
            require(proc.poll() is not None and not reader.is_alive(), "POCKET_TUNNEL_CLEANUP_FAILED")
    print("R02_BACKEND_POCKET_TUNNEL_PROCESS_CLEANUP_PASS", flush=True)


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
    print("R02_INSTALLER_POCKET_PUBLIC_TRANSPORT_AUTOMATED_PASS", flush=True)
