"""D5 durable document-intent receipts, LAB only; no issuance or archive creation.

Reserve one immutable D4-confirmed version before a future effect. A duplicate
never requests execution. Ambiguous outcomes remain PROCESSING until an operator
explicitly moves them to review. COMPLETED links only an archive created by the
existing archive path in the caller transaction. This module never creates or
mutates archives or files.
"""
from __future__ import annotations

from hashlib import sha256
import os
import re
import time
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError, OperationalError

from backend import models
from backend.config import settings
from backend.core.runtime_safety import is_explicitly_isolated
from backend.services.document_draft_store_v15 import TABLE_NAME as DRAFT_TABLE
from backend.services.practitioner_policy import is_assignable_practitioner


TABLE_NAME = "document_issue_receipts_v15"
KEY_TABLE_NAME = "document_issue_receipt_keys_v15"
KINDS = frozenset(("libre", "certificat", "ordonnance", "devis", "honoraires"))
ARCHIVE_TYPES = {
    "libre": "DOCUMENT_LIBRE",
    "certificat": "CERTIFICAT",
    "ordonnance": "ORDONNANCE",
    "devis": "DEVIS",
    "honoraires": "NOTE_HONORAIRES",
}
REVIEW_CODES = frozenset(("UNKNOWN_OUTCOME", "ARCHIVE_MISMATCH", "OPERATOR_HOLD"))
_MAX_LOCK_RETRIES = 10


def _reject(status: int, detail: str):
    raise HTTPException(status_code=status, detail=detail)


def _uuid(value) -> bool:
    try:
        return type(value) is str and str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _hex_digest(value) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _key_digest(value: str) -> str:
    if type(value) is not str or re.fullmatch(r"[!-~]{8,128}", value) is None:
        _reject(422, "Cle d'idempotence invalide")
    return sha256(value.encode("ascii")).hexdigest()


def _require_lab(db) -> None:
    if (settings.ENVIRONMENT != "e2e_install_rehearsal"
            or os.environ.get("GITHUB_ACTIONS") != "true"
            or db.get_bind().dialect.driver != "pysqlcipher"
            or not is_explicitly_isolated(str(settings.DATABASE_URL))):
        _reject(503, "Registre documentaire indisponible hors LAB SQLCipher isole")
    inspector = sa.inspect(db.connection())
    if not inspector.has_table(TABLE_NAME) or not inspector.has_table(KEY_TABLE_NAME):
        _reject(503, "Schema du registre documentaire non qualifie")


def _table(db, name):
    return sa.Table(name, sa.MetaData(), autoload_with=db.connection())


def _identity(db, actor, workstation_id: str, patient_id: int):
    if type(patient_id) is not int or patient_id <= 0:
        _reject(404, "Patient introuvable")
    if (actor is None or type(getattr(actor, "id", None)) is not int
            or not getattr(actor, "is_active", False)):
        _reject(403, "Acteur non autorise")
    employer_id = actor.get_employer_id()
    if type(employer_id) is not int or employer_id <= 0:
        _reject(403, "Cabinet non autorise")
    if not is_assignable_practitioner(actor, employer_id):
        _reject(403, "Acteur non autorise pour une emission documentaire")
    if not _uuid(workstation_id):
        _reject(403, "Poste non autorise ou revoque")
    station = db.query(models.WorkstationMode).filter(
        models.WorkstationMode.id == workstation_id,
        models.WorkstationMode.employer_id == employer_id,
        models.WorkstationMode.revoked_at.is_(None),
    ).one_or_none()
    if station is None:
        _reject(403, "Poste non autorise ou revoque")
    patient = db.query(models.Patient.id).filter(
        models.Patient.id == patient_id,
        models.Patient.employer_id == employer_id,
    ).first()
    if patient is None:
        _reject(404, "Patient introuvable")
    return employer_id, actor.id, station.id, patient_id


def _mobile_identity(db, actor, device_id, patient_id, authorization, kind):
    from backend.routers.mobile_legacy import _decode_mobile_identity
    from backend.routers.auth import has_permission
    from backend.routers.documents import require_document_permission
    current, tenant, claims = _decode_mobile_identity(authorization, db)
    if (current.id != actor.id or claims.get("device_id") != device_id or not _uuid(device_id)
            or not has_permission(current, "patients") or not is_assignable_practitioner(current, tenant)):
        _reject(403, "Mobile authority rejected")
    require_document_permission(kind, current)
    if db.query(models.Patient.id).filter(models.Patient.id == patient_id,
            models.Patient.employer_id == tenant, models.Patient.deleted_at.is_(None)).first() is None:
        _reject(404, "Patient not found")
    return tenant, current.id, device_id, patient_id

