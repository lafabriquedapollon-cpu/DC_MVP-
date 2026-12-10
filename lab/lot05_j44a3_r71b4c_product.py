"""B4c-2 explicit product service candidate on isolated native SQLCipher.
No runtime activation or deletion authorization.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
from tempfile import TemporaryDirectory
from unittest.mock import patch
import uuid
from backend.services.archive_pair_journal import PairJournal, read_record

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require


def mark(name):
    print("J44A71F_" + name + "_PASS", flush=True)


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
    with offline.exclusive(8765):
        offline._sidecars(db)
        source, media_before = sha(db), pair._inventory(media)
        baseline = root / "r71-template-baseline.db"
        offline._sidecars(baseline)
        base_hash = sha(baseline)
        with closing(offline._conn(baseline, key)) as c:
            p, a = c.execute("SELECT id,employer_id FROM patients ORDER BY id LIMIT 1").fetchone()
        with TemporaryDirectory(prefix=".r71b4c-", dir=root) as tmp:
            tmp = Path(tmp)
            target = tmp / "media"
            target.mkdir(mode=0o700)
            copy = tmp / "fixture.db"
            shutil.copyfile(baseline, copy)
            require(sha(copy) == base_hash and database.engine.url.password == key, "B4C_COPY")
            engine = create_engine(database.engine.url.set(database=str(copy)),
                module=cipher, creator=lambda: cipher.connect(copy.as_uri()+"?mode=rw", uri=True),
                poolclass=NullPool)
            event.listen(engine, "connect", database.set_sqlite_pragma)
            journal = PairJournal(tmp / "journal", target, copy)
            original = ars._write_new_archive_pair

            def write(session, label, commit=False):
                return ars.ArchiveService(session, pair_journal=journal).archive_document(
                    p, ("%PDF-1.4 synthetic " + label).encode(), label+".pdf",
                    models.DocumentType.ORDONNANCE, uploaded_by_id=a, commit=commit)[0]

            def token_for(label):
                found = []
                for path in journal.root.glob("*.intent.json"):
                    rec = read_record(path)
                    if Path(rec["paths"][0]).name == label + ".pdf":
                        found.append(rec["token"])
                require(len(found) == 1, "B4C_TOKEN_COUNT")
                return found[0]

            def status(label):
                # Reopen a fresh journal object instead of relying on RAM state.
                reopened = PairJournal(journal.root, target, copy)
                return reopened.inspect(token_for(label), passphrase=key)

            try:
                with engine.connect() as c:
                    require(c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
                            and bool(c.exec_driver_sql("PRAGMA cipher_version").scalar())
                            and any(r[1] == "main" and Path(r[2]).resolve() == copy.resolve()
                                    for r in c.exec_driver_sql("PRAGMA database_list").fetchall()), "B4C_NATIVE")
                mark("NATIVE_COPY_ONLY")
                with patch.multiple(ars, MEDIA_DIR=target, ARCHIVE_BASE_DIR=target/"archives",
                                    LEGACY_DOCS_DIR=target/"documents", BASE_DIR=tmp/"inert"):
                    with Session(engine) as s:
                        write(s, "r71e-external-commit")
                        s.commit()
                    require(status("r71e-external-commit") == "COMMITTED_PAIR", "B4C_COMMIT")
                    mark("EXTERNAL_COMMIT_RECONCILED")
                    token = token_for("r71e-external-commit")
                    require(journal.inspect(token, passphrase="wrong-synthetic-key") == "HOLD", "B4C_WRONG_KEY")
                    mark("WRONG_KEY_HOLD")
                    wrong = tmp / "other.db"
                    shutil.copyfile(baseline, wrong)
                    other = PairJournal(journal.root, target, wrong)
                    require(other.inspect(token, passphrase=key) == "HOLD", "B4C_WRONG_DATABASE")
                    mark("WRONG_DATABASE_HOLD")
                    with Session(engine) as s:
                        require(not list(journal.root.glob("*.intent.json")) == [], "B4C_PERSISTED")
                        try:
                            other.assert_session(s, target)
                        except ValueError:
                            pass
                        else:
                            raise ValueError("B4C_WRONG_SESSION_ACCEPTED")
                    mark("WRONG_SESSION_REFUSED")
                    with Session(engine) as s:
                        write(s, "r71e-external-rollback")
                        s.rollback()
                    require(status("r71e-external-rollback") == "UNREFERENCED_CANDIDATE", "B4C_ROLLBACK")
                    mark("EXTERNAL_ROLLBACK_CLASSIFIED")
                    with Session(engine) as s:
                        try:
                            with patch.object(s, "commit", side_effect=RuntimeError("synthetic no ack")):
                                write(s, "r71e-unknown", commit=True)
                        except RuntimeError as exc:
                            require(str(exc) == "synthetic no ack", "B4C_UNKNOWN_ERROR")
                        else:
                            raise ValueError("B4C_UNKNOWN_NOT_RAISED")
                    require(status("r71e-unknown") == "UNREFERENCED_CANDIDATE", "B4C_UNKNOWN")
                    mark("AMBIGUOUS_NO_ROW_CLASSIFIED")
                    with Session(engine) as s:
                        commit = s.commit
                        def lost_ack():
                            commit()
                            raise RuntimeError("synthetic lost ack")
                        try:
                            with patch.object(s, "commit", side_effect=lost_ack):
                                write(s, "r71e-ack", commit=True)
                        except RuntimeError as exc:
                            require(str(exc) == "synthetic lost ack", "B4C_ACK_ERROR")
                        else:
                            raise ValueError("B4C_ACK_NOT_RAISED")
                    require(status("r71e-ack") == "COMMITTED_PAIR", "B4C_ACK")
                    mark("AMBIGUOUS_COMMITTED_CLASSIFIED")
                    first = pair._inventory(target)
                    require(status("r71e-external-rollback") == "UNREFERENCED_CANDIDATE"
                            and status("r71e-ack") == "COMMITTED_PAIR"
                            and pair._inventory(target) == first, "B4C_REPLAY")
                    mark("REPLAY_NONDESTRUCTIVE")
                    path = next((target/"documents").rglob("r71e-external-rollback.pdf"))
                    path.write_bytes(b"modified synthetic")
                    require(status("r71e-external-rollback") == "HOLD"
                            and path.read_bytes() == b"modified synthetic", "B4C_CHANGED")
                    mark("MODIFIED_PAIR_HOLD")
                    # Default service remains unmodified by the opt-in candidate.
                    before = set(journal.root.iterdir())
                    with Session(engine) as s:
                        ars.ArchiveService(s).archive_document(p, b"%PDF default synthetic",
                            "r71e-default.pdf", models.DocumentType.ORDONNANCE,
                            uploaded_by_id=a)
                    require(set(journal.root.iterdir()) == before, "B4C_DEFAULT_ACTIVATED")
                    mark("DEFAULT_NOT_ACTIVATED")
                    # Existing mirror must never be overwritten during journalled write.
                    from datetime import datetime
                    now = datetime.now()
                    collision = target/"documents"/str(now.year)/f"{now.month:02d}"/"r71e-collision.pdf"
                    collision.write_bytes(b"existing synthetic")
                    with Session(engine) as s:
                        doc = write(s, "r71e-collision", commit=True)
                        actual = doc.filename
                    require(actual != collision.name and collision.read_bytes() == b"existing synthetic"
                            and status(Path(actual).stem) == "COMMITTED_PAIR", "B4C_COLLISION")
                    mark("COLLISION_PRESERVED")

                # Actual SIGKILL at three boundaries of the journal protocol.
                # No database connection or SQL transaction is active here.
                for stage, expected in (("intent", "HOLD"), ("files", "HOLD"),
                                        ("sealed", "UNREFERENCED_CANDIDATE")):
                    token = str(uuid.uuid4())
                    canonical = target/"archives"/str(p)/"ORDONNANCE"/"crash"/(stage+".pdf")
                    mirror = target/"documents"/"crash"/canonical.name
                    canonical.parent.mkdir(parents=True, exist_ok=True)
                    mirror.parent.mkdir(parents=True, exist_ok=True)
                    content = b"%PDF-1.4 synthetic crash " + stage.encode()
                    pid = os.fork()
                    if pid == 0:
                        try:
                            begin, seal = journal.begin, journal.seal
                            def begin_kill(*args):
                                rec = begin(*args)
                                if stage == "intent":
                                    os.kill(os.getpid(), signal.SIGKILL)
                                return rec
                            def seal_kill(*args):
                                if stage == "files":
                                    os.kill(os.getpid(), signal.SIGKILL)
                                seal(*args)
                                os.kill(os.getpid(), signal.SIGKILL)
                            with patch.object(journal, "begin", side_effect=begin_kill), patch.object(journal, "seal", side_effect=seal_kill):
                                original(canonical, mirror.parent, content, journal=journal)
                            os._exit(92)
                        except BaseException:
                            os._exit(91)
                    _, result = os.waitpid(pid, 0)
                    require(os.WIFSIGNALED(result) and os.WTERMSIG(result) == signal.SIGKILL, "B4C_KILL")
                    token = token_for(stage)
                    require(PairJournal(journal.root, target, copy).inspect(token, passphrase=key) == expected, "B4C_CRASH_"+stage)
                    require((canonical.exists(), mirror.exists()) ==
                            ((False, False) if stage == "intent" else (True, True)), "B4C_CRASH_FILES")
                    mark("SIGKILL_" + stage.upper())
                # Invalid record and link substitution fail closed.
                token = token_for("r71e-ack")
                (journal.root/(token+".seal.json")).write_bytes(b"{")
                require(journal.inspect(token, passphrase=key) == "HOLD", "B4C_MALFORMED")
                mark("MALFORMED_JOURNAL_HOLD")
                token = token_for("r71e-external-commit")
                path = next((target/"documents").rglob("r71e-external-commit.pdf"))
                path.rename(path.with_suffix(".saved"))
                path.symlink_to(path.with_suffix(".saved"))
                require(journal.inspect(token, passphrase=key) == "HOLD" and path.is_symlink(), "B4C_LINK")
                mark("LINK_SUBSTITUTION_HOLD")
            finally:
                engine.dispose()
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db) == source and sha(baseline) == base_hash
                and pair._inventory(media) == media_before, "B4C_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71F_18_CHECKS_COMPLETE_PRODUCT_OPT_IN_NO_DELETE", flush=True)


if __name__ == "__main__":
    main()
