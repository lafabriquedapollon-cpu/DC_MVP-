"""Reproduce the observed R2 native candidate exactly; never adopt a product lock."""
import hashlib,json,os,re,stat,sys
from pathlib import Path
P=Path(__file__).resolve().parent.parent/"u3-ucrt-r3"
NATIVE_LOCK="644da1349c40e6328f91405c2cc501b0733613bda1fe9a0540eaeb95819d7018"
NATIVE_WINDOWS_SHA="8668f2e579b69212d98cec52d3371d5e26960381f22cbfb8b3e37406261970ba"
SIGNATURE_LOCK="caedd2d313cb51a9dda722f697cb7c8ecbb4b44818322be519bb4ef42b84a208"
def require(c,m):
    if not c:raise RuntimeError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
def ordinary(p):
    return p.is_file() and not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def load(name,expected):
    p=P/name;require(ordinary(p),"CANDIDATE_LOCK_REQUIRED")
    b=p.read_bytes();require(sha(b)==expected,"CANDIDATE_LOCK_HASH")
    return json.loads(b)
def verify_signatures(archives,rows):
    require(len(rows)==30 and len({x["name"] for x in rows})==30,"SIGNATURE_LOCK_COUNT")
    expected=set()
    for row in rows:
        name="mingw-w64-ucrt-x86_64-"+row["name"]+"-"+row["version"]+"-any.pkg.tar.zst"
        require(re.fullmatch(r"[A-Za-z0-9_.+-]+",name),"ARCHIVE_NAME")
        f=archives/name;s=archives/(name+".sig");expected.update((f.name,s.name))
        require(ordinary(f) and ordinary(s) and sha(f.read_bytes())==row["archive_sha256"] and sha(s.read_bytes())==row["signature_sha256"],"OBSERVED_ARCHIVE_OR_SIGNATURE_DRIFT "+row["name"])
    require({p.name for p in archives.iterdir()}==expected,"ARCHIVE_SIGNATURE_EXACT_SET")
    print("UCRT_R3_ARCHIVE_SIGNATURE_PINS_PASS 30/30",flush=True)
def verify_native(root,lock):
    p=root/"manifest.json";require(ordinary(p),"NATIVE_MANIFEST_REQUIRED")
    b=p.read_bytes()
    require(sha(b)==NATIVE_WINDOWS_SHA and json.loads(b)==lock,"R2_NATIVE_MANIFEST_DRIFT")
    require(len(lock["files"])==30 and len({x["path"] for x in lock["files"]})==30,"NATIVE_LOCK_COUNT")
    paths=set()
    for row in lock["files"]:
        rel=row["path"];require(re.fullmatch(r"bin/[A-Za-z0-9_.+-]+\.dll",rel) or rel=="share/misc/magic.mgc","NATIVE_PATH")
        f=root/rel;require(ordinary(f) and f.stat().st_size==row["bytes"] and sha(f.read_bytes())==row["sha256"],"NATIVE_EXACT_FILE_MISMATCH "+rel);paths.add(rel)
    actual=set()
    for f in root.rglob("*"):
        require(not f.is_symlink() and not (getattr(f.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT),"NATIVE_REPARSE_POINT")
        if f.is_file():actual.add(f.relative_to(root).as_posix())
    require(actual==paths|{"manifest.json"} and "bin/libffi-8.dll" not in actual,"NATIVE_EXACT_SET")
    print("UCRT_R3_NATIVE_MANIFEST_IDENTICAL "+NATIVE_WINDOWS_SHA+" files=30",flush=True)
def main():
    require((os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/r12-public-first-start-build.yml@refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and re.fullmatch(r"[a-f0-9]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")) or (os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/dc-mvp-desktop-integration.yml@refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and re.fullmatch(r"[a-f0-9]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")),"PRIVATE_EXACT_QA_ONLY")
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    native=load("candidate-native.lock.json",NATIVE_LOCK)
    require(sha((json.dumps(native,sort_keys=True,indent=2)+"\n").encode().replace(b"\n",b"\r\n"))==NATIVE_WINDOWS_SHA,"CANONICAL_WINDOWS_HASH")
    rows=load("candidate-signatures.lock.json",SIGNATURE_LOCK)
    require(len(sys.argv)>=2,"MODE_REQUIRED")
    if sys.argv[1]=="signatures" and len(sys.argv)==2:
        verify_signatures(runner/"dc-ucrt-r1-input/archives",rows)
    elif sys.argv[1]=="native" and len(sys.argv)==3:
        root=Path(sys.argv[2]).resolve(strict=True)
        require(root==Path(sys.prefix).resolve(strict=True)/"native-bundle" and root.parent.parent==runner,"NATIVE_LAB_SCOPE")
        verify_native(root,native)
    else:raise RuntimeError("MODE_REFUSED")
if __name__=="__main__":main()
