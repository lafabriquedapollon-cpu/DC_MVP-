"""J4-B4 candidate: durable LAB transaction for the five synthetic PDF kinds.

No routes or clinical authorization. No automatic replay, cleanup or adoption
of orphan files. Revalidate D4 context inside the LAB effect boundary.
"""
from datetime import datetime
from hashlib import sha256
import os
from pathlib import Path
import stat

import sqlalchemy as sa
from fastapi import HTTPException

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.schemas import ConflictResolution
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_issue_recovery_v15 as recovery
from backend.services.archive_service import ArchiveService
from backend.services.document_issuance_preflight_v15 import (
    MAX_PDF_BYTES, ServerBinding, PreflightRejected, check_confirmed_preview,
)
from backend.services import document_validation_v15 as validation


def _sync_archive(path, root):
    """Require successful file and ancestor sync; no best-effort fallback."""
    parts = path.relative_to(root).parts
    dirs = []
    fd = None
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        dirs.append(os.open(root, flags))
        for part in parts[:-1]:
            dirs.append(os.open(part, flags, dir_fd=dirs[-1]))
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirs[-1])
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise RuntimeError("Nonregular archive")
        os.fsync(fd)
        for directory in reversed(dirs):
            os.fsync(directory)
        # The media root is an already provisioned LAB directory.
    finally:
        if fd is not None:
            os.close(fd)
        for directory in reversed(dirs):
            os.close(directory)


def _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root):
    """No authority from a receipt alone; compare live server context and exact preview."""
    row, request, context = validation.current(db, actor, patient_id, kind, actor.id, session_jti)
    t = validation.table(db)
    proof = db.execute(sa.select(t).where(t.c.id == proof_id,
        t.c.employer_id == actor.get_employer_id(), t.c.actor_id == actor.id,
        t.c.author_id == actor.id, t.c.patient_id == patient_id, t.c.kind == kind)).mappings().one_or_none()
    if proof is None or row["revision"] != version:
        raise HTTPException(409, "Current D4 evidence missing or stale")
    binding = ServerBinding(id=proof_id, draft_id=row["id"], employer_id=actor.get_employer_id(),
        actor_id=actor.id, author_id=actor.id, patient_id=patient_id, kind=kind,
        revision=version, draft_sha256=row["payload_sha256"],
        request_sha256=validation.digest(request.model_dump(mode="json")),
        context_sha256=context, preview_sha256=sha256(content).hexdigest())
    import time
    try:
        if validation._capture_pdf(root / "documents", proof["preview_path"]) != content:
            raise PreflightRejected("Stored preview differs")
        check_confirmed_preview(proof, binding, content, now=int(time.time()))
    except PreflightRejected as exc:
        raise HTTPException(409, "Current D4 evidence rejected") from exc


