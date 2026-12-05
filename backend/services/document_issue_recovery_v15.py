"""J4/J5 LAB read-only recovery and scoped verified PDF snapshot.

Native platform-specific pinned checks; unsupported platforms fail closed.
A verified snapshot is not a permission to issue, print, link or mutate.
"""
import os
from pathlib import Path
from hashlib import sha256

import sqlalchemy as sa
from fastapi import HTTPException

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issuance_preflight_v15 import MAX_PDF_BYTES
from backend.services.document_issue_filesystem_v15 import PinnedPDF, supported_platform


def _read_verified_file(row, archive):
    """Read only the exact scoped archive, rejecting links and changed bytes."""
    root = get_media_root()
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if lab.parent != runner or root != lab / "rehearsal-media":
        return None
    if not supported_platform():
        return None
    raw = archive["file_path"]
    if not isinstance(raw, str) or "\\" in raw or any(ord(c) < 32 for c in raw):
        return None
    parts = raw.split("/")
    if (len(parts) != 7 or parts[:4] != ["static", "archives",
            str(row["patient_id"]), ledger.ARCHIVE_TYPES[row["document_kind"]]]
            or any(p in ("", ".", "..") or ":" in p for p in parts)
            or len(parts[4]) != 4 or not parts[4].isascii() or not parts[4].isdigit()
            or parts[5] not in {str(n) for n in range(1, 13)}
            or parts[6] != archive["filename"] or not parts[6].lower().endswith(".pdf")):
        return None
    size = row["document_size"]
    if type(size) is not int or not 0 < size <= MAX_PDF_BYTES:
        return None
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
            if (len(data) != size or not data.startswith(b"%PDF-")
                    or sha256(data).hexdigest() != row["document_sha256"]):
                return None
            import fitz
            with fitz.open(stream=bytes(data), filetype="pdf") as doc:
                if (doc.page_count < 1 or doc.needs_pass or doc.is_repaired
                        or doc.xref_get_key(-1, "Encrypt")[0] != "null"):
                    return None
            if row["document_kind"] != "libre":
                legacy = root / "documents" / parts[4] / f"{int(parts[5]):02d}" / parts[6]
                with PinnedPDF(root, legacy) as copy:
                    copy.open_existing()
                    copy.verify(size, row["document_sha256"])
                    primary.verify(size, row["document_sha256"])
                    copy.verify(size, row["document_sha256"])
            else:
                primary.verify(size, row["document_sha256"])
            return bytes(data)
    except (OSError, ValueError, RuntimeError):
        return None


def _check_file(row, archive):
    return _read_verified_file(row, archive) is not None


def _scoped_receipt(db, identity, receipt_id):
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
    return row


def _completed_bytes(db, row):
    if row["status"] != "COMPLETED" or row["document_kind"] not in ledger.KINDS:
        return None
    a = ledger._table(db, "document_archives")
    archive = db.execute(sa.select(a).where(a.c.id == row["archive_id"])).mappings().one_or_none()
    if (archive is None or archive["patient_id"] != row["patient_id"]
            or archive["uploaded_by_id"] != row["actor_id"]
            or archive["document_type"] != ledger.ARCHIVE_TYPES[row["document_kind"]]
            or archive["status"] != "ACTIF"
            or archive["file_hash"] != row["document_sha256"]
            or archive["file_size"] != row["document_size"]
            or archive["document_group_id"] != row["archive_group_id"]
            or archive["version_number"] != row["archive_version"]):
        return None
    return _read_verified_file(row, archive)


def _delivery_identity(db, actor, workstation_id, patient_id):
    identity = ledger._identity(db, actor, workstation_id, patient_id)
    if db.query(models.Patient.id).filter(
        models.Patient.id == patient_id, models.Patient.employer_id == identity[0],
        models.Patient.deleted_at.is_(None),
    ).first() is None:
        raise HTTPException(404, "Patient introuvable")
    station = db.get(models.WorkstationMode, workstation_id)
    if station is None or station.default_experience == "station":
        raise HTTPException(423, "Poste emetteur indisponible")
    return identity


def list_completed_references(db, actor, patient_id, kind, workstation_id=None):
    """Bounded metadata only. Each delivery rechecks the archive and exact bytes."""
    from backend.routers.documents import require_document_permission
    ledger._require_lab(db)
    require_document_permission(kind, actor)
    if workstation_id is not None:
        _delivery_identity(db, actor, workstation_id, patient_id)
    if db.query(models.Patient.id).filter(
        models.Patient.id == patient_id, models.Patient.employer_id == actor.get_employer_id(),
        models.Patient.deleted_at.is_(None),
    ).first() is None:
        raise HTTPException(404, "Patient introuvable")
    t = ledger._table(db, ledger.TABLE_NAME)
    q = sa.select(t).where(
        t.c.employer_id == actor.get_employer_id(), t.c.actor_id == actor.id,
        t.c.patient_id == patient_id, t.c.document_kind == kind,
        t.c.status == "COMPLETED",
    )
    if workstation_id is not None:
        q = q.where(t.c.workstation_id == workstation_id)
    rows = db.execute(q.order_by(t.c.completed_at.desc(), t.c.id.desc()).limit(20)).mappings().all()
    result = []
    for row in rows:
        try:
            _delivery_identity(db, actor, row["workstation_id"], patient_id)
        except HTTPException:
            continue
        result.append(dict(receipt_id=row["id"], revision=row["document_revision"],
            sha256=row["document_sha256"], size=row["document_size"]))
    return result


def read_completed_pdf(db, actor, workstation_id, patient_id, kind, receipt_id):
    """LAB-only, strict original actor/workstation scope, never issue or regenerate."""
    from backend.routers.documents import require_document_permission
    ledger._require_lab(db)
    require_document_permission(kind, actor)
    identity = _delivery_identity(db, actor, workstation_id, patient_id)
    row = _scoped_receipt(db, identity, receipt_id)
    if row["document_kind"] != kind:
        raise HTTPException(404, "Recu introuvable")
    content = _completed_bytes(db, row)
    if content is None:
        raise HTTPException(409, "Document indisponible ou en revue")
    return content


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
        row = _scoped_receipt(db, identity, receipt_id)
        hold = {"receipt_id": receipt_id, "outcome": "HOLD_MANUAL_REVIEW"}
        if _completed_bytes(db, row) is None:
            return hold
        return {"receipt_id": receipt_id, "outcome": "VERIFIED_COMPLETED_SNAPSHOT"}

def read_pocket_completed_pdf(db, actor, patient_id, kind, receipt_id):
    """Original issuing actor only; caller must authenticate the current paired device.

    No client-supplied workstation, no authorization inherited from a receipt.
    The original issuing workstation must still be valid. No patient sharing.
    """
    from backend.routers.documents import require_document_permission
    ledger._require_lab(db)
    require_document_permission(kind, actor)
    if not ledger._uuid(receipt_id):
        raise HTTPException(404, "Recu introuvable")
    t = ledger._table(db, ledger.TABLE_NAME)
    row = db.execute(sa.select(t).where(
        t.c.id == receipt_id, t.c.employer_id == actor.get_employer_id(),
        t.c.actor_id == actor.id, t.c.patient_id == patient_id,
        t.c.document_kind == kind,
    )).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Recu introuvable")
    return read_completed_pdf(db, actor, row["workstation_id"], patient_id, kind, receipt_id)
