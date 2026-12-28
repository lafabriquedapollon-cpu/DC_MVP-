"""Review-only full R12 packaging recipe. No PyInstaller execution or authority.
Requires actual reviewed full-app launcher before rendering; no demo/probe substitute.
"""
from pathlib import PureWindowsPath
import re

PLATFORM_MODULES = (
    "platform_owner_google_candidate.py",
    "platform_first_start_controller_candidate.py",
    "platform_pending_first_start_ui_candidate.py",
    "platform_first_start_store_candidate.py",
)
BASE_TREE="06b74cfb1b1f9adf838c8c8c3f05739af20aac70"
REQUIRED_OBSERVED={"backend.main","backend.database","sqlcipher3.dbapi2","uvicorn"}
FULL_NAME="DigitalCrown"
PLATFORM_HIDDEN={"google.oauth2.id_token","google.auth.transport.requests",
                 "platform_owner_google_candidate","platform_first_start_controller_candidate",
                 "platform_pending_first_start_ui_candidate","platform_first_start_store_candidate","local_owner_admission_common",
                 "backend.core.oidc_independent_admission","backend.core.oidc_pending_practitioner_candidate",
                 "backend.core.oidc_fresh_clinical_bootstrap","backend.core.sqlite_alembic_baseline"}

def require(ok, reason):
    if not ok:raise ValueError(reason)

def _path(value):
    p=PureWindowsPath(value)
    require(p.is_absolute() and ".." not in p.parts and
            re.fullmatch(r"[A-Za-z]:\\[A-Za-z0-9 _.()\\-]+",str(p)), "BUILD_PATH")
    return str(p)

def render_spec(*, source, assets, asset_manifest, native_ffi, reviewed_full_launcher,
                platform_dir, observed_imports, locked_packages):
    # This renders a build candidate only; independent review must establish that
    # launcher is a real admitted positive path before invoking PyInstaller.
    # No caller-supplied approval, fixture or clinical runtime is accepted here.
    paths=tuple(map(_path,(source,assets,asset_manifest,native_ffi,reviewed_full_launcher,platform_dir)))
    src,dist,manifest,ffi,entry,plat=paths
    require(PureWindowsPath(entry).name=="digitalcrown_pending_owner_entry.py","PENDING_LAUNCHER_REQUIRED")
    require(REQUIRED_OBSERVED<=set(observed_imports),"ACTUAL_BACKEND_IMPORTS_REQUIRED")
    require(all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*",x) for x in observed_imports),"IMPORT_NAME")
    require(all(re.fullmatch(r"[A-Za-z0-9_.-]+",x) for x in locked_packages),"PACKAGE_NAME")
    datas=[(str(PureWindowsPath(src)/"backend/templates"),"backend/templates"),
           (dist,"frontend/dist"),(manifest,".")]
    hidden=sorted(set(observed_imports)|PLATFORM_HIDDEN)
    return (
      "from PyInstaller.utils.hooks import collect_data_files, copy_metadata\n"
      +"datas = "+repr(datas)+"\n"
      +"datas += collect_data_files('weasyprint') + collect_data_files('tzdata')\n"
      +"for package in "+repr(sorted(set(locked_packages)))+":\n    datas += copy_metadata(package)\n"
      +"a = Analysis("+repr([entry])+", pathex="+repr([src,plat])+", binaries="+repr([(ffi,".")])
      +", datas=datas, hiddenimports="+repr(hidden)
      +", excludes=['pytest','IPython','jupyter','matplotlib.tests'], noarchive=False)\n"
      +"pyz = PYZ(a.pure)\n"
      +"exe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='DigitalCrown',console=True,upx=False)\n"
      +"coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='DigitalCrown')\n"
    )

def invoke_build(*args, **kwargs):
    raise RuntimeError("REVIEWED_PENDING_LAUNCHER_AND_ADMISSION_REQUIRED")
