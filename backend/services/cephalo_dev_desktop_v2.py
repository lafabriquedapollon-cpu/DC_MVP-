"""J4-D Desktop DEV-only transport; never imported or mounted by backend.main.

Only the explicit hosted, isolated, synthetic rehearsal launcher can mount it.
The qualified J4-C reader remains unchanged. IAM/Station and read-only study
connections are separate; no clinical projection, archive or write endpoint.
"""
import io
import math
import os
from pathlib import Path
from types import MappingProxyType

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from backend.services.cephalo_candidate_provenance_v2 import digest
from backend.services.cephalo_dev_projection_v2 import (
    ENV, SyntheticStudyBinding, project_dev_candidate,
)

NOTICE = "NON CLINIQUE - DONNEES SYNTHETIQUES - NON ARCHIVABLE"
CACHE = {"Cache-Control": "no-store"}
VARIANTS = {
    "STEINER_RAW": {"ANB", "SNA", "SNB"},
    "TWEED_TANGENT_ME": {"FMA", "FMIA", "IMPA"},
    "TWEED_GO_ME": {"FMA", "FMIA", "IMPA"},
}


def _deny(status=404):
    raise HTTPException(status_code=status, detail="DEV_CANDIDATE_REFUSED", headers=CACHE)


def _desktop_scope():
    from backend.config import settings
    from backend.core.runtime_safety import (
        REHEARSAL_MIGRATION_ONLY, assert_runtime_startup_allowed,
    )
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("DC_LOT07_DESKTOP_REHEARSAL") != "true"
            or os.environ.get("ENVIRONMENT") != ENV
            or settings.ENVIRONMENT != ENV
            or os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") != "true"):
        raise RuntimeError("J4D_REHEARSAL_DISABLED")
    root = Path(os.environ["DC_LOT07_DEV_V2_ROOT"])
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    target = root / "study.db"
    if (not root.is_absolute() or root.resolve(strict=True) != root
            or root.parent != runner or not root.name.startswith("lot07-dev-v2-")
            or root.stat().st_mode & 0o077
            or not target.is_file() or target.resolve(strict=True) != target
            or settings.DATABASE_URL != f"sqlite:///{target}"
            or Path(os.environ["MEDIA_ROOT"]) != root / "media"
            or (root / "media").resolve(strict=True) != root / "media"
            or assert_runtime_startup_allowed(settings) != REHEARSAL_MIGRATION_ONLY):
        raise RuntimeError("J4D_REHEARSAL_SCOPE_REFUSED")
    return root


def _presentation(result):
    if (result.get("status") != "LAB_ONLY"
            or result.get("synthetic_fixture_only") is not True
            or result.get("final_gate") != "OPEN"
            or any(result.get(k) is not False for k in (
                "clinical_authority", "clinical_release", "classification_authority"))):
        _deny(409)
    variant = result.get("variant")
    rows = result.get("rows")
    if variant not in VARIANTS or not isinstance(rows, list) or len(rows) != 3:
        _deny(409)
    shown = []
    seen = set()
    for row in rows:
        value = row.get("value")
        label = row.get("method_id", "").split("_")[-2]
        if (type(value) not in (int, float) or not math.isfinite(value)
                or label not in VARIANTS[variant] or label in seen
                or row.get("unit") != "deg"
                or row.get("candidate_method_id") != f"DC_DEV_{variant}_{label}_V2"
                or row.get("classification_authority") is not False
                or not row.get("landmark_refs")):
            _deny(409)
        seen.add(label)
        shown.append({**row, "label": label,
                      "display": f"{value:.8f}".rstrip("0").rstrip(".") + " deg"})
    dto = {**result, "rows": shown, "notice": NOTICE,
           "archive_permitted": False, "presentation_contract": "DC_DEV_DESKTOP_V2_1"}
    return {**dto, "presentation_sha256": digest(dto)}


