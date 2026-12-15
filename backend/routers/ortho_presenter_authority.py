"""LOT07 D5: isolated R6 server authority candidate (not mounted by product main).

No new authentication, persistence or clinical interpretation. The authenticated
parent can obtain a minimal projection plus its server-resolved scope. Scope
must never be forwarded to the opaque patient window. Integration is a separate
gate; the public empty presenter-window remains unrelated.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.routers.auth import get_current_user, has_permission
from backend.routers.workstation_mode import _find_workstation
from backend.services import ortho_journey_service as journey
from backend.utils.access_control import assert_patient_access

router = APIRouter()


def reject():
    raise HTTPException(status_code=409, detail="R6_CANONICAL_PROJECTION_UNAVAILABLE")


@router.get("/presenter-authority/{patient_id}/{case_id}", include_in_schema=False)
def presenter_authority(
    patient_id: int,
    case_id: int,
    from_ordinal: int,
    to_ordinal: int,
    request: Request,
    db: Session = Depends(database.get_db),
    actor: models.User = Depends(get_current_user),
):
    if str(settings.ENVIRONMENT).lower() not in {"development", "test"}:
        raise HTTPException(status_code=404, detail="R6 LAB unavailable")
    if not actor.is_active or not all(has_permission(actor, p) for p in ("patients", "clinical")):
        raise HTTPException(status_code=403, detail="R6_PERMISSION_REQUIRED")
    tenant = actor.get_employer_id()
    workstation = _find_workstation(request, db, tenant)
    if workstation is None or workstation.default_experience != "cabinet":
        raise HTTPException(status_code=423, detail="R6_CABINET_WORKSTATION_REQUIRED")
    if (from_ordinal, to_ordinal) not in {(0, 1), (0, 2), (1, 2)}:
        raise HTTPException(status_code=422, detail="R6_PAIR_INVALID")
    assert_patient_access(patient_id, actor, db)
    patient = db.get(models.Patient, patient_id)
    if patient is None or patient.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Patient indisponible")
    case = journey.get_ortho_case(db, patient_id, tenant)
    if case is None or case.id != case_id:
        raise HTTPException(status_code=404, detail="Traitement orthodontique introuvable")
    rows = journey.list_ortho_timepoints(db, patient_id, case_id, tenant)
    by_ordinal = {r.ordinal: r for r in rows}
    if len(by_ordinal) != len(rows) or not all(i in by_ordinal for i in (0, 1, 2)):
        reject()
    triple = [by_ordinal[i] for i in (0, 1, 2)]
    if not triple[0].occurred_at < triple[1].occurred_at < triple[2].occurred_at:
        reject()
    seen = set()
    points = []
    for row in triple:
        expected = set()
        if not 1 <= len(row.evidences) <= 32:
            reject()
        for e in row.evidences:
            if e.patient_id != patient_id or e.employer_id != tenant:
                reject()
            refs = [(kind, value) for kind, value in (
                ("CLINICAL_ASSET", e.clinical_asset_id),
                ("CEPHALO", e.cephalo_analysis_id),
                ("PANORAMIC", e.panoramic_analysis_id),
            ) if value is not None]
            if len(refs) != 1 or refs[0][1] <= 0 or refs[0] in seen:
                reject()
            seen.add(refs[0])
            expected.add(refs[0])
        # Existing service independently resolves each canonical source and
        # filters it by patient (and asset tenant). No metrics are calculated.
        actual = journey._f3_evidence_summaries(db, row, patient_id, tenant)
        if len(actual) != len(expected) or {(s.kind, s.ref_id) for s in actual} != expected:
            reject()
        points.append({
            "ordinal": row.ordinal,
            "occurred_at": row.occurred_at.isoformat(),
            "sources": [{"kind": s.kind} for s in actual],
        })
    return JSONResponse({
        "scope": {"actorId": str(actor.id), "tenantId": str(tenant), "workstationId": workstation.id},
        "projection": {"pair": [from_ordinal, to_ordinal], "points": points},
    }, headers={"Cache-Control": "no-store, max-age=0", "Referrer-Policy": "no-referrer"})
