"""Pre-DB deny-only guard for reserved restoration workspaces.

A staged restoration is evidence, not a bootable cabinet. The directory
namespace is independently denying even when the marker is missing/corrupt.
A marker also denies a renamed workspace. This is not a registry for the
active cabinet path or a detector of unrestricted copies outside the namespace.
No release API and no DB or network access.
"""
from pathlib import Path
import os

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