def _authority(db, actor, endpoint_id, patient_id, kind, authorization):
    if authorization is None:
        return _identity(db, actor, endpoint_id, patient_id)
    return _mobile_identity(db, actor, endpoint_id, patient_id, authorization, kind)

def _endpoint_values(identity, mobile):
    return ({"workstation_id": None, "mobile_device_id": identity[2]} if mobile
            else {"workstation_id": identity[2]})

def _endpoint_clause(table, identity, mobile):
    return sa.and_(*(table.c[k] == v for k,v in _endpoint_values(identity, mobile).items()))

def _proof_binding(db, identity, proof_id: str, kind: str, document_version: int, now: int, *, mobile=False):
    if type(kind) is not str or kind not in KINDS:
        _reject(422, "Type documentaire invalide")
    if type(document_version) is not int or document_version < 1:
        _reject(422, "Version documentaire invalide")
    if not _uuid(proof_id):
        _reject(422, "Preuve D4 invalide")
    t = _table(db, "document_validation_v15")
    proof = db.execute(sa.select(t).where(t.c.id == proof_id)).mappings().one_or_none()
    if proof is None:
        _reject(404, "Preuve D4 introuvable")
    employer_id, actor_id, _station_id, patient_id = identity
    if (proof["employer_id"] != employer_id or proof["actor_id"] != actor_id
            or proof["author_id"] != actor_id or proof["patient_id"] != patient_id
            or proof["kind"] != kind):
        _reject(409, "Preuve D4 incompatible avec le perimetre documentaire")
    if (proof["confirmed_at"] is None or proof["expires_at"] <= now
            or proof["revision"] != document_version or proof["revision"] < 1
            or not _hex_digest(proof["preview_sha256"]) or type(proof["preview_size"]) is not int
            or proof["preview_size"] <= 0):
        _reject(409, "Preuve D4 non confirmee, expiree ou incompatible")
    draft_table = _table(db, DRAFT_TABLE)
    draft = db.execute(sa.select(draft_table).where(
        draft_table.c.id == proof["draft_id"],
        draft_table.c.employer_id == employer_id,
        draft_table.c.actor_id == actor_id,
        draft_table.c.patient_id == patient_id,
        draft_table.c.kind == kind,
    )).mappings().one_or_none()
    if (draft is None or draft["revision"] != document_version
            or draft["payload_sha256"] != proof["draft_sha256"]):
        _reject(409, "Version du brouillon incompatible avec la preuve D4")
    return dict(
        employer_id=employer_id, actor_id=actor_id, author_id=proof["author_id"],
        **_endpoint_values(identity, mobile), patient_id=patient_id, proof_id=proof_id,
        document_kind=kind, document_revision=proof["revision"],
        document_version=document_version, document_sha256=proof["preview_sha256"],
        document_size=proof["preview_size"],
    )


def _row_result(row, created: bool):
    return {
        "receipt_id": row["id"], "intent_id": row["intent_id"], "status": row["status"],
        "document_revision": row["document_revision"], "document_sha256": row["document_sha256"],
        "created": created, "replay": not created,
    }


def _identity_matches(row, binding) -> bool:
    return all(row[name] == value for name, value in binding.items())


def _key_row(db, key_table, identity, key_hash, mobile=False):
    return db.execute(sa.select(key_table).where(
        key_table.c.employer_id == identity[0], key_table.c.actor_id == identity[1],
        _endpoint_clause(key_table, identity, mobile),
        key_table.c.idempotency_key_sha256 == key_hash,
    )).mappings().one_or_none()


def _intent_result(db, receipt, key_table, identity, binding, intent_id, key_hash, now, mobile=False):
    if receipt["intent_id"] != intent_id or not _identity_matches(receipt, binding):
        _reject(409, "Conflit d'intention documentaire")
    key_row = _key_row(db, key_table, identity, key_hash, mobile)
    if key_row is not None and key_row["receipt_id"] != receipt["id"]:
        _reject(409, "Cle d'idempotence deja liee a une autre intention")
    if key_row is None:
        db.execute(key_table.insert().values(
            id=str(uuid4()), receipt_id=receipt["id"], employer_id=identity[0],
            actor_id=identity[1], **_endpoint_values(identity, mobile),
            idempotency_key_sha256=key_hash, created_at=now,
        ))
        db.commit()
    else:
        db.rollback()
    return _row_result(receipt, created=False)


