"""Build a backend-only Windows qualification PE; never a cabinet installer."""
from importlib import metadata
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

from lab_scope import REPO, REF, SOURCE_HEAD, TREE, need, ordinary

def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],timeout=25)

def snapshot(repo, dest):
    need(not dest.exists(),"LAB_STAGING_NOT_FRESH")
    need(SOURCE_HEAD==git(repo,"rev-parse",SOURCE_HEAD).decode().strip(),"LAB_CANDIDATE_HEAD_REQUIRED")
    raw=git(repo,"ls-tree","-rz",SOURCE_HEAD,"--","backend","dc_release_gate","relay","queue_core")
    rows={}
    for line in filter(None,raw.split(b"\0")):
        meta,name=line.split(b"\t",1)
        mode,kind,oid=meta.decode("ascii").split(" ")
        rel=PurePosixPath(name.decode("utf-8"))
        if "tests" in rel.parts or rel.name.startswith("test_"):
            continue
        if rel.suffix!=".py" and not (rel.as_posix().startswith("backend/templates/") and rel.suffix==".html"):
            continue
        need(re.fullmatch(r"[A-Za-z0-9_./-]+",rel.as_posix()) and not rel.is_absolute()
             and ".." not in rel.parts and mode in {"100644","100755"} and kind=="blob","LAB_UNSAFE_BLOB")
        rows[rel]=oid
    modules=sorted(".".join(x.with_suffix("").parts).removesuffix(".__init__")
                   for x in rows if x.parts[0]=="queue_core")
    need(len(modules)==19 and "queue_core.integration.desktop_mount" in modules,"LAB_QUEUE_MODULE_COUNT")
    need({PurePosixPath(x) for x in ("backend/main.py","relay/contract.py","dc_release_gate/__init__.py")}<=set(rows),
         "LAB_PRODUCT_ENTRYPOINTS_MISSING")
    dest.mkdir()
    for rel,oid in rows.items():
        p=dest.joinpath(*rel.parts)
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(git(repo,"cat-file","blob",oid))
    return modules

def clean_build_env(lab):
    keep=("SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","COMPUTERNAME")
    env={k:os.environ[k] for k in keep if k in os.environ}
    tmp=lab/"lab-build-temp"
    tmp.mkdir(exist_ok=False)
    system=Path(os.environ["SystemRoot"])
    env.update({k:str(tmp) for k in ("TEMP","TMP","HOME","USERPROFILE","APPDATA","LOCALAPPDATA")})
    env["PATH"]=os.pathsep.join(map(str,(lab/"Scripts",Path(sys.base_prefix),system/"System32",system)))
    env["PYINSTALLER_CONFIG_DIR"]=str(tmp/"pyinstaller")
    return env

