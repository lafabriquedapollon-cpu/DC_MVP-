"""J4-B1 LAB read-only recovery inspection; never emits or returns PDF bytes.

Linux descriptor-relative checks only; unsupported platforms fail closed.
A verified snapshot is not a permission to issue, print, link or mutate.
"""
import hashlib
import os
from pathlib import Path
import stat

import sqlalchemy as sa
from fastapi import HTTPException

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issuance_preflight_v15 import MAX_PDF_BYTES


def _check_file(row, archive):
    """Read only the exact scoped archive, rejecting links and changed bytes."""
    root = get_media_root()
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if lab.parent != runner or root != lab / "rehearsal-media":
        return False
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        return False
    raw = archive["file_path"]
    if not isinstance(raw, str) or "\\" in raw or any(ord(c) < 32 for c in raw):
        return False
    parts = raw.split("/")
    if (len(parts) != 7 or parts[:4] != ["static", "archives",
            str(row["patient_id"]), ledger.ARCHIVE_TYPES[row["document_kind"]]]
            or any(p in ("", ".", "..") or ":" in p for p in parts)
            or len(parts[4]) != 4 or not parts[4].isascii() or not parts[4].isdigit()
            or parts[5] not in {str(n) for n in range(1, 13)}
            or parts[6] != archive["filename"] or not parts[6].lower().endswith(".pdf")):
        return False
    size = row["document_size"]
    if type(size) is not int or not 0 < size <= MAX_PDF_BYTES:
        return False
    dirs = []
    fd = None
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        dirs.append(os.open(root, flags))
        for part in parts[1:-1]:
            dirs.append(os.open(part, flags, dir_fd=dirs[-1]))
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dirs[-1])
        before = os.fstat(fd)
        def identity(st):
            return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if not stat.S_ISREG(before.st_mode) or before.st_size != size:
            return False
        with os.fdopen(fd, "rb") as stream:
            fd = None
            data = stream.read(size + 1)
            after = os.fstat(stream.fileno())
        if (identity(before) != identity(after)
                or identity(before) != identity(os.stat(parts[-1], dir_fd=dirs[-1], follow_symlinks=False))
                or len(data) != size or not data.startswith(b"%PDF-")
                or hashlib.sha256(data).hexdigest() != row["document_sha256"]):
            return False
        import fitz
        with fitz.open(stream=data, filetype="pdf") as doc:
            return (doc.page_count > 0 and not doc.needs_pass and not doc.is_repaired
                    and doc.xref_get_key(-1, "Encrypt")[0] == "null")
    except (OSError, ValueError, RuntimeError):
        return False
    finally:
        if fd is not None:
            os.close(fd)
        for d in reversed(dirs):
            os.close(d)


def inspect_receipt(actor_id, workstation_id, patient_id, receipt_id):
    """Return an integrity verdict, no PDF, no mutation, no retry authorization.

    Caller must provide the authenticated actor identity; no HTTP route exists.
    This candidate takes a fresh session and rechecks current actor/station scope.
    """
    with database.SessionLocal() as db:
        ledger._require_lab(db)
        if type(actor_id) is not int or actor_id <= 0:
            raise HTTPException(403, "Acteur non autorise")
        actor = db.get(models.User, actor_id)
        identity = ledger._identity(db, actor, workstation_id, patient_id)
        if not ledger._uuid(receipt_id):
            raise HTTPException(404, "Recu introuvable")
        t = ledger._table(db, ledger.TABLE_NAME)
        row = db.execute(sa.select(t).where(
            t.c.id == receipt_id, t.c.employer_id == identity[0],
            t.c.actor_id == identity[1], t.c.workstation_id == identity[2],
            t.c.patient_id == identity[3],
        )).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Recu introuvable")
        hold = {"receipt_id": receipt_id, "outcome": "HOLD_MANUAL_REVIEW"}
        if row["status"] != "COMPLETED":
            return hold
        a = ledger._table(db, "document_archives")
        archive = db.execute(sa.select(a).where(a.c.id == row["archive_id"])).mappings().one_or_none()
        if (archive is None or archive["patient_id"] != patient_id
                or archive["uploaded_by_id"] != actor_id
                or archive["document_type"] != ledger.ARCHIVE_TYPES[row["document_kind"]]
                or archive["status"] != "ACTIF"
                or archive["file_hash"] != row["document_sha256"]
                or archive["file_size"] != row["document_size"]
                or archive["document_group_id"] != row["archive_group_id"]
                or archive["version_number"] != row["archive_version"]
                or not _check_file(row, archive)):
            return hold
        return {"receipt_id": receipt_id, "outcome": "VERIFIED_COMPLETED_SNAPSHOT"}