def reserve_document_intent(
    db, actor, workstation_id: str, patient_id: int, kind: str,
    proof_id: str, document_version: int, intent_id: str, idempotency_key: str,
    *, now: int | None = None, mobile_authorization=None,
):
    """Persist PROCESSING once; all duplicates return without authorizing an effect.

    Intent IDs are globally unique. A second key aliases the same receipt only
    for an identical cabinet/actor/station/patient/type/version/proof binding.
    One receipt per actor/patient/type/version prevents a new device or key from
    reissuing an already reserved version.
    """
    _require_lab(db)
    if not _uuid(intent_id):
        _reject(422, "Intention documentaire invalide")
    key_hash = _key_digest(idempotency_key)
    now = int(time.time()) if now is None else now
    if type(now) is not int or now <= 0:
        _reject(422, "Horodatage invalide")
    mobile = mobile_authorization is not None
    identity = _authority(db, actor, workstation_id, patient_id, kind, mobile_authorization)
    binding = _proof_binding(db, identity, proof_id, kind, document_version, now, mobile=mobile)
    receipts = _table(db, TABLE_NAME)
    keys = _table(db, KEY_TABLE_NAME)

    for attempt in range(_MAX_LOCK_RETRIES):
        try:
            existing = db.execute(sa.select(receipts).where(
                receipts.c.intent_id == intent_id
            )).mappings().one_or_none()
            if existing is not None:
                return _intent_result(db, existing, keys, identity, binding, intent_id, key_hash, now, mobile)
            if _key_row(db, keys, identity, key_hash, mobile) is not None:
                _reject(409, "Cle d'idempotence deja liee a une autre intention")
            same_version = db.execute(sa.select(receipts).where(
                receipts.c.employer_id == identity[0], receipts.c.actor_id == identity[1],
                receipts.c.patient_id == identity[3], receipts.c.document_kind == kind,
                receipts.c.document_version == document_version,
            )).mappings().one_or_none()
            if same_version is not None:
                # Another process may commit the same intent between the two reads.
                # Alias only after the existing full binding and key checks.
                if same_version["intent_id"] == intent_id:
                    return _intent_result(db, same_version, keys, identity, binding, intent_id, key_hash, now, mobile)
                _reject(409, "Version documentaire deja reservee")
            receipt_id = str(uuid4())
            db.execute(receipts.insert().values(
                id=receipt_id, intent_id=intent_id, **binding,
                status="PROCESSING", archive_id=None, archive_group_id=None,
                archive_version=None, review_code=None, created_at=now,
                updated_at=now, completed_at=None,
            ))
            db.execute(keys.insert().values(
                id=str(uuid4()), receipt_id=receipt_id, employer_id=identity[0],
                actor_id=identity[1], **_endpoint_values(identity, mobile),
                idempotency_key_sha256=key_hash, created_at=now,
            ))
            db.commit()
            row = db.execute(sa.select(receipts).where(receipts.c.id == receipt_id)).mappings().one()
            db.rollback()
            return _row_result(row, created=True)
        except IntegrityError:
            db.rollback()
            if attempt + 1 == _MAX_LOCK_RETRIES:
                _reject(409, "Conflit de reservation documentaire")
        except OperationalError as exc:
            db.rollback()
            message = str(getattr(exc, "orig", exc)).lower()
            if not any(token in message for token in ("locked", "busy")):
                raise
            if attempt + 1 == _MAX_LOCK_RETRIES:
                _reject(503, "Registre documentaire temporairement occupe")
            time.sleep(0.02 * (attempt + 1))
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise
    _reject(409, "Conflit de reservation documentaire")


def read_receipt(db, actor, workstation_id: str, patient_id: int, receipt_id: str):
    """Read-only lookup in the full current identity scope."""
    _require_lab(db)
    identity = _identity(db, actor, workstation_id, patient_id)
    if not _uuid(receipt_id):
        _reject(404, "Recu introuvable")
    t = _table(db, TABLE_NAME)
    row = db.execute(sa.select(t).where(
        t.c.id == receipt_id, t.c.employer_id == identity[0],
        t.c.actor_id == identity[1], t.c.workstation_id == identity[2],
        t.c.patient_id == identity[3],
    )).mappings().one_or_none()
    db.rollback()
    if row is None:
        _reject(404, "Recu introuvable")
    return _row_result(row, created=False)


