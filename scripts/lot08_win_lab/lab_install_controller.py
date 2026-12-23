"""Run the installed candidate on a disposable hosted runner, once built."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

from lab_scope import REPO, REF, SOURCE_HEAD, TREE, need, ordinary

MARKERS = {
    ("off","check"): "LAB_FUE_OFF_PASS",
    ("on","prepare"): "LAB_FUE_FIXTURE_READY",
    ("on","check"): "LAB_FUE_ON_PASS",
    ("on","restart"): "LAB_FUE_RESTART_PASS",
}

def run_git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],text=True,timeout=20).strip()

def check_exact_markers(returncode, output, expected):
    if returncode!=0:
        return False
    observed=[line.strip() for line in output.splitlines() if line.startswith("LAB_FUE_")]
    return observed==[expected]

def main():
    need(sys.platform=="win32" and os.getenv("GITHUB_ACTIONS")=="true"
         and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and os.getenv("GITHUB_REPOSITORY")==REPO
         and os.getenv("GITHUB_REF")==REF and not sys.argv[1:],"LAB_CONTROLLER_SCOPE_REFUSED")
    repo = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    head = run_git(repo,"rev-parse","HEAD")
    need(head==os.environ["GITHUB_SHA"],"LAB_CONTROLLER_HEAD_MISMATCH")
    need(run_git(repo,"status","--porcelain","--untracked-files=all")=="","LAB_DIRTY_CHECKOUT")
    need(run_git(repo,"merge-base",SOURCE_HEAD,head)==SOURCE_HEAD,"LAB_SOURCE_ANCESTRY_REFUSED")
    permitted={"scripts/lot08_win_lab/"+s for s in ("lab_scope.py","lab_entry.py","lab_cases.py",
                       "lab_install_controller.py","lab_build.py","lab_native_archive.py","test_lab_scope.py")}
    permitted.update({".github/workflows/lot08-windows-installed-qa.yml", ".github/workflows/lot08-windows-native-qa.yml"})
    changed=set(run_git(repo,"diff","--name-only",SOURCE_HEAD,head).splitlines())
    need(changed<=permitted,"LAB_UNAPPROVED_PRODUCT_DIFF")
    # This evidence folder is synthesized under the hosted runner, never on a real machine.
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-lot08-") and ordinary(lab),"LAB_BUILD_ROOT_REFUSED")
    bundle=lab/"dist"/"dc-lot08-lab"
    need(ordinary(bundle) and bundle==bundle.resolve(),"LAB_BUNDLE_MISSING")
    need(ordinary(bundle/"dc-lot08-lab.exe",file=True),"LAB_PE_MISSING")
    # Import the existing installer primitive from the checked-out source, unchanged.
    sys.path.insert(0,str(repo/"scripts"))
    from ci_r02_installer_rehearsal import installed_bundle
    token=secrets.token_hex(16)
    root=runner/("dc-lot08-"+token)
    root.mkdir(exist_ok=False)
    try:
        (root/"lab.json").write_text(json.dumps({"session":token,"checked_sha":head,
                "candidate_sha":SOURCE_HEAD,"product_tree":TREE}),encoding="ascii")
        keys=("SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","COMPUTERNAME",
              "GITHUB_ACTIONS","RUNNER_ENVIRONMENT","GITHUB_REPOSITORY","GITHUB_REF","GITHUB_SHA","RUNNER_TEMP")
        common={k:os.environ[k] for k in keys if k in os.environ}
        common.update(DC_LOT08_LAB_ROOT=str(root),DC_LOT08_LAB_SESSION=token)
        for mode in ("off","on"):
            profile=root/mode
            profile.mkdir(exist_ok=False)
            for name in ("blank.env",".queue-synthetic-only"):
                (profile/name).touch(exist_ok=False)
        lab_secrets = {mode:{key:secrets.token_hex(32) for key in
                    ("DC_LAB_SESSION_SECRET","DC_LAB_CIPHER_SEED","DC_LAB_FIXTURE_SECRET")} for mode in ("off","on")}
        with installed_bundle(bundle,runner,negative=True) as installed:
            exe=installed/"dc-lot08-lab.exe"
            for (mode,stage), marker in MARKERS.items():
                profile=root/mode
                env=dict(common, **lab_secrets[mode], TEMP=str(profile),TMP=str(profile))
                result=subprocess.run([str(exe),mode,stage],env=env,cwd=profile,stdin=subprocess.DEVNULL,
                       capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=240)
                if result.returncode:
                    markers = set(re.findall(r"(?m)^(?:[A-Za-z_.]+\.)?([A-Za-z][A-Za-z0-9]*(?:Error|Exception)):",
                                             result.stderr))
                    for label in sorted(markers):
                        print("LAB_FAILURE_TYPE "+label,flush=True)
                    missing = re.findall(r"(?m)^ModuleNotFoundError: No module named [\\x27\\x22]([A-Za-z0-9_.]+)[\\x27\\x22]", result.stderr)
                    for module in sorted(set(missing)):
                        print("LAB_MISSING_MODULE "+module,flush=True)
                # Raw console output can contain test process state; publish only known exact markers.
                need(check_exact_markers(result.returncode, result.stdout, marker),
                     "LAB_INSTALLED_PHASE_FAILED_"+mode.upper()+"_"+stage.upper())
                print(marker+" CONFIRMED",flush=True)
        print("LAB_INSTALLER_UNINSTALL_COMPLETED",flush=True)
    finally:
        need(ordinary(root) and root==runner/("dc-lot08-"+token),"LAB_CLEANUP_ROOT_REFUSED")
        shutil.rmtree(root)
        need(not root.exists(),"LAB_PROFILE_RESIDUE")
    print("LAB_PROFILES_CLEANED",flush=True)

if __name__=="__main__":
    main()
