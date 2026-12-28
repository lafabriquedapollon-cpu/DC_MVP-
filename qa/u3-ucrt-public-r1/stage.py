"""Stage only the signed native PE closure; preserve the historical FFI and loader proof."""
import hashlib,json,os,re,shutil,sys
from pathlib import Path
from xml.sax.saxutils import escape
def require(c,m):
    if not c:raise RuntimeError(m)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
source=runner/"dc-u3-r12-source/source"
sys.path.insert(0,str(source/"scripts"))
from ci_r02_stage_native_bundle import imported_dlls, qualify_shared_ffi, ordinary, SEEDS
def main():
    require((os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/r12-public-first-start-build.yml@refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA") and sys.version_info[:3]==(3,12,10)) or (os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/dc-mvp-desktop-integration.yml@refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA") and sys.version_info[:3]==(3,12,10)),"QA_CONTEXT_REQUIRED")
    lab=Path(sys.prefix).resolve(strict=True)
    require(lab.parent==runner and lab.name.startswith("dc-full-deps-"),"VENV_SCOPE")
    inp=runner/"dc-ucrt-r1-input";st=inp/"dll-input"
    owners=json.loads((inp/"ownership.json").read_text(encoding="utf-8"))
    actual={p.relative_to(st).as_posix() for p in st.rglob("*") if p.is_file()}
    require(actual==set(owners),"INPUT_FILE_SET")
    for rel,m in owners.items():
        p=st/rel
        require(ordinary(p) and p.stat().st_size==m["bytes"] and sha(p)==m["sha256"],"SIGNED_INPUT_HASH")
    root=lab/"native-bundle";(root/"bin").mkdir(parents=True);(root/"share/misc").mkdir(parents=True)
    todo=set(SEEDS);done=set();entries=[]
    system=Path(os.environ["SystemRoot"])/"System32"
    while todo:
        name=min(todo);todo.remove(name)
        if name in done:continue
        rel="bin/"+name
        require(rel in owners,"UNRESOLVED_PACKAGE_DLL "+name)
        p=st/rel;imports=imported_dlls(p)
        for dep in imports:
            if "bin/"+dep in owners:todo.add(dep)
            else:require(dep.startswith(("api-ms-win-","ext-ms-win-")) or ordinary(system/dep),"UNRESOLVED_SYSTEM_DLL "+dep)
        shutil.copyfile(p,root/rel)
        require(sha(root/rel)==owners[rel]["sha256"],"COPY_SHA")
        entries.append({"path":rel,**owners[rel],"imports":imports});done.add(name)
    rel="share/misc/magic.mgc";shutil.copyfile(st/rel,root/rel)
    require(sha(root/rel)==owners[rel]["sha256"],"MAGIC_DB_COPY")
    entries.append({"path":rel,**owners[rel],"imports":[]})
    # Reuse original PE/FFI qualification, including CPython DLL hash, PE symbols and one-provider rule.
    shared=qualify_shared_ffi(root,entries)
    manifest={"schema":2,"scope":"synthetic-native-rehearsal","shared_runtime":shared,
              "files":[e for e in entries if e["path"]!="bin/libffi-8.dll"]}
    (root/"manifest.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    for e in entries:print("UCRT_CANDIDATE_PE_FILE "+json.dumps(e,sort_keys=True),flush=True)
    print("UCRT_CANDIDATE_MANIFEST_SHA256="+sha(root/"manifest.json"),flush=True)
    print("UCRT_CANDIDATE_MANIFEST "+json.dumps(manifest,sort_keys=True),flush=True)
    fcfg=lab/"fontconfig";fcfg.mkdir()
    fonts=escape((Path(os.environ["SystemRoot"])/"Fonts").as_posix());cache=escape((fcfg/"cache").as_posix())
    (fcfg/"fonts.conf").write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd"><fontconfig><dir>'+fonts+'</dir><cachedir>'+cache+'</cachedir></fontconfig>',encoding="utf-8")
if __name__=="__main__":main()
