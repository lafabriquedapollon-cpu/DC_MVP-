"""Install, execute and uninstall D5 as a real standard Windows user."""
import json
import os
from pathlib import Path
import subprocess
import sys

def main():
    repo=Path(__file__).resolve().parents[1]
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    sys.path.insert(0,str(repo/"scripts"))
    sys.path.insert(0,str(repo/"lab"))
    from lot07_d5_windows_r3 import staged_scope
    staged_scope(repo,runner,lab)
    from ci_r02_installer_rehearsal import installed_bundle,directory_inventory,assert_directory_inventory
    bundle=Path(os.environ["DC_D5_INSTALLED_BUNDLE"]).resolve(strict=True)
    assert bundle==runner/"bundle"
    # Genuine Inno installation, including scope and overwrite negatives, as R02.
    with installed_bundle(bundle,runner,negative=True) as installed:
        dirs=directory_inventory(installed)
        exe=installed/"dc_d5_rehearsal.exe"
        refused=subprocess.run([str(exe),"--runtime"],env={**os.environ,"GITHUB_ACTIONS":"false"},
                               cwd=runner,stdin=subprocess.DEVNULL,capture_output=True,timeout=60)
        assert refused.returncode!=0 and b"D5_R8_CI_ONLY" in refused.stdout
        print("D5_R8_NON_CI_START_REFUSED",flush=True)
        env=dict(os.environ,DC_D5_INSTALLED_EXE=str(exe))
        subprocess.run([sys.executable,"-I","-B",str(repo/"lab"/"lot07_d5_windows_r3.py")],env=env,cwd=repo,stdin=subprocess.DEVNULL,check=True,timeout=420)
        assert_directory_inventory(installed,dirs)
    (runner/"d5-installed-closeout.json").write_text(json.dumps({"head":os.environ["GITHUB_SHA"],"uninstall":True,"immutable":True,"clinicalAuthority":False,"physical":False}),encoding="utf-8")
    print("D5_R8_INSTALLED_REPLAY_AND_UNINSTALL_PASS",flush=True)

if __name__=="__main__":main()
