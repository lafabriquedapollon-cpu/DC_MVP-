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

def stage():
    need(sys.platform=="win32" and os.getenv("GITHUB_ACTIONS")=="true"
         and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
         and os.getenv("GITHUB_REPOSITORY")==REPO and os.getenv("GITHUB_REF")==REF
         and not sys.argv[1:], "LOT08_NATIVE_ARCHIVE_SCOPE_REFUSED")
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
    lab=Path(sys.prefix).resolve(strict=True)
    need(lab.parent==runner and lab.name.startswith("dc-full-deps-lot08-") and ordinary(lab),
         "LOT08_NATIVE_LAB_REFUSED")
    bash=Path(r"C:\msys64\usr\bin\bash.exe")
    need(ordinary(bash,file=True),"LOT08_NATIVE_MSYS2_REQUIRED")
    sys.path.insert(0,str(repo/"scripts"))
    # Generic inspection primitives only; neither old entrypoint nor any branch-specific guard is invoked.
    from ci_r02_stage_native_bundle import ANCHORS, imported_dlls, qualify_shared_ffi
    from ci_r02_relocated_native_probe import verify
    dst=lab/"native-bundle"
    dst.mkdir(exist_ok=False)
    verified=[]
    def shell(command,*args):
        return subprocess.run([str(bash),"--noprofile","--norc","-c",command,"lot08",*(str(a) for a in args)],
                              capture_output=True,stdin=subprocess.DEVNULL,check=True,timeout=100).stdout
    with tempfile.TemporaryDirectory(prefix="lot08-signed-native-",dir=lab) as temp:
        tmp=Path(temp)
        for identity,rows in sorted(groups.items()):
            name,version=identity.split()
            filename=f"{name}-{version.split(':')[-1]}-any.pkg.tar.zst"
            package,sig=tmp/filename,tmp/(filename+".sig")
            download(filename,package,80<<20)
            download(filename+".sig",sig,64<<10)
            status=shell('gpg --batch --no-auto-key-retrieve --homedir /etc/pacman.d/gnupg --status-fd 1 --verify "$(cygpath -u "$1")" "$(cygpath -u "$2")"',sig,package).decode("utf-8","replace")
            need(accepted_signature(status),"LOT08_NATIVE_SIGNATURE_NOT_TRUSTED "+name)
            # Select one named regular member, write only to a fresh known destination, never unpack the package to a prefix.
            members=shell('tar -tf "$(cygpath -u "$1")"',package).decode("utf-8").splitlines()
            def read_member(path):
                paths=[n for n in members if n in (path,"./"+path)]
                need(len(paths)==1,"LOT08_NATIVE_ARCHIVE_MEMBER_MISMATCH")
                return shell('tar -xOf "$(cygpath -u "$1")" -- "$2"',package,paths[0])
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
    stage()
