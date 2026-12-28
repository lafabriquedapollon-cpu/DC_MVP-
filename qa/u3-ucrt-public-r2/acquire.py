"""Candidate QA only: acquire official exact package archives, verify trust, extract DLL bytes only."""
import concurrent.futures, hashlib, importlib.util, json, os, re, subprocess, sys, urllib.request
from pathlib import Path
from urllib.parse import urlparse, unquote
P=Path(__file__).resolve().parent
PIN="3dc35461604443af2adb53e39b7ef16becd32ab1f701583e8b5b3a155efb5720"
def require(c,m):
    if not c:raise RuntimeError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
def qa():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted","HOSTED_WINDOWS_ONLY")
    require((os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="push" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/r12-public-first-start-build.yml@refs/heads/qa/r12-ucrt-public-build-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and re.fullmatch(r"[0-9a-f]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")) or (os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_WORKFLOW_REF")=="lafabriquedapollon-cpu/DC_MVP-/.github/workflows/dc-mvp-desktop-integration.yml@refs/heads/qa/r12-owner-dentist-synthetic-20261228" and os.environ.get("GITHUB_WORKFLOW_SHA")==os.environ.get("GITHUB_SHA") and re.fullmatch(r"[0-9a-f]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA")),"PRIVATE_EXACT_QA")
class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlparse(newurl);require(u.scheme=="https" and not u.username and not u.password,"NONHTTPS_REDIRECT")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
opener=urllib.request.build_opener(HTTPSOnly,urllib.request.ProxyHandler({}))
def get(url,maximum):
    with opener.open(url,timeout=35) as r:
        u=urlparse(r.geturl());require(u.scheme=="https" and not u.username and not u.password,"FINAL_URL_REFUSED")
        data=r.read(maximum+1)
    require(0<len(data)<=maximum,"PUBLIC_DOWNLOAD_BOUND");return data
# Reuse the exact previously dispatched diagnostic classifier; only public categories.
DIAG_PIN="475158415a28c245c9dc63a6d544b5f1d35fcfa040fe98538c33d89896083f1b"
def load_diagnostic():
    p=P.parent/"u3-ucrt-gpg-diag"/"diagnostic.py"
    require(sha(p.read_bytes())==DIAG_PIN,"DIAGNOSTIC_SOURCE_HASH")
    spec=importlib.util.spec_from_file_location("dc_gpg_diag",p)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def posix_path(cygpath,p,diag):
    a=diag.invoke([cygpath,"-u",str(p)])
    require(a.returncode==0,"CYGPATH_UNIX_FAILED")
    pos=a.stdout.decode("utf-8","strict").strip()
    require(pos.startswith("/") and "\n" not in pos and "\r" not in pos,"CYGPATH_UNIX_INVALID")
    w=diag.invoke([cygpath,"-w",pos])
    require(w.returncode==0 and Path(w.stdout.decode("utf-8","strict").strip()).resolve(strict=True)==p.resolve(strict=True),"PATH_ROUNDTRIP_FAILED")
    return pos

def run(args, diag, step, package, timeout=60, limit=100_000_000):
    # Executable file is launched by native CPython; archive filesystem args have
    # already been converted, archive member names remain relative archive names.
    a=diag.invoke(args,timeout=timeout)
    if a.returncode!=0 or len(a.stdout)>limit:
        details=diag.classify(a.returncode,"",a.stderr.decode("utf-8","replace"))
        print("UCRT_TOOL_FAILURE "+json.dumps({"package":package,"step":step,"returncode":a.returncode,"stderr_categories":details["stderr_categories"],"output_limit_exceeded":len(a.stdout)>limit},sort_keys=True),flush=True)
        raise RuntimeError("ARCHIVE_COMMAND_FAILED")
    return a.stdout
def main():
    qa()
    root=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)/"dc-ucrt-r1-input"
    require(not root.exists(),"FRESH_INPUT_REQUIRED");root.mkdir();archives=root/"archives";archives.mkdir()
    diag=load_diagnostic()
    mbytes=(P.parent/"u3-ucrt-r1"/"packages.json").read_bytes();require(sha(mbytes)==PIN,"CATALOGUE_LOCK_SHA")
    m=json.loads(mbytes); packages=m["packages"];names={x["name"] for x in packages}
    require(len(packages)==len(names)==30 and set(d for x in packages for d in x["deps"])<=names,"CATALOGUE_CLOSURE")
    msys=Path(r"C:\msys64"); gpg=msys/"usr/bin/gpg.exe"; tar=msys/"usr/bin/bsdtar.exe"; keyring=msys/"etc/pacman.d/gnupg"
    cygpath=msys/"usr/bin/cygpath.exe"
    require(gpg.is_file() and tar.is_file() and cygpath.is_file() and keyring.is_dir(),"DEPS_TRUST_TOOLS_UNAVAILABLE")
    kpos=posix_path(cygpath,keyring,diag)
    def download(row):
        url=row["url"];u=urlparse(url);name=unquote(u.path.rsplit("/",1)[-1])
        require(u.scheme=="https" and u.hostname=="mirror.msys2.org" and not u.username and not u.query and name=="mingw-w64-ucrt-x86_64-"+row["name"]+"-"+row["version"]+"-any.pkg.tar.zst" and re.fullmatch(r"[A-Za-z0-9+_.-]+",name),"CATALOGUE_ORIGIN")
        data=get(url,50_000_000);require(sha(data)==row["sha"],"ARCHIVE_HASH_DRIFT")
        sig=get(url+".sig",64_000)
        f=archives/name;f.write_bytes(data);s=archives/(name+".sig");s.write_bytes(sig)
        return f,s
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:pairs=list(pool.map(download,packages))
    stage=root/"dll-input";(stage/"bin").mkdir(parents=True);(stage/"share/misc").mkdir(parents=True)
    ownership={}
    for row,(f,s) in zip(packages,pairs):
        # Existing MSYS2 trust DB only; never import keys, skip signatures, or use trust-model always.
        fpos=posix_path(cygpath,f,diag);spos=posix_path(cygpath,s,diag)
        a=diag.invoke([gpg,"--batch","--no-auto-key-retrieve","--no-auto-key-import","--no-auto-key-locate","--disable-dirmngr","--status-fd","1","--homedir",kpos,"--verify",spos,fpos],timeout=30)
        out=a.stdout.decode("utf-8","replace")
        details=diag.classify(a.returncode,out,a.stderr.decode("utf-8","replace"))
        if not details["trusted"]:
            print("UCRT_SIGNATURE_FAILURE "+json.dumps({"name":row["name"],"archive_sha256":row["sha"],"signature_sha256":sha(s.read_bytes()),**details},sort_keys=True),flush=True)
            raise RuntimeError("PACKAGE_SIGNATURE_OR_TRUST")
        require(a.returncode==0 and len(a.stdout)<=100_000_000,"SIGNATURE_COMMAND_FAILED")
        signals=[v.split() for v in out.splitlines() if v.startswith("[GNUPG:] ")]
        valid=[v for v in signals if len(v)>2 and v[1]=="VALIDSIG"]
        require(len(valid)==1 and (valid[0][2] in m["signing_keys"] or valid[0][-1] in m["signing_keys"]) and any(v[1] in ("TRUST_FULLY","TRUST_ULTIMATE") for v in signals) and not any(v[1] in ("BADSIG","ERRSIG","REVKEYSIG","EXPKEYSIG","EXPSIG","NO_PUBKEY") for v in signals),"PACKAGE_SIGNATURE_OR_TRUST")
        print("UCRT_SIGNED_PACKAGE "+json.dumps({"name":row["name"],"version":row["version"],"archive_sha256":row["sha"],"signature_sha256":sha(s.read_bytes()),"signer":valid[0][2],"primary":valid[0][-1]},sort_keys=True),flush=True)
        entries=run([tar,"-tf",fpos],diag,"archive_list",row["name"],limit=10_000_000).decode("utf-8","strict").splitlines()
        metadata=[v for v in entries if v.lstrip("./")==".PKGINFO" or v==".PKGINFO"]
        # bsdtar emits .PKGINFO or ./.PKGINFO; explicit normalized match.
        metadata=[v for v in entries if v in (".PKGINFO","./.PKGINFO")]
        require(len(metadata)==1,"PACKAGE_METADATA_MISSING")
        meta=run([tar,"-xOf",fpos,metadata[0]],diag,"package_metadata",row["name"],limit=200000).decode("utf-8","strict")
        fields={}
        for line in meta.splitlines():
            if " = " in line:
                k,v=line.split(" = ",1);fields.setdefault(k,[]).append(v)
        require(fields.get("pkgname")==["mingw-w64-ucrt-x86_64-"+row["name"]] and fields.get("pkgver")==[row["version"]],"SIGNED_PACKAGE_IDENTITY")
        actual_deps={re.split("[<>=]",v,1)[0] for v in fields.get("depend",[])}
        expected_deps={"mingw-w64-ucrt-x86_64-"+v for v in row["deps"]}
        require(actual_deps==expected_deps,"SIGNED_PACKAGE_DEPENDENCY_DRIFT")
        for original in entries:
            rel=original[2:] if original.startswith("./") else original
            if not (re.fullmatch(r"ucrt64/bin/[A-Za-z0-9_.+-]+\.dll",rel,re.I) or rel=="ucrt64/share/misc/magic.mgc"):continue
            rel=rel[len("ucrt64/"):].lower()
            require(rel not in ownership,"DUPLICATE_NATIVE_PROVIDER")
            b=run([tar,"-xOf",fpos,original],diag,"native_member",row["name"],limit=60_000_000);require(bool(b),"EMPTY_NATIVE_FILE")
            target=stage/rel
            with target.open("xb") as w:w.write(b)
            ownership[rel]={"bytes":len(b),"sha256":sha(b),"package":"mingw-w64-ucrt-x86_64-"+row["name"]+" "+row["version"]}
    require("bin/libmagic-1.dll" in ownership and "share/misc/magic.mgc" in ownership,"LIBMAGIC_MANDATORY")
    (root/"ownership.json").write_text(json.dumps(ownership,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print("UCRT_SIGNED_CLOSURE_PASS packages=30 selected_runtime_files="+str(len(ownership)),flush=True)
if __name__=="__main__":main()
