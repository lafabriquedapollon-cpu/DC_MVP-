"""R30 FINAL: explicit synthetic legacy-root preservation adapter.

No product path discovery, no migration, no apply. R33 must bind this
capture to quiescence and an approved source-root contract. Original legacy
file content has no historical authenticated hash; this proves equality at
the captured point, not retrospective integrity.
"""
import hashlib,os,stat,sys
from pathlib import Path
from backend.services import backup_pair_lab as pair
from backend.services.acte_attachment_access import legacy_attachment_path

PREFIX="legacy-actes-v1/"
MAX_FILE=16*1024*1024
MAX_TOTAL=64*1024*1024

def need(ok,reason):
    if not ok:
        raise ValueError("R30FINAL_"+reason)

def guard(root):
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and not getattr(sys,"frozen",False) and root==Path(os.environ["DC_LAB_ROOT"])
         and root.resolve(strict=True)==root and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.name.startswith(("dc-j41-r22-r28-r30-final-","dc-j41-win-r22-r28-r30-final-","dc-j41-r22-r28-r30-c-final-","dc-j41-win-r22-r28-r30-c-final-")),"ROOT")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        need(stat.S_IMODE(root.stat().st_mode)==0o700,"PRIVATE_ROOT")

def mkdir(path):
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import mkdir_private_child
        mkdir_private_child(path.parent,path.name)
    else:
        path.mkdir(mode=0o700)

def read(root,base,name):
    # Only names prevalidated by plan(c) and a root explicitly scoped below.
    p=legacy_attachment_path(str(base),name)
    need(p.resolve(strict=True)==p and root in p.parents,"PATH")
    s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=MAX_FILE,"FILE")
    fd=os.open(p,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
    with os.fdopen(fd,"rb") as f:
        before=os.fstat(f.fileno())
        data=f.read(MAX_FILE+1)
        after=os.fstat(f.fileno())
    need((s.st_dev,s.st_ino,s.st_size)==(before.st_dev,before.st_ino,before.st_size)
         and before.st_nlink==1 and stat.S_ISREG(before.st_mode)
         and (before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_size,after.st_mtime_ns,after.st_ctime_ns)
         and len(data)==before.st_size,"CHANGED")
    return data

def inventory(root,media,base,bindings):
    guard(root)
    need(base in (root/"legacy-actes-fixture",media/"legacy-actes-v1") and
         root in media.parents and media.resolve(strict=True)==media and
         base.is_dir() and base.resolve(strict=True)==base,"LEGACY_ROOT")
    need((base/"actes").is_dir() and (base/"actes").resolve(strict=True)==base/"actes","LEGACY_ROOT")
    if os.name!="nt":
        need(all(stat.S_IMODE(p.stat().st_mode)==0o700 for p in (base,base/"actes")),"PRIVATE_LEGACY")
    actual=pair._inventory(base)
    need(set(actual)=={"actes/"+n for n in bindings},"FILE_SET")
    need(sum(v[0] for v in actual.values())<=MAX_TOTAL,"TOTAL")
    result={}
    for n,binding in bindings.items():
        data=read(root,base,n)
        value=[len(data),hashlib.sha256(data).hexdigest()]
        need(actual["actes/"+n]==value,"CHANGED")
        result[PREFIX+"actes/"+n]=value
    need(pair._inventory(base)==actual,"CHANGED")
    return result

def stage(root,media,bindings):
    source=root/"legacy-actes-fixture"
    dest=media/"legacy-actes-v1"
    expected=inventory(root,media,source,bindings)
    need(not os.path.lexists(dest),"DEST_EXISTS")
    mkdir(dest)
    mkdir(dest/"actes")
    for n in bindings:
        data=read(root,source,n)
        fd=os.open(dest/"actes"/n,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0),0o600)
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    need(inventory(root,media,dest,bindings)==expected and inventory(root,media,source,bindings)==expected,"STAGE_MISMATCH")
    return expected
