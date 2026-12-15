"""Build the D5 synthetic PE with the qualified R02 packaging primitives."""
from importlib import metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

def main():
    repo=Path(__file__).resolve().parents[1]
    lab=Path(sys.prefix).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert os.name=="nt" and os.environ["GITHUB_ACTIONS"]=="true" and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
    assert os.environ["GITHUB_REPOSITORY"]=="lafabriquedapollon-cpu/DC_MVP-" and os.environ["GITHUB_REF_NAME"]=="qualification/lot07-d5-r1-20261215"
    assert lab.parent==runner and lab.name.startswith("dc-full-deps-")
    assert subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()==os.environ["GITHUB_SHA"]
    sys.path.insert(0,str(repo/"scripts"))
    from ci_r02_backend_rehearsal_harness import stage_source,child_env,run
    from ci_r02_windows_desktop import stage_assets
    from ci_j5_03c_asset_exclusion import scan
    source=stage_source(repo,lab)
    assets,manifest=stage_assets(repo,lab)
    native=lab/"native-bundle"
    # Same qualified source init/serve/restart observations as the existing PE.
    probe=repo/"scripts"/"ci_r02_backend_rehearsal_probe.py"
    with tempfile.TemporaryDirectory(prefix="dc-backend-rehearsal-",dir=runner) as tmp:
        root=Path(tmp)
        env=child_env(root,lab)
        observed=set()
        for stage in ("init","serve","restart"):
            observed.update(run([sys.executable,"-I","-B",str(probe),stage,str(source),str(native)],
                                env,root,"R02_BACKEND_SOURCE_"+stage.upper()+"_PASS",180))
        assert {"backend.main","backend.database","sqlcipher3.dbapi2","uvicorn"}<=observed
    sys.path.insert(0,str(source))
    from backend.scripts.ci_v15_lot04_latin_fonts import provision,FONT_DIR
    assert FONT_DIR.is_relative_to(source)
    tracked=subprocess.check_output(["git","-C",str(repo),"ls-files","-z","--","backend/static/assets/fonts"]).decode("utf-8").split("\0")
    for name in filter(None,tracked):
        rel=Path(name)
        assert not rel.is_absolute() and ".." not in rel.parts
        if rel.suffix.lower() not in (".ttf",".otf") and rel.name!="LICENSE_DEJAVU":continue
        f=repo/rel
        assert f.is_file() and not f.is_symlink() and not (getattr(f.stat(),"st_file_attributes",0)&0x400)
        dst=source/rel;dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(f,dst)
    provision()
    stage_lab=source/"lab";stage_lab.mkdir()
    names=("lot07_d5_installed_entry.py","lot07_d5_authority_browser.py","lot07_d5_integrated_browser.py",
           "lot07_d5_screen_fixture.py","lot07_d5_lease_http.py","lot07_d5_native_target.py","lot07_d5_native_ipc.py")
    for name in names:shutil.copyfile(repo/"lab"/name,stage_lab/name)
    # External stdlib child is copied as exact source; no interpreter/credential in payload.
    datas=[(str(source/"backend/templates"),"backend/templates"),
           (str(FONT_DIR),"backend/static/assets/fonts"),(str(assets),"frontend/dist"),(str(manifest),"."),
           *[(str(stage_lab/name),"lab") for name in ("lot07_d5_native_target.py","lot07_d5_native_ipc.py")]]
    # Preserve existing public, tracked font assets needed by actual product routes.
    packages=sorted({d.metadata["Name"] for d in metadata.distributions()
                     if d.metadata.get("Name") and re.fullmatch(r"[A-Za-z0-9_.-]+",d.metadata["Name"])})
    imports=sorted(observed|{"lab."+name[:-3] for name in names[1:]}|{"lot07_d5_native_target","lot07_d5_native_ipc","ci_r02_relocated_native_probe"})
    spec=lab/"dc_d5_rehearsal.spec"
    ffi=Path(sys.base_prefix)/"DLLs"/"libffi-8.dll"
    code="from PyInstaller.utils.hooks import collect_data_files, copy_metadata\n"
    code+="datas = "+repr(datas)+"\n"
    code+="datas += collect_data_files('weasyprint') + collect_data_files('tzdata')\n"
    code+="for package in "+repr(packages)+":\n    datas += copy_metadata(package)\n"
    code+="a = Analysis("+repr([str(stage_lab/names[0])])+", pathex="+repr([str(source),str(stage_lab),str(repo/"scripts")])+", binaries="+repr([(str(ffi),".")])+", datas=datas, hiddenimports="+repr(imports)+", excludes=['pytest','IPython','jupyter','matplotlib.tests'], noarchive=False)\n"
    code+="pyz = PYZ(a.pure)\nexe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='dc_d5_rehearsal',console=True,upx=False)\n"
    code+="coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='dc_d5_rehearsal')\n"
    spec.write_text(code,encoding="utf-8")
    win=Path(os.environ["SystemRoot"])
    keep={"SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PUBLIC"}
    env={k:v for k,v in os.environ.items() if k.upper() in keep}
    env.update(PATH=os.pathsep.join(map(str,(lab/"Scripts",Path(sys.base_prefix),win/"System32",win))),
               HOME=str(lab),USERPROFILE=str(lab),APPDATA=str(lab),LOCALAPPDATA=str(lab),TEMP=str(lab),TMP=str(lab),
               ENVIRONMENT="packaging-rehearsal",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_DATASETS_OFFLINE="1")
    subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",str(spec)],env=env,cwd=lab,stdin=subprocess.DEVNULL,check=True,timeout=1200)
    bundle=lab/"dist"/"dc_d5_rehearsal"
    exe=bundle/"dc_d5_rehearsal.exe"
    with exe.open("rb") as f:assert f.read(2)==b"MZ"
    shutil.copytree(native,bundle/"native")
    scan(bundle)
    print("D5_R8_REAL_PE_BUILD_PASS SYNTHETIC_ONLY",flush=True)

if __name__=="__main__":main()
