"""Dedicated SQLCipher platform owner store candidate; never imports clinical DB.
Requires owner-admitted existing protected installation root and dedicated key.
No fallback to plaintext, no auto-repair, no existing clinical records.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
from platform_owner_google_candidate import Refused, require
from platform_first_start_controller_candidate import MIGRATION

TABLES={"dc_local_owner_identity","dc_local_owner_attempt","dc_local_owner_session","dc_local_cabinet_intent"}

def _ordinary(path):
    st=path.lstat()
    return not path.is_symlink() and not (getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))

def _path(admitted_root):
    root=Path(admitted_root)
    require(root.is_absolute() and root.name.startswith("DigitalCrown-Platform-") and
            root.is_dir() and root.resolve(strict=True)==root, "PLATFORM_ROOT_REQUIRED")
    require(all(_ordinary(p) for p in (root,*root.parents)), "PLATFORM_ROOT_ALIAS")
    return root/"platform_owner.db"

def _connect(path,key_hex):
    require(type(key_hex) is str and re.fullmatch(r"[0-9a-fA-F]{64}",key_hex) is not None,
            "DEDICATED_KEY_REQUIRED")
    try:
        from sqlcipher3 import dbapi2 as sqlcipher
    except ImportError:
        raise Refused("SQLCIPHER_UNAVAILABLE") from None
    db=None
    try:
        db=sqlcipher.connect(str(path),timeout=5)
        db.execute("PRAGMA key = \"x'"+key_hex+"'\"")
        cipher=db.execute("PRAGMA cipher_version").fetchone()
        require(cipher and cipher[0],"SQLCIPHER_REQUIRED")
        db.execute("PRAGMA foreign_keys=ON")
        # Wrong key or unreadable DB fails before querying application tables.
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return db
    except BaseException:
        if db is not None:db.close()
        raise Refused("PLATFORM_STORE_REFUSED") from None

def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

def initialize(admitted_root,key_hex):
    """One explicit first-run migration only; no existing-store overwrite.
    Caller has separately checked private Windows ACL and root admission.
    """
    require(os.name=="nt","WINDOWS_PLATFORM_STORE_ONLY")
    path=_path(admitted_root)
    require(re.fullmatch(r"[0-9a-fA-F]{64}",key_hex or "") is not None,"DEDICATED_KEY_REQUIRED")
    # No file is created until SQLCipher dependency exists.
    try:from sqlcipher3 import dbapi2
    except ImportError:raise Refused("SQLCIPHER_UNAVAILABLE") from None
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_NOFOLLOW",0),0o600)
        os.close(fd)
    except OSError:raise Refused("EXISTING_OR_UNSAFE_PLATFORM_STORE") from None
    require(_ordinary(path) and path.is_file(),"PLATFORM_FILE_REQUIRED")
    db=_connect(path,key_hex)
    try:
        db.execute("BEGIN IMMEDIATE")
        require(not _tables(db),"NOT_EMPTY_PLATFORM_STORE")
        for statement in MIGRATION:db.execute(statement)
        require(_tables(db)==TABLES,"PLATFORM_SCHEMA_MISMATCH")
        db.commit()
    except BaseException:
        db.rollback()
        # No delete/recreate on failure; owner recovery required.
        raise
    finally:db.close()

@contextmanager
def open_store(admitted_root,key_hex):
    require(os.name=="nt","WINDOWS_PLATFORM_STORE_ONLY")
    path=_path(admitted_root)
    require(path.is_file() and _ordinary(path),"PLATFORM_FILE_REQUIRED")
    db=_connect(path,key_hex)
    try:
        require(_tables(db)==TABLES,"PLATFORM_SCHEMA_MISMATCH")
        yield db
    finally:db.close()
