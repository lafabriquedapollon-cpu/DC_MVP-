"""R13 UCRT exact public lock reconstruction, Windows dependency probe only."""
import hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
import pefile

ROOT=Path(__file__).resolve().parents[1]
LOCKDIR=ROOT/"scripts"/"r13-native-locks"
LOCKS={
 "packages.json":"3dc35461604443af2adb53e39b7ef16becd32ab1f701583e8b5b3a155efb5720",
 "candidate-signatures.lock.json":"caedd2d313cb51a9dda722f697cb7c8ecbb4b44818322be519bb4ef42b84a208",
 "candidate-native.lock.json":"644da1349c40e6328f91405c2cc501b0733613bda1fe9a0540eaeb95819d7018",
}
SOURCE="https://repo.msys2.org/mingw/ucrt64/"
SIGNER="5F944B027F7FE2091985AA2EFA11531AA0AA7F57"
FFI_SHA="eff52743773eb550fcc6ce3efc37c85724502233b6b002a35496d828bd7b280a"

def need(ok,label):
    if not ok: raise RuntimeError(label)

def sha(data): return hashlib.sha256(data).hexdigest()
def ordinary(p):
    import stat
    return p.is_file() and not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise RuntimeError("NATIVE_REDIRECT_REFUSED")
opener=build_opener(ProxyHandler({}),NoRedirect())

def fetch(url,digest,cap):
    u=urlsplit(url)
    need(url.startswith(SOURCE) and u.scheme=="https" and u.hostname=="repo.msys2.org" and not (u.username or u.password or u.query or u.fragment),"NATIVE_URL")
    with opener.open(Request(url,headers={"Accept-Encoding":"identity","User-Agent":"DC-R13-native/1"}),timeout=35) as r:
        need(r.geturl()==url,"NATIVE_FINAL_URL")
        data=r.read(cap+1)
    need(0<len(data)<=cap and sha(data)==digest,"NATIVE_DOWNLOAD_HASH")
    return data

