"""Exact authorization for historical clinical attachment reads.

No migration, writing, deletion, fallback or new storage path. The old root is
still a legacy risk; this module does not claim OS-level race protection.
"""
from pathlib import Path
import re
import stat

from fastapi import HTTPException
from sqlalchemy import text

PREFIX = "/api/static/uploads/actes/"
_NAME = re.compile(r"acte_([1-9][0-9]{0,18})_([0-9]{1,18})_([A-Za-z0-9][A-Za-z0-9_.-]{0,160})\Z", re.ASCII)
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}


def attachment_act_id(filename: str) -> int:
    match = _NAME.fullmatch(filename) if isinstance(filename, str) else None
    if (match is None or ".." in filename or filename.endswith(".")
            or match.group(3).split(".")[0].upper() in _RESERVED):
        raise HTTPException(403, "Chemin non autorisé")
    return int(match.group(1))


def authorize_attachment(db, current_user, filename: str) -> tuple[int, int, int]:
    from backend.routers.auth import has_permission
    aid = attachment_act_id(filename)
    # Agenda alone must not authorize clinical attachment content.
    if not has_permission(current_user, "clinical"):
        raise HTTPException(403, "Accès refusé")
    url = PREFIX + filename
    # Parse JSON arrays, not textual LIKE. Invalid JSON/non-arrays cannot grant
    # access. Search globally before tenant filtering so aliases and duplicate
    # references (even in a different cabinet) never authorize a download.
    rows = db.execute(text("""
        SELECT a.id, a.patient_id, p.employer_id, j.value,
               u.id, u.employer_id
        FROM actes AS a
        LEFT JOIN patients AS p ON p.id=a.patient_id
        LEFT JOIN users AS u ON u.id=a.praticien_id
        JOIN json_each(
          CASE WHEN json_valid(a.attachments)
            THEN CASE WHEN json_type(a.attachments)='array' THEN a.attachments ELSE '[]' END
            ELSE '[]' END
        ) AS j
        WHERE j.type='text' AND lower(j.value)=lower(:url)
        LIMIT 2
    """), {"url": url}).fetchall()
    if not rows:
        raise HTTPException(404, "Fichier non référencé")
    if len(rows) != 1:
        raise HTTPException(403, "Accès refusé")
    act_id, patient_id, owner, value, practitioner, employer = rows[0]
    if (act_id != aid or value != url or owner is None or practitioner is None
            or (employer or practitioner) != owner
            or owner != current_user.get_employer_id()):
        raise HTTPException(403, "Accès refusé")
    return int(owner), int(patient_id), int(act_id)


def legacy_attachment_path(upload_dir: str, filename: str) -> Path:
    attachment_act_id(filename)
    root = Path(upload_dir) / "actes"
    target = root / filename
    # Deny explicit link aliases; this is not a general hostile-local-writer
    # defense. Storage migration and Windows reparse-point tests are separate.
    try:
        if root.is_symlink() or Path(upload_dir).is_symlink():
            raise HTTPException(403, "Chemin non autorisé")
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise HTTPException(403, "Chemin non autorisé")
        if target.resolve(strict=True).parent != root.resolve(strict=True):
            raise HTTPException(403, "Chemin non autorisé")
    except FileNotFoundError:
        raise HTTPException(404, "Fichier introuvable") from None
    except OSError:
        raise HTTPException(403, "Chemin non autorisé") from None
    return target
