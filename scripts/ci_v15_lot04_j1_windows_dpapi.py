"""CI-only Windows DPAPI + real Companion browser. No product modifications."""
import base64, datetime, hashlib, json, os, pathlib, secrets, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE="857cff367130be780c5cecf2845b2178a6e6e74f"
def require(value, message):
    if not value: raise RuntimeError(message)

def child_run(args, env, log, timeout=180):
    with log.open("wb") as out:
        p=subprocess.Popen(args,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT)
        try: p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill.exe","/PID",str(p.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
            p.wait(timeout=15)
            raise RuntimeError("CHILD_TIMEOUT_"+log.stem) from None
    require(p.returncode==0,"CHILD_FAILED_"+log.stem)

def ps(command, timeout=60):
    return subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",command],capture_output=True,timeout=timeout,check=True,text=True).stdout.strip()

def main():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted","WINDOWS_HOSTED_CI_ONLY")
    require(os.environ.get("GITHUB_REF_NAME")=="ci/v15-lot04-j1-windows-dpapi-r1-20261130","BRANCH_REFUSED")
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    evidence=runner/"dc-lot04-windows-evidence"
    evidence.mkdir(exist_ok=False)
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    require(head==os.environ["GITHUB_SHA"],"HEAD_MISMATCH")
    (evidence/"head.txt").write_text(head+"\n",encoding="ascii")
    (evidence/"baseline-main.txt").write_text(BASE+"\n",encoding="ascii")
    rows=[]
    def mark(label):
        rows.append({"label":label,"pass":True}); print("LOT04_WINDOWS "+label,flush=True)
        (evidence/"windows-orchestration.json").write_text(json.dumps(rows),encoding="utf-8")
    lab=Path(tempfile.mkdtemp(prefix="dc-lot04-dpapi-",dir=runner))
    group="DC-L04-"+secrets.token_hex(8)
    procs=[]
    stage="init"
    try:
        native=Path(os.environ["DC_NATIVE_MINGW_BIN"]).resolve(strict=True)
        require(native==Path(r"C:\msys64\mingw64\bin").resolve(strict=True),"NATIVE_ROOT_REFUSED")
        node=Path(shutil.which("node") or "").resolve(strict=True)
        tools=Path(os.environ["DC_BROWSER_TOOLS"]).resolve(strict=True)
        browserenv=dict(os.environ,PLAYWRIGHT_BROWSERS_PATH=str(tools/"browsers"))
        chrome=Path(subprocess.check_output([str(node),"-e","console.log(require(process.argv[1]).chromium.executablePath())",str(tools/"node_modules"/"playwright-core")],env=browserenv,text=True,timeout=20).strip()).resolve(strict=True)
        require(chrome.is_relative_to(tools),"CHROMIUM_PATH_REFUSED")
        exe=Path(sys.executable).resolve(strict=True)
        # Scope network policy to the exact runtime programs on this disposable runner.
        stage="firewall"
        require(ps("if (@(Get-NetFirewallProfile | Where-Object { -not $_.Enabled }).Count -ne 0) { throw 'FIREWALL_DISABLED' }; 'ENABLED'")=="ENABLED","FIREWALL_NOT_ENABLED")
        programs=sorted({str(exe),str(Path(sys.base_prefix)/"python.exe"),str(node),str(chrome)})
        for i,program in enumerate(programs):
            require(Path(program).is_file(),"RUNTIME_PROGRAM_MISSING")
            q=program.replace("'","''")
            ps(f"$ErrorActionPreference='Stop'; New-NetFirewallRule -DisplayName '{group}-{i}' -Group '{group}' -Direction Outbound -Action Block -Enabled True -Profile Any -Program '{q}' -RemoteAddress @('0.0.0.0-126.255.255.255','128.0.0.0-255.255.255.255','::/0') | Out-Null")
        require(int(ps(f"@(Get-NetFirewallRule -Group '{group}' | Where-Object {{ $_.Enabled -eq 'True' -and $_.Action -eq 'Block' }}).Count"))==len(programs),"FIREWALL_RULE_COUNT")
        mark("runtime program non-loopback outbound rules installed")
        stage="environment"
        keep={"SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","SYSTEMDRIVE","RUNNER_TEMP","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PUBLIC","HOMEDRIVE","HOMEPATH"}
        env={k:v for k,v in os.environ.items() if k.upper() in keep}
        for key in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP","DIGITALCROWN_USER_DATA_DIR","DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_LOG_DIR","DIGITALCROWN_RUNTIME_DIR"):
            dest=lab/key.lower();dest.mkdir();env[key]=str(dest)
        media=lab/"rehearsal-media";media.mkdir()
        empty=lab/"empty-rehearsal.env";empty.touch()
        win=Path(os.environ["SystemRoot"])
        env.update(PATH=os.pathsep.join(map(str,[native,exe.parent,Path(sys.base_prefix),node.parent,win/"System32",win])),
            GITHUB_ACTIONS="true",ENVIRONMENT="e2e_install_rehearsal",DC_LAB_ROOT=str(lab),DC_EVIDENCE=str(evidence),DC_PYTHON=str(exe),
            DC_NATIVE_MINGW_BIN=str(native),WEASYPRINT_DLL_DIRECTORIES=str(native),MAGIC=str(native.parent/"share"/"misc"/"magic.mgc"),
            DC_BROWSER_TOOLS=str(tools),PLAYWRIGHT_BROWSERS_PATH=str(tools/"browsers"),DC_CHROME=str(chrome),
            DIGITALCROWN_ENV_FILE=str(empty),DIGITALCROWN_ISOLATED_RUNTIME="true",DIGITALCROWN_INSTANCE_ID=secrets.token_hex(16),
            DATABASE_URL=f"sqlite:///{lab/'fresh-rehearsal.db'}",MEDIA_ROOT=str(media),
            SECRET_KEY=secrets.token_hex(32),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),SQLCIPHER_KEY_HEX=secrets.token_hex(32),MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),
            DC_SYNTH_PASSWORD=secrets.token_urlsafe(24),SUPERADMIN_EMAIL="ci-platform-admin@example.com",
            TELEMETRY_ENABLED="false",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_DATASETS_OFFLINE="1",
            GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="",
            ALLOWED_ORIGINS="https://digitalcrown.local:8005",STATION_HANDOFF_PUBLIC_ORIGIN="https://digitalcrown.local:8005",
            VITE_API_URL="https://digitalcrown.local:8005",VITE_ENABLE_HTTPS="false",__VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS="digitalcrown.local",
            PYTHONDONTWRITEBYTECODE="1")
        bootstrap="import os,runpy; handle=os.add_dll_directory(os.environ['DC_NATIVE_MINGW_BIN']); "
        fp=subprocess.check_output([str(exe),"-B","-c",bootstrap+"from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],cwd=ROOT,env=env,text=True,timeout=20).strip().splitlines()[-1]
        require(len(fp)==64,"DB_FINGERPRINT");env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=fp
        stage="native-dpapi"
        probe="from backend.services.patient_companion_key_protection import protect_os_bound,unprotect_os_bound; import secrets; p=secrets.token_bytes(32); c=protect_os_bound(p); assert p not in c and unprotect_os_bound(c)==p; print('DPAPI_NATIVE_PASS')"
        child_run([str(exe),"-B","-c",bootstrap+probe],env,lab/"dpapi.log")
        require("DPAPI_NATIVE_PASS" in (lab/"dpapi.log").read_text(errors="replace"),"DPAPI_PROBE_MISSING");mark("native CryptProtectData and CryptUnprotectData")
        stage="sqlcipher"
        child_run([str(exe),"-B","-c",bootstrap+"runpy.run_module('backend.scripts.ci_fresh_backend_rehearsal',run_name='__main__')"],env,lab/"baseline.log",300)
        child_run([str(exe),"-B","-c",bootstrap+"import sys; sys.argv=['seed','seed']; runpy.run_module('backend.scripts.ci_v15_lot01_stock_seed',run_name='__main__')"],env,lab/"seed.log")
        require((lab/"fresh-rehearsal.db").is_file() and (lab/"fresh-rehearsal.db").open("rb").read(16)!=b"SQLite format 3\x00","SQLCIPHER_HEADER_REFUSED");mark("fresh encrypted SQLCipher and synthetic seed")
        stage="tls"
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"digitalcrown.local")]);now=datetime.datetime.now(datetime.timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=1)).not_valid_after(now+datetime.timedelta(hours=2)).add_extension(x509.SubjectAlternativeName([x509.DNSName("digitalcrown.local")]),False).sign(key,hashes.SHA256()))
        (lab/"tls.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        (lab/"tls.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        env["DC_TLS_SPKI"]=base64.b64encode(hashlib.sha256(key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
        stage="runtime"
        def start(args,cwd,log):
            stream=log.open("wb")
            try: p=subprocess.Popen(args,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
            finally: stream.close()
            procs.append(p);return p
        backend=start([str(exe),"-B","-c",bootstrap+"import uvicorn; uvicorn.run('backend.main:app',host='127.0.0.1',port=8008)"],ROOT,lab/"backend.log")
        dist=ROOT/"frontend/dist-rehearsal"
        require((dist/"index.html").is_file() and json.loads((dist/"build-manifest.json").read_text())["commit"]==head,"FRONTEND_BUILD_HEAD_MISMATCH")
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for url in ("http://127.0.0.1:8008/api/health",):
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                require(backend.poll() is None,"RUNTIME_EXITED")
                try:
                    with opener.open(url,timeout=2) as response:
                        if response.status==200: break
                except OSError: pass
                time.sleep(1)
            else: raise RuntimeError("RUNTIME_HEALTH_TIMEOUT")
        mark("actual FastAPI loopback health and exact built frontend")
        stage="browser"
        child_run([str(node),str(ROOT/"frontend/scripts/ci-v15-lot04-j1-windows-dpapi.mjs")],env,lab/"browser.log",420)
        mark("real Companion browser journey")
        stage="oracle"
        oracle=r"""import json,base64
from backend import database
from backend.models_patient_companion import PatientCompanionCabinetRemoteKey as Key,PatientCompanionRemoteKeyset as Keyset
from backend.services.patient_companion_remote_keys import load_cabinet_private_jwk
from backend.services.patient_companion_key_protection import unprotect_os_bound
assert database.engine.dialect.driver=='pysqlcipher'
with database.SessionLocal() as db:
    keys=db.query(Key).filter_by(status='ACTIVE').all()
    assert len(keys)==2 and {k.key_use for k in keys}=={'sig','enc'}
    for k in keys:
        raw=base64.urlsafe_b64decode(k.protected_private_jwk_b64)
        private=load_cabinet_private_jwk(k); public=json.loads(k.public_jwk_json)
        assert 'd' in private and 'd' not in public and all(private[x]==public[x] for x in ('x','y','crv','kty'))
        assert private['d'].encode() not in raw
        bad=bytearray(raw);bad[len(bad)//2]^=1
        try: unprotect_os_bound(bytes(bad))
        except (OSError,ValueError): pass
        else: raise AssertionError('tampered DPAPI blob accepted')
    sets=db.query(Keyset).filter_by(status='ACTIVE').all()
    assert len(sets)==1
    for field in ('patient_signing_public_jwk_json','patient_encryption_public_jwk_json'):
        assert 'd' not in json.loads(getattr(sets[0],field))
print('DPAPI_PERSISTED_ORACLE_PASS')
"""
        child_run([str(exe),"-B","-c",bootstrap+oracle],env,lab/"oracle.log")
        require("DPAPI_PERSISTED_ORACLE_PASS" in (lab/"oracle.log").read_text(errors="replace"),"ORACLE_MISSING")
        mark("independent SQLCipher persisted DPAPI two keys, public-only patient keys and tamper denial")
    except BaseException as exc:
        (evidence/"failure.json").write_text(json.dumps({"stage":stage,"errorType":type(exc).__name__}),encoding="utf-8")
        print("LOT04_WINDOWS_FAILED stage="+stage+" type="+type(exc).__name__,flush=True)
        raise RuntimeError("WINDOWS_LAB_FAILED") from None
    finally:
        # Kill only the processes created here, and their child trees.
        cleanup=True
        for p in reversed(procs):
            if p.poll() is None:
                subprocess.run(["taskkill.exe","/PID",str(p.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
                try: p.wait(timeout=15)
                except subprocess.TimeoutExpired: cleanup=False
        try:
            ps(f"Get-NetFirewallRule -Group '{group}' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction Stop")
            cleanup=cleanup and ps(f"@(Get-NetFirewallRule -Group '{group}' -ErrorAction SilentlyContinue).Count")=="0"
        except Exception: cleanup=False
        try: shutil.rmtree(lab)
        except Exception: cleanup=False
        (evidence/"cleanup.json").write_text(json.dumps({"pass":cleanup and not lab.exists()}),encoding="utf-8")
        require(cleanup and not lab.exists(),"LAB_CLEANUP_FAILED")
        print("LOT04_WINDOWS_CLEANUP_PASS",flush=True)

if __name__=="__main__": main()
