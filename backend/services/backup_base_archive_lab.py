"""R33-H isolated historical BASE_DIR file preservation; no source discovery or live apply."""
import hashlib
import os
from pathlib import Path
import stat
import sys

FLAG="DC_R33_BASE_ARCHIVE_LAB"
PREFIX="legacy-archives/"
CAPTURED="legacy-base-v1/"
MAX_FILE=16*1024*1024

def need(ok,reason):
    if not ok:
        raise ValueError("R33_"+reason)

def guard():
    root=Path(os.environ["DC_LAB_ROOT"])
    need(os.environ.get(FLAG)=="1" and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal" and not getattr(sys,"frozen",False)
         and root.resolve(strict=True)==root and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.name.startswith(("dc-j41-r22-r28-r30-c-final-","dc-j41-win-r22-r28-r30-c-final-")),"BASE_ARCHIVE_GUARD")
    return root

def mapped(value):
    from backend.services.backup_pair_lab import _safe_name
    guard()
    need(isinstance(value,str) and value.startswith(PREFIX),"BASE_ARCHIVE_PREFIX")
    _safe_name(value)
    # Restrict this first positive contract to a single approved relative family.
    need(len(value.split("/"))==2 and value.lower().endswith(".pdf"),"BASE_ARCHIVE_PATH")
    return CAPTURED+value

def verified(path,size,digest,root):
    from backend.services.backup_pair_lab import _regular
    need(root in path.parents and path.resolve(strict=True)==path,"BASE_ARCHIVE_PATH")
    _regular(path)
    st=path.lstat()
    need(type(size) is int and 0<size<=MAX_FILE and st.st_size==size,"BASE_ARCHIVE_SIZE")
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
    with os.fdopen(fd,"rb") as f:
        before=os.fstat(f.fileno())
        data=f.read(MAX_FILE+1)
        after=os.fstat(f.fileno())
    need((st.st_dev,st.st_ino,st.st_size)==(before.st_dev,before.st_ino,before.st_size)
         and before.st_nlink==1 and stat.S_ISREG(before.st_mode)
         and (before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_size,after.st_mtime_ns,after.st_ctime_ns)
         and len(data)==size and hashlib.sha256(data).hexdigest()==digest,"BASE_ARCHIVE_HASH")
    return data

def stage(media,value,size,digest):
    from lab.lot05_r30final_legacy import mkdir
    root=guard()
    need(media==root/"rehearsal-media","BASE_ARCHIVE_SOURCE_ROOT")
    relative=mapped(value)
    source=root/"legacy-base-fixture"/value
    data=verified(source,size,digest,root)
    dest=media/relative
    need(not os.path.lexists(media/CAPTURED.rstrip("/")),"BASE_ARCHIVE_DEST_EXISTS")
    mkdir(media/CAPTURED.rstrip("/"))
    mkdir(dest.parent)
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0),0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    need(verified(dest,size,digest,root)==verified(source,size,digest,root),"BASE_ARCHIVE_STAGE")
    return relative

def validate_source(conn,media):
    root=guard()
    need(media==root/"rehearsal-media","BASE_ARCHIVE_SOURCE_ROOT")
    from backend.services.backup_pair_lab import _inventory
    expected={}
    for value,size,digest,patient,tenant,uploader,employer in conn.execute(
        "SELECT d.file_path,d.file_size,d.file_hash,d.patient_id,p.employer_id,d.uploaded_by_id,u.employer_id "
        "FROM document_archives d JOIN patients p ON p.id=d.patient_id "
        "LEFT JOIN users u ON u.id=d.uploaded_by_id WHERE d.file_path LIKE 'legacy-archives/%'"):
        need(tenant is not None and uploader is not None and (employer or uploader)==tenant,"BASE_ARCHIVE_TENANT")
        rel=mapped(value)
        need(rel.casefold() not in {k.casefold() for k in expected},"BASE_ARCHIVE_ALIAS")
        need(verified(root/"legacy-base-fixture"/value,size,digest,root)==verified(media/rel,size,digest,root),"BASE_ARCHIVE_SOURCE_CHANGED")
        expected[rel]=[size,digest]
    if expected:
        need(_inventory(root/"legacy-base-fixture")=={k.removeprefix(CAPTURED):v for k,v in expected.items()},"BASE_ARCHIVE_FILE_SET")
    return expected

def resolve_document(doc,media):
    root=guard()
    need(root in media.parents and media.resolve(strict=True)==media,"BASE_ARCHIVE_TARGET_ROOT")
    target=media/mapped(doc.file_path)
    verified(target,doc.file_size,doc.file_hash,root)
    return target
