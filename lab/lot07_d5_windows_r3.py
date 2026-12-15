"""Run existing R6 authority harness using qualified Windows source dependencies.
Only synthetic disposable hosted runner; no installation, release or physical test."""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import secrets
import subprocess
import csv
import ctypes
import json
import hashlib


def standard_identity():
    sid=os.environ.get('DC_D5_STANDARD_SID')
    if not sid:return False
    exe=Path(os.environ['SystemRoot'])/'System32'/'whoami.exe'
    row=next(csv.reader([subprocess.check_output([str(exe),'/user','/fo','csv','/nh'],text=True).strip()]))
    assert len(row)==2 and row[1]==sid and not ctypes.windll.shell32.IsUserAnAdmin(), 'D5_STANDARD_TOKEN_REQUIRED'
    return True


def staged_scope(repo,runner,lab):
    assert standard_identity()
    stage=runner.parent
    assert stage.parent==Path(os.environ['PUBLIC']).resolve(strict=True) and stage.name.startswith('dc-d5-integrated-')
    assert runner.name=='work' and repo==stage/'code' and lab.parent==stage
    manifest=json.loads((repo/'d5-source-manifest.json').read_text(encoding='utf-8-sig'))
    assert manifest['head']==os.environ['GITHUB_SHA'] and len(manifest['files'])>400
    for item in manifest['files']:
        rel=Path(item['path'])
        assert not rel.is_absolute() and '..' not in rel.parts
        f=repo/rel
        assert f.is_file() and not f.is_symlink() and hashlib.sha256(f.read_bytes()).hexdigest()==item['sha256'].lower()
    print('D5_R7_STAGED_SOURCE_AND_STANDARD_TOKEN_PASS',flush=True)

