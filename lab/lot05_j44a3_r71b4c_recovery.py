"""B4c-3 native runtime lock / reference refusal campaign."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import uuid

from backend.services import offline_backup_runtime_lab as offline
from backend.services.archive_pair_recovery_lab import reconcile, MAX_RECORDS
from backend.services.archive_pair_journal import PairJournal, read_record
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require


def mark(name):
    print("J44A71G_" + name + "_PASS", flush=True)


def denied(call, expected=None):
    try:
        call()
    except Exception as exc:
        if expected is not None:
            require(str(exc) == expected, "B4C_WRONG_REFUSAL")
    else:
        raise ValueError("B4C_UNSAFE_ACCEPTANCE")


def main():
    root, db, media = offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import archive_service as ars, backup_pair_lab as pair
    from backend import database, models
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    key = sqlcipher_passphrase()
    offline._sidecars(db)
    source, media_before = sha(db), pair._inventory(media)
    baseline = root/"r71-template-baseline.db"
    offline._sidecars(baseline)
    base_hash = sha(baseline)
    with closing(offline._conn(baseline,key)) as c:
        p,a = c.execute("SELECT id,employer_id FROM patients ORDER BY id LIMIT 1").fetchone()
    with TemporaryDirectory(prefix=".r71b4c-recovery-",dir=root) as name:
        scope = Path(name)
        target = scope/"media"
        target.mkdir(mode=0o700)
        copy = scope/"fixture.db"
        shutil.copyfile(baseline,copy)
        journal = PairJournal(scope/"journal",target,copy)
        engine = create_engine(database.engine.url.set(database=str(copy)),
            module=cipher,creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),
            poolclass=NullPool)
        event.listen(engine,"connect",database.set_sqlite_pragma)

        def write(label, commit=True):
            with Session(engine) as s:
                d = ars.ArchiveService(s,pair_journal=journal).archive_document(
                    p,("%PDF-1.4 synthetic "+label).encode(),label+".pdf",
                    models.DocumentType.ORDONNANCE,uploaded_by_id=a,commit=False)[0]
                result=d.id
                if commit:
                    s.commit()
                else:
                    s.rollback()
                return result

        def token(label):
            matches=[]
            for f in journal.root.glob("*.intent.json"):
                rec=read_record(f)
                if Path(rec["paths"][0]).name==label+".pdf":
                    matches.append(rec["token"])
            require(len(matches)==1,"B4C_TOKEN")
            return matches[0]

        def scan():
            return reconcile(scope,passphrase=key)

        try:
            with offline.exclusive(8765):
                with patch.multiple(ars,MEDIA_DIR=target,ARCHIVE_BASE_DIR=target/"archives",
                                    LEGACY_DOCS_DIR=target/"documents",BASE_DIR=scope/"inert"):
                    committed=write("r71g-committed")
                    write("r71g-rolledback",False)
                    write("r71g-alias",False)
                    write("r71g-thumb",False)
                with Session(engine) as s:
                    d=s.get(models.DocumentArchive,committed)
                    d.thumbnail_path="static/documents/other/r71g-thumb.pdf"
                    s.commit()
                # Insert a second genuine row with a different canonical path
                # but the same mirror basename as an unreferenced candidate.
                with Session(engine) as s:
                    d=s.get(models.DocumentArchive,committed)
                    alias=models.DocumentArchive(
                        patient_id=p,uploaded_by_id=a,document_type=models.DocumentType.ORDONNANCE,
                        filename="r71g-alias.pdf",original_filename="r71g-alias.pdf",
                        document_group_id=str(uuid.uuid4()),version_number=1,is_latest_version=True,
                        file_hash=d.file_hash,file_size=d.file_size,
                        file_path="static/archives/other/r71g-alias.pdf",
                        status=models.DocumentStatus.ACTIF)
                    s.add(alias)
                    s.commit()
                engine.dispose()
                # An independent process must be refused by the actual OS lock.
                probe=subprocess.run([sys.executable,"-B","-m",__name__ if __name__!="__main__" else "lab.lot05_j44a3_r71b4c_recovery",
                                      "--busy",str(scope)],capture_output=True,text=True,timeout=30)
                require(probe.returncode==0 and "B4C_RUNTIME_BUSY_CONFIRMED" in probe.stdout,"B4C_LOCK")
                mark("CROSS_PROCESS_RUNTIME_BUSY")
            offline._sidecars(copy)
            original_hash=sha(copy)
            files=pair._inventory(target)
            receipts=pair._inventory(journal.root)
            result=scan()
            require(result["status"]=="HOLD" and not result["deletion_permitted"]
                    and not result["restore_permitted"],"B4C_AUTHORITY")
            mark("NO_RECOVERY_AUTHORITY")
            require(result["records"][token("r71g-committed")]=="COMMITTED_PAIR","B4C_COMMITTED")
            mark("COMMITTED_RECONCILED")
            require(result["records"][token("r71g-rolledback")]=="UNREFERENCED_CANDIDATE","B4C_ORPHAN")
            mark("ROLLBACK_RECONCILED")
            require(result["records"][token("r71g-alias")]=="HOLD","B4C_ALIAS")
            mark("LEGACY_BASENAME_ALIAS_HOLD")
            require(result["records"][token("r71g-thumb")]=="HOLD","B4C_THUMB")
            mark("THUMBNAIL_REFERENCE_HOLD")
            require(scan()==result and sha(copy)==original_hash and pair._inventory(target)==files
                    and pair._inventory(journal.root)==receipts,"B4C_REPLAY")
            mark("REPLAY_ZERO_DELTA")
            # Native SQL transaction creates a sidecar; do not silently inspect.
            with closing(cipher.connect(copy.as_uri()+"?mode=rw",uri=True)) as c:
                c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                c.execute("PRAGMA journal_mode=WAL")
                c.execute("BEGIN IMMEDIATE")
                c.execute("SELECT count(*) FROM document_archives").fetchone()
                denied(scan,"OFFLINE_DB_SIDECARS")
                c.rollback()
            offline._sidecars(copy)
            mark("ACTIVE_SQL_SIDECARS_REFUSED")
            denied(lambda:reconcile(scope,passphrase="wrong-synthetic-key"))
            offline._sidecars(copy)
            mark("WRONG_KEY_REFUSED")
            # An orphan seal, malformed name and symlink are not hidden.
            orphan=str(uuid.uuid4())
            (journal.root/(orphan+".seal.json")).write_bytes(b"{}")
            (journal.root/"unknown.txt").write_bytes(b"synthetic")
            link=str(uuid.uuid4())
            (journal.root/(link+".intent.json")).symlink_to(journal.root/"unknown.txt")
            (journal.root/(link+".seal.json")).write_bytes(b"{}")
            result=scan()
            require(result["records"][orphan]=="HOLD" and result["records"][link]=="HOLD"
                    and result["unknown_entries"]==1 and result["status"]=="HOLD","B4C_UNKNOWN")
            mark("INCOMPLETE_AND_UNKNOWN_HOLD")
            for _ in range(MAX_RECORDS+1):
                (journal.root/(str(uuid.uuid4())+".intent.json")).write_bytes(b"{}")
            denied(scan,"B4C_RECOVERY_LIMIT")
            mark("BOUNDED_SCAN_REFUSED")
            denied(lambda:reconcile(root,passphrase=key),"B4C_RECOVERY_SCOPE")
            mark("OUTSIDE_SCOPE_REFUSED")
            require(sha(copy)==original_hash and pair._inventory(target)==files,"B4C_MUTATION")
            mark("DB_AND_MEDIA_UNCHANGED")
        finally:
            engine.dispose()
    offline._sidecars(db)
    offline._sidecars(baseline)
    require(sha(db)==source and sha(baseline)==base_hash and pair._inventory(media)==media_before,"B4C_SOURCE")
    mark("SOURCE_UNCHANGED")
    print("J44A71G_14_CHECKS_COMPLETE_LOCKED_LAB_NO_DELETE_NOT_RESTORE",flush=True)


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--busy":
        from backend.core.key_material import sqlcipher_passphrase
        denied(lambda:reconcile(Path(sys.argv[2]),passphrase=sqlcipher_passphrase()),"OFFLINE_RUNTIME_BUSY")
        print("B4C_RUNTIME_BUSY_CONFIRMED",flush=True)
    else:
        main()
