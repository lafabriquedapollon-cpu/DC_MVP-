"""CI-only installed PE entry for D5. Not the Digital Crown release launcher."""
import csv
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

def require(ok, marker):
    if not ok:raise RuntimeError(marker)

def main():
    # Refuse before importing the application, creating a DB or starting a listener.
    require(os.name=="nt" and getattr(sys,"frozen",False) and sys.argv[1:]==["--runtime"],"D5_R8_FROZEN_ONLY")
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
            and os.environ.get("GITHUB_REPOSITORY")=="lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF_NAME")=="qualification/lot07-d5-r1-20261215"
            and os.environ.get("DC_D5_INSTALLED")=="1" and os.environ.get("DC_D5_R3")=="1"
            and os.environ.get("DC_D5_ALT03")=="1" and os.environ.get("ENVIRONMENT")=="test","D5_R8_CI_ONLY")
    head=os.environ["GITHUB_SHA"];require(re.fullmatch("[a-f0-9]{40}",head),"D5_R8_HEAD")
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    exe=Path(sys.executable).resolve(strict=True)
    internal=Path(sys._MEIPASS).resolve(strict=True)
    require(runner.name=="work" and runner.parent.name.startswith("dc-d5-integrated-") and runner.parent.parent==Path(os.environ["PUBLIC"]).resolve(strict=True),"D5_R8_STAGE")
    require(exe.name=="dc_d5_rehearsal.exe" and exe.parent.name=="installed"
            and exe.parent.parent.parent==runner and exe.parent.parent.name.startswith("dc-installer-rehearsal-")
            and internal==exe.parent/"_internal","D5_R8_INSTALL_PATH")
    require(root.parent==runner and root.name.startswith("dc-r6auth.") and not (root/"r6-fresh.db").exists()
            and os.environ.get("DATABASE_URL")=="sqlite:///"+str(root/"r6-fresh.db")
            and os.environ.get("DIGITALCROWN_ENV_FILE")==str(root/"empty.env")
            and (root/"empty.env").read_bytes()==b"","D5_R8_ISOLATED_DB")
    system=Path(os.environ["SystemRoot"])/"System32"
    setdir=ctypes.windll.kernel32.SetDllDirectoryW
    setdir.argtypes=[ctypes.c_wchar_p];setdir.restype=ctypes.c_int
    require(setdir(None),"D5_R8_EXTERNAL_DLL_RESET")
    try:who=next(csv.reader([subprocess.check_output([str(system/"whoami.exe"),"/user","/fo","csv","/nh"],text=True).strip()]))
    finally:require(setdir(str(internal)),"D5_R8_INTERNAL_DLL_RESTORE")
    require(len(who)==2 and who[1]==os.environ.get("DC_D5_STANDARD_SID") and not ctypes.windll.shell32.IsUserAnAdmin(),"D5_R8_STANDARD_TOKEN")
    require(not any((internal/p).exists() for p in ("backend/.env","backend/.env.local","backend/ai_models","backend/static/uploads")),"D5_R8_FORBIDDEN_PAYLOAD")
    manifest=json.loads((internal/"desktop-assets.json").read_text(encoding="utf-8"))
    dist=internal/"frontend"/"dist"
    files={p.relative_to(dist).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in dist.rglob("*") if p.is_file()}
    require(manifest["sha"]==head and files==manifest["files"],"D5_R8_FRONTEND_HASH")
    from ci_r02_relocated_native_probe import verify,verify_single_ffi
    native=exe.parent/"native";verify(native);verify_single_ffi(True)
    dll=native/"bin"
    os.environ.update(PATH=os.pathsep.join([str(dll),str(system),os.environ["SystemRoot"]]),
                      MAGIC=str(native/"share"/"misc"/"magic.mgc"),WEASYPRINT_DLL_DIRECTORIES=str(dll))
    def guard(event,args):
        if event in ("socket.connect","socket.bind"):
            address=args[1]
            require(isinstance(address,tuple) and address[0] in ("127.0.0.1","::1"),"D5_R8_NONLOOPBACK_DENIED")
    sys.addaudithook(guard)
    with os.add_dll_directory(str(dll)):
        from backend.core.runtime_safety import database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        print("D5_R8_INSTALLED_PE_STANDARD_TOKEN_AND_ASSET_HASH_PASS",flush=True)
        # R6 lab route remains test-only; no change to the product registry/launcher.
        try:import lab.lot07_d5_authority_browser
        except SystemExit as e:
            if e.code!=0:raise
        else:raise RuntimeError("D5_R8_AUTHORITY_EXIT_REQUIRED")
        verify_single_ffi(True)

if __name__=="__main__":
    try:main()
    except Exception as e:
        marker=str(e)
        print("D5_R8_PE_FAILURE type="+type(e).__name__+" marker="+(marker if re.fullmatch(r"D5_R8_[A-Z_]+",marker) else "unidentified"),flush=True)
        raise SystemExit(1) from None
