"""Draft-only store candidate, no routes, no bootstrap, no emission or finance writes.

One private working draft per authenticated actor/patient/document kind.
No draft can grant approval or authorize issuance. Revision is a compare-and-swap.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException

from backend import models

KINDS = frozenset(("ordonnance", "certificat", "devis", "honoraires", "libre"))
MAX_PAYLOAD_BYTES = 65536
TABLE_NAME = "document_drafts_v15"


def _table(db):
    # The versioned migration must already have installed the schema.
    # No create_all, implicit migration, localStorage or unencrypted fallback.
    return sa.Table(TABLE_NAME, sa.MetaData(), autoload_with=db.connection())


def _scope(db, actor, patient_id, kind):
    from backend.routers.documents import require_document_permission

    if kind not in KINDS:
        raise HTTPException(422, "Type de brouillon invalide")
    if not actor.is_active:
        raise HTTPException(403, "Accès refusé")
    require_document_permission(kind, actor)
    employer_id = actor.get_employer_id()
    patient = db.query(models.Patient.id).filter(
        models.Patient.id == patient_id,
        models.Patient.employer_id == employer_id,
    ).first()
    if not patient:
        raise HTTPException(404, "Patient introuvable")
    return dict(employer_id=employer_id, actor_id=actor.id, patient_id=patient_id, kind=kind)


def _where(table, scope):
    return sa.and_(*(table.c[key] == value for key, value in scope.items()))


def _encode(payload):
    if type(payload) is not dict or set(payload) - {"data", "is_accounted", "payment_status"}:
        raise HTTPException(422, "Structure de brouillon invalide")
    if type(payload.get("data")) is not dict:
        raise HTTPException(422, "Données de brouillon invalides")
    # Do not persist archive replacement/issuance control flags.
    if any(str(k).startswith("_") for k in payload["data"]):
        raise HTTPException(422, "Champ de contrôle interdit")
    if "is_accounted" in payload and type(payload["is_accounted"]) is not bool:
        raise HTTPException(422, "Option comptable invalide")
    if "payment_status" in payload and payload["payment_status"] not in ("EN_ATTENTE", "PAYE", "PARTIEL"):
        raise HTTPException(422, "Statut invalide")
    try:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        raw = encoded.encode("utf-8")
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise HTTPException(422, "Données de brouillon invalides")
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise HTTPException(413, "Brouillon trop volumineux")
    return encoded, sha256(raw).hexdigest()


def _result(row):
    if row is None:
        return None
    raw = row["payload_json"]
    if sha256(raw.encode("utf-8")).hexdigest() != row["payload_sha256"]:
        raise HTTPException(409, "Intégrité du brouillon invalide")
    return {"id": row["id"], "revision": row["revision"], "payload": json.loads(raw),
            "payload_sha256": row["payload_sha256"]}


def read_draft(db, actor, patient_id, kind):
    scope = _scope(db, actor, patient_id, kind)
    table = _table(db)
    return _result(db.execute(sa.select(table).where(_where(table, scope))).mappings().one_or_none())


def save_draft(db, actor, patient_id, kind, expected_revision, payload):
    if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647:
        raise HTTPException(422, "Révision invalide")
    scope = _scope(db, actor, patient_id, kind)
    encoded, digest = _encode(payload)
    table = _table(db)
    values = dict(revision=expected_revision + 1, payload_json=encoded,
                  payload_sha256=digest, updated_at=datetime.now(timezone.utc).replace(tzinfo=None))
    try:
        if expected_revision == 0:
            db.execute(table.insert().values(id=str(uuid4()), **scope, **values))
        else:
            change = db.execute(table.update().where(
                _where(table, scope), table.c.revision == expected_revision
            ).values(**values))
            if change.rowcount != 1:
                raise HTTPException(409, "Révision de brouillon obsolète")
        row = db.execute(sa.select(table).where(_where(table, scope))).mappings().one()
        result = _result(row)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Conflit de brouillon")
    except Exception:
        db.rollback()
        raise
