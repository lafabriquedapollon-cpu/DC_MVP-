"""Opt-in POSIX archive pair journal candidate. No startup sweep or deletion.

Caller must own the local runtime maintenance lock and quiesce all writers
before inspection. Classification is evidence, never deletion authority.
Not enabled by default; Windows and power-loss qualification remain open.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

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
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or not 0 < before.st_size <= 16384 or stat.S_IMODE(before.st_mode) != 0o600):
            raise ValueError("B4C_RECORD")
        data = stream.read(16385)
        after = os.fstat(stream.fileno())
    ident = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    if len(data) != before.st_size or ident(before) != ident(after) or ident(before) != ident(path.lstat()):
        raise ValueError("B4C_RECORD_CHANGED")
    return json.loads(data)


def private_directory(path):
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700:
        raise ValueError("B4C_PRIVATE_DIRECTORY")


def database_identity(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("B4C_DATABASE_FILE")
    return [st.st_dev, st.st_ino]


def check_db(connection, db):
    rows = connection.execute("PRAGMA database_list").fetchall()
    if not any(r[1] == "main" and Path(r[2]) == db for r in rows):
        raise ValueError("B4C_DATABASE_PATH")
    if not connection.execute("PRAGMA cipher_version").fetchone():
        raise ValueError("B4C_DATABASE_CIPHER")


class PairJournal:
    def __init__(self, root, media, db):
        if os.name != "posix":
            raise ValueError("B4C_PLATFORM_UNQUALIFIED")
        root, media, db = map(Path, (root, media, db))
        if (not all(p.is_absolute() for p in (root, media, db))
                or root.parent.resolve(strict=True) != root.parent
                or media.resolve(strict=True) != media
                or db.resolve(strict=True) != db
                or root.parent != media.parent or db.parent != media.parent
                or root == media or root == db):
            raise ValueError("B4C_ROOT_BINDING")
        private_directory(root.parent)
        private_directory(media)
        self.root, self.media, self.db = root, media, db
        self.db_identity = database_identity(db)
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass
        private_directory(root)
        sync_dir(root.parent)

    def assert_session(self, session, media):
        if Path(media) != self.media or database_identity(self.db) != self.db_identity:
            raise ValueError("B4C_DATABASE_BINDING")
        connection = session.connection()
        if connection.dialect.name != "sqlite":
            raise ValueError("B4C_DATABASE_DIALECT")
        rows = connection.exec_driver_sql("PRAGMA database_list").fetchall()
        if not any(r[1] == "main" and Path(r[2]) == self.db for r in rows):
            raise ValueError("B4C_DATABASE_PATH")
        if (not connection.exec_driver_sql("PRAGMA cipher_version").fetchone()
                or connection.exec_driver_sql("PRAGMA foreign_keys").scalar() != 1):
            raise ValueError("B4C_DATABASE_CIPHER_FK")

    def begin(self, token, canonical, mirror, data):
        private_directory(self.root)
        if database_identity(self.db) != self.db_identity or str(uuid.UUID(token)) != token:
            raise ValueError("B4C_TOKEN_BINDING")
        names = [p.relative_to(self.media).as_posix() for p in (canonical, mirror)]
        if (not names[0].startswith("archives/") or not names[1].startswith("documents/")
                or canonical.name != mirror.name or canonical == mirror):
            raise ValueError("B4C_PAIR")
        for name in names:
            if os.path.lexists(safe_path(self.media, name)):
                raise FileExistsError("B4C_PREEXISTING")
        rec = {"version": 1, "token": token, "paths": names,
               "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
               "db_identity": self.db_identity}
        write_record(self.root / (token + ".intent.json"), rec)
        return rec

    def seal(self, rec, receipt):
        private_directory(self.root)
        if database_identity(self.db) != self.db_identity or len(receipt) != 2:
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
            for parent in path.parents:
                if not parent.is_relative_to(self.media):
                    break
                sync_dir(parent)
        write_record(self.root / (rec["token"] + ".seal.json"),
                     {"intent": rec, "identities": identities})

    def inspect(self, token, *, passphrase):
        # Called only while the LAB owns runtime exclusivity and after the
        # caller's SQL session has ended. Never delete, move or rewrite files.
        try:
            private_directory(self.root)
            if database_identity(self.db) != self.db_identity or str(uuid.UUID(token)) != token:
                return "HOLD"
            rec = read_record(self.root / (token + ".intent.json"))
            seal = read_record(self.root / (token + ".seal.json"))
            if (set(rec) != {"version", "token", "paths", "size", "sha256", "db_identity"}
                    or rec["version"] != 1 or rec["token"] != token or seal["intent"] != rec
                    or rec["db_identity"] != self.db_identity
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
            from sqlcipher3 import dbapi2 as cipher
            if not isinstance(passphrase, str) or not passphrase:
                return "HOLD"
            with closing(cipher.connect(self.db.as_uri() + "?mode=rw", uri=True, timeout=0)) as c:
                c.execute("PRAGMA key = '" + passphrase.replace("'", "''") + "'")
                c.execute("PRAGMA query_only=ON")
                check_db(c, self.db)
                if c.execute("PRAGMA query_only").fetchone() != (1,):
                    return "HOLD"
                c.execute("BEGIN")
                if (c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or c.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    return "HOLD"
                rows = c.execute("SELECT file_path,file_hash,file_size,thumbnail_path,patient_id,document_type FROM document_archives").fetchall()
            if database_identity(self.db) != self.db_identity:
                return "HOLD"
            exact = [r for r in rows if r[0] == canonical]
            # Same basename on another path could share the historical mirror.
            other = [r for r in rows if (r[0] != canonical and r[0] and
                     Path(r[0].replace("\\", "/")).name.casefold() == basename)
                     or (r[3] and Path(r[3].replace("\\", "/")).name.casefold() == basename)]
            if other:
                return "HOLD"
            parts = Path(names[0]).parts
            if len(parts) < 4 or not parts[1].isdigit():
                return "HOLD"
            if (len(exact) == 1 and exact[0][1:3] == (rec["sha256"], rec["size"])
                    and exact[0][4:] == (int(parts[1]), parts[2])):
                return "COMMITTED_PAIR"
            if not exact:
                # NOT permission to delete: other historical consumers and
                # global ownership must be proved before destructive recovery.
                return "UNREFERENCED_CANDIDATE"
            return "HOLD"
        except Exception:
            return "HOLD"