def main():
    repo=Path(__file__).resolve().parents[1]
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    head=os.environ["GITHUB_SHA"]
    assert os.name=="nt" and os.environ["GITHUB_ACTIONS"]=="true" and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
    assert os.environ["GITHUB_REPOSITORY"]=="lafabriquedapollon-cpu/DC_MVP-" and os.environ["GITHUB_REF_NAME"]=="qualification/lot07-d5-r1-20261215"
    assert lab.name.startswith("dc-full-deps-")
    if os.environ.get("DC_D5_STANDARD_SID"):staged_scope(repo,runner,lab)
    else:
        assert lab.parent==runner
        assert subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()==head
    assert not any((repo/x).exists() for x in (".env",".env.local","backend/.env","backend/.env.local"))
    evidence=runner/"d5-r3-evidence";evidence.mkdir()
    sys.path.insert(0,str(repo))
    sys.path.insert(0,str(repo/"scripts"))
    from ci_r02_relocated_native_probe import verify
    native=lab/"native-bundle";verify(native)
    dll=native/"bin"
    # Keep only runtime necessities; no CI credentials or private config.
    keep={"SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","PROCESSOR_ARCHITECTURE",
          "NUMBER_OF_PROCESSORS","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PUBLIC","PLAYWRIGHT_BROWSERS_PATH","DC_D5_STANDARD_SID"}
    env={k:v for k,v in os.environ.items() if k.upper() in keep}
    with tempfile.TemporaryDirectory(prefix="dc-r6auth.",dir=runner) as tmp:
        root=Path(tmp)
        for d in ("media","home","config","appdata","localappdata","temp"):(root/d).mkdir()
        empty=root/"empty.env";empty.touch()
        env.update(GITHUB_ACTIONS="true",GITHUB_SHA=head,RUNNER_TEMP=str(runner),DC_LAB_ROOT=str(root),
                   DC_EVIDENCE=str(evidence),DC_D5_ALT03="1",DC_D5_R3="1",
                   ENVIRONMENT="test",SUPERADMIN_EMAIL="ci-platform-admin@example.invalid",
                   ALLOWED_ORIGINS="http://127.0.0.1:5173",DATABASE_URL="sqlite:///"+str(root/"r6-fresh.db"),
                   DIGITALCROWN_ISOLATED_RUNTIME="true",TELEMETRY_ENABLED="false",
                   HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_DATASETS_OFFLINE="1",
                   DIGITALCROWN_ENV_FILE=str(empty),MEDIA_ROOT=str(root/"media"),
                   HOME=str(root/"home"),USERPROFILE=str(root/"home"),APPDATA=str(root/"appdata"),
                   LOCALAPPDATA=str(root/"localappdata"),TEMP=str(root/"temp"),TMP=str(root/"temp"),
                   DIGITALCROWN_USER_DATA_DIR=str(root/"home"),DIGITALCROWN_CONFIG_DIR=str(root/"config"),
                   DIGITALCROWN_LOG_DIR=str(root/"home"),DIGITALCROWN_RUNTIME_DIR=str(root/"temp"),
                   GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",PATIENT_COMPANION_RELAY_URL="",
                   PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="",PATH=os.pathsep.join([str(dll),str(Path(os.environ["SystemRoot"])/"System32"),os.environ["SystemRoot"]]),
                   MAGIC=str(native/"share"/"misc"/"magic.mgc"),WEASYPRINT_DLL_DIRECTORIES=str(dll))
        for key in ("SECRET_KEY","CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","MOBILE_PAIRING_KEY_HEX"):env[key]=secrets.token_hex(32)
        # The DB-owning process must exit before the supervisor removes its
        # synthetic directory. SQLAlchemy/SQLCipher/native finalizers may hold
        # Windows file handles beyond engine.dispose() in the same interpreter.
        installed=os.environ.get("DC_D5_INSTALLED_EXE")
        if installed:
            exe=Path(installed).resolve(strict=True)
            assert standard_identity() and exe.name=="dc_d5_rehearsal.exe"
            assert exe.parent.name=="installed" and exe.parent.parent.parent==runner
            assert exe.parent.parent.name.startswith("dc-installer-rehearsal-")
            interpreter=Path(sys._base_executable).resolve(strict=True)
            assert interpreter==Path(sys.base_prefix,"python.exe").resolve(strict=True)
            assert sys.version_info[:3]==(3,12,10)
            env.update(DC_D5_INSTALLED="1",DC_D5_BASE_PYTHON=str(interpreter),
                       DC_D5_BASE_PYTHON_SHA256=hashlib.sha256(interpreter.read_bytes()).hexdigest(),
                       GITHUB_REPOSITORY="lafabriquedapollon-cpu/DC_MVP-",
                       GITHUB_REF_NAME="qualification/lot07-d5-r1-20261215",RUNNER_ENVIRONMENT="github-hosted")
            command=[str(exe),"--runtime"]
        else:command=[sys.executable,"-I","-B",str(Path(__file__).resolve()),"--runtime"]
        proc=subprocess.Popen(command,env=env,cwd=root if installed else repo,
                              stdin=subprocess.DEVNULL,close_fds=True)
        try:
            rc=proc.wait(timeout=300)
        except subprocess.TimeoutExpired:
            # Only the exact owned child tree, never unrelated host processes.
            subprocess.run([str(Path(os.environ["SystemRoot"])/"System32"/"taskkill.exe"),
                            "/PID",str(proc.pid),"/T","/F"],check=True,timeout=30,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            proc.wait(timeout=20)
            raise RuntimeError("D5_R3_OWNED_RUNTIME_TIMEOUT")
    assert not root.exists()
    print("D5_R3_SYNTHETIC_DATA_CLEANUP_PASS",flush=True)
    if rc:raise SystemExit(rc)

def runtime():
    repo=Path(__file__).resolve().parents[1]
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    assert os.name=="nt" and os.environ["GITHUB_ACTIONS"]=="true"
    assert os.environ["DC_D5_R3"]=="1" and os.environ["DC_D5_ALT03"]=="1"
    assert root.parent==runner and root.name.startswith("dc-r6auth.")
    assert lab.name.startswith("dc-full-deps-")
    if os.environ.get("DC_D5_STANDARD_SID"):
        staged_scope(repo,runner,lab)
        print("D5_R7_RUNTIME_STANDARD_TOKEN_PASS",flush=True)
    else:assert lab.parent==runner
    assert os.environ["DATABASE_URL"]=="sqlite:///"+str(root/"r6-fresh.db")
    assert not (root/"r6-fresh.db").exists()
    sys.path.insert(0,str(repo))
    dll=lab/"native-bundle"/"bin"
    with os.add_dll_directory(str(dll)):
        from backend.core.runtime_safety import database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        def guard(event,args):
            if event in ("socket.connect","socket.bind"):
                address=args[1]
                if not isinstance(address,tuple) or address[0] not in ("127.0.0.1","::1"):
                    raise RuntimeError("D5_R3_NONLOOPBACK_DENIED")
        sys.addaudithook(guard)
        from backend.scripts.ci_v15_lot04_latin_fonts import provision
        provision()
        try:runpy.run_path(str(repo/"lab"/"lot07_d5_authority_browser.py"),run_name="__main__")
        except SystemExit as e:
            if e.code!=0:raise

if __name__=="__main__":
    if sys.argv[1:]==["--runtime"]:runtime()
    elif not sys.argv[1:]:main()
    else:raise SystemExit("D5_R3_ARGUMENTS_REFUSED")