def mark_review_required(db, actor, receipt_id: str, review_code: str):
    """Explicitly hold an uncertain PROCESSING record; never retries the effect."""
    _require_lab(db)
    if (not _uuid(receipt_id) or type(review_code) is not str
            or review_code not in REVIEW_CODES):
        _reject(422, "Mise en revue invalide")
    if actor is None or not getattr(actor, "is_active", False):
        _reject(403, "Acteur non autorise")
    employer_id = actor.get_employer_id()
    if not is_assignable_practitioner(actor, employer_id):
        _reject(403, "Acteur non autorise")
    t = _table(db, TABLE_NAME)
    row = db.execute(sa.select(t).where(
        t.c.id == receipt_id, t.c.employer_id == employer_id, t.c.actor_id == actor.id,
    )).mappings().one_or_none()
    if row is None:
        db.rollback()
        _reject(404, "Recu introuvable")
    if row["status"] == "REVIEW_REQUIRED":
        if row["review_code"] != review_code:
            db.rollback()
            _reject(409, "Recu deja place en revue")
        db.rollback()
        return _row_result(row, created=False)
    if row["status"] != "PROCESSING":
        db.rollback()
        _reject(409, "Transition de recu interdite")
    db.execute(t.update().where(
        t.c.id == receipt_id, t.c.status == "PROCESSING"
    ).values(status="REVIEW_REQUIRED", review_code=review_code, updated_at=int(time.time())))
    db.commit()
    row = db.execute(sa.select(t).where(t.c.id == receipt_id)).mappings().one()
    db.rollback()
    return _row_result(row, created=False)


def complete_with_existing_archive(
    db, actor, workstation_id: str, patient_id: int, receipt_id: str, archive_id: int,
    *, now: int | None = None, mobile_authorization=None, kind=None,
):
    """Link an existing archive in the caller transaction; this never creates one.

    The caller must commit this registry update atomically with the existing
    archive path. No route or standalone commit is provided here.
    """
    _require_lab(db)
    mobile = mobile_authorization is not None
    identity = _authority(db, actor, workstation_id, patient_id, kind, mobile_authorization)
    if not _uuid(receipt_id) or type(archive_id) is not int or archive_id <= 0:
        _reject(422, "Reference d'archive invalide")
    now = int(time.time()) if now is None else now
    if type(now) is not int or now <= 0:
        _reject(422, "Horodatage invalide")
    receipts = _table(db, TABLE_NAME)
    row = db.execute(sa.select(receipts).where(
        receipts.c.id == receipt_id, receipts.c.employer_id == identity[0],
        receipts.c.actor_id == identity[1], _endpoint_clause(receipts, identity, mobile),
        receipts.c.patient_id == identity[3],
    )).mappings().one_or_none()
    if row is None:
        _reject(404, "Recu introuvable")
    if mobile and row["document_kind"] != kind:
        _reject(404, "Receipt not found")
    if row["status"] == "COMPLETED":
        if row["archive_id"] == archive_id:
            return _row_result(row, created=False)
        _reject(409, "Recu deja lie a une autre archive")
    if row["status"] != "PROCESSING":
        _reject(409, "Recu en revue: aucune completion automatique")
    proof_table = _table(db, "document_validation_v15")
    proof = db.execute(sa.select(proof_table).where(
        proof_table.c.id == row["proof_id"], proof_table.c.confirmed_at.is_not(None),
        proof_table.c.expires_at > now,
    )).mappings().one_or_none()
    if (proof is None or proof["employer_id"] != row["employer_id"]
            or proof["actor_id"] != row["actor_id"] or proof["author_id"] != row["author_id"]
            or proof["patient_id"] != patient_id or proof["kind"] != row["document_kind"]
            or proof["revision"] != row["document_revision"]
            or proof["preview_sha256"] != row["document_sha256"]
            or proof["preview_size"] != row["document_size"]):
        _reject(409, "Preuve D4 non disponible ou modifiee")
    patient_table = _table(db, "patients")
    archive_table = _table(db, "document_archives")
    archive = db.execute(sa.select(
        archive_table, patient_table.c.employer_id.label("archive_employer_id")
    ).join(patient_table, patient_table.c.id == archive_table.c.patient_id)
      .where(archive_table.c.id == archive_id)).mappings().one_or_none()
    if (archive is None or archive["archive_employer_id"] != identity[0]
            or archive["patient_id"] != patient_id or archive["uploaded_by_id"] != actor.id
            or archive["document_type"] != ARCHIVE_TYPES[row["document_kind"]]
            or archive["status"] != "ACTIF"
            or archive["file_hash"] != row["document_sha256"]
            or archive["file_size"] != row["document_size"]
            or type(archive["version_number"]) is not int or archive["version_number"] < 1
            or not archive["document_group_id"]):
        _reject(409, "Archive existante incompatible avec le recu")
    changed = db.execute(receipts.update().where(
        receipts.c.id == receipt_id, receipts.c.status == "PROCESSING",
        receipts.c.proof_id == row["proof_id"],
    ).values(status="COMPLETED", archive_id=archive_id,
             archive_group_id=archive["document_group_id"],
             archive_version=archive["version_number"],
             completed_at=now, updated_at=now, review_code=None)).rowcount
    if changed != 1:
        _reject(409, "Transition concurrente du recu")
    return _row_result(dict(row, status="COMPLETED"), created=False)
