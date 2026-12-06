"""R7.1-B4a: characterize archive pair / SQL transaction outcomes.
All writes occur on a disposable encrypted synthetic fixture. Findings are
not security passes. In particular, never delete after an ambiguous commit.
"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import shutil
import hashlib

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require


def mark(name):
    print("J44A71D_"+name+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import archive_service as ars, backup_pair_lab as pair
    from backend import database,models
    from sqlalchemy import create_engine,event
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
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
            p,a=c.execute("SELECT id,employer_id FROM patients ORDER BY id LIMIT 1").fetchone()
            absent=c.execute("SELECT COALESCE(MAX(id),0)+1 FROM users").fetchone()[0]
            require(c.execute("SELECT 1 FROM users WHERE id=?",(absent,)).fetchone() is None,"R71D_INVALID_FK")
        with TemporaryDirectory(prefix=".r71b4-",dir=root) as tmp:
            tmp=Path(tmp)
            target=tmp/"media";target.mkdir()
            copy=tmp/"fixture.db";shutil.copyfile(baseline,copy)
            require(sha(copy)==base_hash and database.engine.url.password==key,"R71D_COPY")
            engine=create_engine(database.engine.url.set(database=str(copy)),
                module=cipher,creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),
                poolclass=NullPool)
            event.listen(engine,"connect",database.set_sqlite_pragma)
            def write(s,label,owner=a,commit=True,group=None):
                return ars.ArchiveService(s).archive_document(
                    p,("%PDF-1.4 synthetic "+label).encode(),"r71d-"+label+".pdf",
                    models.DocumentType.ORDONNANCE,uploaded_by_id=owner,
                    force_group_id=group,commit=commit)[0]
            def files(label):
                return list(target.rglob("r71d-"+label+"*.pdf"))
            def rows(label):
                with Session(engine) as s:
                    return [(d.id,d.is_latest_version,d.file_hash) for d in
                        s.query(models.DocumentArchive).filter_by(original_filename="r71d-"+label+".pdf").all()]
            def exact_pair(label):
                found=files(label)
                data=("%PDF-1.4 synthetic "+label).encode()
                require(len(found)==2 and all(f.read_bytes()==data for f in found),"R71D_PAIR_"+label)
                require({f.relative_to(target).parts[0] for f in found}=={"archives","documents"},"R71D_ROOTS")
                return hashlib.sha256(data).hexdigest()
            try:
                with engine.connect() as c:
                    require(c.exec_driver_sql("PRAGMA foreign_keys").scalar()==1
                         and bool(c.exec_driver_sql("PRAGMA cipher_version").scalar()),"R71D_NATIVE")
                    require(any(r[1]=="main" and Path(r[2]).resolve()==copy.resolve()
                                for r in c.exec_driver_sql("PRAGMA database_list").fetchall()),"R71D_DB_PATH")
                mark("NATIVE_COPY_ONLY")
                with patch.multiple(ars,MEDIA_DIR=target,ARCHIVE_BASE_DIR=target/"archives",
                                    LEGACY_DOCS_DIR=target/"documents",BASE_DIR=tmp/"inert"):
                    with Session(engine) as s:
                        old=write(s,"original")
                        group=old.document_group_id
                    old_hash=exact_pair("original")
                    require(len(rows("original"))==1 and rows("original")[0][1],"R71D_ORIGINAL")
                    mark("ORIGINAL_COMMITTED")
                    # Real native FK failure during commit of a new version.
                    with Session(engine) as s:
                        try:
                            write(s,"commit-fail",owner=absent,group=group)
                        except IntegrityError:
                            s.rollback()
                        else:
                            raise ValueError("R71D_COMMIT_FAILURE_NOT_RAISED")
                    require(not rows("commit-fail") and rows("original")[0][1],"R71D_SQL_ROLLBACK")
                    mark("COMMIT_FK_ROLLBACK_PRESERVES_VERSION")
                    require(not files("commit-fail"),"R71D_PRECOMMIT_ORPHAN")
                    mark("PRECOMMIT_FK_PAIR_REMOVED")
                    # Real FK failure in the caller-managed flush path.
                    with Session(engine) as s:
                        try:
                            write(s,"flush-fail",owner=absent,commit=False)
                        except IntegrityError:
                            s.rollback()
                        else:
                            raise ValueError("R71D_FLUSH_FAILURE_NOT_RAISED")
                    require(not rows("flush-fail"),"R71D_FLUSH_ROW")
                    mark("FLUSH_FK_NO_ROW")
                    require(not files("flush-fail"),"R71D_FLUSH_ORPHAN")
                    mark("FLUSH_FK_PAIR_REMOVED")
                    # A successful flush is not a durable commit.
                    with Session(engine) as s:
                        pending=write(s,"outer-rollback",commit=False)
                        require(pending.id is not None and not rows("outer-rollback"),"R71D_PENDING_VISIBILITY")
                        exact_pair("outer-rollback")
                        s.rollback()
                    require(not rows("outer-rollback"),"R71D_OUTER_ROLLBACK")
                    mark("EXTERNAL_ROLLBACK_NO_ROW")
                    exact_pair("outer-rollback")
                    print("J44A71D_FINDING_EXTERNAL_ROLLBACK_ORPHAN_PAIR",flush=True)
                    mark("EXTERNAL_ROLLBACK_ORPHAN_REPRODUCED")
                    with Session(engine) as s:
                        write(s,"outer-commit",commit=False)
                        s.commit()
                    expected=exact_pair("outer-commit")
                    require(len(rows("outer-commit"))==1 and rows("outer-commit")[0][2]==expected,"R71D_OUTER_COMMIT")
                    mark("EXTERNAL_COMMIT_PERSISTS_PAIR")
                    # Simulate an exception after the real native commit.
                    # The service must not be assumed to have rolled back
                    # just because the Python call raised.
                    with Session(engine) as s:
                        original_commit=s.commit
                        def ambiguous():
                            original_commit()
                            raise RuntimeError("synthetic lost commit acknowledgement")
                        try:
                            with patch.object(s,"commit",side_effect=ambiguous):
                                write(s,"ambiguous")
                        except RuntimeError as exc:
                            require(str(exc)=="synthetic lost commit acknowledgement","R71D_ACK_ERROR")
                        else:
                            raise ValueError("R71D_ACK_NOT_RAISED")
                    expected=exact_pair("ambiguous")
                    require(len(rows("ambiguous"))==1 and rows("ambiguous")[0][2]==expected,"R71D_COMMITTED_DESPITE_ERROR")
                    mark("AMBIGUOUS_COMMIT_PRESERVES_DURABLE_PAIR")
                    # Even an exception before the actual commit is ambiguous to
                    # the service once commit() has been invoked; retain bytes.
                    with Session(engine) as s:
                        try:
                            with patch.object(s,"commit",side_effect=RuntimeError("synthetic commit error")):
                                write(s,"commit-unknown")
                        except RuntimeError as exc:
                            require(str(exc)=="synthetic commit error","R71D_UNKNOWN_ERROR")
                        else:
                            raise ValueError("R71D_UNKNOWN_NOT_RAISED")
                    require(not rows("commit-unknown"),"R71D_UNKNOWN_ROW")
                    exact_pair("commit-unknown")
                    mark("COMMIT_EXCEPTION_RETAINS_UNCERTAIN_PAIR")
                    # A changed object must never be deleted by the rollback helper.
                    scratch=tmp/"identity";scratch.mkdir()
                    mirror=scratch/"mirror";mirror.mkdir()
                    receipt=[]
                    f=ars._write_new_archive_pair(scratch/"identity.pdf",mirror,b"original",receipt=receipt)
                    (mirror/f.name).write_bytes(b"changed")
                    try:
                        ars._discard_uncommitted_archive_pair(receipt,hashlib.sha256(b"original").hexdigest())
                    except ars.ArchiveMutationConflict:
                        pass
                    else:
                        raise ValueError("R71D_CHANGED_RECEIPT_ACCEPTED")
                    require(f.read_bytes()==b"original" and (mirror/f.name).read_bytes()==b"changed","R71D_CHANGED_PAIR_DELETED")
                    mark("CHANGED_PAIR_RETAINED")
                    require(exact_pair("original")==old_hash and rows("original")[0][1],"R71D_ORIGINAL_MUTATED")
                    mark("ORIGINAL_PAIR_UNCHANGED")
                offline._sidecars(copy)
                _,after=offline.inventory(copy,key)
                _,before=offline.inventory(baseline,key)
                require(len(after["document_archives"])==len(before["document_archives"])+3
                        and all(after[t]==v for t,v in before.items() if t!="document_archives"),"R71D_DB_SCOPE")
                mark("ONLY_COMMITTED_ARCHIVES_PERSIST")
            finally:
                engine.dispose()
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db)==source and sha(baseline)==base_hash
                and pair._inventory(media)==media_before,"R71D_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71D_15_CHECKS_COMPLETE_PRECOMMIT_GUARD_EXTERNAL_OPEN",flush=True)


if __name__=="__main__":
    main()