def _preview_pdf(dto):
    # Use the already pinned product PDF backend (ReportLab), but never call the
    # clinical BilanOrtho generator, archive service, or write a PDF to disk.
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    pdf.setTitle("Digital Crown - Apercu candidat V2 non clinique")
    pdf.setAuthor("Digital Crown DEV")
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(42, 797, "Digital Crown | Candidat cephalometrique V2")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(42, 771, dto["notice"])
    pdf.setFont("Helvetica", 10)
    pdf.drawString(42, 744, "Variante : " + dto["variant"])
    scope = dto["scope"]
    pdf.drawString(42, 729, f"Etude {scope['study']} / revision {scope['revision']}")
    pdf.drawString(42, 714, "Aucune norme, classification, conclusion ou autorite clinique.")
    y = 680
    for row in dto["rows"]:
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(42, y, row["label"] + " : " + row["display"])
        pdf.setFont("Helvetica", 9)
        pdf.drawString(42, y - 17, row["candidate_method_id"])
        y -= 48
    pdf.setFont("Helvetica", 8)
    for name, value in (
        ("Presentation SHA256", dto["presentation_sha256"]),
        ("Graphe SHA256", dto["graph_sha256"]),
        ("Source SHA256", dto["source_sha256"]),
        ("Binding SHA256", dto["binding_sha256"]),
    ):
        pdf.drawString(42, y, name + " : " + value)
        y -= 15
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(42, 45, dto["notice"])
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def mount_dev_candidate(app, bindings):
    """Mount only in the real Desktop app launched by the synthetic CI driver."""
    root = _desktop_scope()
    from backend import database
    from backend.main import app as canonical_app
    from backend.models import User
    from backend.routers.auth import require_permission
    from backend.services.clinical_asset_storage import read_clinical_asset_bytes
    if app is not canonical_app or getattr(app.state, "lot07_j4d_mounted", False):
        raise RuntimeError("J4D_APP_SCOPE_REFUSED")
    if (database.engine.dialect.driver != "pysqlcipher"
            or Path(database.engine.url.database).resolve(strict=True) != root / "study.db"):
        raise RuntimeError("J4D_SQLCIPHER_REQUIRED")
    if (not isinstance(bindings, tuple) or len(bindings) != 3
            or any(type(b) is not SyntheticStudyBinding for b in bindings)
            or len({b.study for b in bindings}) != len(bindings)):
        raise RuntimeError("J4D_TRUSTED_FIXTURES_REQUIRED")
    study_bindings = MappingProxyType({b.study: b for b in bindings})
    reader = create_engine(database.engine.url, poolclass=NullPool, hide_parameters=True,
                           connect_args={"check_same_thread": False})

    @event.listens_for(reader, "connect")
    def configure_reader(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
        if not conn.execute("PRAGMA cipher_version").fetchone()[0]:
            raise RuntimeError("J4D_SQLCIPHER_REQUIRED")
        conn.execute("PRAGMA query_only=ON")
        if conn.execute("PRAGMA query_only").fetchone() != (1,):
            raise RuntimeError("J4D_QUERY_ONLY_REQUIRED")

    router = APIRouter(prefix="/api/ia/analyses", include_in_schema=False)
    permission = require_permission("cephalo")

    def read(study, actor, patient=None, revision=None, variant=None):
        try:
            _desktop_scope()
        except (RuntimeError, OSError, KeyError, ValueError):
            _deny()
        binding = study_bindings.get(study)
        if (binding is None or actor.id != binding.actor
                or actor.get_employer_id() != binding.tenant):
            _deny()
        if patient is not None and patient != binding.patient:
            _deny()
        if revision is not None and revision != binding.revision:
            _deny(409)
        with Session(reader, autoflush=False) as db:
            dto = _presentation(project_dev_candidate(db, binding=binding, actor_id=actor.id))
        if variant is not None and dto["variant"] != variant:
            _deny(409)
        return binding, dto

    def exact_query(request, expected):
        items = list(request.query_params.multi_items())
        if len(items) != len(expected) or {k for k, _ in items} != set(expected):
            _deny(400)

    @router.get("/{study}/dev-candidate-v2")
    def candidate(study: int, request: Request, response: Response,
                  expected_patient: int = Query(..., ge=1),
                  expected_revision: int = Query(..., ge=1),
                  actor: User = Depends(permission)):
        exact_query(request, ("expected_patient", "expected_revision"))
        _, dto = read(study, actor, expected_patient, expected_revision)
        response.headers.update(CACHE)
        return dto

    @router.get("/{study}/dev-candidate-v2/pdf")
    def pdf(study: int, request: Request,
            expected_patient: int = Query(..., ge=1),
            expected_revision: int = Query(..., ge=1),
            expected_variant: str = Query(...),
            expected_digest: str = Query(..., min_length=64, max_length=64),
            actor: User = Depends(permission)):
        exact_query(request, ("expected_patient", "expected_revision",
                              "expected_variant", "expected_digest"))
        _, dto = read(study, actor, expected_patient, expected_revision, expected_variant)
        if dto["presentation_sha256"] != expected_digest:
            _deny(409)
        return Response(_preview_pdf(dto), media_type="application/pdf", headers={
            **CACHE, "Content-Disposition": 'inline; filename="DC-V2-NON-CLINIQUE.pdf"',
            "X-DC-Candidate-SHA256": dto["presentation_sha256"],
            "Access-Control-Expose-Headers": "X-DC-Candidate-SHA256",
        })

    @router.get("/{study}/dev-candidate-v2/source")
    def source(study: int, request: Request, actor: User = Depends(permission)):
        exact_query(request, ())
        binding, _ = read(study, actor)
        with Session(reader, autoflush=False) as db:
            # Revalidate and read under the same read-only transaction.
            _presentation(project_dev_candidate(db, binding=binding, actor_id=actor.id))
            raw = read_clinical_asset_bytes(db, employer_id=binding.tenant,
                patient_id=binding.patient, asset_id=binding.asset, media_root=root / "media")
        from hashlib import sha256
        if sha256(raw).hexdigest() != binding.source_sha256:
            _deny(409)
        return Response(raw, media_type="image/png", headers=CACHE)

    # The actual app is started only by the isolated driver, without a built
    # static dist/catch-all route. Refuse a runtime with any competing fallback.
    if any(getattr(r, "path", "") == "/{full_path:path}" for r in app.routes):
        reader.dispose()
        raise RuntimeError("J4D_UNEXPECTED_SPA_FALLBACK")
    app.include_router(router)
    app.state.lot07_j4d_mounted = True
    return reader
