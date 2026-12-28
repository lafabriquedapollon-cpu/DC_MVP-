"""Public hosted Windows compile-only of genuine R12 full payload. No installed runtime or delivery."""
import ast,hashlib,importlib.metadata,json,os,re,runpy,shutil,stat,subprocess,sys,tempfile
from pathlib import Path

def need(ok,msg):
    if not ok:raise RuntimeError(msg)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def ordinary(p):return not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def main():
    need(os.name=="nt" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and
         os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and
         os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-ucrt-public-build-20261228" and
         os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")
         and os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
         and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted","EXACT_PUBLIC_QA_SCOPE")
    repo=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-"),"LAB_SCOPE")
    need(sys.version_info[:3]==(3,12,10) and importlib.metadata.version("pyinstaller")=="6.22.3" and
         os.environ.get("DC_INNO_VERSION")=="6.7.1","COMPILER_PINS")
    sys.path.insert(0,str(repo/"scripts"))
    from ci_r02_backend_rehearsal_harness import stage_source,child_env,run
    from ci_r02_installer_rehearsal import inventory,compiler
    from ci_j5_03c_asset_exclusion import scan
    native=lab/"native-bundle"
    need(sha(native/"manifest.json")=="8668f2e579b69212d98cec52d3371d5e26960381f22cbfb8b3e37406261970ba","UCRT_NATIVE_MANIFEST_PIN")
    source=stage_source(repo,lab)
    sys.path.insert(0,str(source))
    try:runpy.run_path(str(source/"backend/scripts/ci_v15_lot04_latin_fonts.py"))["provision"]()
    finally:sys.path.pop(0)
    fonts=source/"backend/static/assets/fonts/dc-latin-v1"
    ledger=json.loads((repo/"qa/u3-ucrt-r4-font/font-assets.lock.json").read_bytes())["files"]
    need({p.relative_to(source).as_posix():{"bytes":p.stat().st_size,"sha256":sha(p)} for p in fonts.iterdir() if ordinary(p) and p.is_file()}==ledger,"FONT_LEDGER")
    frontend=repo/"frontend/dist-rehearsal"
    m=json.loads((frontend/"build-manifest.json").read_bytes())
    need(m["commit"]==os.environ["GITHUB_SHA"] and m["mode"]=="rehearsal","FRONTEND_SOURCE")
    # Match every font and notice against original exact tracked source bytes.
    source_fonts={sha(p) for p in (repo/"frontend/src/assets/fonts").glob("*.ttf")}
    source_notices={sha(p) for p in (repo/"frontend/public/fonts").glob("*-OFL.txt")}
    allowed={".html",".js",".mjs",".css",".json",".svg",".png",".ico",".woff",".woff2",".wasm",".webp",".jpg",".jpeg"}
    files={}
    for p in sorted(frontend.rglob("*")):
        need(ordinary(p),"FRONTEND_REPARSE")
        if p.is_dir():continue
        rel=p.relative_to(frontend).as_posix()
        h=sha(p)
        need(p.is_file() and not any(x.startswith(".") for x in Path(rel).parts) and
             (p.suffix.lower() in allowed or (p.suffix.lower()==".ttf" and h in source_fonts)
              or (p.name.endswith("-OFL.txt") and h in source_notices)),"FRONTEND_ASSET_TYPE")
        files[rel]=h
    need(len(files)==98 and {"index.html","pwa-sw.js","push-sw.js","manifest.json","build-manifest.json"}<=set(files),"FRONTEND_ASSET_COUNT")
    identity=lab/"desktop-assets.json";identity.write_text(json.dumps({"sha":os.environ["GITHUB_SHA"],"files":files},sort_keys=True),encoding="utf-8")
    probe=repo/"scripts/ci_r02_backend_rehearsal_probe.py"
    observed=set()
    # Existing source probe only to observe actual backend imports; not packaged entry.
    with tempfile.TemporaryDirectory(prefix="dc-backend-rehearsal-",dir=runner) as t:
        for stage in ("init","serve","restart"):
            # child_env creates fresh marker once, so use same env across stages.
            if stage=="init":
                root=Path(t);env=child_env(root,lab)
                env["DC_UCRT_NATIVE_BIN"]=str(native/"bin")
            observed.update(run([sys.executable,"-I","-B",str(probe),stage,str(source),str(native)],
                env,root,"R02_BACKEND_SOURCE_"+stage.upper()+"_PASS",150))
    need({"backend.main","backend.database","sqlcipher3.dbapi2","uvicorn"}<=observed,"ACTUAL_IMPORTS_REQUIRED")
    platform=repo/"qa/r12-local-owner"
    sys.path.insert(0,str(platform))
    from full_r12_packaging_candidate import render_spec
    packages=sorted({d.metadata["Name"] for d in importlib.metadata.distributions()
        if d.metadata.get("Name") and re.fullmatch(r"[A-Za-z0-9_.-]+",d.metadata["Name"])})
    code=render_spec(source=str(source),assets=str(frontend),asset_manifest=str(identity),
        native_ffi=str(Path(sys.base_prefix)/"DLLs/libffi-8.dll"),
        reviewed_full_launcher=str(platform/"digitalcrown_local_owner_entry.py"),
        platform_dir=str(platform),observed_imports=observed,locked_packages=packages)
    code=code.replace("datas += collect_data_files('weasyprint')",
        "datas += "+repr([(str(fonts),"backend/static/assets/fonts/dc-latin-v1")])+"\n"+"datas += collect_data_files('weasyprint')",1)
    ast.parse(code)
    spec=lab/"DigitalCrown.local-owner.spec";spec.write_text(code,encoding="utf-8")
    win=Path(os.environ["SystemRoot"])
    keep=("SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","SYSTEMDRIVE","RUNNER_TEMP")
    env={k.upper():os.environ[k] for k in keep if k in os.environ}
    env["PATH"]=os.pathsep.join(map(str,(lab/"Scripts",Path(sys.base_prefix),win/"System32",win)))
    for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP"):env[k]=str(lab)
    env.update(ENVIRONMENT="packaging-rehearsal",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    need(subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",str(spec)],
        env=env,cwd=lab,stdin=subprocess.DEVNULL,timeout=1200).returncode==0,"FULL_PE_BUILD_FAILED")
    bundle=lab/"dist/DigitalCrown";exe=bundle/"DigitalCrown.exe"
    need(exe.is_file() and exe.open("rb").read(2)==b"MZ","FULL_PE_REQUIRED")
    shutil.copytree(native,bundle/"native")
    scan(bundle);expected=inventory(bundle)
    need(bool(expected),"EMPTY_PAYLOAD")
    for rel,h in files.items():need(sha(bundle/"_internal/frontend/dist"/rel)==h,"PACKAGED_FRONTEND_HASH")
    for p in fonts.iterdir():need(sha(bundle/"_internal/backend/static/assets/fonts/dc-latin-v1"/p.name)==sha(p),"PACKAGED_FONT_HASH")
    payload={k:{"size":v[0],"sha256":v[1]} for k,v in expected.items()}
    manifest=lab/"payload-manifest.json";manifest.write_text(json.dumps(payload,sort_keys=True),encoding="utf-8")
    iss=lab/"DigitalCrown_local_owner.iss";shutil.copyfile(platform/iss.name,iss)
    need(subprocess.run([str(compiler()),"/Qp",str(iss)],cwd=lab,env=env,timeout=1200).returncode==0,"INNO_FULL_BUILD_FAILED")
    setup=lab/"output/DigitalCrown_Setup.exe"
    need(setup.is_file() and setup.open("rb").read(2)==b"MZ","REAL_SETUP_REQUIRED")
    print("R12_FULL_PE_COMPILED bytes="+str(exe.stat().st_size)+" sha256="+sha(exe),flush=True)
    print("R12_FULL_PAYLOAD_MANIFEST files="+str(len(payload))+" sha256="+sha(manifest),flush=True)
    print("R12_SETUP_COMPILED bytes="+str(setup.stat().st_size)+" sha256="+sha(setup)+" COMPILE_ONLY_NOT_DELIVERED",flush=True)
if __name__=="__main__":main()
