"""B4c-1 LAB-only durable pair journal and read-only reconciliation.
No product hook, automatic deletion, restore qualification or Windows claim.
Intent is persisted before exclusive creation; a separate seal records file
identity only after both writes. An incomplete intent is never ownership proof.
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

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require


def mark(name):
    print("J44A71E_" + name + "_PASS", flush=True)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_record(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())
        stream.flush()
        os.fsync(stream.fileno())
    sync_dir(path.parent)


def safe_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("B4C_PATH")
    rel = Path(name)
    if rel.is_absolute() or rel.as_posix() != name or ".." in rel.parts:
        raise ValueError("B4C_PATH")
    path = root / rel
    for ancestor in [root, *reversed(path.parents)]:
        if ancestor == root or ancestor.is_relative_to(root):
            st = ancestor.lstat()
            if not stat.S_ISDIR(st.st_mode):
                raise ValueError("B4C_PARENT")
    return path


def snapshot(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("B4C_FILE")
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
    identity = lambda s: [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]
    if identity(st) != identity(after) or identity(st) != identity(path.lstat()):
        raise ValueError("B4C_CHANGED")
    return identity(st), digest


def read_record(path):
    identity, _ = snapshot(path)
    if identity[2] > 16384:
        raise ValueError("B4C_RECORD_SIZE")
    return json.loads(path.read_text(encoding="utf-8"))


class Journal:
    def __init__(self, root, media, key, db):
        self.root, self.media, self.key, self.db = root, media, key, db
        root.mkdir(mode=0o700)
        sync_dir(root.parent)

    def begin(self, token, canonical, mirror, data):
        if str(uuid.UUID(token)) != token:
            raise ValueError("B4C_TOKEN")
        names = [p.relative_to(self.media).as_posix() for p in (canonical, mirror)]
        if (not names[0].startswith("archives/") or not names[1].startswith("documents/")
                or canonical.name != mirror.name or canonical == mirror):
            raise ValueError("B4C_PAIR")
        for name in names:
            if os.path.lexists(safe_path(self.media, name)):
                raise ValueError("B4C_PREEXISTING")
        rec = {"version": 1, "token": token, "paths": names,
               "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        write_record(self.root / (token + ".intent.json"), rec)
        return rec

    def seal(self, rec, receipt):
        if len(receipt) != 2:
            raise ValueError("B4C_RECEIPT")
        identities = []
        for name, entry in zip(rec["paths"], receipt):
            path = safe_path(self.media, name)
            if entry[0] != path:
                raise ValueError("B4C_COLLISION")
            identity, digest = snapshot(path)
            if identity != list(entry[1:]) or digest != rec["sha256"] or identity[2] != rec["size"]:
                raise ValueError("B4C_RECEIPT")
            identities.append(identity)
            sync_dir(path.parent)
        write_record(self.root / (rec["token"] + ".seal.json"),
                     {"intent": rec, "identities": identities})

    def inspect(self, token):
        # Called only while the LAB owns runtime exclusivity and after the
        # caller's SQL session has ended. Never delete, move or rewrite files.
        try:
            if str(uuid.UUID(token)) != token:
                return "HOLD"
            rec = read_record(self.root / (token + ".intent.json"))
            seal = read_record(self.root / (token + ".seal.json"))
            if (set(rec) != {"version", "token", "paths", "size", "sha256"}
                    or rec["version"] != 1 or rec["token"] != token or seal["intent"] != rec
                    or len(rec["paths"]) != 2 or len(seal["identities"]) != 2):
                return "HOLD"
            names = rec["paths"]
            if (not names[0].startswith("archives/") or not names[1].startswith("documents/")
                    or Path(names[0]).name != Path(names[1]).name):
                return "HOLD"
            for name, expected in zip(names, seal["identities"]):
                identity, digest = snapshot(safe_path(self.media, name))
                if identity != expected or identity[2] != rec["size"] or digest != rec["sha256"]:
                    return "HOLD"
            canonical = "static/" + names[0]
            basename = Path(names[0]).name.casefold()
            with closing(offline._conn(self.db, self.key)) as c:
                if not c.execute("PRAGMA cipher_version").fetchone() or c.execute("PRAGMA query_only").fetchone() != (1,):
                    return "HOLD"
                if c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    return "HOLD"
                rows = c.execute("SELECT file_path,file_hash,file_size,thumbnail_path FROM document_archives").fetchall()
            exact = [r for r in rows if r[0] == canonical]
            # Same basename on another path could share the historical mirror.
            other = [r for r in rows if (r[0] != canonical and r[0] and
                     Path(r[0].replace("\\", "/")).name.casefold() == basename)
                     or (r[3] and Path(r[3].replace("\\", "/")).name.casefold() == basename)]
            if other:
                return "HOLD"
            if len(exact) == 1 and exact[0][1:3] == (rec["sha256"], rec["size"]):
                return "COMMITTED_PAIR"
            if not exact:
                # NOT permission to delete: other historical consumers and
                # global ownership must be proved before destructive recovery.
                return "UNREFERENCED_CANDIDATE"
            return "HOLD"
        except Exception:
            return "HOLD"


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
            journal = Journal(tmp / "journal", target, key, copy)
            original = ars._write_new_archive_pair
            tokens = {}

            def wrapped(storage_path, legacy_dir, content, *, receipt=None):
                legacy_dir.mkdir(parents=True, exist_ok=True)
                token = str(uuid.uuid4())
                tokens[storage_path.stem] = token
                rec = journal.begin(token, storage_path, legacy_dir / storage_path.name, content)
                identities = []
                actual = original(storage_path, legacy_dir, content, receipt=identities)
                journal.seal(rec, identities)
                if receipt is not None:
                    receipt.extend(identities)
                return actual

            def write(session, label, commit=False):
                return ars.ArchiveService(session).archive_document(
                    p, ("%PDF-1.4 synthetic " + label).encode(), label+".pdf",
                    models.DocumentType.ORDONNANCE, uploaded_by_id=a, commit=commit)[0]

            def status(label):
                return journal.inspect(tokens[label])

            try:
                with engine.connect() as c:
                    require(c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
                            and bool(c.exec_driver_sql("PRAGMA cipher_version").scalar())
                            and any(r[1] == "main" and Path(r[2]).resolve() == copy.resolve()
                                    for r in c.exec_driver_sql("PRAGMA database_list").fetchall()), "B4C_NATIVE")
                mark("NATIVE_COPY_ONLY")
                with patch.multiple(ars, MEDIA_DIR=target, ARCHIVE_BASE_DIR=target/"archives",
                                    LEGACY_DOCS_DIR=target/"documents", BASE_DIR=tmp/"inert",
                                    _write_new_archive_pair=wrapped):
                    with Session(engine) as s:
                        write(s, "r71e-external-commit")
                        s.commit()
                    require(status("r71e-external-commit") == "COMMITTED_PAIR", "B4C_COMMIT")
                    mark("EXTERNAL_COMMIT_RECONCILED")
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

                # Actual SIGKILL at three boundaries of the journal protocol.
                # No database connection or SQL transaction is active here.
                for stage, expected in (("intent", "HOLD"), ("files", "HOLD"),
                                        ("sealed", "UNREFERENCED_CANDIDATE")):
                    token = str(uuid.uuid4())
                    canonical = target/"archives"/str(p)/"crash"/(stage+".pdf")
                    mirror = target/"documents"/"crash"/canonical.name
                    canonical.parent.mkdir(parents=True, exist_ok=True)
                    mirror.parent.mkdir(parents=True, exist_ok=True)
                    content = b"%PDF-1.4 synthetic crash " + stage.encode()
                    pid = os.fork()
                    if pid == 0:
                        try:
                            rec = journal.begin(token, canonical, mirror, content)
                            if stage != "intent":
                                identities = []
                                original(canonical, mirror.parent, content, receipt=identities)
                                if stage == "sealed":
                                    journal.seal(rec, identities)
                            os.kill(os.getpid(), signal.SIGKILL)
                        except BaseException:
                            os._exit(91)
                    _, result = os.waitpid(pid, 0)
                    require(os.WIFSIGNALED(result) and os.WTERMSIG(result) == signal.SIGKILL, "B4C_KILL")
                    require(journal.inspect(token) == expected, "B4C_CRASH_"+stage)
                    require((canonical.exists(), mirror.exists()) ==
                            ((False, False) if stage == "intent" else (True, True)), "B4C_CRASH_FILES")
                    mark("SIGKILL_" + stage.upper())
                # Invalid record and link substitution fail closed.
                token = tokens["r71e-ack"]
                (journal.root/(token+".seal.json")).write_bytes(b"{")
                require(journal.inspect(token) == "HOLD", "B4C_MALFORMED")
                mark("MALFORMED_JOURNAL_HOLD")
                token = tokens["r71e-external-commit"]
                path = next((target/"documents").rglob("r71e-external-commit.pdf"))
                path.rename(path.with_suffix(".saved"))
                path.symlink_to(path.with_suffix(".saved"))
                require(journal.inspect(token) == "HOLD" and path.is_symlink(), "B4C_LINK")
                mark("LINK_SUBSTITUTION_HOLD")
            finally:
                engine.dispose()
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db) == source and sha(baseline) == base_hash
                and pair._inventory(media) == media_before, "B4C_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71E_13_CHECKS_COMPLETE_LAB_JOURNAL_NO_DELETE_NOT_PRODUCT", flush=True)


if __name__ == "__main__":
    main()
