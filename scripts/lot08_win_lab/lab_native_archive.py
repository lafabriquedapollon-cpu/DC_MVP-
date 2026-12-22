"""Assemble LOT08 LAB native sidecar from the existing, unmodified package lock."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote,urlsplit
from urllib.request import urlopen
import json
import os
import re
import subprocess
import sys
import tempfile

from lab_scope import REPO, REF, SOURCE_HEAD, need, ordinary

LOCK_SHA = "b7b66dfaf69ad3ca37fc1f6a18836049b97553e654bcc4b73d30d2165521d224"
ORIGIN = "repo.msys2.org"
BAD = {"BADSIG","ERRSIG","REVKEYSIG","EXPKEYSIG","EXPSIG","KEYREVOKED","KEYEXPIRED","NO_PUBKEY","NODATA"}

def accepted_signature(raw):
    codes = [line.split()[1] for line in raw.splitlines()
             if line.startswith("[GNUPG:] ") and len(line.split())>=2]
    return (codes.count("VALIDSIG")==1 and codes.count("GOODSIG")==1
            and sum(x in {"TRUST_FULLY","TRUST_ULTIMATE"} for x in codes)==1
            and not BAD.intersection(codes))

def package_groups(raw):
    need(sha256(raw).hexdigest()==LOCK_SHA,"LOT08_NATIVE_LOCK_DRIFT")
    lock=json.loads(raw)
    need(lock["schema"]==1 and lock["scope"]=="synthetic-native-rehearsal",
         "LOT08_NATIVE_LOCK_SCOPE")
    groups=defaultdict(list)
    found=set()
    for row in lock["files"]:
        identity,entry=row["package"],row["path"]
        need(re.fullmatch(r"mingw-w64-x86_64-[A-Za-z0-9_.+-]+ [A-Za-z0-9_.+:-]+",identity),
             "LOT08_NATIVE_PACKAGE_INVALID")
        need(re.fullmatch(r"(?:bin/[a-z0-9_.+-]+\.dll|share/misc/magic\.mgc)",entry)
             and entry not in found and re.fullmatch(r"[0-9a-f]{64}",row["sha256"]) and row["bytes"]>0,
             "LOT08_NATIVE_MEMBER_INVALID")
        found.add(entry)
        groups[identity].append(row)
    need(len(found)==30 and len(groups)==24,"LOT08_NATIVE_LOCK_COUNTS")
    return lock,groups

def download(name,target,limit):
    url="https://"+ORIGIN+"/mingw/mingw64/"+quote(name,safe="-._")
    with urlopen(url,timeout=50) as resp:
        actual=urlsplit(resp.geturl())
        need(actual.scheme=="https" and actual.hostname==ORIGIN and actual.path==urlsplit(url).path,
             "LOT08_NATIVE_ARCHIVE_ORIGIN_REFUSED")
        count=0
        with target.open("xb") as f:
            while chunk:=resp.read(64<<10):
                count+=len(chunk)
                need(count<=limit,"LOT08_NATIVE_DOWNLOAD_LIMIT")
                f.write(chunk)
        need(count>0,"LOT08_NATIVE_ARCHIVE_EMPTY")

def scope():
    need(sys.platform=="win32" and os.getenv("GITHUB_ACTIONS")=="true"
         and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
         and os.getenv("GITHUB_REPOSITORY")==REPO and os.getenv("GITHUB_REF")==REF
         and sys.argv[1:] in ([],["--preflight"]), "LOT08_NATIVE_ARCHIVE_SCOPE_REFUSED")
    repo=Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    def git(*args):
        return subprocess.check_output(["git","-C",str(repo),*args],timeout=20)
    head=git("rev-parse","HEAD").decode().strip()
    need(head==os.environ["GITHUB_SHA"] and git("merge-base",SOURCE_HEAD,head).decode().strip()==SOURCE_HEAD,
         "LOT08_NATIVE_ARCHIVE_HEAD_REFUSED")
    frozen_lock=git("show",SOURCE_HEAD+":scripts/r02-native-bundle-lock.json")
    need((repo/"scripts/r02-native-bundle-lock.json").read_bytes()==frozen_lock,"LOT08_NATIVE_LOCK_OVERLAY_REFUSED")
    lock,groups=package_groups(frozen_lock)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if sys.argv[1:]==["--preflight"]:
        return repo,runner,lock,groups
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-lot08-") and ordinary(lab),
         "LOT08_NATIVE_LAB_REFUSED")
    return repo,lab,lock,groups

BASH=Path(r"C:\msys64\usr\bin\bash.exe")
def shell(command,*args,check=True):
    need(ordinary(BASH,file=True),"LOT08_NATIVE_MSYS2_REQUIRED")
    # Do not let Git for Windows or the caller's PATH select a different GPG.
    prefix = "export PATH=/usr/bin:/bin; "
    return subprocess.run([str(BASH),"--noprofile","--norc","-c",prefix+command,"lot08",*(str(a) for a in args)],
                          capture_output=True,stdin=subprocess.DEVNULL,check=check,timeout=100)

def locked_signature(home, package, sig):
    result=shell('gpg --batch --no-auto-key-retrieve --homedir "$(cygpath -u "$1")" --status-fd 1 --verify "$(cygpath -u "$2")" "$(cygpath -u "$3")"',
                 home,sig,package,check=False)
    status=result.stdout.decode("utf-8","replace")
    codes=re.findall(r"(?m)^\[GNUPG:\] ([A-Z_]+)",status)
    # No key IDs, local paths, raw stderr or signature material in CI logs.
    print("LOT08_GPG_STATUS rc="+str(result.returncode)+" tags="+",".join(codes),flush=True)
    need(result.returncode==0 and accepted_signature(status),"LOT08_NATIVE_SIGNATURE_NOT_TRUSTED")

def init_lab_keyring(tmp):
    home=tmp/"gnupg"
    home.mkdir(exist_ok=False)
    # Seed only from the canonical MSYS2 runner installation keyring; no keyserver or new trusted issuer.
    dependencies=shell('for c in pacman-key cygpath gpg tar; do command -v "$c" >/dev/null || { printf "LOT08_TOOL_MISSING %s\\n" "$c"; exit 127; }; done',check=False)
    print(dependencies.stdout.decode("ascii","replace").strip(),flush=True)
    need(dependencies.returncode==0,"LOT08_MSYS_BINARY_SET_INCOMPLETE")
    for phase,command in (
        ("seed", 'test -f /usr/share/pacman/keyrings/msys2.gpg && test -f /usr/share/pacman/keyrings/msys2-trusted'),
        ("init", 'pacman-key --gpgdir "$(cygpath -u "$1")" --init'),
        ("populate", 'pacman-key --gpgdir "$(cygpath -u "$1")" --populate msys2'),
    ):
        setup=shell(command,home,check=False)
        print("LOT08_KEYRING_PHASE="+phase+" RC="+str(setup.returncode),flush=True)
        need(setup.returncode==0,"LOT08_OFFICIAL_LOCAL_KEYRING_NOT_READY")
    print("LOT08_KEYRING_BOOTSTRAP_RC=0",flush=True)
    return home

def fetch_pair(identity,tmp):
    name,version=identity.split()
    filename=f"{name}-{version.split(':')[-1]}-any.pkg.tar.zst"
    package,sig=tmp/filename,tmp/(filename+".sig")
    download(filename,package,80<<20)
    download(filename+".sig",sig,64<<10)
    return package,sig

def preflight():
    _,runner,_,groups=scope()
    with tempfile.TemporaryDirectory(prefix="lot08-trust-preflight-",dir=runner) as temp:
        tmp=Path(temp)
        home=init_lab_keyring(tmp)
        identity=sorted(groups)[0]
        package,sig=fetch_pair(identity,tmp)
        locked_signature(home,package,sig)
        print("LOT08_FIRST_OFFICIAL_ARCHIVE_SIGNATURE_PASS "+identity,flush=True)

def stage():
    repo,lab,lock,groups=scope()
    sys.path.insert(0,str(repo/"scripts"))
    # Generic inspection primitives only; neither old entrypoint nor any branch-specific guard is invoked.
    from ci_r02_stage_native_bundle import ANCHORS, imported_dlls, qualify_shared_ffi
    from ci_r02_relocated_native_probe import verify
    dst=lab/"native-bundle"
    dst.mkdir(exist_ok=False)
    verified=[]
    with tempfile.TemporaryDirectory(prefix="lot08-trust-stage-",dir=lab.parent) as temp:
        tmp=Path(temp)
        home=init_lab_keyring(tmp)
        for identity,rows in sorted(groups.items()):
            name,version=identity.split()
            package,sig=fetch_pair(identity,tmp)
            locked_signature(home,package,sig)
            # Select named members only; never unpack to the installed toolchain prefix.
            members=shell('tar -tf "$(cygpath -u "$1")"',package).stdout.decode("utf-8").splitlines()
            def read_member(path):
                paths=[n for n in members if n in (path,"./"+path)]
                need(len(paths)==1,"LOT08_NATIVE_ARCHIVE_MEMBER_MISMATCH")
                return shell('tar -xOf "$(cygpath -u "$1")" -- "$2"',package,paths[0]).stdout
            kv=read_member(".PKGINFO").decode("utf-8").splitlines()
            need(f"pkgname = {name}" in kv and f"pkgver = {version}" in kv,"LOT08_NATIVE_ARCHIVE_VERSION_DRIFT")
            for row in rows:
                rel=row["path"]
                payload=read_member("mingw64/"+rel)
                need(len(payload)==row["bytes"] and sha256(payload).hexdigest()==row["sha256"],
                     "LOT08_NATIVE_ARCHIVE_FILE_DRIFT "+rel)
                target=dst/rel
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open("xb") as f: f.write(payload)
                if target.suffix==".dll":
                    need(imported_dlls(target)==row["imports"],"LOT08_NATIVE_DLL_IMPORT_DRIFT")
                    need(ANCHORS.get(target.name,row["sha256"])==row["sha256"],"LOT08_NATIVE_ANCHOR_DRIFT")
                else:
                    need(row["imports"]==[],"LOT08_NATIVE_MAGIC_IMPORT_DRIFT")
                verified.append(row)
            print("LOT08_SIGNED_LOCKED_PACKAGE_PASS "+identity,flush=True)
    entries=sorted(verified,key=lambda e:e["path"])
    need(entries==sorted(lock["files"],key=lambda e:e["path"]),"LOT08_NATIVE_SET_DRIFT")
    # External dependencies not provided by the exact bundle must be real system DLLs/API sets.
    built={Path(x["path"]).name for x in entries if x["path"].endswith(".dll")}
    system=Path(os.environ["SystemRoot"])/"System32"
    for entry in entries:
        need(all(d in built or d.startswith(("api-ms-win-","ext-ms-win-")) or ordinary(system/d,file=True)
                 for d in entry["imports"]),"LOT08_NATIVE_DLL_CLOSURE_DRIFT")
    shared=qualify_shared_ffi(dst,entries)
    manifest={"schema":2,"scope":"synthetic-native-rehearsal","shared_runtime":shared,
              "files":[r for r in entries if r["path"]!="bin/libffi-8.dll"]}
    (dst/"manifest.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    need(len(verify(dst))==29,"LOT08_NATIVE_RUNTIME_COUNT_DRIFT")
    print("LOT08_NATIVE_ARCHIVE_PASS packages=24 locked=30 sidecar=29 shared=1",flush=True)

if __name__=="__main__":
    preflight() if sys.argv[1:]==["--preflight"] else stage()
