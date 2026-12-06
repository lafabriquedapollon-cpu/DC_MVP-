"""R6-B: reversible migration rehearsal. CI-only; never a production entry point.

Source is a private synthetic fixture; SQLCipher copies are disposable. No
production root read, no automatic activation, no unlink of clinical objects.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from backend.services import offline_backup_runtime_lab as offline
from backend.services import acte_attachment_storage as storage
from backend.services.acte_attachment_access import PREFIX
from lab.lot05_j44a3_r4_attachments import plan, verify_fixture
from lab.lot05_j44a3_r3_photos import require

def mark(label):
    print("J44A6B_"+label+"_PASS",flush=True)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def check_error(fn,reason):
    try:
        fn()
    except ValueError as exc:
        require(str(exc)=="A3_"+reason,"R6B_WRONG_ERROR_"+reason)
    else:
        raise ValueError("A3_R6B_EXPECTED_"+reason)

def denied_format(fn):
    try:
        fn()
    except HTTPException as exc:
        require(exc.status_code in (413,422),"R6B_FORMAT_STATUS")
    else:
        raise ValueError("A3_R6B_FORMAT_ACCEPTED")

def scan(root,db,key,legacy):
    with closing(offline._conn(db,key)) as c:
        manifest=verify_fixture(c,root,legacy)
        rows={}
        for aid,pid,pract,raw in c.execute("SELECT id,patient_id,praticien_id,attachments FROM actes ORDER BY id"):
            values=json.loads(raw) if raw is not None else []
            if values:
                rows[aid]=(pid,pract,raw,tuple(values))
    offline._sidecars(db)
    return manifest,rows

def read_source(legacy,name,record):
    # Reopen the specific fixture through a directory descriptor; compare
    # against independently captured inventory, not just the current length.
    fd=os.open(legacy,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.stat(name,dir_fd=fd,follow_symlinks=False)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink==1,"R6B_SOURCE_TYPE")
        require(st.st_size==record["size"] and st.st_size<=storage.MAX_BYTES,"R6B_SOURCE_SIZE")
        f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(f,"rb") as stream:
            before=os.fstat(stream.fileno())
            require((st.st_dev,st.st_ino,st.st_size)==(before.st_dev,before.st_ino,before.st_size),"R6B_SOURCE_RACE")
            data=stream.read(storage.MAX_BYTES+1)
            after=os.fstat(stream.fileno())
            require((before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_size,after.st_mtime_ns,after.st_ctime_ns),"R6B_SOURCE_RACE")
        require(len(data)==record["size"] and digest(data)==record["sha256"],"R6B_SOURCE_DIGEST")
        return data
    finally:
        os.close(fd)

@contextmanager
def canonical_fixture(root,media):
    guarded,_,expected=offline.guard()
    require(guarded==root and expected==media,"R6B_GUARD")
    with TemporaryDirectory(prefix=".rehearsal-r6b-",dir=root) as d:
        destination=Path(d)
        original=os.environ["MEDIA_ROOT"]
        os.environ["MEDIA_ROOT"]=str(destination)
        try:
            yield destination
        finally:
            os.environ["MEDIA_ROOT"]=original

@dataclass(frozen=True)
class Entry:
    name: str
    binding: tuple
    size: int
    sha256: str
    url: str

def stage_batch(legacy,manifest):
    # Validate EVERY source before creating any new envelope. A PDF or other
    # unsupported historical format blocks the whole candidate batch.
    total=0
    for name,record in manifest.items():
        data=read_source(legacy,name,record)
        storage._image(data)
        total+=len(data)
        require(total<=64*1024*1024,"R6B_TOTAL")
    entries=[]
    for name,record in manifest.items():
        data=read_source(legacy,name,record)
        url=storage.stage_attachment(record["binding"],data)
        entries.append(Entry(name,record["binding"],record["size"],record["sha256"],url))
    return tuple(entries)

def verify_entries(legacy,manifest,entries):
    require(len(entries)==len(manifest) and {e.name for e in entries}==set(manifest),"R6B_ENTRY_SET")
    require(len({e.url for e in entries})==len(entries),"R6B_TARGET_ALIAS")
    require(set(os.listdir(legacy))==set(manifest),"R6B_SOURCE_SET")
    for e in entries:
        record=manifest[e.name]
        require((e.binding,e.size,e.sha256)==(record["binding"],record["size"],record["sha256"]),"R6B_ENTRY_BINDING")
        require(e.url.startswith(PREFIX) and storage.is_canonical(e.url[len(PREFIX):]),"R6B_TARGET_URL")
        data=read_source(legacy,e.name,record)
        try:
            stored,_=storage.read_attachment(e.binding,e.url[len(PREFIX):])
        except HTTPException:
            raise ValueError("A3_R6B_TARGET_UNVERIFIED") from None
        require(data==stored and digest(stored)==e.sha256,"R6B_TARGET_DIGEST")

def targets(rows,entries):
    mapping={PREFIX+e.name:e.url for e in entries}
    return {aid:json.dumps([mapping[url] for url in values]) for aid,(_,_,_,values) in rows.items()}

def transition(copy,key,rows,entries,legacy,manifest,reverse=False,interrupt=False):
    # The real SQLCipher transaction is executed only on a disposable copy.
    # All rows must match either the original or the complete target state.
    # Publication and reversal are all-or-nothing, and idempotent on retry.
    from sqlcipher3 import dbapi2 as sqlcipher
    verify_entries(legacy,manifest,entries)
    new=targets(rows,entries)
    expected={aid:raw for aid,(_,_,raw,_) in rows.items()}
    before,after=(new,expected) if reverse else (expected,new)
    with closing(sqlcipher.connect(copy.as_uri()+"?mode=rw",uri=True)) as c:
        c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN IMMEDIATE")
        try:
            actual={}
            owners={e.binding[2]:e.binding for e in entries}
            for aid,(pid,pract,_,_) in rows.items():
                row=c.execute("SELECT a.patient_id,a.praticien_id,p.employer_id,COALESCE(u.employer_id,u.id),a.attachments FROM actes a JOIN patients p ON p.id=a.patient_id JOIN users u ON u.id=a.praticien_id WHERE a.id=?",(aid,)).fetchone()
                require(row is not None and row[:4]==(pid,pract,owners[aid][0],owners[aid][0]),"R6B_BINDING_CHANGED")
                actual[aid]=row[4]
            # No new external attachment ownership or alias may appear.
            all_values=[]
            for aid,raw in c.execute("SELECT id,attachments FROM actes"):
                if aid not in rows:
                    values=json.loads(raw) if raw is not None else []
                    require(values in (None,[]),"R6B_SCOPE_CHANGED")
                else:
                    all_values.extend(json.loads(raw))
            require(len({v.casefold() for v in all_values})==len(all_values),"R6B_SCOPE_CHANGED")
            if actual==after:
                c.rollback()
                return "already"
            require(actual==before,"R6B_STALE_STATE")
            for i,(aid,(pid,pract,_,_)) in enumerate(rows.items()):
                count=c.execute("UPDATE actes SET attachments=? WHERE id=? AND patient_id=? AND praticien_id=? AND attachments IS ?",(after[aid],aid,pid,pract,before[aid])).rowcount
                require(count==1,"R6B_CAS")
                if interrupt and i==0:
                    raise ValueError("A3_R6B_INTERRUPTED")
            require(c.execute("PRAGMA foreign_key_check").fetchone() is None,"R6B_FK")
            c.commit()
            return "changed"
        except Exception:
            c.rollback()
            raise

def read_rows(copy,key):
    with closing(offline._conn(copy,key)) as c:
        result=dict(c.execute("SELECT id,attachments FROM actes ORDER BY id"))
        require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and c.execute("PRAGMA foreign_key_check").fetchone() is None,"R6B_INTEGRITY")
    offline._sidecars(copy)
    return result

def write(copy,key,sql,args):
    from sqlcipher3 import dbapi2 as sqlcipher
    with closing(sqlcipher.connect(copy.as_uri()+"?mode=rw",uri=True)) as c:
        c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute(sql,args)
        c.commit()
    offline._sidecars(copy)

def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from PIL import Image
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        source_hash=pair.archive._sha256(db)
        source_media=pair._inventory(media)
        with TemporaryDirectory(prefix=".r6b-db-",dir=root) as tmp:
            copy=Path(tmp)/"fixture.db"
            shutil.copyfile(db,copy)
            legacy=root/"legacy-actes-fixture"
            legacy.mkdir(mode=0o700)
            try:
                names=["acte_901_1893456000_first.png","acte_901_1893456000_second.png","acte_902_1893456000_third.png"]
                for i,name in enumerate(names):
                    out=io.BytesIO()
                    Image.new("RGB",(48,48),(40+i*30,80,120)).save(out,format="PNG")
                    (legacy/name).write_bytes(out.getvalue())
                write(copy,key,"UPDATE actes SET attachments=? WHERE id=901",(json.dumps([PREFIX+n for n in names[:2]]),))
                write(copy,key,"UPDATE actes SET attachments=? WHERE id=902",(json.dumps([PREFIX+names[2]]),))
                manifest,rows=scan(root,copy,key,legacy)
                require(len(manifest)==3 and len(rows)==2 and len({v["binding"][0] for v in manifest.values()})==2,"R6B_PLAN")
                mark("EXACT_TWO_CABINET_INVENTORY")
                originals=read_rows(copy,key)
                original_bytes={n:(legacy/n).read_bytes() for n in names}
                # A missing, extra, or modified source cannot be silently adopted.
                (legacy/"extra.png").write_bytes(b"x")
                check_error(lambda:scan(root,copy,key,legacy),"LEGACY_DISK_SET")
                (legacy/"extra.png").unlink()
                mark("EXTRA_SOURCE_REFUSED")
                (legacy/names[0]).unlink()
                check_error(lambda:scan(root,copy,key,legacy),"LEGACY_DISK_SET")
                (legacy/names[0]).write_bytes(original_bytes[names[0]])
                mark("MISSING_SOURCE_REFUSED")
                with canonical_fixture(root,media) as dest:
                    # Negative format before ANY canonical write.
                    bad=legacy/names[2]
                    bad.write_bytes(b"%PDF-1.4\n% SYNTHETIC UNSUPPORTED\n")
                    rejected=dict(manifest)
                    rejected[names[2]]={**manifest[names[2]],"size":bad.stat().st_size,"sha256":digest(bad.read_bytes())}
                    denied_format(lambda:stage_batch(legacy,rejected))
                    require(not (dest/"acte-attachments").exists() and read_rows(copy,key)==originals,"R6B_PARTIAL_STAGE")
                    bad.write_bytes(original_bytes[names[2]])
                    mark("UNSUPPORTED_BATCH_NO_WRITE")
                    entries=stage_batch(legacy,manifest)
                    verify_entries(legacy,manifest,entries)
                    require(read_rows(copy,key)==originals,"R6B_EARLY_PUBLICATION")
                    mark("STAGED_BYTES_EXACT_DB_UNCHANGED")
                    paths=[storage._location(e.binding,e.url[len(PREFIX):])[0] for e in entries]
                    require(len(set(paths))==3 and all(p.is_relative_to(dest) and p.read_bytes().startswith(storage.MAGIC) for p in paths),"R6B_ENCRYPTED")
                    mark("OPAQUE_ENCRYPTED_TARGETS")
                    # Serialize/reload the synthetic manifest (not an authenticated
                    # production migration journal). Simulate process restart.
                    journal=Path(tmp)/"synthetic-plan.json"
                    with journal.open("x") as f:
                        json.dump([e.__dict__ for e in entries],f)
                        f.flush()
                        os.fsync(f.fileno())
                    journal.chmod(0o600)
                    entries=tuple(Entry(**{**e,"binding":tuple(e["binding"])}) for e in json.loads(journal.read_text()))
                    verify_entries(legacy,manifest,entries)
                    mark("REOPEN_STAGED_PLAN")
                    src=legacy/names[0]
                    altered=bytearray(original_bytes[names[0]])
                    altered[-1]^=1
                    src.write_bytes(altered)
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest),"R6B_SOURCE_DIGEST")
                    require(read_rows(copy,key)==originals,"R6B_SOURCE_REFUSAL")
                    src.write_bytes(original_bytes[names[0]])
                    mark("SOURCE_CHANGED_BEFORE_COMMIT_REFUSED")
                    blob=paths[0].read_bytes()
                    paths[0].write_bytes(blob[:-1]+bytes([blob[-1]^1]))
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest),"R6B_TARGET_UNVERIFIED")
                    require(read_rows(copy,key)==originals,"R6B_TARGET_REFUSAL")
                    paths[0].write_bytes(blob)
                    mark("CORRUPT_TARGET_REFUSED")
                    paths[0].unlink()
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest),"R6B_TARGET_UNVERIFIED")
                    paths[0].write_bytes(blob)
                    mark("MISSING_TARGET_REFUSED")
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest,interrupt=True),"R6B_INTERRUPTED")
                    require(read_rows(copy,key)==originals,"R6B_INTERRUPTION_ATOMIC")
                    mark("MID_TRANSACTION_ROLLBACK")
                    # A valid but stale same-act edit must not be overwritten.
                    stale=json.dumps([PREFIX+names[1],PREFIX+names[0]])
                    write(copy,key,"UPDATE actes SET attachments=? WHERE id=901",(stale,))
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest),"R6B_STALE_STATE")
                    require(read_rows(copy,key)[901]==stale,"R6B_STALE_OVERWRITTEN")
                    write(copy,key,"UPDATE actes SET attachments=? WHERE id=901",(originals[901],))
                    mark("STALE_REFERENCE_CAS_REFUSED")
                    require(transition(copy,key,rows,entries,legacy,manifest)=="changed","R6B_PUBLISH")
                    expected=targets(rows,entries)
                    require(read_rows(copy,key)==expected,"R6B_PERSISTENCE")
                    mark("ATOMIC_TWO_CABINET_PUBLICATION")
                    require(transition(copy,key,rows,entries,legacy,manifest)=="already","R6B_RESUME")
                    require(read_rows(copy,key)==expected,"R6B_RESUME_STATE")
                    mark("IDEMPOTENT_COMMIT_RETRY")
                    for e in entries:
                        actual,_=storage.read_attachment(e.binding,e.url[len(PREFIX):])
                        require(actual==original_bytes[e.name],"R6B_READBACK")
                    mark("POST_COMMIT_READBACK")
                    # A mixed publication state is never auto-completed.
                    write(copy,key,"UPDATE actes SET attachments=? WHERE id=901",(originals[901],))
                    check_error(lambda:transition(copy,key,rows,entries,legacy,manifest),"R6B_STALE_STATE")
                    write(copy,key,"UPDATE actes SET attachments=? WHERE id=901",(expected[901],))
                    mark("MIXED_STATE_REFUSED")
                    require(transition(copy,key,rows,entries,legacy,manifest,reverse=True)=="changed","R6B_REVERSE")
                    require(read_rows(copy,key)==originals,"R6B_REVERSE_EXACT")
                    mark("REVERSAL_EXACT_REFERENCES")
                    require(transition(copy,key,rows,entries,legacy,manifest,reverse=True)=="already","R6B_REVERSE_RETRY")
                    mark("IDEMPOTENT_REVERSAL")
                    require(all((legacy/n).read_bytes()==v for n,v in original_bytes.items()) and all(p.is_file() for p in paths),"R6B_RETENTION")
                    mark("ORIGINALS_AND_CIPHERTEXT_RETAINED")
                # No restore authorization is granted even after this isolated migration.
                from lab.lot05_j44a_runtime import expected_error
                expected_error(lambda:offline.inventory(copy,key),"OFFLINE_UNREVIEWED_POPULATED_TABLE:actes")
                mark("RESTORE_WHITELIST_UNCHANGED")
            finally:
                shutil.rmtree(legacy)
        offline._sidecars(db)
        require(pair.archive._sha256(db)==source_hash and pair._inventory(media)==source_media,"R6B_SOURCE_MUTATION")
        mark("SOURCE_DB_MEDIA_UNCHANGED")
    print("J44A6B_21_CHECKS_COMPLETE_SYNTHETIC_ONLY",flush=True)

if __name__=="__main__":
    main()
