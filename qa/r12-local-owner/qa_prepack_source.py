"""Read-only synthetic R12 source prepack proof on one approved hosted Windows QA branch."""
import ast,hashlib,importlib.metadata,json,os,re,runpy,shutil,stat,subprocess,sys,tempfile
from pathlib import Path

def need(ok,msg):
    if not ok:raise RuntimeError(msg)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def ordinary(p):return not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def main():
    need(os.name=="nt" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084"
         and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758"
         and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-owner-dentist-synthetic-20261228"
         and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
         and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
         and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/dc-mvp-desktop-integration.yml@refs/heads/qa/r12-owner-dentist-synthetic-20261228"
         and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA"),"EXACT_QA_PREPACK_SCOPE")
    repo=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-"),"LAB_SCOPE")
    need(sys.version_info[:3]==(3,12,10),"SOURCE_PYTHON_PIN")
    need(subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True,timeout=20).strip()==os.environ["GITHUB_SHA"],"QA_HEAD_REQUIRED")
    sys.path.insert(0,str(repo/"scripts"))
    from ci_r02_backend_rehearsal_harness import stage_source,child_env,run
    native=lab/"native-bundle"
    need(sha(native/"manifest.json")=="8668f2e579b69212d98cec52d3371d5e26960381f22cbfb8b3e37406261970ba","UCRT_NATIVE_MANIFEST_PIN")
    source=stage_source(repo,lab)
    sys.path.insert(0,str(source))
    try:runpy.run_path(str(source/"backend/scripts/ci_v15_lot04_latin_fonts.py"))["provision"]()
    finally:sys.path.pop(0)
    fonts=source/"backend/static/assets/fonts/dc-latin-v1"
    ledger=json.loads((repo/"qa/u3-ucrt-r4-font/font-assets.lock.json").read_bytes())["files"]
    need({p.relative_to(source).as_posix():{"bytes":p.stat().st_size,"sha256":sha(p)} for p in fonts.iterdir() if ordinary(p) and p.is_file()}==ledger,"FONT_LEDGER")
    print("QA_R12_BACKEND_FONT_LEDGER_PASS count=13",flush=True)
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
    print("QA_R12_PREPACK_SOURCE_INIT_SERVE_RESTART_PASS; NO_PE_NO_SETUP_NO_DELIVERY",flush=True)
if __name__=="__main__":main()
