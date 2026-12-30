"""One bounded Windows dependency qualification, no app or patient data."""
import base64, csv, hashlib, io, json, os, platform, re, stat, subprocess, sys, tempfile, venv, zipfile
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
GRAPH_SHA = "3cbb50acae773ce61b278fb3958103f0c21bf9e8265c81e7f2c8f70e27b89c36"
REGISTER_SHA = "d685f7ecd50d30e2fa815fc9d10d2ea578ab3401078b5f5b44795655943e54e9"
PREFIX = "https://files.pythonhosted.org/packages/"
BOOTSTRAP = [
 ("pip","26.3.1","81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl",1951159,"5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb"),
 ("setuptools","84.1.0","18/02/b4bbb90f8f29e334898ff45c6d9b1fffaa6f378017052b3023a06262b5f7/setuptools-84.1.0-py3-none-any.whl",819380,"5231689c6ac8156cd155cfb98c3fd6fb252c3e7e9bd3d78b64d3c55f132624c9"),
 ("wheel","0.46.3","87/22/b76d483683216dde3d67cba61fb2444be8d5be289bf628c13fc0fd90e5f9/wheel-0.46.3-py3-none-any.whl",30557,"4b399d56c9d9338230118d705d9737a2a468ccca63d5e813e2a4fc7815d8bc4d"),
 ("packaging","26.4","ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl",140049,"81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2"),
]
SDIST = ("7c/af/249d1576653b69c20b9ac30e284b63bd94af6a175d72d87813235caf2482/http_ece-1.2.1.tar.gz",8830,"8c6ab23116bbf6affda894acfd5f2ca0fb8facbcbb72121c11c75c33e7ce8cff")
ECE_SHA = "0208c2e59c9f636a2104bb05a7ae35c0c014a9f37d0cab36bc2716ff4717cb73"
ECE_MEMBERS = {
    "http_ece/__init__.py": (13073,"2ddd0f18e1b0c287fe6bea53be7fbab1d950fe15b7184bb80ffabd98c40433f9"),
    "http_ece-1.2.1.dist-info/METADATA": (1092,"3b8e06fc02362bedcf735facecbd835149af5f339e6827a68496df5f53349d08"),
    "http_ece-1.2.1.dist-info/WHEEL": (109,"b1d79969c780e8d17f44d95e0be20b5e9cf59027ced65d1261615d8df943f04d"),
    "http_ece-1.2.1.dist-info/top_level.txt": (9,"fbbe03a364f0c71fa6a5da8082763a4a301f86771d8f92ce2bd2269976c3b63e"),
    "http_ece-1.2.1.dist-info/RECORD": (380,"c7b929355ae65d9e77c00e49fdf680f8b41d30bfea2600806e161e63d6931473"),
}
PIP = ["-m","pip","--isolated","--disable-pip-version-check","--no-cache-dir"]

def need(ok, label):
    if not ok:
        raise RuntimeError(label)

def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise RuntimeError("REDIRECT_REFUSED")

OPENER = build_opener(ProxyHandler({}), NoRedirect())

def fetch(url, path, size, digest):
    u = urlsplit(url)
    need(u.scheme=="https" and u.hostname in {"files.pythonhosted.org","download-r2.pytorch.org"}
         and u.port in (None,443) and not (u.username or u.password or u.query or u.fragment)
         and unquote(u.path.rsplit("/",1)[-1])==path.name and not path.exists(), "URL_OR_PATH")
    need(0<size<=300_000_000 and re.fullmatch(r"[0-9a-f]{64}",digest), "SIZE_OR_HASH")
    h=hashlib.sha256(); count=0
    with OPENER.open(Request(url,headers={"Accept-Encoding":"identity","User-Agent":"DC-R13-runtime/1"}),timeout=60) as r, path.open("xb") as out:
        need(r.geturl()==url,"FINAL_URL")
        while chunk:=r.read(1024*1024):
            count+=len(chunk)
            need(count<=size,"OVER_SIZE")
            h.update(chunk);out.write(chunk)
    need(count==size and h.hexdigest()==digest,"DOWNLOAD_IDENTITY")