def run(args,cap,timeout=45):
    r=subprocess.run(list(map(str,args)),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
    need(r.returncode==0 and len(r.stdout)<=cap and len(r.stderr)<=10000000,"NATIVE_TOOL_FAILED")
    return r.stdout

def path_unix(cyg,p):
    raw=run([cyg,"-u",str(p)],8192).decode("utf-8","strict").strip()
    need(raw.startswith("/") and not any(c in raw for c in "\r\n"),"NATIVE_PATH_INVALID")
    check=run([cyg,"-w",raw],8192).decode("utf-8","strict").strip()
    need(Path(check).resolve(strict=True)==p.resolve(strict=True),"NATIVE_PATH_ROUNDTRIP")
    return raw

def locked(name):
    p=LOCKDIR/name
    need(ordinary(p),"NATIVE_LOCK_REQUIRED")
    b=p.read_bytes()
    # Windows checkout may translate LF to CRLF; canonical hash is still mandatory.
    if sha(b)!=LOCKS[name]:
        raw=b.replace(b"\r\n",b"\n")
        need(b==raw.replace(b"\n",b"\r\n") and sha(raw)==LOCKS[name],"NATIVE_LOCK_HASH")
        b=raw
    return json.loads(b),b

def pe_edges(path):
    pe=pefile.PE(str(path),fast_load=True)
    try:
        need(pe.FILE_HEADER.Machine==0x8664,"NATIVE_AMD64_REQUIRED")
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        names=set();ffi=set()
        for attr in ("DIRECTORY_ENTRY_IMPORT","DIRECTORY_ENTRY_DELAY_IMPORT"):
            for item in getattr(pe,attr,()):
                n=item.dll.decode("ascii").lower()
                need(re.fullmatch(r"[a-z0-9_.+-]+\.dll",n) and n not in {"msys-2.0.dll","cygwin1.dll"},"NATIVE_PE_IMPORT_REFUSED")
                names.add(n)
                if n=="libffi-8.dll":
                    for symbol in item.imports:
                        need(symbol.name is not None,"NATIVE_FFI_ORDINAL")
                        ffi.add(symbol.name.decode("ascii"))
        return sorted(names),ffi
    finally: pe.close()

def export_names(path):
    pe=pefile.PE(str(path),fast_load=True)
    try:
        need(pe.FILE_HEADER.Machine==0x8664,"NATIVE_FFI_AMD64")
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        return {x.name.decode("ascii") for x in pe.DIRECTORY_ENTRY_EXPORT.symbols if x.name}
    finally: pe.close()

def main():
    need(sys.argv[1:] in ([],["--backend-health"]),"NATIVE_INVALID_ARGUMENTS")
    backend_health=sys.argv[1:]==["--backend-health"]
    need(os.name=="nt" and sys.version_info[:3]==(3,12,10) and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758"
         and os.environ.get("GITHUB_REF")=="refs/heads/main" and re.fullmatch(r"[0-9a-f]{40}",os.environ.get("GITHUB_SHA",""))
         and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA"),"PUBLIC_EXACT_WINDOWS_ONLY")
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(Path(sys.prefix).resolve().is_relative_to(runner),"NATIVE_EPHEMERAL_VENV_REQUIRED")
    packages,_=locked("packages.json"); signatures,_=locked("candidate-signatures.lock.json"); native,native_bytes=locked("candidate-native.lock.json")
    rows=packages["packages"]; names={x["name"] for x in rows}; sigs={x["name"]:x for x in signatures}
    need(len(rows)==len(names)==len(signatures)==len(sigs)==30 and names==set(sigs)
         and set(d for x in rows for d in x["deps"])<=names and native["schema"]==2 and native["scope"]=="synthetic-native-rehearsal","NATIVE_LOCK_STRUCTURE")
    files=native["files"]; paths={x["path"] for x in files}
    need(len(files)==len(paths)==30 and sum(x["bytes"] for x in files)==25367837 and "bin/libffi-8.dll" not in paths and all(re.fullmatch(r"bin/[a-z0-9_.+-]+\.dll",p) or p=="share/misc/magic.mgc" for p in paths),"NATIVE_FILE_LOCK")
    mapping={x["name"]:[f for f in files if f["package"]=="mingw-w64-ucrt-x86_64-"+x["name"]+" "+x["version"]] for x in rows}
    need(sum(map(len,mapping.values()))==30 and sum(bool(v) for v in mapping.values())==23,"NATIVE_PRODUCER_LOCK")
    msys=Path(r"C:\msys64");gpg=msys/"usr/bin/gpg.exe";tar=msys/"usr/bin/bsdtar.exe";cyg=msys/"usr/bin/cygpath.exe";kr=msys/"etc/pacman.d/gnupg"
    need(all(ordinary(x) for x in (gpg,tar,cyg)) and kr.is_dir(),"NATIVE_TRUST_TOOLS_REQUIRED")
    with tempfile.TemporaryDirectory(prefix="dc-r13-native-",dir=runner) as tmp:
        area=Path(tmp);root=area/"native-bundle";root.mkdir();archives=area/"archives";archives.mkdir()
        acquired=0
        for x in rows:
            n=x["name"];v=x["version"];pinned=sigs[n]
            need(pinned["version"]==v and pinned["archive_sha256"]==x["sha"] and pinned["signer"]==pinned["primary"]==SIGNER,"NATIVE_SIGNATURE_LOCK")
            if not mapping[n]: continue
            u=urlsplit(x["url"]);name="mingw-w64-ucrt-x86_64-"+n+"-"+v+"-any.pkg.tar.zst"
            need(u.scheme=="https" and u.hostname=="mirror.msys2.org" and not(u.username or u.password or u.query or u.fragment)
                 and unquote(u.path.rsplit("/",1)[-1])==name and re.fullmatch(r"[A-Za-z0-9+_.-]+",name),"NATIVE_PACKAGE_ORIGIN")
            url=SOURCE+u.path.rsplit("/",1)[-1]
            f=archives/name;s=archives/(name+".sig")
            archive=fetch(url,x["sha"],50000000);signature=fetch(url+".sig",pinned["signature_sha256"],64000)
            acquired+=len(archive)+len(signature);need(acquired<=250000000,"NATIVE_TRANSFER_CAP")
            f.write_bytes(archive);s.write_bytes(signature)
            fpos=path_unix(cyg,f);spos=path_unix(cyg,s);kpos=path_unix(cyg,kr)
            status=run([gpg,"--batch","--no-auto-key-retrieve","--no-auto-key-import","--no-auto-key-locate","--disable-dirmngr","--status-fd","1","--homedir",kpos,"--verify",spos,fpos],10000000,30).decode("utf-8","strict")
            signals=[line.split() for line in status.splitlines() if line.startswith("[GNUPG:] ")]
            valid=[v for v in signals if v[1]=="VALIDSIG"]
            need(len(valid)==1 and valid[0][2]==valid[0][-1]==SIGNER and any(v[1] in ("TRUST_FULLY","TRUST_ULTIMATE") for v in signals)
                 and not any(v[1] in ("BADSIG","ERRSIG","REVKEYSIG","EXPKEYSIG","EXPSIG","NO_PUBKEY") for v in signals),"NATIVE_SIGNER_TRUST")
            entries=run([tar,"-tf",fpos],10000000).decode("utf-8","strict").splitlines()
            verbose=run([tar,"-tvf",fpos],10000000).decode("utf-8","strict").splitlines()
            def exact_member(rel,cap):
                names=[e for e in entries if (e[2:] if e.startswith("./") else e)==rel]
                need(len(names)==1,"NATIVE_ARCHIVE_MEMBER")
                lines=[l for l in verbose if l.endswith(" "+names[0])]
                need(len(lines)==1 and lines[0].startswith("-"),"NATIVE_MEMBER_NOT_REGULAR")
                return run([tar,"-xOf",fpos,names[0]],cap)
            meta=exact_member(".PKGINFO",200000).decode("utf-8","strict")
            fields={}
            for line in meta.splitlines():
                if " = " in line:
                    k,val=line.split(" = ",1);fields.setdefault(k,[]).append(val)
            need(fields.get("pkgname")==["mingw-w64-ucrt-x86_64-"+n] and fields.get("pkgver")==[v] and {re.split("[<>=]",a,1)[0] for a in fields.get("depend",[])}=={"mingw-w64-ucrt-x86_64-"+a for a in x["deps"]},"NATIVE_PACKAGE_METADATA_DRIFT")
            for frow in mapping[n]:
                data=exact_member("ucrt64/"+frow["path"],60000000)
                need(len(data)==frow["bytes"] and sha(data)==frow["sha256"],"NATIVE_FILE_HASH")
                dest=root/frow["path"];dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("xb") as dst: dst.write(data)
            print("DC_UCRT_PRODUCER_PASS name="+n,flush=True)
        (root/"manifest.json").write_bytes(native_bytes)
        need({p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}==paths|{"manifest.json"},"NATIVE_FINAL_SET")
        ffi=Path(sys.base_prefix)/"DLLs/libffi-8.dll";ctypes_ext=Path(sys.base_prefix)/"DLLs/_ctypes.pyd"
        need(ordinary(ffi) and sha(ffi.read_bytes())==FFI_SHA and ordinary(ctypes_ext),"NATIVE_FFI_PROVIDER")
        required=set();consumers=set()
        for frow in files:
            p=root/frow["path"]
            need(ordinary(p) and p.stat().st_size==frow["bytes"] and sha(p.read_bytes())==frow["sha256"],"NATIVE_FINAL_FILE")
            if p.suffix==".dll":
                imports,symbols=pe_edges(p);need(imports==frow["imports"],"NATIVE_PE_IMPORT_DRIFT")
                system=Path(os.environ["SystemRoot"])/"System32"
                for name in imports:
                    if "bin/"+name not in paths and name!="libffi-8.dll" and not name.startswith(("api-ms-win-","ext-ms-win-")):
                        need(ordinary(system/name),"NATIVE_SYSTEM_IMPORT_MISSING")
                if symbols: required.update(symbols);consumers.add(frow["path"])
        _,symbols=pe_edges(ctypes_ext);need(bool(symbols),"NATIVE_FFI_CTYPES_SYMBOLS")
        required.update(symbols);consumers.add("_ctypes.pyd")
        shared=native["shared_runtime"]
        need(shared["sha256"]==FFI_SHA and consumers==set(shared["consumers"]) and required==set(shared["required_symbols"]) and len(required)==15 and required<=export_names(ffi),"NATIVE_FFI_EXPORTS")
        print("DC_UCRT_30_EXACT_PASS producers=23 native_files=30 ffi_symbols=15",flush=True)
        probe=ROOT/"scripts/ci_r02_relocated_native_probe.py"
        need(ordinary(probe),"NATIVE_PROBE_REQUIRED")
        source=probe.read_bytes();expected_source="8a860921403792fda361266fe19a341ee791e729097de052642ccfe0d3c0a965"
        if sha(source)!=expected_source:
            raw=source.replace(b"\r\n",b"\n")
            need(source==raw.replace(b"\n",b"\r\n") and sha(raw)==expected_source,"NATIVE_PROBE_SOURCE_HASH")
            source=raw
        need(sha(source)==expected_source,"NATIVE_PROBE_SOURCE_HASH")
        exact_probe=area/"native_probe.py";exact_probe.write_bytes(source)
        output=run([sys.executable,"-I","-B",exact_probe,root],1000000,180).decode("utf-8","strict").splitlines()
        need("R02_RELOCATED_NATIVE_MANIFEST_PASS" in output and output.count("R02_RELOCATED_NATIVE_SHARED_FFI_PASS")==2
             and "R02_RELOCATED_NATIVE_SOURCE_PASS" in output
             and sum(bool(re.fullmatch(r"R02_RELOCATED_NATIVE_MIME_PDF_PASS dlls=[0-9]+",v)) for v in output)==1,"NATIVE_PROBE_MARKERS")
        for line in output:
            if re.fullmatch(r"R02_RELOCATED_NATIVE_[A-Z_]+(?: dlls=[0-9]+)?",line): print(line,flush=True)
        print("DC_R13_NATIVE_SOURCE_FFI_PASS full_product=false setup=false clinical=false",flush=True)
        if backend_health:
            helper=ROOT/"scripts/ci_r13_backend_health.py"
            need(ordinary(helper) and helper.resolve(strict=True)==helper and helper.stat().st_nlink==1 and helper.stat().st_size==38015,"BACKEND_HELPER_PATH")
            with helper.open("rb") as source_file:
                actual=source_file.read(38016)
            need(len(actual)==38015 and sha(actual)=="3ca73293b921f948f6c280f6281e2b1b24fc56cef5cafe7b0d27a823bb3d1b2a","BACKEND_HELPER_HASH")
            lab=area/"backend-health";lab.mkdir()
            # Diagnostic only: preserve the former returncode/output caps. Never emit child stderr or raw stdout.
            try:
                child=subprocess.run(list(map(str,[sys.executable,"-I","-B",helper,root,lab])),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,check=False)
            except subprocess.TimeoutExpired:
                print("DC_R13_BACKEND_FAILURE stage=UNKNOWN kind=TIMEOUT label=NONE origin=UNKNOWN line=0",flush=True)
                raise RuntimeError("NATIVE_TOOL_FAILED") from None
            capped=len(child.stdout)<=1000000 and len(child.stderr)<=10000000
            if child.returncode!=0 or not capped:
                stages=frozenset(["ENTRY","HOST","RAW_PATHS","NATIVE_MANIFEST","MODEL_WEIGHTS","LOCAL_CONFIG","EPHEMERAL_ENV","DLL_DIR","EVENT_LOOP","AUDIT","RUNTIME_SAFETY_IMPORT","POLICY_CONFIG","PRODUCT_IMPORT","ORM_AND_SQLCIPHER_IMPORT","BASELINE","EMPTY_DB","UVICORN_LIFESPAN","HTTP_HEALTH","SERVER_SHUTDOWN","POSTCHECK","SQLITE_OPEN","SQLITE_QUERY","DONE","FONT_ASSETS"])
                kinds=frozenset(["MISSING_MODULE","IMPORT","PERMISSION","TIMEOUT","SQLITE","OS","VALUE","TYPE","ASSERTION","RUNTIME","OTHER"])
                labels=frozenset(["BACKEND_ARGS","BACKEND_BASELINE","BACKEND_CIPHER","BACKEND_DB_FILE","BACKEND_DB_NOT_FRESH","BACKEND_DRIVER_HEAD","BACKEND_EGRESS_OR_PROCESS_REFUSED","BACKEND_HEAD","BACKEND_HEALTH_CAP","BACKEND_HEALTH_HTTP","BACKEND_HEALTH_JSON","BACKEND_ISOLATION","BACKEND_LOCAL_CONFIG_REFUSED","BACKEND_MODEL_DIR","BACKEND_MODEL_PARENT","BACKEND_MODEL_WEIGHT_PRESENT","BACKEND_NATIVE_COUNT","BACKEND_NATIVE_EXACT_SET","BACKEND_NATIVE_FILE","BACKEND_NATIVE_MANIFEST","BACKEND_NATIVE_MANIFEST_HASH","BACKEND_NATIVE_MEMBER","BACKEND_NATIVE_MEMBER_HASH","BACKEND_NATIVE_PARENT","BACKEND_NOT_EMPTY","BACKEND_PANORAMIC_WEIGHT_PRESENT","BACKEND_PLAINTEXT_READABLE","BACKEND_PLAINTEXT_UNEXPECTED_ERROR","BACKEND_POLICY","BACKEND_POSTCHECK","BACKEND_RAW_PATHS","BACKEND_REPO","BACKEND_RUNNER","BACKEND_SHUTDOWN","BACKEND_STARTUP_FAILED","BACKEND_TABLES","BACKEND_TARGET","BACKEND_VERSION_LOOKUP_BLOCKED","BACKEND_FONT_ROOT","BACKEND_FONT_DISTRIBUTION","BACKEND_FONT_SOURCE","BACKEND_FONT_HASH","BACKEND_FONT_DEST","BACKEND_FONT_EXACT_SET","BACKEND_POSTCHECK_TABLES","BACKEND_POSTCHECK_AUDIT","BACKEND_POSTCHECK_VERSION_REFUSAL","BACKEND_IPV6_PROBE_PROVENANCE","BACKEND_POSTCHECK_IPV6_REFUSAL","PRODUCT_MEDIA_ROOT","PRODUCT_SQLITE_FK","PRODUCT_OTP_CONFIG","PRODUCT_OTP_DISABLED","PRODUCT_RESTORE_AMBIGUOUS","PRODUCT_RESTORE_PATH","NONE"])
                origins={"M001":98,"M002":56,"M003":60,"M004":52,"M005":262,"M006":113,"M007":179,"M008":57,"M009":445,"M010":123,"M011":1213,"M012":24,"M013":105,"M014":981,"M015":330,"M016":778,"M017":420,"M018":54,"M019":489,"M020":352,"M021":117,"M022":751,"M023":730,"M024":433,"M025":262,"M026":155,"M027":191,"M028":528,"M029":157,"M030":173,"M031":384,"M032":1237,"M033":319,"M034":525,"M035":153,"M036":109,"M037":280,"M038":606,"M039":210,"M040":142,"M041":71,"M042":499,"M043":199,"M044":822,"M045":159,"M046":155,"M047":411,"M048":634,"M049":54,"M050":17,"M051":1803,"M052":385,"M053":250,"M054":256,"M055":1085,"M056":270,"M057":165,"M058":146,"M059":398,"M060":442,"M061":82,"M062":405,"M063":1224,"M064":339,"M065":905,"M066":59,"M067":742,"M068":102,"M069":69,"M070":274,"M071":150,"M072":223,"M073":368,"M074":381,"M075":224,"M076":323,"M077":256,"M078":300,"M079":294,"M080":217,"M081":126,"M082":198,"M083":72,"M084":173,"M085":29}
                accepted=[]
                if capped:
                    if child.stdout.splitlines().count(b"DC_R13_LOCKED_LATIN_ASSETS_PASS files=13 bytes=5345048")==1:
                        print("DC_R13_LOCKED_LATIN_ASSETS_PASS files=13 bytes=5345048",flush=True)
                    if child.stdout.splitlines().count(b"DC_R13_EXPECTED_VERSION_PROBE_DENIED count=1")==1:
                        print("DC_R13_EXPECTED_VERSION_PROBE_DENIED count=1",flush=True)
                    if child.stdout.splitlines().count(b"DC_R13_EXPECTED_IPV6_PROBE_DENIED count=1")==1:
                        print("DC_R13_EXPECTED_IPV6_PROBE_DENIED count=1",flush=True)
                    denied_rows={}
                    denied_valid=True
                    for line in child.stdout.splitlines():
                        if not line.startswith(b"DC_R13_DENIED_EVENT"):
                            continue
                        match=re.fullmatch(rb"DC_R13_DENIED_EVENT stage=([A-Z_]+) event=(E0[1-9]|E10|UNKNOWN) count=([1-9][0-9]{0,3})",line)
                        if not match:
                            denied_valid=False
                            continue
                        phase,code,count=(v.decode("ascii") for v in match.groups())
                        key=(phase,code)
                        if phase not in stages and phase!="UNKNOWN" or key in denied_rows or len(denied_rows)>=(len(stages)+1)*11:
                            denied_valid=False
                            continue
                        denied_rows[key]=int(count)
                    if denied_valid:
                        for (phase,code),count in sorted(denied_rows.items()):
                            print(f"DC_R13_DENIED_EVENT stage={phase} event={code} count={count}",flush=True)
                    for line in child.stdout.splitlines():
                        match=re.fullmatch(rb"DC_R13_BACKEND_FAILURE stage=([A-Z_]+) kind=([A-Z_]+) label=([A-Z0-9_]+) origin=(M[0-9]{3}|UNKNOWN) line=([0-9]{1,5})",line)
                        if match:
                            stage,kind,label,origin,number=(v.decode("ascii") for v in match.groups())
                            public_line=int(number)
                            valid_origin=(origin=="UNKNOWN" and public_line==0) or (origin in origins and 1<=public_line<=origins[origin])
                            if stage in stages and kind in kinds and label in labels and valid_origin:
                                accepted.append((stage,kind,label,origin,public_line))
                if len(accepted)==1:
                    stage,kind,label,origin,public_line=accepted[0]
                    print(f"DC_R13_BACKEND_FAILURE stage={stage} kind={kind} label={label} origin={origin} line={public_line}",flush=True)
                else:
                    print("DC_R13_BACKEND_FAILURE stage=UNKNOWN kind=OTHER label=NONE origin=UNKNOWN line=0",flush=True)
                raise RuntimeError("NATIVE_TOOL_FAILED")
            output=child.stdout.decode("utf-8","strict").splitlines()
            need(output.count("DC_R13_LOCKED_LATIN_ASSETS_PASS files=13 bytes=5345048")==1,"BACKEND_FONT_MARKER")
            print("DC_R13_LOCKED_LATIN_ASSETS_PASS files=13 bytes=5345048",flush=True)
            need(output.count("DC_R13_EXPECTED_VERSION_PROBE_DENIED count=1")==1,"BACKEND_VERSION_REFUSAL_MARKER")
            print("DC_R13_EXPECTED_VERSION_PROBE_DENIED count=1",flush=True)
            need(output.count("DC_R13_EXPECTED_IPV6_PROBE_DENIED count=1")==1,"BACKEND_IPV6_REFUSAL_MARKER")
            print("DC_R13_EXPECTED_IPV6_PROBE_DENIED count=1",flush=True)
            markers=[v for v in output if re.fullmatch(r"DC_R13_CURRENT_SOURCE_BACKEND_HEALTH_PASS tables=[0-9]+ revision=neo000000033 users=0 patients=0 setup=false clinical=false",v)]
            need(len(markers)==1,"BACKEND_HEALTH_MARKER")
            print(markers[0],flush=True)

if __name__=="__main__":main()
