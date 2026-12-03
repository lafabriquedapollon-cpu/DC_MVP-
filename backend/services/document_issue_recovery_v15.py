"""J4-B1 LAB read-only recovery inspection; never emits or returns PDF bytes.

Linux descriptor-relative checks only; unsupported platforms fail closed.
A verified snapshot is not a permission to issue, print, link or mutate.
"""
import os
from pathlib import Path

import sqlalchemy as sa
from fastapi import HTTPException

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issuance_preflight_v15 import MAX_PDF_BYTES
from backend.services.document_issue_filesystem_v15 import PinnedPDF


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
    try:
        with PinnedPDF(root, root.joinpath(*parts[1:])) as primary:
            primary.open_existing()
            primary.verify(size, row["document_sha256"])
            os.lseek(primary.fd, 0, os.SEEK_SET)
            data = bytearray()
            while len(data) <= size:
                chunk = os.read(primary.fd, min(65536, size + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) != size or not data.startswith(b"%PDF-"):
                return False
            import fitz
            with fitz.open(stream=bytes(data), filetype="pdf") as doc:
                if (doc.page_count < 1 or doc.needs_pass or doc.is_repaired
                        or doc.xref_get_key(-1, "Encrypt")[0] != "null"):
                    return False
            if row["document_kind"] != "libre":
                legacy = root / "documents" / parts[4] / f"{int(parts[5]):02d}" / parts[6]
                with PinnedPDF(root, legacy) as copy:
                    copy.open_existing()
                    copy.verify(size, row["document_sha256"])
                    primary.verify(size, row["document_sha256"])
                    copy.verify(size, row["document_sha256"])
            else:
                primary.verify(size, row["document_sha256"])
            return True
    except (OSError, ValueError, RuntimeError):
        return False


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
