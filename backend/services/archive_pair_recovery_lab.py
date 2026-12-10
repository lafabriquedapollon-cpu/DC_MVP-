"""B4c-3 offline recovery orchestration, synthetic LAB only.

No production entry point. The canonical runtime OS lock is held for the
entire bounded scan. The only outcome is a local classification; this is
not authorization to delete, move, restore or activate archives.
"""
from pathlib import Path
from contextlib import closing
import os
import stat
import uuid

from backend.services import offline_backup_runtime_lab as offline
from backend.services.archive_pair_journal import PairJournal, database_identity, private_directory, check_db

MAX_RECORDS = 128


def _scope(root, scope):
    scope = Path(scope)
    if (scope.parent != root or not scope.name.startswith(".r71b4c-recovery-")
            or scope.resolve(strict=True) != scope):
        raise ValueError("B4C_RECOVERY_SCOPE")
    private_directory(scope)
    return scope


def _tokens(directory):
    private_directory(directory)
    result = {}
    unknown = 0
    count = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            count += 1
            if count > MAX_RECORDS * 2:
                raise ValueError("B4C_RECOVERY_LIMIT")
            token, dot, suffix = entry.name.partition(".")
            try:
                valid = str(uuid.UUID(token)) == token
            except ValueError:
                valid = False
            if (not dot or not valid or suffix not in ("intent.json", "seal.json")):
                unknown += 1
                continue
            result.setdefault(token, set()).add(suffix)
            if len(result) > MAX_RECORDS:
                raise ValueError("B4C_RECOVERY_LIMIT")
    return result, unknown


def reconcile(scope, *, passphrase, port=8765):
    root, _, _ = offline.guard()
    scope = _scope(root, scope)
    with offline.exclusive(port):
        # Reject an active WAL/journal or a redirected target before SQL access.
        _scope(root, scope)
        db, media, directory = scope/"fixture.db", scope/"media", scope/"journal"
        private_directory(media)
        private_directory(directory)
        if directory.resolve(strict=True) != directory or db.resolve(strict=True) != db:
            raise ValueError("B4C_RECOVERY_PATH")
        offline._sidecars(db)
        db_id = database_identity(db)
        tokens, unknown = _tokens(directory)
        journal = PairJournal(directory, media, db)
        # The OS lock protects cooperating runtimes. A native SQLite reserved
        # writer lock additionally excludes competing database writers.
        from sqlcipher3 import dbapi2 as cipher
        if not isinstance(passphrase, str) or not passphrase:
            raise ValueError("B4C_RECOVERY_KEY")
        with closing(cipher.connect(db.as_uri()+"?mode=rw", uri=True, timeout=0)) as conn:
            conn.execute("PRAGMA key = '" + passphrase.replace("'", "''") + "'")
            check_db(conn, db)
            conn.execute("BEGIN IMMEDIATE")
            try:
                if (conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or conn.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ValueError("B4C_RECOVERY_INTEGRITY")
                # Each journal inspection uses a fresh query-only connection.
                # BEGIN IMMEDIATE prevents SQL writes while these reads run.
                statuses = {}
                for token, parts in sorted(tokens.items()):
                    statuses[token] = (journal.inspect(token, passphrase=passphrase)
                                       if parts == {"intent.json", "seal.json"} else "HOLD")
                if database_identity(db) != db_id or _tokens(directory) != (tokens, unknown):
                    raise ValueError("B4C_RECOVERY_CHANGED")
            finally:
                conn.rollback()
        offline._sidecars(db)
        # Never classify an incomplete scan as a successful recovery.
        return {"records": statuses, "unknown_entries": unknown,
                "deletion_permitted": False, "restore_permitted": False,
                "status": "HOLD" if unknown or any(v != "COMMITTED_PAIR" for v in statuses.values())
                          else "CLASSIFIED_ONLY"}
