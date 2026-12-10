"""R7.1-B2: actual archive service double-export on isolated synthetic SQLCipher.
The historical collision is now a strict no-overwrite regression.
No production changes, no real archive access.
"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import shutil

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require

def mark(name):
    print("J44A71C_"+name+"_PASS",flush=True)

def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from backend.services import archive_service as ars
    from backend import database,models
    from backend.schemas import ConflictResolution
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
            p=sorted(owners)[0]
            q=next(x for x in sorted(owners) if owners[x]!=owners[p])
            a,b=owners[p],owners[q]
        with TemporaryDirectory(prefix=".r71b2-",dir=root) as tmp:
            tmp=Path(tmp)
            target=tmp/"media"
            target.mkdir()
            copy=tmp/"fixture.db"
            shutil.copyfile(baseline,copy)
            require(sha(copy)==base_hash,"R71C_COPY_HASH")
            require(database.engine.url.password==key,"R71C_KEY")
            engine=create_engine(database.engine.url.set(database=str(copy)),
                module=cipher,creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),
                poolclass=NullPool)
            event.listen(engine,"connect",database.set_sqlite_pragma)
            def payload(label):
                return ("%PDF-1.4 synthetic "+label).encode()
            def verify(doc,expected):
                f=ars.ArchiveService._resolve_archive_storage_path(None,doc)
                require(f.is_relative_to(target/"archives"),"R71C_CANONICAL_ROOT")
                require(f.read_bytes()==expected and doc.file_size==len(expected)
                        and doc.file_hash==hashlib.sha256(expected).hexdigest(),"R71C_BYTES_SQL")
                return f
            try:
                with engine.connect() as c:
                    require(bool(c.exec_driver_sql("PRAGMA cipher_version").scalar())
                         and c.exec_driver_sql("PRAGMA foreign_keys").scalar()==1,
                         "R71C_NATIVE")
                    require(any(r[1]=="main" and Path(r[2]).resolve()==copy.resolve()
                                for r in c.exec_driver_sql("PRAGMA database_list").fetchall()),
                            "R71C_COPY_ONLY")
                mark("NATIVE_COPY_ONLY")
                with patch.multiple(ars,MEDIA_DIR=target,ARCHIVE_BASE_DIR=target/"archives",
                                    LEGACY_DOCS_DIR=target/"documents",BASE_DIR=tmp/"inert-base"):
                    with Session(engine) as s:
                        svc=ars.ArchiveService(s)
                        d1,v1=svc.archive_document(p,payload("one"),"r71b2.pdf",
                            models.DocumentType.ORDONNANCE,uploaded_by_id=a)
                        f1=verify(d1,payload("one"))
                        id1=d1.id
                        group=d1.document_group_id
                        require(not v1 and d1.version_number==1 and d1.is_latest_version
                                and d1.patient_id==p and d1.uploaded_by_id==a,"R71C_FIRST")
                        mark("FIRST_PERSISTED_PROVENANCE")
                        mirrors=list((target/"documents").rglob(f1.name))
                        require(len(mirrors)==1 and mirrors[0].read_bytes()==payload("one"),"R71C_MIRROR")
                        mirror=mirrors[0]
                        mark("FIRST_DOUBLE_EXPORT")
                        d2,v2=svc.archive_document(p,payload("two"),"r71b2.pdf",
                            models.DocumentType.ORDONNANCE,uploaded_by_id=a,
                            on_conflict=ConflictResolution.CREATE_VERSION,force_group_id=group)
                        f2=verify(d2,payload("two"))
                        id2=d2.id
                        require(v2 and d2.version_number==2 and d2.is_latest_version
                                and d2.document_group_id==group and not d1.is_latest_version,
                                "R71C_VERSION")
                        mark("VERSION_TRANSITION")
                        require(f1!=f2 and f1.read_bytes()==payload("one"),"R71C_ORIGINAL")
                        mark("ORIGINAL_VERSION_PRESERVED")
                        mirrors2=list((target/"documents").rglob(f2.name))
                        require(len(mirrors2)==1 and mirrors2[0].read_bytes()==payload("two"),"R71C_MIRROR2")
                        mark("VERSION_DOUBLE_EXPORT")
                        d3,_=svc.archive_document(q,payload("other"),"r71b2.pdf",
                            models.DocumentType.ORDONNANCE,uploaded_by_id=b)
                        f3=verify(d3,payload("other"))
                        id3=d3.id
                        require(d3.patient_id==q and d3.uploaded_by_id==b
                                and d3.document_group_id!=group and f3!=f1,"R71C_TENANT")
                        mark("CANONICAL_TENANT_SEPARATION")
                        # The previous exact-HEAD run reproduced an overwrite.
                        # New writes must use a shared distinct basename and
                        # retain both previous copies, not merely detect damage.
                        other_mirrors=list((target/"documents").rglob(f3.name))
                        require(f3.name!=f1.name and len(other_mirrors)==1
                                and other_mirrors[0].read_bytes()==payload("other")
                                and mirror.read_bytes()==payload("one")
                                and f1.read_bytes()==payload("one"),"R71C_COLLISION_PREVENTION")
                        mark("COLLISION_PREVENTED")
                    with Session(engine) as s:
                        rows=[s.get(models.DocumentArchive,i) for i in (id1,id2,id3)]
                        require(all(x is not None for x in rows),"R71C_REOPEN")
                        require([x.patient_id for x in rows]==[p,p,q]
                                and [x.uploaded_by_id for x in rows]==[a,a,b]
                                and [x.version_number for x in rows]==[1,2,1]
                                and [x.is_latest_version for x in rows]==[False,True,True],
                                "R71C_REOPEN_PROVENANCE")
                        for row,data in zip(rows,(payload("one"),payload("two"),payload("other"))):
                            verify(row,data)
                        mark("REOPEN_EXACT_PROVENANCE")
                        require(len(ars.ArchiveService(s).get_document_versions(group))==2,
                                "R71C_GROUP")
                        mark("GROUP_REOPEN")
                        for row in rows:
                            matches=list((target/"documents").rglob(row.filename))
                            require(len(matches)==1 and hashlib.sha256(matches[0].read_bytes()).hexdigest()==row.file_hash,
                                    "R71C_LEGACY_EQUIVALENCE")
                        mark("ALL_NEW_MIRRORS_MATCH_SQL")
                # Additional isolated negative controls on the actual helper.
                scratch=tmp/"pair-test";scratch.mkdir()
                canonical=scratch/"canonical";canonical.mkdir()
                historical=scratch/"historical";historical.mkdir()
                preexisting=historical/"old.pdf";preexisting.write_bytes(b"old")
                result=ars._write_new_archive_pair(canonical/"old.pdf",historical,b"new")
                require(preexisting.read_bytes()==b"old" and result.name!="old.pdf"
                        and result.read_bytes()==b"new"
                        and (historical/result.name).read_bytes()==b"new"
                        and not (canonical/"old.pdf").exists(),"R71C_PREEXISTING")
                mark("PREEXISTING_MIRROR_PRESERVED")
                symlink=historical/"link.pdf";symlink.symlink_to(preexisting)
                result=ars._write_new_archive_pair(canonical/"link.pdf",historical,b"safe")
                require(symlink.is_symlink() and preexisting.read_bytes()==b"old"
                        and result.name!="link.pdf" and (historical/result.name).read_bytes()==b"safe",
                        "R71C_SYMLINK")
                mark("SYMLINK_DESTINATION_NOT_FOLLOWED")
                original_open=Path.open
                def fail_mirror(path,*args,**kwargs):
                    if path.parent==historical and path.name=="failure.pdf":
                        raise OSError("synthetic write failure")
                    return original_open(path,*args,**kwargs)
                try:
                    with patch.object(Path,"open",fail_mirror):
                        ars._write_new_archive_pair(canonical/"failure.pdf",historical,b"fail")
                except OSError as exc:
                    require(str(exc)=="synthetic write failure","R71C_EXPECTED_FAILURE")
                else:
                    raise ValueError("R71C_FAILURE_NOT_PROPAGATED")
                require(not (canonical/"failure.pdf").exists()
                        and not (historical/"failure.pdf").exists()
                        and preexisting.read_bytes()==b"old","R71C_FAILURE_CLEANUP")
                mark("MIRROR_IO_FAILURE_CLEANUP")
                offline._sidecars(copy)
                _,after=offline.inventory(copy,key)
                _,before=offline.inventory(baseline,key)
                require(len(after["document_archives"])==len(before["document_archives"])+3
                        and all(after[t]==v for t,v in before.items() if t!="document_archives"),
                        "R71C_DB_SCOPE")
                mark("ONLY_ARCHIVE_ROWS_ADDED")
            finally:
                engine.dispose()
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db)==source and sha(baseline)==base_hash
                and pair._inventory(media)==media_before,"R71C_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71C_16_CHECKS_COMPLETE_NO_OVERWRITE_NOT_RESTORE",flush=True)

if __name__=="__main__":
    main()
