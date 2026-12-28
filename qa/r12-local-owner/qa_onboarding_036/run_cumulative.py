"""Cumulative 036 source-only QA; no installed positive admission or real authority."""
import hashlib,json,os,re,runpy,subprocess,sys,tempfile
from pathlib import Path
def need(ok,code):
    if not ok:raise RuntimeError(code)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def main():
    need(os.name=="nt" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and
        os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and
        os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and
        os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-owner-dentist-synthetic-20261228" and
        os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and
        os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/dc-mvp-desktop-integration.yml@refs/heads/qa/r12-owner-dentist-synthetic-20261228" and
        os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA"),"EXACT_QA_SCOPE")
    repo=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-") and sys.version_info[:3]==(3,12,10),"LAB_SCOPE")
    need(subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True,timeout=20).strip()==os.environ["GITHUB_SHA"],"QA_HEAD")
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
    need({p.relative_to(source).as_posix():{"bytes":p.stat().st_size,"sha256":sha(p)} for p in fonts.iterdir() if p.is_file()}==ledger,"FONT_LEDGER")
    with tempfile.TemporaryDirectory(prefix="dc-backend-rehearsal-",dir=runner) as t:
        root=Path(t)
        env=child_env(root,lab)
        env["DC_UCRT_NATIVE_BIN"]=str(native/"bin")
        p=subprocess.run([sys.executable,"-I","-B",str(Path(__file__).with_name("exercise_cumulative.py")),str(repo),str(source),str(native)],env=env,cwd=root,capture_output=True,text=True,timeout=180)
        if p.returncode!=0:
            diagnostics=[l for l in p.stdout.splitlines() if re.fullmatch(r"QA_036_DIAGNOSTIC phase=[A-Z_]+ category=[A-Za-z]+ op=[A-Z_]+ table=(?:NONE|[a-z_][a-z0-9_]*) sqlite_code=(?:NONE|[0-9]{1,5}) sqlite_name=(?:NONE|SQLITE_[A-Z0-9_]{1,40}) family=[A-Z_]+",l)]
            print(diagnostics[0] if len(diagnostics)==1 else "QA_036_DIAGNOSTIC child_exit_no_category",flush=True)
        for marker in ("QA_CUMULATIVE_036_METADATA_SQLCIPHER_PASS","QA_CUMULATIVE_036_SOURCE_AUTHORITY_REFUSALS_PASS","QA_CUMULATIVE_036_PENDING_FIXTURE_REOPEN_ROLLBACK_DENY_PASS; NO_AUTHORITY_OR_LICENCE"):
            if marker in p.stdout.splitlines(): print(marker,flush=True)
            need(p.returncode==0 and marker in p.stdout.splitlines(),"QA_CUMULATIVE_PROOF_REFUSED")
if __name__=="__main__":main()
