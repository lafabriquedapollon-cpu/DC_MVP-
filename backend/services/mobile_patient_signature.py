"""Patient-drawn signature: immutable source + archived derivative, not a qualified e-signature.

No background task, raw signature sidecar, original overwrite or practitioner
signature transfer. A successful response requires the canonical archive commit.
"""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import stat
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.core.media_paths import get_media_root
from backend.services.archive_service import (
    ArchiveMutationConflict, ArchiveService, lock_archive_mutation,
)

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_PAGES = 128
SIGNATURE_ATTACHMENT = "dc-patient-signature.png"


def _refuse(reason):
    raise HTTPException(status_code=409, detail=reason)


def _read_original(doc):
    root = get_media_root().resolve(strict=True)
    value = doc.file_path or ""
    if not isinstance(value, str) or not value.startswith("static/archives/"):
        _refuse("MOBILE_SIGNATURE_SOURCE_PATH")
    parts = value.removeprefix("static/").split("/")
    if any(not p or p in (".", "..") or ":" in p or chr(92) in p for p in parts):
        _refuse("MOBILE_SIGNATURE_SOURCE_PATH")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            _refuse("MOBILE_SIGNATURE_SOURCE_PATH")
    try:
        st = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1 or not 0 < st.st_size <= MAX_SOURCE_BYTES):
            _refuse("MOBILE_SIGNATURE_SOURCE_PATH")
        with path.open("rb") as handle:
            content = handle.read(MAX_SOURCE_BYTES + 1)
    except OSError:
        _refuse("MOBILE_SIGNATURE_SOURCE_MISSING")
    if len(content) != doc.file_size or len(content) > MAX_SOURCE_BYTES or hashlib.sha256(content).hexdigest() != doc.file_hash:
        _refuse("MOBILE_SIGNATURE_SOURCE_INTEGRITY")
    return content


def _signed_copy(content, png, digest, recorded_at):
    import fitz
    try:
        with fitz.open(stream=content, filetype="pdf") as pdf:
            if (pdf.is_encrypted or pdf.is_repaired or not 0 < pdf.page_count <= MAX_PAGES
                    or pdf.get_sigflags() > 0 or SIGNATURE_ATTACHMENT in pdf.embfile_names()):
                _refuse("MOBILE_SIGNATURE_PDF_UNQUALIFIED")
            page = pdf.new_page(width=595, height=842)
            page.insert_text((48, 72), "Signature manuscrite recueillie", fontsize=19)
            page.insert_text((48, 112), "Copie du devis original - preuve applicative", fontsize=11)
            page.insert_text((48, 136), "Date UTC : " + recorded_at, fontsize=10)
            page.insert_text((48, 160), "SHA-256 du PDF original :", fontsize=10)
            page.insert_text((48, 178), digest, fontsize=8)
            page.insert_image(fitz.Rect(48, 212, 350, 400), stream=png, keep_proportion=True)
            page.insert_text((48, 440), "Ne constitue pas une signature electronique qualifiee.", fontsize=10)
            pdf.embfile_add(SIGNATURE_ATTACHMENT, png, filename=SIGNATURE_ATTACHMENT,
                            desc="Signature manuscrite normalisee")
            result = pdf.tobytes(deflate=True)
    except HTTPException:
        raise
    except Exception:
        _refuse("MOBILE_SIGNATURE_PDF_UNQUALIFIED")
    if not result or len(result) > MAX_SOURCE_BYTES + 4 * 1024 * 1024:
        _refuse("MOBILE_SIGNATURE_PDF_SIZE")
    return result


def record_patient_signature(db: Session, doc, patient, actor, png: bytes) -> int:
    expected_hash = doc.file_hash
    try:
        lock_archive_mutation(db, doc)
    except ArchiveMutationConflict:
        _refuse("MOBILE_SIGNATURE_ARCHIVE_BUSY")
    if (doc.patient_id != patient.id or patient.employer_id != actor.get_employer_id()
            or doc.document_type != models.DocumentType.DEVIS
            or doc.status != models.DocumentStatus.ACTIF or doc.file_hash != expected_hash):
        _refuse("MOBILE_SIGNATURE_SOURCE_CHANGED")
    data = doc.clinical_data
    if (not isinstance(data, dict) or data.get("signed") or "signature_path" in data
            or "signature_date" in data or "patient_signature_v1" in data
            or "_replace_archive_id" in data or doc.is_latest_version is not True):
        _refuse("MOBILE_SIGNATURE_ALREADY_SIGNED_OR_UNQUALIFIED")
    if not doc.document_group_id:
        _refuse("MOBILE_SIGNATURE_GROUP")
    members = db.query(models.DocumentArchive).filter(
        models.DocumentArchive.document_group_id == doc.document_group_id
    ).all()
    if any(item.patient_id != doc.patient_id or item.document_type != doc.document_type for item in members):
        _refuse("MOBILE_SIGNATURE_GROUP")
    if [item.id for item in members if item.is_latest_version] != [doc.id]:
        _refuse("MOBILE_SIGNATURE_GROUP")
    original = _read_original(doc)
    recorded_at = datetime.now(timezone.utc).isoformat()
    derived = _signed_copy(original, png, expected_hash, recorded_at)
    cdata = dict(data)
    cdata.update(signed=True, patient_signature_v1={
        "source_archive_id": doc.id,
        "source_sha256": expected_hash,
        "source_size": len(original),
        "recorded_by_user_id": actor.id,
        "recorded_at": recorded_at,
        "png_sha256": hashlib.sha256(png).hexdigest(),
    })
    # Audit is in the same SQL transaction as the new version. Existing
    # ArchiveService exclusively creates and fsyncs canonical + mirror copies.
    db.add(models.AuditLog(
        user_id=actor.id, employer_id=patient.employer_id,
        action="MOBILE_PATIENT_SIGNATURE_RECORDED", resource_type="document",
        resource_id=str(doc.id), severity="INFO", details="Patient signature derivative",
    ))
    try:
        signed, _ = ArchiveService(db).archive_document(
            patient_id=doc.patient_id, file_content=derived,
            filename="devis-signe-" + uuid4().hex + ".pdf",
            doc_type=models.DocumentType.DEVIS, uploaded_by_id=actor.id,
            title=doc.title, description=doc.description, tags=list(doc.tags or []),
            clinical_data=cdata, force_group_id=doc.document_group_id,
            is_accounted=doc.is_accounted, is_collected=doc.is_collected,
            payment_status=doc.payment_status, on_conflict=schemas.ConflictResolution.CANCEL,
        )
    except (ValueError, OSError):
        db.rollback()
        _refuse("MOBILE_SIGNATURE_PUBLICATION_FAILED")
    return signed.id
