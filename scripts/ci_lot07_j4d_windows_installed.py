"""J4-D R15 Windows-hosted nonclinical installation using existing R02 primitives.
No private profiles, clinical activation, release binary or scientific FUE claim.
"""
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_r02_backend_rehearsal_harness as harness
from ci_r02_backend_rehearsal_harness import child_env, run, require
from ci_r02_windows_desktop import stage_assets as original_stage_assets
from ci_lot07_j4d_desktop_assets import stage_assets as r15_stage_assets
from ci_r02_installer_rehearsal import installed_bundle, directory_inventory, assert_directory_inventory
from ci_r02_windows_desktop import desktop_cycle
from ci_j5_03c_asset_exclusion import scan as scan_unadmitted_assets

def main():
    repo = Path(__file__).resolve().parents[1]
    branch = "qualification/lot07-j4d-r15-windows-20261214"
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF") == "refs/heads/" + branch
            and os.environ.get("GITHUB_REF_NAME") == branch, "R15_WINDOWS_SCOPE_REFUSED")
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, timeout=20).strip()
    require(head == os.environ.get("GITHUB_SHA"), "R15_HEAD_MISMATCH")
    require(len(sys.argv) == 1, "R15_ARGUMENTS_REFUSED")
    lab = Path(sys.prefix).resolve(strict=True)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(lab.parent == runner and lab.name.startswith("dc-full-deps-"), "R15_LAB_REFUSED")
    for name in ("steiner_protocol_profile_v1.json", "tweed_merrifield_protocol_profile_v1.json"):
        require(not (repo / "backend" / "data" / "cephalometry" / name).exists(), "PRIVATE_PROFILE_REFUSED")
    # Explicit branch-local staging adapter; preserve all downstream R02 oracles.
    require(harness.stage_assets is original_stage_assets, "R15_ASSET_ADAPTER_REFUSED")
    harness.stage_assets = r15_stage_assets
    try:
        harness.main()
    finally:
        harness.stage_assets = original_stage_assets
    bundle = lab / "dist" / "dc_backend_rehearsal"
    scan_unadmitted_assets(bundle)
    # Preserve the pre-install synthetic evidence in the disposable lab; upload
    # only the subsequent evidence produced by the real installed PE.
    previous = runner / "dc-packaged-desktop-evidence"
    require(previous.is_dir() and not previous.is_symlink(), "R15_PRIOR_EVIDENCE_MISSING")
    shutil.move(str(previous), str(lab / "pre-install-evidence"))
    with installed_bundle(bundle, runner, negative=True) as installed:
        scan_unadmitted_assets(installed)
        dirs = directory_inventory(installed)
        exe = installed / "dc_backend_rehearsal.exe"
        with tempfile.TemporaryDirectory(prefix="dc-backend-rehearsal-", dir=runner) as tmp:
            root = Path(tmp).resolve(strict=True)
            env = child_env(root, lab)
            env.update(DC_INSTALLER_REHEARSAL="true", DC_DESKTOP_HEAD=head,
                       DC_SYNTH_PASSWORD=secrets.token_urlsafe(24), ALLOWED_ORIGINS="http://127.0.0.1:8008")
            run([str(exe), "desktop-init"], env, root, "R02_BACKEND_FROZEN_DESKTOP-INIT_PASS", 180)
            desktop_cycle(repo, root, exe, env)
            assert_directory_inventory(installed, dirs)
        require(not root.exists(), "R15_DATA_RESIDUE")
        print("J4D_R15_WINDOWS_INSTALLED_DESKTOP_PASS SYNTHETIC_ONLY", flush=True)
    print("J4D_R15_WINDOWS_UNINSTALL_CLEAN_PASS", flush=True)

if __name__ == "__main__":
    main()
