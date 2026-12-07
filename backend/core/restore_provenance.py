"""Pre-DB deny-only guard for reserved restoration workspaces.

A staged restoration is evidence, not a bootable cabinet. The directory
namespace is independently denying even when the marker is missing/corrupt.
A marker also denies a renamed workspace. Active-target locks are independently deny-only directory entries.
Unrestricted copies and deletion of both entries are not detected.
No release API and no DB or network access.
"""
from pathlib import Path
import os
import stat

RESTORE_NAMES = frozenset({"guided-restore", "dc-restore-quarantine"})
MARKER = ".dc-restore-quarantined"
DENIAL = "RESTORE_PROVENANCE_QUARANTINED"


def assert_not_restore_staging(database_url: str) -> None:
    if not str(database_url).strip().lower().startswith("sqlite"):
        return
    from sqlalchemy.engine import make_url
    try:
        url = make_url(database_url)
        raw = url.database
        if not raw or raw == ":memory:":
            return
        # URI filenames are not a supported restoration/runtime target form.
        if raw.lower().startswith("file:") or str(url.query.get("uri","")).lower() in ("true","1"):
            raise RuntimeError("RESTORE_PROVENANCE_AMBIGUOUS_SQLITE_URI")
        lexical = Path(raw).absolute()
        resolved = lexical.resolve(strict=False)
        for target in (lexical,resolved):
            for indicator in active_lock_paths(target):
                if entry_exists(indicator):
                    raise RuntimeError(DENIAL)
            if any(part.casefold() in RESTORE_NAMES for part in target.parts):
                raise RuntimeError(DENIAL)
            for directory in target.parents:
                # lstat, not marker contents: any entry is deny-only.
                try:
                    (directory / MARKER).lstat()
                except FileNotFoundError:
                    continue
                else:
                    raise RuntimeError(DENIAL)
    except (OSError, ValueError) as exc:
        raise RuntimeError("RESTORE_PROVENANCE_PATH_UNVERIFIED") from exc


def entry_exists(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def active_lock_paths(target: Path) -> tuple[Path, Path]:
    return (target.parent / ("."+target.name+".dc-restore-hold"),
            target.parent / ("."+target.name+".dc-restore-lock"))


def _sync_directory(directory: Path) -> None:
    if os.name == "posix":
        fd=os.open(directory,os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def arm_active_restore(target: Path) -> None:
    """Arm both deny entries before swap. No automatic release or recovery API.

    A partial arm remains denied; caller must not proceed on any error.
    The caller must already hold the exclusive offline restore lease.
    """
    target=Path(target).absolute()
    if target.resolve(strict=True)!=target or target.is_symlink():
        raise RuntimeError("RESTORE_ACTIVE_TARGET_ALIAS")
    info=target.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
        raise RuntimeError("RESTORE_ACTIVE_TARGET_UNSAFE")
    if any(entry_exists(Path(str(target)+s)) for s in ("-wal","-shm","-journal")):
        raise RuntimeError("RESTORE_ACTIVE_SIDECARS")
    hold,receipt=active_lock_paths(target)
    if entry_exists(hold) or entry_exists(receipt):
        raise RuntimeError(DENIAL)
    # First independent durable entry; if receipt creation fails, leave HOLD.
    hold.mkdir(mode=0o700)
    _sync_directory(target.parent)
    with receipt.open("xb") as f:
        f.write(b"RESTORE_ACTIVE_HOLD_V1\n")
        f.flush()
        os.fsync(f.fileno())
    _sync_directory(target.parent)
    if not entry_exists(hold) or not entry_exists(receipt):
        raise RuntimeError("RESTORE_ACTIVE_LOCK_INCOMPLETE")
