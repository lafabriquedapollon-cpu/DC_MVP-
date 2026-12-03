"""Windows J4 LAB campaign, isolated roots and no inherited cabinet configuration."""
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

CASES = {
    "crash": ("ci_v15_lot04_j4b2_persistence", "J4B2", 7),
    "restore": ("ci_v15_lot04_j4b4_restore", "J4B4", 9),
    "context": ("ci_v15_lot04_j4b5_context_qualification", "J4B5", 10),
    "filesystem": ("ci_v15_lot04_j4_windows_integration", "J4W1", 7),
}

def run(env, root, module, prefix=None, count=None):
    result = subprocess.run([sys.executable, "-B", "-m", "backend.scripts."+module],
                            cwd=Path(__file__).resolve().parents[2], env=env,
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=420)
    # Emit only controlled evidence and traceback identifiers, never raw
    # exception messages which could include ephemeral credentials.
    markers = []
    for line in result.stdout.splitlines():
        if re.fullmatch(r"(?:J4[A-Z0-9_]+_PASS|FRESH_SQLCIPHER_BASELINE_PASS tables=\d+ revision=neo\d+ users=0 patients=0|RESTORED_DB_MEDIA_RECEIPTS_PASS|FASTAPI_IMPORT_PASS|OPERATOR_BASELINE_METADATA_PASS)",line):
            print(line,flush=True)
            markers.append(line)
    if result.returncode:
        for line in result.stderr.splitlines():
            m = re.search(r'File "[^"]*?[\\/](backend[\\/][^"]+)", line (\d+), in ([\w<>]+)',line)
            if m:
                print("TRACE",m[1],m[2],m[3],flush=True)
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception):",line):
                print("ERROR_TYPE",line.split(":",1)[0],flush=True)
            if line.startswith("ModuleNotFoundError:"):
                m=re.fullmatch(r"ModuleNotFoundError: No module named '([\w.]+)'",line)
                if m:
                    print("MISSING_MODULE",m[1],flush=True)
        raise RuntimeError("LAB_CASE_FAILED "+module+" rc="+str(result.returncode))
    if prefix:
        found = [m for m in markers if m.startswith(prefix+"_") and m.endswith("_PASS")]
        assert len(found)==count and len(set(found))==count
    return markers

def main():
    assert os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true"
    label=sys.argv[1]
    module,prefix,count=CASES[label]
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j4w1-"+label+"-",dir=base))
    try:
        empty=root/"empty.env"
        empty.touch(exist_ok=False)
        home=root/"home"
        media=root/"rehearsal-media"
        for p in (home,media,home/"config",home/"data",home/"runtime"):
            p.mkdir()
        keep=("SystemRoot","WINDIR","SystemDrive","PATH","PATHEXT","COMSPEC")
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update({k:str(home) for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP",
                   "DIGITALCROWN_USER_DATA_DIR","DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_LOG_DIR",
                   "DIGITALCROWN_RUNTIME_DIR")})
        env.update(GITHUB_ACTIONS="true",RUNNER_TEMP=str(base),DC_LAB_ROOT=str(root),
                   DC_BUILT_REHEARSAL="true", ENVIRONMENT="e2e_install_rehearsal",
                   DIGITALCROWN_ENV_FILE=str(empty), DIGITALCROWN_ISOLATED_RUNTIME="true",
                   TELEMETRY_ENABLED="false",SUPERADMIN_EMAIL="ci-platform-admin@example.com",
                   ALLOWED_ORIGINS="http://127.0.0.1:5173",
                   DATABASE_URL=f"sqlite:///{root/'fresh-rehearsal.db'}",MEDIA_ROOT=str(media),
                   SECRET_KEY=secrets.token_hex(32),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),
                   SQLCIPHER_KEY_HEX=secrets.token_hex(32),MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),
                   PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",PYTHONPATH=str(Path(__file__).resolve().parents[2]),
                   GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",
                   PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        result=subprocess.run([sys.executable,"-B","-c","import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],env=env,capture_output=True,text=True,timeout=60)
        assert result.returncode==0 and re.fullmatch(r"[a-f0-9]{64}",result.stdout.strip())
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=result.stdout.strip()
        baseline=run(env,root,"ci_fresh_backend_rehearsal")
        assert any(m.startswith("FRESH_SQLCIPHER_BASELINE_PASS") for m in baseline)
        run(env,root,module,prefix,count)
    finally:
        shutil.rmtree(root)
        assert not root.exists()
    print("J4W1_CASE_"+label.upper()+"_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    main()