def persist_lab_document(actor_id, workstation_id, patient_id, proof_id, version,
                         intent_id, key, session_jti, content, *, kind, _checkpoint=lambda stage: None):
    """Exercise a single newly reserved intent; all repeats return inspection.

    Private fault checkpoint for the isolated LAB harness, not a production API.
    All failures after reservation leave PROCESSING or an already committed
    COMPLETED; a fresh read decides the verdict. Never delete an ambiguous PDF.
    """
    if type(kind) is not str or kind not in ledger.KINDS:
        raise HTTPException(422, "Document kind invalid")
    doc_type = models.DocumentType[ledger.ARCHIVE_TYPES[kind]]
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise HTTPException(503, "LAB platform unsupported")
    root = get_media_root()
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (lab.parent != runner or root != lab / "rehearsal-media"
            or not root.is_dir() or root.is_symlink()
            or Path(database.engine.url.database).resolve() != lab / "fresh-rehearsal.db"):
        raise HTTPException(503, "LAB target rejected")
    if type(content) is not bytes or not 0 < len(content) <= MAX_PDF_BYTES:
        raise HTTPException(422, "PDF bytes invalid")
    import fitz
    try:
        with fitz.open(stream=content, filetype="pdf") as pdf:
            if (not content.startswith(b"%PDF-") or pdf.page_count < 1
                    or pdf.needs_pass or pdf.is_repaired
                    or pdf.xref_get_key(-1, "Encrypt")[0] != "null"):
                raise ValueError("Invalid PDF")
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(422, "PDF invalid") from exc
    rid = None
    with database.engine.connect() as conn:
        # Keep the same physical connection for the reservation and archive
        # transaction; restore the original connection-local setting on exit.
        previous = conn.exec_driver_sql("PRAGMA synchronous").scalar_one()
        conn.commit()
        conn.exec_driver_sql("PRAGMA synchronous=FULL")
        assert conn.exec_driver_sql("PRAGMA synchronous").scalar_one() >= 2
        conn.commit()
        try:
            with database.SessionLocal(bind=conn) as db:
                ledger._require_lab(db)
                if type(actor_id) is not int or actor_id <= 0:
                    raise HTTPException(403, "Actor invalid")
                actor = db.get(models.User, actor_id)
                identity = ledger._identity(db, actor, workstation_id, patient_id)
                import time
                binding = ledger._proof_binding(db, identity, proof_id, kind, version, int(time.time()))
                if binding["document_sha256"] != sha256(content).hexdigest() or binding["document_size"] != len(content):
                    raise HTTPException(409, "PDF binding mismatch")
                _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root)
                result = ledger.reserve_document_intent(
                    db, actor, workstation_id, patient_id, kind, proof_id, version, intent_id, key)
                rid = result["receipt_id"]
                if result["created"]:
                    _checkpoint("reserved")
                    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
                    actor = db.get(models.User, actor_id, populate_existing=True)
                    identity = ledger._identity(db, actor, workstation_id, patient_id)
                    binding = ledger._proof_binding(db, identity, proof_id, kind, version, int(time.time()))
                    t = ledger._table(db, ledger.TABLE_NAME)
                    row = db.execute(sa.select(t).where(t.c.id == rid)).mappings().one()
                    if (row["status"] != "PROCESSING" or not ledger._identity_matches(row, binding)
                            or binding["document_sha256"] != sha256(content).hexdigest()
                            or binding["document_size"] != len(content)):
                        raise HTTPException(409, "Receipt changed")
                    _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root)
                    filename = "j4b-" + rid + ".pdf"
                    today = datetime.now()
                    expected = root / "archives" / str(patient_id) / doc_type.value / str(today.year) / str(today.month) / filename
                    for parent in expected.parents:
                        if parent == root:
                            break
                        if parent.is_symlink():
                            raise RuntimeError("Archive parent symlink")
                    if expected.exists() or expected.is_symlink():
                        raise RuntimeError("Unexpected archive file")
                    legacy = None
                    if kind != "libre":
                        legacy = root / "documents" / str(today.year) / f"{today.month:02d}" / filename
                        for parent in legacy.parents:
                            if parent == root:
                                break
                            if parent.is_symlink():
                                raise RuntimeError("Legacy parent symlink")
                        if legacy.exists() or legacy.is_symlink():
                            raise RuntimeError("Unexpected legacy file")
                    archive, _ = ArchiveService(db).archive_document(
                        patient_id, content, filename, doc_type,
                        uploaded_by_id=actor_id, is_accounted=False, commit=False,
                        on_conflict=ConflictResolution.CANCEL)
                    path = root / archive.file_path.removeprefix("static/")
                    if path != expected:
                        raise RuntimeError("Unexpected archive path")
                    _checkpoint("file_written")
                    _sync_archive(path, root)
                    meta = {"file_path": archive.file_path, "filename": archive.filename}
                    if not recovery._check_file(row, meta):
                        raise RuntimeError("Archive verification failed")
                    if legacy is not None:
                        _sync_archive(legacy, root)
                        if not _verify_legacy(legacy, root, content):
                            raise RuntimeError("Legacy PDF verification failed")
                    _checkpoint("file_synced")
                    _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root)
                    ledger.complete_with_existing_archive(db, actor, workstation_id,
                                                          patient_id, rid, archive.id)
                    _checkpoint("before_commit")
                    db.commit()
                    _checkpoint("after_commit")
        finally:
            conn.rollback()
            conn.exec_driver_sql("PRAGMA synchronous=" + str(int(previous)))
            conn.commit()
    return recovery.inspect_receipt(actor_id, workstation_id, patient_id, rid)


def _verify_legacy(path, root, content):
    """Check exact regular legacy bytes via no-follow descriptors."""
    dirs = []
    fd = None
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        dirs.append(os.open(root, flags))
        parts = path.relative_to(root).parts
        for part in parts[:-1]:
            dirs.append(os.open(part, flags, dir_fd=dirs[-1]))
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dirs[-1])
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size != len(content):
            return False
        with os.fdopen(fd, "rb") as stream:
            fd = None
            saved = stream.read(len(content) + 1)
            after = os.fstat(stream.fileno())
        def identity(st):
            return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        return (saved == content and identity(before) == identity(after)
                and identity(before) == identity(os.stat(parts[-1], dir_fd=dirs[-1], follow_symlinks=False)))
    except OSError:
        return False
    finally:
        if fd is not None:
            os.close(fd)
        for directory in reversed(dirs):
            os.close(directory)


def persist_lab_libre(actor_id, workstation_id, patient_id, proof_id, version,
                      intent_id, key, session_jti, content, *, _checkpoint=lambda stage: None):
    """Keep the previously qualified libre harness interface."""
    return persist_lab_document(actor_id, workstation_id, patient_id, proof_id, version,
                                intent_id, key, session_jti, content, kind="libre", _checkpoint=_checkpoint)