def norm(s):
    return re.sub(r"[-_.]+","-",s).lower()

def meta(path,n,v):
    with zipfile.ZipFile(path) as z:
        m=[q for q in z.infolist() if re.fullmatch(r"[^/]+\.dist-info/METADATA",q.filename)]
        need(len(m)==1 and m[0].file_size<=2_000_000,"META_SELECTION")
        msg=BytesParser().parsebytes(z.read(m[0]))
    need(len(msg.get_all("Name",[]))==1 and len(msg.get_all("Version",[]))==1
         and norm(msg["Name"])==n and msg["Version"]==v,"META_IDENTITY")

def run(py,args,env,cwd,timeout=600):
    subprocess.run([str(py),"-I","-B",*args],env=env,cwd=cwd,timeout=timeout,check=True)

def make_venv(p):
    venv.EnvBuilder(with_pip=True,system_site_packages=False).create(p)
    return p/"Scripts"/"python.exe"

def install(py,env,cwd,wh,rows):
    lock=cwd/"pins.txt"
    lock.write_text("".join(f"{n}=={v} --hash=sha256:{h}\n" for n,v,h in rows),encoding="ascii")
    run(py,PIP+["install","--no-index","--no-deps","--only-binary=:all:","--require-hashes","--find-links",str(wh),"-r",str(lock)],env,cwd)

def diagnostic_ece_members(z, infos):
    # Diagnostic only: no change to acceptance, no member payload in logs.
    for i in infos:
        size,digest=ECE_MEMBERS[i.filename]
        mode=(i.external_attr>>16)&0xffff
        regular=not i.is_dir() and stat.S_IFMT(mode) in (0,stat.S_IFREG)
        info={"name":i.filename,"expected_size":size,"actual_size":i.file_size,
              "expected_sha256":digest,"create_system":i.create_system,
              "external_attr":i.external_attr,"mode":mode,"regular":regular,
              "flags":i.flag_bits,"extra_len":len(i.extra),"comment_len":len(i.comment),
              "compression":i.compress_type,"date_time":i.date_time}
        if regular and not (i.flag_bits&1) and 0<=i.file_size<=20000 and i.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
            try:
                with z.open(i) as member:
                    raw=member.read(20001)
                if len(raw)==i.file_size and len(raw)<=20000:
                    info["actual_sha256"]=hashlib.sha256(raw).hexdigest()
                else:
                    info["hash_status"]="size_mismatch"
            except Exception:
                info["hash_status"]="read_refused"
        else:
            info["hash_status"]="not_regular_or_bounded"
        print("DC_ECE_MEMBER_DIAGNOSTIC "+json.dumps(info,sort_keys=True,separators=(",",":")),flush=True)

def exact_ece_payload(path):
    # Only ZIP container metadata may differ between Linux and Windows.
    # Every uncompressed member, including WHEEL and RECORD, stays exact.
    recname="http_ece-1.2.1.dist-info/RECORD"
    need(path.stat().st_size<=20000,"ECE_CONTAINER_SIZE")
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        need(len(infos)==5 and {i.filename for i in infos}==set(ECE_MEMBERS)
             and not z.comment,"ECE_MEMBER_SET")
        diagnostic_ece_members(z,infos)
        for i in infos:
            size,digest=ECE_MEMBERS[i.filename]
            mode=(i.external_attr>>16)&0xffff
            need(not i.is_dir() and stat.S_IFMT(mode) in (0,stat.S_IFREG) and not (i.flag_bits&1)
                 and not i.extra and not i.comment and i.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
                 and i.file_size==size,"ECE_MEMBER_TYPE_SIZE")
            raw=z.read(i)
            need(hashlib.sha256(raw).hexdigest()==digest,"ECE_MEMBER_HASH")
        need(z.testzip() is None,"ECE_CRC")
        record=list(csv.reader(io.StringIO(z.read(recname).decode("utf-8"),newline="")))
    need(len(record)==5 and all(len(x)==3 for x in record)
         and {x[0] for x in record}==set(ECE_MEMBERS),"ECE_RECORD_SET")
    for fname,h,sz in record:
        if fname==recname:
            need(h==sz=="","ECE_RECORD_SELF")
        else:
            size,digest=ECE_MEMBERS[fname]
            token=base64.urlsafe_b64encode(bytes.fromhex(digest)).decode("ascii").rstrip("=")
            need(h=="sha256="+token and sz==str(size),"ECE_RECORD_VALUE")

