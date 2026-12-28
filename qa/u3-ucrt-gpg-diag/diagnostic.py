"""One public package only; diagnostic evidence, not native qualification."""
import hashlib,json,os,re,subprocess,sys,tempfile,urllib.request
from pathlib import Path
from urllib.parse import urlparse
PIN="bbb3902c8d814bb32e8dee71859ec8742f74ed94ef3e8d2da23518caf329e168"
URL="https://mirror.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-brotli-1.2.1-2-any.pkg.tar.zst"
ALLOWED={"87771331B3F1FF5263856A6D974C8BE49078F532","5F944B027F7FE2091985AA2EFA11531AA0AA7F57"}
def require(c,m):
    if not c:raise RuntimeError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlparse(newurl);require(u.scheme=="https" and not u.username and not u.password,"NONHTTPS_REDIRECT")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def get(url,maximum):
    opener=urllib.request.build_opener(HTTPSOnly,urllib.request.ProxyHandler({}))
    with opener.open(url,timeout=25) as r:
        require(urlparse(r.geturl()).scheme=="https","FINAL_URL_REFUSED")
        data=r.read(maximum+1)
    require(0<len(data)<=maximum,"PUBLIC_DOWNLOAD_BOUND");return data
def invoke(args,timeout=30):
    env=os.environ.copy();env["LC_ALL"]="C";env["LANG"]="C"
    return subprocess.run([str(x) for x in args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env=env)
def classify(code,stdout,stderr):
    rows=[v.split() for v in stdout.splitlines() if v.startswith("[GNUPG:] ") and len(v.split())>=2]
    tags={v[1] for v in rows}
    valid=[v for v in rows if v[1]=="VALIDSIG" and len(v)>2]
    signers=[v[2] for v in valid if re.fullmatch("[A-Fa-f0-9]{40,64}",v[2])]
    primary=[v[-1] for v in valid if re.fullmatch("[A-Fa-f0-9]{40,64}",v[-1])]
    missing=[v[2] for v in rows if v[1]=="NO_PUBKEY" and len(v)>2 and re.fullmatch("[A-Fa-f0-9]{16,64}",v[2])]
    sig_err=[v[-2:] for v in rows if v[1]=="ERRSIG" and len(v)>=8 and all(re.fullmatch("[0-9]+",x) for x in v[-2:])]
    low=stderr.lower()
    errors=[]
    patterns={
      "PATH_OR_FILE_NOT_FOUND":r"no such file|file not found|cannot find the file|can't open|cannot open|can't access",
      "KEYRING_OR_TRUSTDB":r"trustdb|keyring|keyblock resource|key database|database_open",
      "PERMISSION_DENIED":r"permission denied|access is denied",
      "INVALID_OPTION":r"invalid option|unknown option|unrecognized option",
      "MISSING_PUBLIC_KEY":r"no public key",
      "INVALID_SIGNATURE_FORMAT":r"no valid openpgp data|not a detached signature|invalid packet|invalid signature",
      "SIGNATURE_MISMATCH":r"bad signature",
      "EXPIRED_OR_REVOKED":r"expired|revoked",
      "GPG_AGENT_OR_DAEMON":r"agent|dirmngr|ipc connect",
    }
    for key,pattern in patterns.items():
        if re.search(pattern,low):errors.append(key)
    good=(code==0 and len(valid)==1 and bool(ALLOWED.intersection(signers+primary)) and bool(tags.intersection({"TRUST_FULLY","TRUST_ULTIMATE"})) and not tags.intersection({"BADSIG","ERRSIG","REVKEYSIG","EXPKEYSIG","EXPSIG","NO_PUBKEY","KEYEXPIRED","SIGEXPIRED"}))
    if good:reason="TRUSTED_SIGNATURE_VALID"
    elif "NO_PUBKEY" in tags or "MISSING_PUBLIC_KEY" in errors:reason="MISSING_PUBLIC_KEY"
    elif tags.intersection({"REVKEYSIG","EXPKEYSIG","EXPSIG","KEYEXPIRED","SIGEXPIRED"}) or "EXPIRED_OR_REVOKED" in errors:reason="EXPIRED_OR_REVOKED"
    elif "BADSIG" in tags or "SIGNATURE_MISMATCH" in errors:reason="SIGNATURE_MISMATCH"
    elif "NODATA" in tags or "INVALID_SIGNATURE_FORMAT" in errors:reason="INVALID_SIGNATURE_FORMAT"
    elif "INVALID_OPTION" in errors:reason="TOOL_OPTION_UNSUPPORTED"
    elif "PERMISSION_DENIED" in errors:reason="PERMISSION_DENIED"
    elif "PATH_OR_FILE_NOT_FOUND" in errors:reason="PATH_OR_FILE_NOT_FOUND"
    elif "KEYRING_OR_TRUSTDB" in errors:reason="KEYRING_OR_TRUSTDB"
    elif valid and not ALLOWED.intersection(signers+primary):reason="SIGNER_NOT_ALLOWLISTED"
    elif valid and not tags.intersection({"TRUST_FULLY","TRUST_ULTIMATE"}):reason="TRUST_NOT_FULL"
    else:reason="UNKNOWN_GPG_FAILURE"
    return {"returncode":code,"status_tags":sorted(tags),"stderr_categories":errors,"public_signer_fingerprint":signers,"public_primary_fingerprint":primary,"missing_public_key_id":missing,"errsig_numeric_tail":sig_err,"trusted":good,"reason":reason}
def main():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.environ.get("GITHUB_REPOSITORY_ID")=="1512324335" and os.environ.get("GITHUB_REF")=="refs/heads/main" and re.fullmatch(r"[a-f0-9]{40}",os.environ.get("GITHUB_SHA","")) and os.environ.get("GITHUB_SHA")==os.environ.get("DC_EXPECTED_SHA"),"PRIVATE_EXACT_QA_ONLY")
    base=Path(r"C:\msys64");gpg=base/"usr/bin/gpg.exe";cygpath=base/"usr/bin/cygpath.exe";pacman=base/"usr/bin/pacman.exe";keyring=base/"etc/pacman.d/gnupg"
    require(gpg.is_file() and cygpath.is_file() and pacman.is_file() and keyring.is_dir(),"MSYS2_TRUST_TOOLS_MISSING")
    ver=invoke([gpg,"--version"]);pv=invoke([pacman,"-Q","msys2-keyring"])
    print("UCRT_GPG_ENV "+json.dumps({"gpg_version":re.search(r"gpg \(GnuPG\) ([0-9.]+)",ver.stdout.decode("utf-8","replace")).group(1) if re.search(r"gpg \(GnuPG\) ([0-9.]+)",ver.stdout.decode("utf-8","replace")) else "UNKNOWN","keyring_version":pv.stdout.decode("utf-8","replace").strip() if re.fullmatch(r"msys2-keyring [A-Za-z0-9.+:-]+",pv.stdout.decode("utf-8","replace").strip()) else "UNKNOWN","trustdb_present":(keyring/"trustdb.gpg").is_file(),"public_ring_present":(keyring/"pubring.kbx").is_file() or (keyring/"pubring.gpg").is_file()}),flush=True)
    with tempfile.TemporaryDirectory(prefix="dc-ucrt-gpg-diag-",dir=os.environ["RUNNER_TEMP"]) as t:
        root=Path(t);f=root/"brotli.pkg.tar.zst";s=root/"brotli.pkg.tar.zst.sig"
        b=get(URL,50_000_000);require(sha(b)==PIN,"ARCHIVE_SHA_DRIFT");f.write_bytes(b);s.write_bytes(get(URL+".sig",64_000))
        print("UCRT_ONE_ARCHIVE_SHA_PASS "+json.dumps({"archive_sha256":sha(b),"signature_sha256":sha(s.read_bytes()),"signature_bytes":s.stat().st_size}),flush=True)
        def convert(p):
            a=invoke([cygpath,"-u",str(p)]);require(a.returncode==0,"CYGPATH_UNIX_FAILED")
            pos=a.stdout.decode("utf-8","strict").strip()
            require(pos.startswith("/") and "\n" not in pos and "\r" not in pos,"CYGPATH_UNIX_INVALID")
            w=invoke([cygpath,"-w",pos]);require(w.returncode==0 and Path(w.stdout.decode("utf-8","strict").strip()).resolve(strict=True)==p.resolve(strict=True),"PATH_ROUNDTRIP_FAILED")
            return pos
        kpos,spos,fpos=map(convert,(keyring,s,f))
        # Same package, same signature, same existing keyring; no key retrieval/import.
        opts=["--batch","--no-auto-key-retrieve","--no-auto-key-import","--no-auto-key-locate","--disable-dirmngr","--status-fd","1"]
        def verify(label,k,sig,file):
            a=invoke([gpg,*opts,"--homedir",k,"--verify",sig,file])
            result=classify(a.returncode,a.stdout.decode("utf-8","replace"),a.stderr.decode("utf-8","replace"))
            print("UCRT_GPG_DIAG "+json.dumps({"path_representation":label,**result},sort_keys=True),flush=True)
            return result
        win=verify("WINDOWS_SLASH",keyring.as_posix(),s.as_posix(),f.as_posix())
        pos=verify("POSIX_CYGPATH",kpos,spos,fpos)
        # Validate only observations, never accept native baseline. No fallback for R1.
        if not win["trusted"] and pos["trusted"] and win["reason"]=="PATH_OR_FILE_NOT_FOUND": verdict="CONFIRMED_PATH_REPRESENTATION"
        elif win["trusted"] and pos["trusted"]:verdict="R1_FAILURE_NOT_REPRODUCED"
        elif win["reason"]==pos["reason"]:verdict="HOLD_"+win["reason"]
        else:verdict="HOLD_DIVERGENT_DIAGNOSTIC"
        print("UCRT_GPG_DIAGNOSTIC_ONLY "+json.dumps({"verdict":verdict,"qualification":False,"key_import":False,"trust_changed":False,"package_extracted":False,"runtime_started":False},sort_keys=True),flush=True)
if __name__=="__main__":main()
