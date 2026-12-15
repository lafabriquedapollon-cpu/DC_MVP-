"""Build the D5 synthetic PE with the qualified R02 packaging primitives."""
from importlib import metadata
import hashlib
import json
import stat
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

# D5-local adaptation of R02 stage_assets (blob 5f5a692e0c5c66d36fb8613893ebbb0ee3b5306f).
# Keep shared packaging unchanged until convergence.
def require(ok, marker):
    if not ok:raise RuntimeError(marker)

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def stage_assets(repo, lab):
    source = repo / "frontend" / "dist-rehearsal"
    manifest = json.loads((source / "build-manifest.json").read_text(encoding="utf-8"))
    head = os.environ["GITHUB_SHA"]
    require(re.fullmatch(r"[0-9a-f]{40}", head) and manifest["commit"] == head
            and manifest["mode"] == "rehearsal", "UNQUALIFIED_FRONTEND_BUILD")
    # R02's historical extension allowlist predates the 13 locked UI fonts.
    # Reuse its staging contract with only exact provenance-approved additions.
    font_manifest = json.loads((repo / "frontend/public/fonts/provenance.json").read_text(encoding="utf-8"))
    require(font_manifest["version"] == 1 and len(font_manifest["faces"]) == 13 and len(font_manifest["notices"]) == 6, "D5_FONT_MANIFEST_INVALID")
    faces = {f["sha256"]: f for f in font_manifest["faces"]}
    notices = {"fonts/" + f["file"]: f for f in font_manifest["notices"]}
    require(len(faces) == 13 and len(notices) == 6, "D5_FONT_MANIFEST_DUPLICATE")
    found_faces, found_notices = set(), set()
    provenance = source / "fonts/provenance.json"
    require(provenance.is_file() and sha(provenance) == sha(repo / "frontend/public/fonts/provenance.json"), "D5_FONT_PROVENANCE_COPY_MISMATCH")
    allowed = {".html", ".js", ".mjs", ".css", ".json", ".svg", ".png", ".ico",
               ".woff", ".woff2", ".wasm", ".webp", ".jpg", ".jpeg"}
    target = lab / "desktop-assets"
    target.mkdir()
    files = {}
    for file in sorted(source.rglob("*")):
        require(not file.is_symlink() and not (
            getattr(file.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            "UNSAFE_FRONTEND_ASSET")
        if file.is_dir():
            continue
        rel = file.relative_to(source)
        approved = file.suffix.lower() in allowed
        if file.suffix.lower() == ".ttf":
            digest = sha(file)
            f = faces.get(digest)
            require(f is not None and digest not in found_faces and rel.parent.as_posix() == "assets"
                    and re.fullmatch(re.escape(Path(f["file"]).stem) + r"-[A-Za-z0-9_-]+\.ttf", rel.name)
                    and file.stat().st_size == f["bytes"], "D5_UNAPPROVED_FONT_ASSET")
            found_faces.add(digest)
            approved = True
        elif rel.as_posix() in notices:
            f = notices[rel.as_posix()]
            data = file.read_bytes()
            blob = hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()
            require(len(data) == f["bytes"] and blob == f["gitBlob"]
                    and data == (repo / "frontend/public" / rel).read_bytes(), "D5_FONT_NOTICE_MISMATCH")
            found_notices.add(rel.as_posix())
            approved = True
        require(file.is_file() and approved
                and not any(part.startswith(".") for part in rel.parts), "UNAPPROVED_FRONTEND_ASSET_TYPE")
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, dest)
        require(sha(dest) == sha(file), "ASSET_COPY_MISMATCH")
        files[rel.as_posix()] = sha(dest)
    require({"index.html", "pwa-sw.js", "push-sw.js", "manifest.json", "build-manifest.json"} <= files.keys()
            and any(p.startswith("assets/") and p.endswith(".js") for p in files), "INCOMPLETE_FRONTEND_ASSETS")
    require(found_faces == set(faces) and found_notices == set(notices), "D5_FONT_ASSETS_INCOMPLETE")
    print("D5_R9_FONT_ASSET_INVENTORY_19_OF_19_PASS", flush=True)
    identity = lab / "desktop-assets.json"
    identity.write_text(json.dumps({"sha": head, "files": files}, sort_keys=True), encoding="utf-8")
    print(f"R02_DESKTOP_STAGED_ASSETS_PASS files={len(files)} sha256={sha(identity)}", flush=True)
    return target, identity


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
    from ci_j5_03c_asset_exclusion import scan
    source=stage_source(repo,lab)
    assets,manifest=stage_assets(repo,lab)
    native=lab/"native-bundle"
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
