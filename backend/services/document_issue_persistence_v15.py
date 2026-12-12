"""J4-B4 candidate: durable LAB transaction for the five synthetic PDF kinds.

No routes or clinical authorization. No automatic replay, cleanup or adoption
of orphan files. Revalidate D4 context inside the LAB effect boundary.
"""
from contextlib import ExitStack
from datetime import datetime
from uuid import uuid4
from hashlib import sha256
import os
from pathlib import Path

import sqlalchemy as sa
from fastapi import HTTPException

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_issue_recovery_v15 as recovery
from backend.services.archive_service import ArchiveService
from backend.services.document_issue_filesystem_v15 import PinnedPDF, supported_platform
from backend.services.document_issuance_preflight_v15 import (
    MAX_PDF_BYTES, ServerBinding, PreflightRejected, check_confirmed_preview,
)
from backend.services import document_validation_v15 as validation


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
                         intent_id, key, session_jti, content, *, kind, _checkpoint=lambda stage: None, mobile_authorization=None):
    """Exercise a single newly reserved intent; all repeats return inspection.

    Private fault checkpoint for the isolated LAB harness, not a production API.
    All failures after reservation leave PROCESSING or an already committed
    COMPLETED; a fresh read decides the verdict. Never delete an ambiguous PDF.
    """
    if type(kind) is not str or kind not in ledger.KINDS:
        raise HTTPException(422, "Document kind invalid")
    doc_type = models.DocumentType[ledger.ARCHIVE_TYPES[kind]]
    if not supported_platform():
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
                identity = ledger._authority(db, actor, workstation_id, patient_id, kind, mobile_authorization)
                import time
                binding = ledger._proof_binding(db, identity, proof_id, kind, version, int(time.time()), mobile=mobile_authorization is not None)
                if binding["document_sha256"] != sha256(content).hexdigest() or binding["document_size"] != len(content):
                    raise HTTPException(409, "PDF binding mismatch")
                _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root)
                result = ledger.reserve_document_intent(
                    db, actor, workstation_id, patient_id, kind, proof_id, version, intent_id, key, mobile_authorization=mobile_authorization)
                rid = result["receipt_id"]
                if result["created"]:
                    _checkpoint("reserved")
                    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
                    actor = db.get(models.User, actor_id, populate_existing=True)
                    identity = ledger._authority(db, actor, workstation_id, patient_id, kind, mobile_authorization)
                    binding = ledger._proof_binding(db, identity, proof_id, kind, version, int(time.time()), mobile=mobile_authorization is not None)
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
                    legacy = (root / "documents" / str(today.year) / f"{today.month:02d}" / filename
                              if kind != "libre" else None)
                    digest = sha256(content).hexdigest()
                    conflict = ArchiveService(db).check_conflicts(patient_id, digest, filename, doc_type)
                    if conflict["has_conflict"]:
                        raise ValueError(conflict["message"])
                    # This is a separate LAB writer; legacy routes are unchanged.
                    # Do not use path-based copy2 or overwrite existing destinations.
                    with ExitStack() as stack:
                        files = [stack.enter_context(PinnedPDF(root, p))
                                 for p in (expected, legacy) if p is not None]
                        _checkpoint("before_file_create")
                        for f in files:
                            f.create(content)
                        archive = models.DocumentArchive(
                            patient_id=patient_id, uploaded_by_id=actor_id,
                            document_type=doc_type, filename=filename, original_filename=filename,
                            document_group_id=str(uuid4()), version_number=1, is_latest_version=True,
                            file_hash=digest, file_size=len(content),
                            file_path="static/" + expected.relative_to(root).as_posix(),
                            title=filename, tags=[], is_accounted=False, is_collected=False,
                            payment_status=models.PaiementStatut.EN_ATTENTE,
                            status=models.DocumentStatus.ACTIF)
                        db.add(archive)
                        db.flush()
                        _checkpoint("file_written")
                        for f in files:
                            f.sync(len(content), digest)
                        _checkpoint("file_synced")
                        _require_current_d4(db, actor, patient_id, kind, proof_id, version, session_jti, content, root)
                        ledger.complete_with_existing_archive(db, actor, workstation_id,
                                                              patient_id, rid, archive.id, mobile_authorization=mobile_authorization, kind=kind)
                        _checkpoint("before_commit")
                        # Retain both descriptors, re-open and compare full path
                        # chains after the last checkpoint, immediately before SQL commit.
                        for f in files:
                            f.verify(len(content), digest)
                        db.commit()
                    _checkpoint("after_commit")
        finally:
            conn.rollback()
            conn.exec_driver_sql("PRAGMA synchronous=" + str(int(previous)))
            conn.commit()
    if mobile_authorization is not None:
        with database.SessionLocal() as db:
            actor = db.get(models.User, actor_id)
            identity = ledger._authority(db, actor, workstation_id, patient_id, kind, mobile_authorization)
            table = ledger._table(db, ledger.TABLE_NAME)
            row = db.execute(sa.select(table).where(table.c.id == rid,
                table.c.employer_id == identity[0], table.c.actor_id == identity[1],
                ledger._endpoint_clause(table, identity, True), table.c.patient_id == patient_id,
                table.c.document_kind == kind)).mappings().one()
            return {"receipt_id": rid, "outcome": "VERIFIED_COMPLETED_SNAPSHOT" if
                recovery._completed_bytes(db, row) is not None else "HOLD_MANUAL_REVIEW"}
    return recovery.inspect_receipt(actor_id, workstation_id, patient_id, rid)


def persist_lab_libre(actor_id, workstation_id, patient_id, proof_id, version,
                      intent_id, key, session_jti, content, *, _checkpoint=lambda stage: None):
    """Keep the previously qualified libre harness interface."""
    return persist_lab_document(actor_id, workstation_id, patient_id, proof_id, version,
                                intent_id, key, session_jti, content, kind="libre", _checkpoint=_checkpoint)
