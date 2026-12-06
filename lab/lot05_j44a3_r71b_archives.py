"""R7.1-B1: isolated archive provenance and legacy candidate preflight.
No real legacy directory is opened; no restore authorization or product mutation.
"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import shutil
from dataclasses import dataclass, replace

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r71_documents import refuse, need, sha
from lab.lot05_j44a3_r3_photos import require

def mark(name):
    print("J44A71B_"+name+"_PASS",flush=True)

@dataclass(frozen=True)
class Record:
    patient: int
    uploader: int
    group: str
    version: int
    latest: bool
    path: str
    size: int
    digest: str

def qualify(records, owners, users, legacy):
    from backend.services import backup_pair_lab as pair
    inventory=pair._inventory(legacy)
    seen=set()
    groups={}
    for r in records:
        need(r.patient in owners and r.uploader in users
             and users[r.uploader]==owners[r.patient],"PROVENANCE_TENANT")
        need(type(r.version) is int and r.version>0
             and type(r.latest) is bool and bool(r.group),"VERSION_INVALID")
        # Explicit LAB-only mapping, never BASE_DIR or arbitrary absolute paths.
        need(r.path.startswith("legacy/documents/"),"LEGACY_SCOPE")
        name=pair._safe_name(r.path.removeprefix("legacy/documents/"))
        need(name.casefold() not in seen,"LEGACY_ALIAS")
        seen.add(name.casefold())
        need(name in inventory,"LEGACY_MISSING")
        need(inventory[name]==[r.size,r.digest],"LEGACY_DIGEST")
        groups.setdefault(r.group,[]).append(r)
    for group in groups.values():
        need(len({r.patient for r in group})==1,"GROUP_PATIENT")
        versions=sorted(r.version for r in group)
        need(versions==list(range(1,len(group)+1)),"GROUP_VERSIONS")
        need([r.version for r in group if r.latest]==[len(group)],"GROUP_LATEST")
    need(set(inventory)=={r.path.removeprefix("legacy/documents/") for r in records},"LEGACY_EXTRA")
    return tuple((r.patient,r.group,r.version,r.digest) for r in records)

def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from backend.services import archive_service as ars
    from backend import database,models
    from sqlalchemy import create_engine,event
    from sqlalchemy.pool import NullPool
    from sqlalchemy.orm import Session
    from sqlcipher3 import dbapi2 as cipher
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        source=sha(db)
        media_before=pair._inventory(media)
        baseline=root/"r71-template-baseline.db"
        offline._sidecars(baseline)
        base_hash=sha(baseline)
        with closing(offline._conn(baseline,key)) as c:
            owners=dict(c.execute("SELECT id,employer_id FROM patients"))
            users=dict(c.execute("SELECT id,COALESCE(employer_id,id) FROM users"))
            require(len(set(owners.values()))==2,"R71B_TWO_TENANTS")
            patients=sorted(owners)
            p=patients[0]
            q=next(x for x in patients if owners[x]!=owners[p])
            a,b=owners[p],owners[q]
            require(users[a]==a and users[b]==b,"R71B_OWNER")
        with TemporaryDirectory(prefix=".r71b-",dir=root) as tmp:
            tmp=Path(tmp)
            legacy=tmp/"legacy"
            legacy.mkdir()
            def fixture(name,data):
                (legacy/name).write_bytes(data)
                return len(data),hashlib.sha256(data).hexdigest()
            n1,h1=fixture("first.pdf",b"%PDF-1.4 synthetic version 1")
            n2,h2=fixture("second.pdf",b"%PDF-1.4 synthetic version 2")
            r1=Record(p,a,"synthetic-group",1,False,"legacy/documents/first.pdf",n1,h1)
            r2=Record(p,a,"synthetic-group",2,True,"legacy/documents/second.pdf",n2,h2)
            good=[r1,r2]
            def verify(rows):
                return qualify(rows,owners,users,legacy)
            require(len(verify(good))==2,"R71B_POSITIVE")
            mark("LEGACY_BOUNDED_POSITIVE")
            refuse(lambda:verify([r1,replace(r2,uploader=b)]),"PROVENANCE_TENANT")
            mark("UPLOADER_CROSS_TENANT")
            refuse(lambda:verify([r1,replace(r2,patient=999999999)]),"PROVENANCE_TENANT")
            mark("PATIENT_UNKNOWN")
            refuse(lambda:verify([r1,replace(r2,patient=q,uploader=b)]),"GROUP_PATIENT")
            mark("GROUP_CROSS_PATIENT")
            refuse(lambda:verify([r1,replace(r2,version=1)]),"GROUP_VERSIONS")
            mark("DUPLICATE_VERSION")
            refuse(lambda:verify([r1,replace(r2,version=3)]),"GROUP_VERSIONS")
            mark("VERSION_GAP")
            refuse(lambda:verify([replace(r1,latest=True),r2]),"GROUP_LATEST")
            mark("DUPLICATE_LATEST")
            refuse(lambda:verify([r1,replace(r2,latest=False)]),"GROUP_LATEST")
            mark("MISSING_LATEST")
            refuse(lambda:verify([r1,replace(r2,path="/synthetic/second.pdf")]),"LEGACY_SCOPE")
            mark("ABSOLUTE_REFUSED")
            refuse(lambda:verify([r1,replace(r2,path="legacy/documents/../second.pdf")]),"PAIR_MEDIA_PATH")
            mark("TRAVERSAL_REFUSED")
            refuse(lambda:verify([r1,replace(r2,path=r1.path)]),"LEGACY_ALIAS")
            mark("ALIAS_REFUSED")
            refuse(lambda:verify([r1,replace(r2,path="legacy/documents/absent.pdf")]),"LEGACY_MISSING")
            mark("MISSING_REFUSED")
            refuse(lambda:verify([r1,replace(r2,digest="0"*64)]),"LEGACY_DIGEST")
            mark("HASH_REFUSED")
            refuse(lambda:verify([r1,replace(r2,size=n2+1)]),"LEGACY_DIGEST")
            mark("SIZE_REFUSED")
            extra=legacy/"extra.pdf";extra.write_bytes(b"synthetic")
            refuse(lambda:verify(good),"LEGACY_EXTRA");extra.unlink()
            mark("EXTRA_REFUSED")
            link=legacy/"link.pdf";link.symlink_to(legacy/"first.pdf")
            refuse(lambda:verify(good),"PAIR_MEDIA_ALIAS");link.unlink()
            mark("SYMLINK_REFUSED")
            # Actual product archive guards on a real disposable SQLCipher copy.
            # Do not invoke legacy resolver on any uncontrolled path or write
            # to MEDIA_ROOT. Test signature immutability without file mutation.
            copy=tmp/"fixture.db";shutil.copyfile(baseline,copy)
            require(sha(copy)==base_hash,"R71B_COPY_HASH")
            require(database.engine.url.password==key,"R71B_KEY")
            engine=create_engine(database.engine.url.set(database=str(copy)),
                module=cipher,creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),
                poolclass=NullPool)
            event.listen(engine,"connect",database.set_sqlite_pragma)
            try:
                with Session(engine) as s:
                    doc=s.query(models.DocumentArchive).filter_by(patient_id=p).first()
                    if doc is None:
                        doc=s.query(models.DocumentArchive).first()
                    require(doc is not None,"R71B_ARCHIVE")
                    require(doc.patient_id in owners,"R71B_DB_PATIENT")
                    ars._require_unsigned_replacement(doc)
                    # The exact model may expose provenance through extension;
                    # use a plain synthetic object for partial signature states.
                    from types import SimpleNamespace
                    for state in (SimpleNamespace(signed_by_practitioner_id=a,signed_at=None),
                                  SimpleNamespace(signed_by_practitioner_id=None,signed_at="synthetic")):
                        try:
                            ars._require_unsigned_replacement(state)
                        except ars.SignedArchiveReplacementDenied:
                            pass
                        else:
                            raise ValueError("R71B_SIGNATURE_MUTABLE")
                    mark("PRODUCT_SIGNATURE_IMMUTABILITY")
                    for bad in ("../bad.pdf","CON.pdf","bad:stream.pdf","bad.pdf."):
                        try:
                            ars._validate_archive_filename(bad)
                        except ValueError:
                            pass
                        else:
                            raise ValueError("R71B_FILENAME_ACCEPTED")
                    ars._validate_archive_filename("synthetic.pdf")
                    mark("PRODUCT_FILENAME_GUARD")
            finally:
                engine.dispose()
            offline._sidecars(copy)
            require(sha(copy)==base_hash,"R71B_COPY_CHANGED")
            require(len(verify(good))==2,"R71B_ORIGINAL_FIXTURES_CHANGED")
            mark("LEGACY_ORIGINALS_PRESERVED")
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db)==source and sha(baseline)==base_hash
                and pair._inventory(media)==media_before,"R71B_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71B_20_CHECKS_COMPLETE_CANDIDATE_ONLY",flush=True)

if __name__=="__main__":
    main()
