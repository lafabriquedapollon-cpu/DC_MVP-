"""D4-A1 isolated Libre validation evidence only; no issuance consumer.

The server renders the saved editor version, never a caller's arbitrary PDF.
Proof remains bound to the exact PDF bytes, private draft and current actor.
No approval for clinical use, financial mutation or legacy route authorization.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
import json
import os
import stat
from pathlib import Path
import time
from uuid import uuid4
import re

import sqlalchemy as sa
from fastapi import HTTPException

from backend import models, schemas
from backend.services.document_draft_store_v15 import read_draft, TABLE_NAME as DRAFT_TABLE
from backend.services.practitioner_policy import is_assignable_practitioner
from backend.services.document_preview_token import PREVIEW_TOKEN_TTL_SECONDS, verify_document_preview_token

TABLE_NAME = "document_validation_v15"
FIELDS = {"editor_schema","title","content","custom_patient","custom_date","doc_date","hide_patient_header","page_size","alignment"}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",",":"), ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")).hexdigest()


def libre_request(patient_id, payload):
    if type(payload) is not dict or set(payload) != {"data"}:
        raise HTTPException(422, "Brouillon Libre incompatible")
    d = payload["data"]
    if type(d) is not dict or set(d) != FIELDS or d["editor_schema"] != "libre-v1":
        raise HTTPException(422, "Brouillon Libre incompatible")
    if any(type(d[k]) is not str for k in FIELDS - {"hide_patient_header"}) or type(d["hide_patient_header"]) is not bool:
        raise HTTPException(422, "Champs Libre invalides")
    if (not d["title"].strip() or len(d["title"]) > 200 or not d["content"].strip()
            or len(d["custom_patient"]) > 500 or len(d["custom_date"]) > 120
            or d["page_size"] not in {"A4","A5"} or d["alignment"] not in {"left","center","right","justify"}):
        raise HTTPException(422, "Champs Libre invalides")
    try:
        if date.fromisoformat(d["doc_date"]).isoformat() != d["doc_date"]:
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "Date Libre invalide")
    return schemas.DocumentRequest(type="libre", patient_id=patient_id,
        data={k:v for k,v in d.items() if k != "editor_schema"},
        is_accounted=False, payment_status="EN_ATTENTE")



def certificate_request(patient_id, payload):
    from backend.services.certificate_payload_policy import (
        CERTIFICATE_TYPE_WORK_STOP, CERTIFICATE_TYPE_PRESENCE,
        CERTIFICATE_TYPE_FREE, normalize_and_validate_certificate_data,
    )
    if type(payload) is not dict or set(payload) != {"data"}:
        raise HTTPException(422, "Brouillon certificat incompatible")
    d = payload["data"]
    fields = {"editor_schema","certif_type","days","start_date","custom_content","doc_date"}
    if (type(d) is not dict or set(d) != fields or d["editor_schema"] != "certificat-v1"
            or any(type(d[k]) is not str for k in fields-{"days"})
            or type(d["days"]) is not int or not 0 <= d["days"] <= 365
            or len(d["custom_content"]) > 20000):
        raise HTTPException(422, "Champs certificat invalides")
    def explicit_date(value):
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError()
            return value
        except ValueError:
            raise HTTPException(422, "Date certificat invalide")
    issue = explicit_date(d["doc_date"])
    start = explicit_date(d["start_date"]) if d["start_date"] else None
    reason = d["certif_type"]
    if reason not in {CERTIFICATE_TYPE_WORK_STOP,CERTIFICATE_TYPE_PRESENCE,CERTIFICATE_TYPE_FREE}:
        raise HTTPException(422, "Nature certificat explicite requise")
    data = {"reason":reason, "days":0, "doc_date":issue}
    if reason == CERTIFICATE_TYPE_WORK_STOP:
        # The native editor uses its explicit issue date if start_date is empty.
        data.update(days=d["days"], start_date=start or issue)
    elif reason == CERTIFICATE_TYPE_FREE:
        data["content"] = d["custom_content"].strip()
    try:
        normalize_and_validate_certificate_data(schemas.CertificatData(**data))
        return schemas.DocumentRequest(type="certificat", patient_id=patient_id,
            data=data, is_accounted=False, payment_status="EN_ATTENTE")
    except ValueError:
        raise HTTPException(422, "Certificat incomplet ou invalide")



EPOCH_TABLE = "document_validation_context_epochs_v15"


def context_epochs(db, patient_id, employer_id, actor_id):
    required = {f"dv15_epoch_{scope}_{event}" for scope in ("patient", "cabinet", "actor")
                for event in ("insert", "update", "delete")}
    if not sa.inspect(db.connection()).has_table(EPOCH_TABLE):
        raise HTTPException(503, "Versions de contexte indisponibles")
    actual = set(db.execute(sa.text("SELECT name FROM sqlite_master WHERE type='trigger'")).scalars())
    if not required <= actual:
        raise HTTPException(503, "Protection de contexte indisponible")
    keys = (("patient", patient_id), ("cabinet", employer_id),
            ("actor", actor_id), ("actor", employer_id))
    return [db.execute(sa.text(f"SELECT generation FROM {EPOCH_TABLE} WHERE scope=:scope AND subject_id=:id"),
                       {"scope": scope, "id": subject_id}).scalar_one_or_none() or 0
            for scope, subject_id in keys]


def _asset_state(root, relative):
    # Cover both renderer candidate roots without reading outside them.
    root = Path(root).resolve()
    path = (root / relative).resolve(strict=False)
    if not path.is_relative_to(root):
        raise HTTPException(409, "Ressource de rendu hors périmètre")
    try:
        initial = path.stat()
    except FileNotFoundError:
        return ["missing", str(path.relative_to(root))]
    except OSError:
        raise HTTPException(409, "Ressource de rendu indisponible")
    def identity(info):
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    try:
        if not stat.S_ISREG(initial.st_mode) or initial.st_size > 20*1024*1024:
            raise ValueError()
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if identity(opened) != identity(initial):
                raise ValueError()
            data = stream.read(20*1024*1024+1)
            if len(data) != initial.st_size or identity(os.fstat(stream.fileno())) != identity(initial):
                raise ValueError()
        if identity(path.stat()) != identity(initial):
            raise ValueError()
    except (OSError, ValueError):
        raise HTTPException(409, "Ressource de rendu modifiée ou invalide")
    return ["present", str(path.relative_to(root)), identity(initial), sha256(data).hexdigest()]


def branding_assets(config):
    from backend.core.media_paths import get_media_root
    base = Path(__file__).resolve().parents[1]
    roots = (get_media_root(), base / "static" / "uploads")
    state = {"default_logo": _asset_state(base / "static" / "assets", Path("logo.png"))}
    for name in ("logo_path", "letterhead_path"):
        raw = str(getattr(config, name, None) or "").strip()
        if not raw or raw in {"null", "None"}:
            state[name] = None
            continue
        relative = Path(raw)
        if relative.is_absolute() or ".." in relative.parts or ":" in raw or chr(92) in raw:
            raise HTTPException(409, "Chemin de ressource de rendu invalide")
        state[name] = [_asset_state(root, relative) for root in roots]
    return state



def render_font_state():
    """Bind the exact bytes registered by ReportLab, not only the font name.

    The legacy renderer caches global aliases. Do not mutate its cache from
    validation or silently bless changed files; require a coherent cache first.
    Candidate discovery is shared with the actual renderer. The environment
    override is a local runtime setting, not a request or cabinet-provided path.
    """
    from reportlab.pdfbase import pdfmetrics
    from backend.services.premium_document_headers import _arabic_font_candidates

    font_dir = Path(__file__).resolve().parents[1] / "static" / "assets" / "fonts"
    choices = {
        "Outfit": (font_dir / "Outfit-Regular.ttf",),
        "Outfit-Bold": (font_dir / "Outfit-Bold.ttf",),
        "ArabicFont": tuple(_arabic_font_candidates(font_dir)),
    }
    registered = set(pdfmetrics.getRegisteredFontNames())
    state = {}
    for alias, candidates in choices.items():
        checked = []
        selected = None
        for candidate in candidates:
            path = candidate.absolute()
            file_state = _asset_state(path.parent, Path(path.name))
            checked.append([str(path), file_state])
            if file_state[0] == "present":
                selected = file_state[-1]
                break
        if selected is None:
            if alias in registered:
                raise HTTPException(409, "Police de rendu en cache sans source")
            state[alias] = [checked, None]
            continue
        if alias not in registered:
            # Includes newly added files or failed registration. Never invent
            # a fingerprint for a font not actually loaded by the renderer.
            raise HTTPException(409, "Police de rendu non qualifiée en mémoire")
        cached = getattr(getattr(pdfmetrics.getFont(alias), "face", None), "_ttf_data", None)
        if not isinstance(cached, bytes) or not cached or len(cached) > 20*1024*1024:
            raise HTTPException(409, "Octets de police en cache non vérifiables")
        cached_hash = sha256(cached).hexdigest()
        if cached_hash != selected:
            raise HTTPException(409, "Police modifiée : cache de rendu obsolète")
        state[alias] = [checked, cached_hash]
    return state


def schema_generation(db):
    # SQLite advances this cookie for committed schema changes, including
    # DROP/CREATE repair restoring identical trigger definitions. It is not a
    # backup anti-rollback counter; full DB restoration is a separate gate.
    value = db.connection().exec_driver_sql("PRAGMA schema_version").scalar_one()
    if type(value) is not int or value < 0:
        raise HTTPException(503, "Génération de schéma non qualifiée")
    return value


def current(db, actor, patient_id, kind, author_id):
    codecs = {"libre": libre_request, "certificat": certificate_request}
    if kind not in codecs:
        raise HTTPException(503, "Validation de ce type non qualifiée")
    db.expire_all()
    row = read_draft(db, actor, patient_id, kind)
    if actor.id != author_id or not is_assignable_practitioner(actor, actor.get_employer_id()):
        raise HTTPException(403, "Validation réservée au praticien auteur actif")
    if not row:
        raise HTTPException(404, "Brouillon introuvable")
    patient = db.get(models.Patient, patient_id)
    # Bind database epochs, schema generation and actual render assets/cache.
    # Full restore and filesystem concurrency remain separate issuance gates.
    config = db.query(models.CabinetConfig).filter_by(owner_id=actor.get_employer_id()).one_or_none()
    fields = ("nom_cabinet","nom_praticien","nom_praticien_ar","logo_path","letterhead_path",
        "use_letterhead","header_lines_fr","header_lines_ar","specialty_ids","custom_specialty_fr",
        "custom_specialty_ar","header_customized","footer_address","footer_phones","ice","if_","inpe",
        "primary_color","secondary_color","accent_color","font_fr","font_ar","watermark_enabled",
        "watermark_opacity","margin_top","margin_bottom","selected_template","header_scale",
        "header_font_scale","header_logo_scale","header_line_height","footer_font_scale","footer_qr_scale",
        "footer_line_height","header_logo_offset_x","header_logo_offset_y","contacts_json",
        "qr_code_enabled","qr_code_type","qr_code_value","qr_code_color","qr_code_label","qr_code_style",
        "qr_code_offset_x","qr_code_offset_y","hide_header","hide_footer")
    branding = {k:getattr(config,k) for k in fields} if config is not None else None
    context = digest([patient.id, patient.nom, patient.prenom, patient.date_naissance,
                      actor.id, actor.nom_complet, actor.get_employer_id(),
                      getattr(actor,"telephone_mobile",None),getattr(actor,"adresse_complete",None),
                      branding, context_epochs(db, patient_id, actor.get_employer_id(), actor.id),
                      branding_assets(config), render_font_state(), schema_generation(db)])
    return row, codecs[kind](patient_id,row["payload"]), context


def lock_draft(db, row):
    t = sa.Table(DRAFT_TABLE,sa.MetaData(),autoload_with=db.connection())
    n = db.execute(t.update().where(t.c.id==row["id"], t.c.revision==row["revision"],
        t.c.payload_sha256==row["payload_sha256"]).values(revision=t.c.revision)).rowcount
    if n != 1:
        raise HTTPException(409,"Brouillon modifié")


def table(db):
    return sa.Table(TABLE_NAME,sa.MetaData(),autoload_with=db.connection())


def pdf_bytes(documents_dir, relative):
    if not isinstance(relative,str) or not re.fullmatch(r"cycle-previews-v1/preview-[a-z0-9_]+/[0-9]{4}/(?:0[1-9]|1[0-2])/[^/\\\\:]+[.]pdf",relative):
        raise HTTPException(409,"Aperçu invalide")
    root = Path(documents_dir).absolute()
    path = root / relative
    try:
        if path.resolve() != path or any(p.is_symlink() for p in [root,*path.parents,path]):
            raise ValueError()
        if not path.is_file() or path.stat().st_size > 20*1024*1024:
            raise ValueError()
        content = path.read_bytes()
        if not content.startswith(b"%PDF-") or len(content)>20*1024*1024:
            raise ValueError()
    except (OSError,ValueError):
        raise HTTPException(409,"Aperçu indisponible ou invalide")
    return sha256(content).hexdigest(), len(content)


def register_preview(db, actor, patient_id, kind, author_id, before, pdf_url, documents_dir):
    row, req, context = current(db,actor,patient_id,kind,author_id)
    lock_draft(db,row)
    row, req, context = current(db,actor,patient_id,kind,author_id)
    if (row["id"],row["revision"],row["payload_sha256"],context) != before:
        raise HTTPException(409,"Brouillon ou contexte modifié pendant le rendu")
    prefix = "static/documents/"
    if not pdf_url.startswith(prefix) or "?preview_token=" not in pdf_url:
        raise HTTPException(409,"Aperçu non confirmé")
    relative, token = pdf_url[len(prefix):].split("?preview_token=",1)
    if not verify_document_preview_token(token,actor.get_employer_id(),relative):
        raise HTTPException(409,"Aperçu expiré")
    pdf_hash,size = pdf_bytes(documents_dir,relative)
    proof_id = str(uuid4())
    expiry = min(int(token.split(".",1)[0]),int(time.time())+PREVIEW_TOKEN_TTL_SECONDS)
    db.execute(table(db).insert().values(id=proof_id,draft_id=row["id"],employer_id=actor.get_employer_id(),
        actor_id=actor.id,author_id=author_id,patient_id=patient_id,kind=kind,revision=row["revision"],
        draft_sha256=row["payload_sha256"],request_sha256=digest(req.model_dump(mode="json")),
        context_sha256=context,preview_path=relative,preview_sha256=pdf_hash,preview_size=size,expires_at=expiry))
    db.commit()
    return {"proof_id":proof_id,"revision":row["revision"],"draft_sha256":row["payload_sha256"],
            "preview_sha256":pdf_hash,"preview_size":size,"pdf_url":pdf_url,"expires_at":expiry,
            "issuance_authorized":False}


def confirm(db, actor, patient_id, kind, proof_id, revision, pdf_hash, documents_dir):
    t = table(db)
    row, req, context = current(db,actor,patient_id,kind,actor.id)
    lock_draft(db,row)
    row, req, context = current(db,actor,patient_id,kind,actor.id)
    scope = sa.and_(t.c.id==proof_id,t.c.employer_id==actor.get_employer_id(),t.c.actor_id==actor.id,
                   t.c.author_id==actor.id,t.c.patient_id==patient_id,t.c.kind==kind)
    proof = db.execute(sa.select(t).where(scope)).mappings().one_or_none()
    if proof is None:
        raise HTTPException(404,"Preuve introuvable")
    now = int(time.time())
    if (proof["confirmed_at"] is not None or now >= proof["expires_at"]
            or revision != row["revision"] or proof["revision"] != revision or proof["draft_id"] != row["id"]
            or proof["draft_sha256"] != row["payload_sha256"] or proof["context_sha256"] != context
            or proof["request_sha256"] != digest(req.model_dump(mode="json"))
            or proof["preview_sha256"] != pdf_hash):
        raise HTTPException(409,"Preuve obsolète ou incompatible")
    if pdf_bytes(documents_dir,proof["preview_path"]) != (proof["preview_sha256"],proof["preview_size"]):
        raise HTTPException(409,"Octets de l’aperçu modifiés")
    if db.execute(t.update().where(scope,t.c.confirmed_at.is_(None),t.c.expires_at>now).values(confirmed_at=now)).rowcount!=1:
        raise HTTPException(409,"Confirmation concurrente ou expirée")
    db.commit()
    return {"proof_id":proof_id,"revision":revision,"preview_sha256":pdf_hash,"confirmed_at":now,
            "issuance_authorized":False}