def build():
    need(sys.platform=="win32" and os.getenv("GITHUB_ACTIONS")=="true" and
         os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and os.getenv("GITHUB_REPOSITORY")==REPO
         and os.getenv("GITHUB_REF")==REF and not sys.argv[1:],"LAB_BUILD_SCOPE_REFUSED")
    need(sys.version_info[:3]==(3,12,10),"LAB_PYTHON_DRIFT")
    repo=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    need(git(repo,"rev-parse","HEAD").decode().strip()==os.environ["GITHUB_SHA"],"LAB_BUILD_HEAD_DRIFT")
    lab=Path(sys.prefix).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-lot08-") and ordinary(lab),"LAB_BUILD_ROOT_REFUSED")
    source=lab/"source"
    modules=snapshot(repo,source)
    env=clean_build_env(lab)
    # Font qualification uses the already locked native DLL bundle.
    env["WEASYPRINT_DLL_DIRECTORIES"]=str(lab/"native-bundle"/"bin")
    # Only official assets from the declared environment. No clinical model/profile.
    fontcommand=("import sys; sys.path.insert(0,sys.argv[1]); "
                 "from backend.scripts.ci_v15_lot04_latin_fonts import provision,qualify; "
                 "provision(); qualify()")
    subprocess.run([sys.executable,"-I","-c",fontcommand,str(source)],cwd=lab,env={**env,"RUNNER_TEMP":str(runner)},
                   stdin=subprocess.DEVNULL,check=True,timeout=180)
    fontdir=source/"backend/static/assets/fonts/dc-latin-v1"
    need(sum(p.suffix==".ttf" for p in fontdir.iterdir())==12 and (fontdir/"LICENSE_DEJAVU").is_file(),
         "LAB_FONT_ASSETS_MISSING")
    spec=lab/"lot08-lab.spec"
    ffi=Path(sys.base_prefix)/"DLLs"/"libffi-8.dll"
    need(ordinary(ffi,file=True),"LAB_FFI_MISSING")
    native=lab/"native-bundle"
    need(ordinary(native) and ordinary(native/"manifest.json",file=True),"LAB_EXACT_NATIVE_BUNDLE_PREREQUISITE")
    scripts=Path(__file__).resolve().parent
    probe=repo/"scripts"
    packages=sorted({d.metadata["Name"] for d in metadata.distributions()
                     if d.metadata.get("Name") and re.fullmatch(r"[A-Za-z0-9_.-]+",d.metadata["Name"])})
    hidden=modules+["sqlcipher3.dbapi2","sqlalchemy.dialects.sqlite.pysqlcipher","backend.core.paths",
            "passlib.handlers.bcrypt"]
    datas=[(str(source/"backend/templates"),"backend/templates"),
           (str(fontdir),"backend/static/assets/fonts/dc-latin-v1")]
    spec.write_text(
        "from PyInstaller.utils.hooks import collect_data_files, copy_metadata\n"
        f"datas = {datas!r} + collect_data_files('weasyprint') + collect_data_files('tzdata')\n"
        f"for package in {packages!r}:\n    datas += copy_metadata(package)\n"
        f"a = Analysis({[str(scripts/'lab_entry.py')]!r},pathex={[str(source),str(scripts),str(probe)]!r},"
        f"binaries={[(str(ffi),'.')]!r},datas=datas,hiddenimports={hidden!r},"
        "excludes=['pytest','IPython','jupyter','matplotlib.tests'],noarchive=False)\n"
        "pyz = PYZ(a.pure)\n"
        "exe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='dc-lot08-lab',console=True,upx=False)\n"
        "coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='dc-lot08-lab')\n",
        encoding="utf-8")
    subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",str(spec)],
                   cwd=lab,env=env,check=True,stdin=subprocess.DEVNULL,timeout=1200)
    bundle=lab/"dist"/"dc-lot08-lab"
    exe=bundle/"dc-lot08-lab.exe"
    from PyInstaller.archive.readers import CArchiveReader
    arch=CArchiveReader(str(exe))
    keys=[k for k in arch.toc if k.endswith(".pyz")]
    need(len(keys)==1,"LAB_PYTHON_ARCHIVE_COUNT")
    actual=set(arch.open_embedded_archive(keys[0]).toc)
    # PYZ includes implicit namespace packages as well as source modules.
    source_modules=set(modules)
    namespaces={ ".".join(m.split(".")[:i])
                 for m in source_modules for i in range(1,len(m.split(".")))
                 }-source_modules
    need(namespaces=={"queue_core.integration"},"LAB_QUEUE_NAMESPACE_SOURCE_DRIFT")
    expected=source_modules|namespaces
    frozen={m for m in actual if m=="queue_core" or m.startswith("queue_core.")}
    print("LOT08_QUEUE_INVENTORY expected="+str(len(expected))+" actual="+str(len(frozen)),flush=True)
    print("LOT08_QUEUE_MISSING="+",".join(sorted(expected-frozen)),flush=True)
    print("LOT08_QUEUE_EXTRA="+",".join(sorted(frozen-expected)),flush=True)
    need(expected==frozen,"LAB_FROZEN_QUEUE_INVENTORY_MISMATCH")
    shutil.copytree(native,bundle/"native")
    for path in bundle.rglob("*"):
        need(not path.is_symlink(),"LAB_SYMLINK_IN_PAYLOAD")
        if path.is_file():
            need(path.suffix.lower() not in {".db",".sqlite",".sqlite3",".onnx",".pt",".pth"}
                 and not path.name.lower().startswith(".env") and path.name!="firebase_creds.json",
                 "LAB_PROHIBITED_PAYLOAD")
    print("LAB_BACKEND_PE_BUILT FROZEN_QUEUE_MODULES=19 FROZEN_QUEUE_NAMESPACES=1 SOURCE_PRODUCT_TREE="+TREE,flush=True)

if __name__=="__main__":
    build()
