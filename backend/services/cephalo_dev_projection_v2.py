"""Unmounted J4-C DEV reader. No clinical authority or standard API/PDF changes.

A trusted in-process synthetic fixture must provision the binding and receipt.
Neither an HTTP body, an arbitrary persisted JSON flag, nor a file path proves
that a study is synthetic or that a clinician approved it. This service is not
a clinical source attestation and must not be mounted by backend.main.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from backend.services.cephalo_candidate_provenance_v2 import (
    DEFAULT, ALTERNATE, VERSION, digest, project_lab,
)

CONTRACT = "DC_DEV_CEPHALO_CANDIDATE_PROJECTION_V2_1"
ENV = "lot07_dev_projection_rehearsal"


class DevProjectionBlocked(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise DevProjectionBlocked(reason)


@dataclass(frozen=True)
class SyntheticStudyBinding:
    tenant: int
    actor: int
    patient: int
    study: int
    case: str
    revision: int
    asset: int
    source_ref: str
    source_sha256: str
    graph_sha256: str
    width: int
    height: int
    method: str
    plane: str | None
    receipt_json: str


def _isolated_read_only(db):
    require(os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true"
            and os.environ.get("ENVIRONMENT") == ENV
            and os.environ.get("DC_LOT07_DEV_V2_ROOT"), "DEV_DISABLED")
    root = Path(os.environ["DC_LOT07_DEV_V2_ROOT"])
    require(root.is_absolute() and root.name.startswith("lot07-dev-v2-")
            and root.is_dir() and root.resolve() == root, "DEV_ROOT")
    if os.name != "nt":
        require(root.stat().st_mode & 0o077 == 0, "DEV_ROOT_PRIVATE")
    media = root / "media"
    require(media.is_dir() and media.resolve() == media, "DEV_MEDIA_ROOT")
    require(db.get_bind().dialect.name == "sqlite"
            and not (db.new or db.dirty or db.deleted), "DEV_DB")
    conn = db.connection()
    require(bool(conn.exec_driver_sql("PRAGMA cipher_version").scalar()), "SQLCIPHER_REQUIRED")
    require(conn.exec_driver_sql("PRAGMA query_only").scalar() == 1, "READ_ONLY_REQUIRED")
    entries = conn.exec_driver_sql("PRAGMA database_list").all()
    require(all(x[1] in ("main", "temp") for x in entries), "DB_ATTACHMENTS")
    main = [x[2] for x in entries if x[1] == "main"]
    target = root / "study.db"
    require(len(main) == 1 and bool(main[0]) and target.is_file()
            and target.resolve() == target
            and Path(main[0]).resolve() == target, "DEV_DB_SCOPE")
    return media


def _snapshot(db, binding, actor_id):
    # Only a trusted in-process caller can provision this dataclass. It is not
    # a request schema and its receipt is explicitly a synthetic fixture.
    media = _isolated_read_only(db)
    from PIL import Image
    from backend import models
    from backend.routers.auth import has_permission
    from backend.utils.access_control import assert_patient_access
    from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY
    from backend.services.cephalo_typed_read import deserialize_evidence_snapshot
    from backend.services.cephalo_runtime_chain import validate_active_runtime_chain
    from backend.services.cephalo_evidence_case_integrity import validate_case_evidence_graph
    from backend.services.clinical_asset_service import get_clinical_asset_for_patient
    from backend.services.clinical_asset_storage import read_clinical_asset_bytes
    from backend.services.clinical_asset_ingestion import validate_clinical_import_payload

    require(type(binding) is SyntheticStudyBinding
            and all(type(x) is int and x > 0 for x in (
                binding.tenant, binding.actor, binding.patient, binding.study,
                binding.revision, binding.asset, binding.width, binding.height))
            and type(actor_id) is int and actor_id == binding.actor, "BINDING_SCOPE")
    require((binding.method == "STEINER" and binding.plane is None)
            or (binding.method == "TWEED" and binding.plane in (DEFAULT, ALTERNATE)),
            "METHOD_PLANE")
    u = db.query(models.User).filter_by(id=actor_id).populate_existing().one_or_none()
    require(u is not None and u.role == models.UserRole.DENTISTE
            and u.is_active and not u.is_archived and not u.is_suspended
            and u.approval_status == models.ApprovalStatus.APPROVED.value
            and u.get_employer_id() == binding.tenant and has_permission(u, "cephalo"),
            "ACTOR_DENIED")
    p = db.query(models.Patient).filter_by(id=binding.patient,
            employer_id=binding.tenant).populate_existing().one_or_none()
    require(p is not None and p.deleted_at is None, "PATIENT_SCOPE")
    # Existing product access check; foreign scope was already rejected without
    # attempting an audit write against the read-only synthetic connection.
    assert_patient_access(p.id, u, db)
    a = db.query(models.CephaloAnalysis).filter_by(id=binding.study,
            patient_id=p.id).populate_existing().one_or_none()
    require(a is not None and isinstance(a.angles_data, dict), "STUDY_SCOPE")
    payload = a.angles_data.get(EVIDENCE_GRAPH_KEY)
    require(type(payload) is dict and payload.get("case_id") == binding.case
            and type(payload.get("revision")) is int and payload["revision"] == binding.revision
            and digest(payload) == binding.graph_sha256, "STALE_GRAPH")
    graph = deserialize_evidence_snapshot(payload)
    validate_case_evidence_graph(graph, patient_id=p.id, case_id=binding.case)
    chain = validate_active_runtime_chain(payload, graph)
    originals = [s for s in graph.sources if s.kind == "lateral_ceph"]
    require(len(originals) == 1, "SOURCE_COUNT")
    s = originals[0]
    require(s.evidence_id == binding.source_ref and s.source_record_id == a.image_original_path
            and s.availability_status.value == "AVAILABLE", "SOURCE_SCOPE")
    asset = get_clinical_asset_for_patient(db, employer_id=binding.tenant,
            patient_id=p.id, asset_id=binding.asset)
    require(asset is not None and asset.asset_type == "RADIOGRAPH"
            and asset.parent_asset_id is None and asset.source_kind in ("IMPORT", "UPLOAD")
            and asset.mime_type == "image/png" and asset.source_ref == s.evidence_id
            and asset.sha256 == binding.source_sha256, "ASSET_SCOPE")
    raw = read_clinical_asset_bytes(db, employer_id=binding.tenant, patient_id=p.id,
            asset_id=asset.id, media_root=media)
    require(len(raw) == asset.byte_size and sha256(raw).hexdigest() == binding.source_sha256,
            "SOURCE_BYTES")
    image_data = validate_clinical_import_payload(raw, claimed_mime_type="image/png")
    with Image.open(BytesIO(raw)) as image:
        require(image.format == "PNG" and getattr(image, "n_frames", 1) == 1
                and image.getexif().get(274, 1) == 1
                and image.size == (binding.width, binding.height)
                and image.size == (image_data.width, image_data.height), "SOURCE_FRAME")
        image.load()
    orientations = [o for o in graph.image_orientations
                    if o.source_image_ref == s.evidence_id and o.availability_status.value == "AVAILABLE"]
    require(len(orientations) == 1, "ORIENTATION_COUNT")
    o = orientations[0]
    require(o.origin.value == "MANUAL_VERIFIED" and o.is_mirrored is False
            and o.validated_by == str(actor_id) and o.validated_at is not None
            and (o.anterior_x, o.anterior_y, o.superior_x, o.superior_y) == (1, 0, 0, -1),
            "ORIENTATION_UNQUALIFIED")
    refs = payload.get("current_landmark_refs")
    require(type(refs) is list and bool(refs), "CURRENT_REFS")
    # Do not infer anatomical Po from the generic detector or derived alias.
    needed = ("S", "N", "A", "B") if binding.method == "STEINER" else (
        "Po_anatomic", "Or", "Me", "L1_apex", "L1_incisal",
        "TangentPosterior" if binding.plane == DEFAULT else "Go",
    )
    scope = dict(tenant=str(binding.tenant), patient=str(p.id), study=str(a.id),
                 case=binding.case, revision=binding.revision)
    rows = []
    for key in needed:
        lm = chain.landmarks.get(key)
        require(lm is not None and lm.evidence_id in refs
                and lm.source_image_ref == s.evidence_id
                and lm.origin.value in ("MANUAL", "MANUAL_CORRECTED")
                and lm.availability_status.value == "AVAILABLE", "LANDMARK_UNQUALIFIED")
        rows.append(dict(ref=lm.evidence_id, id="Po" if key == "Po_anatomic" else key,
                         source_ref=s.evidence_id, source_sha256=asset.sha256,
                         scope=scope.copy(), xy=[lm.x, lm.y], origin=lm.origin.value))
    # The graph digest separately binds every active and historical object,
    # including unused points. The synthetic receipt binds the chosen geometry.
    source = dict(asset_id=str(asset.id), source_ref=s.evidence_id, scope=scope.copy(),
                  sha256=asset.sha256, byte_size=len(raw), width=binding.width,
                  height=binding.height, frame="ORIGINAL_PIXELS", isotropy="VERIFIED_ISOTROPIC")
    orientation = dict(ref=o.evidence_id, source_ref=s.evidence_id,
                  source_sha256=asset.sha256, scope=scope.copy(),
                  axes="ANTERIOR_RIGHT_Y_DOWN", mirrored=False, origin="MANUAL_VERIFIED")
    receipt = json.loads(binding.receipt_json)
    snap = dict(scope=scope, source=source, orientation=orientation,
                landmarks=rows, current_refs=[x["ref"] for x in rows], receipt=receipt)
    req = dict(scope=scope, method=binding.method, plane=binding.plane, receipt_id=receipt["id"])
    principal = dict(tenant=str(binding.tenant), actor=str(actor_id), role="DENTISTE",
                     active=True, cephalo_allowed=True, patient_allowed=True)
    return req, snap, raw, principal


def project_dev_candidate(db, *, binding, actor_id, now=None):
    """Read only; no writes, clinical fields, norm selection, or public route."""
    try:
        _isolated_read_only(db)
    except (DevProjectionBlocked, ValueError, TypeError, KeyError, OSError) as exc:
        return dict(contract=CONTRACT, status="BLOCKED", clinical_authority=False,
                    clinical_release=False, classification_authority=False,
                    final_gate="OPEN", synthetic_fixture_only=True, reason="DEV_SCOPE_BLOCKED", rows=[])
    from backend.services.clinical_asset_storage import ClinicalAssetStorageError
    from backend.services.clinical_asset_ingestion import ClinicalAssetIngestionError
    from fastapi import HTTPException
    try:
        req, snap, raw, principal = _snapshot(db, binding, actor_id)
        result = project_lab(req, snap, raw, principal, now or datetime.now(timezone.utc))
        require(result["status"] == "LAB_ONLY" and result["clinical_authority"] is False,
                result.get("reason", "GEOMETRY_BLOCKED"))
        variant = ("STEINER_RAW" if binding.method == "STEINER" else
                   "TWEED_TANGENT_ME" if binding.plane == DEFAULT else "TWEED_GO_ME")
        rows = []
        for row in result["measurements"]:
            label = row["method_id"].split("_")[-2]
            rows.append(dict(**row, candidate_method_id="DC_DEV_" + variant + "_" + label + "_V2",
                             plane=binding.plane, classification_authority=False))
        return dict(contract=CONTRACT, status="LAB_ONLY", clinical_authority=False,
                    clinical_release=False, classification_authority=False,
                    final_gate="OPEN", synthetic_fixture_only=True, variant=variant,
                    scope=result["scope"], graph_sha256=binding.graph_sha256,
                    source_sha256=result["source_sha256"], binding_sha256=result["binding_sha256"],
                    receipt_id=result["receipt_id"], rows=rows)
    except (DevProjectionBlocked, ValueError, TypeError, KeyError, OSError,
            ClinicalAssetStorageError, ClinicalAssetIngestionError, HTTPException) as exc:
        reason = str(exc) if isinstance(exc, DevProjectionBlocked) else "SOURCE_OR_GRAPH_BLOCKED"
        return dict(contract=CONTRACT, status="BLOCKED", clinical_authority=False,
                    clinical_release=False, classification_authority=False,
                    final_gate="OPEN", synthetic_fixture_only=True, reason=reason, rows=[])