def canonicalize_windows_ece(raw):
    # Exact observed Windows intermediate only; final acceptance stays historical.
    need(len(raw)==4865 and hashlib.sha256(raw).hexdigest()=="d27f5ec32ee8d66d500a1c2a392681fda0bfa4ac5a92064dbf28e847782d1372","ECE_INTERMEDIATE_RAW_IDENTITY")
    metaname="http_ece-1.2.1.dist-info/METADATA"
    recname="http_ece-1.2.1.dist-info/RECORD"
    observed=dict(ECE_MEMBERS)
    observed[metaname]=(1125,"13be42774f0fa5e7ceb8eb3dfb1cfc70d950c68499334e1cce77149dc71769ea")
    observed[recname]=(380,"aeec682b21dd37d0663787624035091204797dbbf69fe6c16bc69ee17967cc85")
    stamp=(2024,8,8,0,10,46)
    payload={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos=z.infolist()
        need([i.filename for i in infos]==list(ECE_MEMBERS) and not z.comment,"ECE_INTERMEDIATE_MEMBER_SET")
        for i in infos:
            size,digest=observed[i.filename]
            mode=(i.external_attr>>16)&0xffff
            attrs=2176057344 if i.filename==recname else 2176188416
            need(not i.is_dir() and stat.S_IFMT(mode)==stat.S_IFREG
                 and i.create_system==0 and i.external_attr==attrs and i.flag_bits==0
                 and not i.extra and not i.comment and i.compress_type==zipfile.ZIP_DEFLATED
                 and i.date_time==stamp and i.file_size==size,"ECE_INTERMEDIATE_MEMBER_TYPE_SIZE")
            data=z.read(i)
            need(len(data)==size and hashlib.sha256(data).hexdigest()==digest,"ECE_INTERMEDIATE_MEMBER_HASH")
            payload[i.filename]=data
        need(z.testzip() is None,"ECE_INTERMEDIATE_CRC")
    def record_token(digest):
        return "sha256="+base64.urlsafe_b64encode(bytes.fromhex(digest)).decode("ascii").rstrip("=")
    record=list(csv.reader(io.StringIO(payload[recname].decode("utf-8"),newline="")))
    need(len(record)==5 and all(len(x)==3 for x in record)
         and {x[0] for x in record}==set(observed),"ECE_INTERMEDIATE_RECORD_SET")
    for fname,h,sz in record:
        if fname==recname:
            need(h==sz=="","ECE_INTERMEDIATE_RECORD_SELF")
        else:
            size,digest=observed[fname]
            need(h==record_token(digest) and sz==str(size),"ECE_INTERMEDIATE_RECORD_VALUE")
    metadata=payload[metaname]
    need(metadata.count(b"\r\n")==33 and metadata.count(b"\r")==33 and metadata.count(b"\n")==33,"ECE_METADATA_LINE_ENDINGS")
    canonical=metadata.replace(b"\r\n",b"\n")
    size,digest=ECE_MEMBERS[metaname]
    need(len(canonical)==size and hashlib.sha256(canonical).hexdigest()==digest,"ECE_CANONICAL_METADATA")
    old_size,old_digest=observed[metaname]
    old_row=f"{metaname},{record_token(old_digest)},{old_size}\n".encode("ascii")
    new_row=f"{metaname},{record_token(digest)},{size}\n".encode("ascii")
    need(payload[recname].count(old_row)==1,"ECE_CANONICAL_RECORD_ROW")
    payload[metaname]=canonical
    payload[recname]=payload[recname].replace(old_row,new_row,1)
    for fname,(expected_size,expected_digest) in ECE_MEMBERS.items():
        need(len(payload[fname])==expected_size and hashlib.sha256(payload[fname]).hexdigest()==expected_digest,"ECE_CANONICAL_MEMBER_HASH")
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as final:
        for fname in ECE_MEMBERS:
            entry=zipfile.ZipInfo(fname,stamp)
            entry.create_system=3
            entry.external_attr=0x81b40000 if fname==recname else 0x81a40000
            final.writestr(entry,payload[fname],compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
    result=output.getvalue()
    need(len(result)<=20000,"ECE_CANONICAL_CONTAINER_SIZE")
    return result

def exact_checkout_locks():
    # GitHub Windows can translate LF to CRLF when checking out text.
    # Use the approved commit's actual blob bytes, not a relaxed hash comparison.
    expected = {
        "scripts/r13-candidate-versions.json": GRAPH_SHA,
        "scripts/r13-windows-wheel-register.json": REGISTER_SHA,
        "scripts/r02-desktop-proven-versions.json": "df92e3da52fcb7961fb95659d7dd014f6e47d2fe26ad9a86b0593c6acf9061a3",
        "scripts/ci_r13_candidate_versions.py": "e48ab17639f6ee314b20924a7886b8102970de05f445451423b8f0fddb9caae5",
    }
    head = subprocess.check_output(["git", "rev-parse", "HEAD"],cwd=ROOT,text=True).strip()
    need(head == os.environ.get("GITHUB_SHA"), "CHECKOUT_HEAD")
    for name,digest in expected.items():
        path=ROOT/name
        need(path.is_file() and not path.is_symlink(),"CHECKOUT_LOCK_PATH")
        raw=subprocess.check_output(["git","cat-file","blob",head+":"+name],cwd=ROOT)
        need(hashlib.sha256(raw).hexdigest()==digest,"GIT_BLOB_IDENTITY")
        present=path.read_bytes()
        if present != raw:
            need(b"\r" not in raw and present==raw.replace(b"\n",b"\r\n"),"UNEXPECTED_CHECKOUT_BYTES")
            path.write_bytes(raw)
            print("DC_CHECKOUT_CRLF_RESTORED "+name,flush=True)
        need(sha(path)==digest,"LOCK_IDENTITY")
    print("DC_EXACT_CHECKOUT_LOCKS_PASS count=4",flush=True)

def main(native_startup=False,backend_health=False):
    need(not backend_health or native_startup,"BACKEND_NATIVE_PREREQUISITE")
    need(os.name=="nt" and sys.version_info[:3]==(3,12,10) and platform.machine().upper()=="AMD64"
         and os.environ.get("GITHUB_ACTIONS")=="true","TARGET")
    exact_checkout_locks()
    graph=ROOT/"scripts/r13-candidate-versions.json"; reg=ROOT/"scripts/r13-windows-wheel-register.json"
    need(sha(graph)==GRAPH_SHA and sha(reg)==REGISTER_SHA,"LOCK_IDENTITY")
    pins=json.loads(graph.read_bytes())["packages"]; register=json.loads(reg.read_bytes()); rows=register["wheels"]
    need(len(pins)==187 and len(rows)==186 and not register["gaps"] and register["graph_sha256"]==GRAPH_SHA
         and {r["name"] for r in rows}==set(pins)-{"http-ece"} and len({r["filename"] for r in rows})==186
         and all(r["version"]==pins[r["name"]] for r in rows)
         and sum(r["bytes"] for r in rows)==538509742,"GRAPH_COVERAGE")
    native_temp=None
    if native_startup:
        need(os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1468617084"
             and os.environ.get("GITHUB_REPOSITORY_OWNER_ID")=="262976758" and os.environ.get("GITHUB_REF")=="refs/heads/main"
             and re.fullmatch(r"[0-9a-f]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA"),"NATIVE_PUBLIC_EXACT_HOST")
        temp_path=Path(os.environ["RUNNER_TEMP"])
        need(temp_path.is_absolute() and temp_path.is_dir() and not temp_path.is_symlink()
             and not (getattr(temp_path.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT),"NATIVE_RUNNER_TEMP")
        native_temp=temp_path.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="dc-r13-",dir=native_temp) as t:
        work=Path(t); wh=work/"wheels"; wh.mkdir(); boot=work/"boot";boot.mkdir()
        env={k:os.environ[k] for k in ("SystemRoot","WINDIR","COMSPEC","PATH","PATHEXT") if k in os.environ}
        env.update({"HOME":t,"USERPROFILE":t,"APPDATA":t,"LOCALAPPDATA":t,"TEMP":t,"TMP":t,
                    "PIP_CONFIG_FILE":os.devnull,"PIP_NO_INDEX":"1","PYTHONNOUSERSITE":"1",
                    "PYTHONDONTWRITEBYTECODE":"1","SOURCE_DATE_EPOCH":"1723075847","TZ":"UTC","LC_ALL":"C","PYTHONHASHSEED":"0"})
        # Check the unique source exception before downloading the large runtime graph.
        for n,v,s,size,digest in BOOTSTRAP:
            p=boot/s.rsplit("/",1)[-1]; fetch(PREFIX+s,p,size,digest);meta(p,n,v)
        s,size,digest=SDIST; source=boot/s.rsplit("/",1)[-1];fetch(PREFIX+s,source,size,digest)
        copies=[]
        for i in range(2):
            build=work/f"build{i}";build.mkdir(); py=make_venv(build/"env")
            install(py,env,build,boot,[(n,v,h) for n,v,_,_,h in BOOTSTRAP])
            out=build/"out";out.mkdir()
            run(py,PIP+["wheel","--no-index","--no-deps","--no-build-isolation","--check-build-dependencies",
                         "--wheel-dir",str(out),str(source)],env,build,120)
            p=out/"http_ece-1.2.1-py2.py3-none-any.whl"
            need(p.is_file() and len(list(out.iterdir()))==1,"ECE_OUTPUT")
            meta(p,"http-ece","1.2.1");copies.append(p)
        intermediate_sha=sha(copies[0])
        need(intermediate_sha==sha(copies[1]),"ECE_WINDOWS_REPRODUCIBILITY")
        print(f"DC_ECE_TARGET_RAW bytes={copies[0].stat().st_size} sha256={intermediate_sha}",flush=True)
        finals=[]
        for i,candidate in enumerate(copies):
            need(candidate.stat().st_size==4865,"ECE_INTERMEDIATE_RAW_SIZE")
            with candidate.open("rb") as source_file:
                raw=source_file.read(4866)
            data=canonicalize_windows_ece(raw)
            final_dir=work/f"canonical{i}";final_dir.mkdir()
            final=final_dir/candidate.name
            with final.open("xb") as output:
                output.write(data)
            exact_ece_payload(final)
            meta(final,"http-ece","1.2.1");finals.append(final)
        target_sha=sha(finals[0])
        need(target_sha==sha(finals[1]) and finals[0].read_bytes()==finals[1].read_bytes(),"ECE_CANONICAL_REPRODUCIBILITY")
        print(f"DC_ECE_CANONICAL_RAW bytes={finals[0].stat().st_size} sha256={target_sha}",flush=True)
        (wh/finals[0].name).write_bytes(finals[0].read_bytes())
        need(sha(wh/finals[0].name)==target_sha,"ECE_COPY_IDENTITY")
        print("DC_ECE_TARGET_CONTENT_PARITY_PASS count=5 historical_raw_equal="+str(target_sha==ECE_SHA).lower(),flush=True)
        for i,r in enumerate(rows,1):
            n=r["name"]; name=r["filename"]
            need(re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",name),"FILENAME")
            p=wh/name;fetch(r["url"],p,r["bytes"],r["sha256"]);meta(p,n,pins[n])
            if i%20==0 or i==186: print(f"DC_WHEEL_BYTES {i}/186",flush=True)
        runtime=work/"runtime";runtime.mkdir();py=make_venv(runtime/"env")
        install(py,env,runtime,boot,[(BOOTSTRAP[0][0],BOOTSTRAP[0][1],BOOTSTRAP[0][4])])
        install(py,env,runtime,wh,[(r["name"],r["version"],r["sha256"]) for r in rows]+[("http-ece","1.2.1",target_sha)])
        run(py,PIP+["check"],env,runtime,60)
        run(py,[str(ROOT/"scripts/ci_r13_candidate_versions.py"),str(ROOT/"scripts/r02-desktop-proven-versions.json"),
                str(graph),"--observe-installed"],env,runtime,60)
        print("DC_WIN187_RUNTIME_PASS full187=true dependency_check=true resolver_proven=false ffi=false product=false setup=false clinical=false",flush=True)
        if native_startup:
            sources=[("scripts/ci_r13_native_startup.py",20127,251,"f64a60cb05a010cb19fbe99b651ce39a5d4123fb86ef7eccd6f9da7ad753e108")]
            if backend_health:
                sources.append(("scripts/ci_r13_backend_health.py",32692,377,"b2d269f50e213f2997c64af3383768f484f9e3940d9d9f60d6e9470adeccfd48"))
            for name,size,lf,expected in sources:
                helper=ROOT/name
                def helper_regular():
                    directory=helper.parent
                    return directory.is_dir() and not directory.is_symlink() and directory.resolve(strict=True)==directory and not (getattr(directory.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT) and helper.is_file() and not helper.is_symlink() and helper.resolve(strict=True)==helper and stat.S_ISREG(helper.stat().st_mode) and helper.stat().st_nlink==1 and not (getattr(helper.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
                need(helper_regular(),"NATIVE_HELPER_CHECKOUT_PATH")
                head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True,timeout=20).strip()
                need(head==os.environ.get("GITHUB_SHA") and head==os.environ.get("DC_EXPECTED_SHA"),"NATIVE_HELPER_CHECKOUT_HEAD")
                tree_entry=subprocess.check_output(["git","ls-tree",head,"--",name],cwd=ROOT,text=True,timeout=20).strip()
                need(re.fullmatch(r"100644 blob [0-9a-f]{40}\t"+re.escape(name),tree_entry),"NATIVE_HELPER_GIT_PATH")
                blob_size=subprocess.check_output(["git","cat-file","-s",head+":"+name],cwd=ROOT,text=True,timeout=20).strip()
                need(blob_size==str(size),"NATIVE_HELPER_BLOB_SIZE")
                raw=subprocess.check_output(["git","cat-file","blob",head+":"+name],cwd=ROOT,timeout=20)
                need(len(raw)==size and b"\r" not in raw and raw.count(b"\n")==lf and hashlib.sha256(raw).hexdigest()==expected,"NATIVE_HELPER_GIT_BLOB")
                need(helper_regular() and helper.stat().st_size in (size,size+lf),"NATIVE_HELPER_CHECKOUT_SIZE")
                with helper.open("rb") as source_file:
                    present=source_file.read(size+lf+1)
                need(helper_regular() and len(present)==helper.stat().st_size,"NATIVE_HELPER_CHECKOUT_READ")
                if present!=raw:
                    need(present==raw.replace(b"\n",b"\r\n"),"NATIVE_HELPER_SOURCE_HASH")
                    need(helper_regular(),"NATIVE_HELPER_RESTORE_PATH")
                    helper.write_bytes(raw)
                need(helper_regular() and helper.stat().st_size==size and sha(helper)==expected,"NATIVE_HELPER_SOURCE_HASH")
            native_env=dict(env)
            win=Path(os.environ["SystemRoot"]).resolve(strict=True)
            native_env["PATH"]=os.pathsep.join(map(str,(win/"System32",win)))
            for key in ("GITHUB_ACTIONS","RUNNER_ENVIRONMENT","GITHUB_REPOSITORY_ID","GITHUB_REPOSITORY_OWNER_ID","GITHUB_REF","GITHUB_SHA","DC_EXPECTED_SHA","RUNNER_TEMP"):
                need(key in os.environ,"NATIVE_HOST_CONTEXT_MISSING")
                native_env[key]=os.environ[key]
            print("DC_NATIVE_STARTUP_PREREQUISITES_READY",flush=True)
            native_helper=ROOT/"scripts/ci_r13_native_startup.py"
            run(py,[str(native_helper)]+(["--backend-health"] if backend_health else []),native_env,runtime,1200)

if __name__=="__main__":
    need(sys.argv[1:] in ([],["--native-startup"],["--backend-health"]),"INVALID_ARGUMENTS")
    main(bool(sys.argv[1:]),sys.argv[1:]==["--backend-health"])
