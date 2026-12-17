from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend import database, models, schemas
from backend.models_imaging_p4 import ImagingTrashRecord
from backend.routers.auth import require_permission
from backend.utils.access_control import assert_patient_access


router = APIRouter()


class PanoramicTrashOut(schemas.PanoramicAnalysisOut):
    deleted_at: datetime


class CephaloTrashOut(schemas.CephaloAnalysisOut):
    deleted_at: datetime


def _trash_record(db: Session, modality: str, analysis_id: int):
    return (
        db.query(ImagingTrashRecord)
        .filter(
            ImagingTrashRecord.modality == modality,
            ImagingTrashRecord.analysis_id == analysis_id,
        )
        .first()
    )


def _check_binding(record, analysis):
    if record is not None and record.patient_id != analysis.patient_id:
        raise HTTPException(status_code=409, detail="Corbeille incohérente.")


def _commit_lifecycle(db: Session, current_user: models.User, modality: str, analysis, action: str):
    # Audit and marker are part of the SAME database transaction.
    # The generic audit service commits separately; do not use it here.
    details = (
        f"patient_id={analysis.patient_id} recoverable=true file_preserved=true"
        if action == "TRASH" else f"patient_id={analysis.patient_id} restored=true"
    )
    try:
        db.add(models.AuditLog(
            user_id=current_user.id,
            employer_id=current_user.get_employer_id(),
            action=action,
            resource_type="PanoramicAnalysis" if modality == "panoramic" else "CephaloAnalysis",
            resource_id=str(analysis.id),
            details=details,
            severity="INFO",
        ))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=500, detail="Opération de corbeille non enregistrée.") from None


def _move_to_trash(db: Session, current_user: models.User, modality: str, analysis):
    assert_patient_access(analysis.patient_id, current_user, db)
    record = _trash_record(db, modality, analysis.id)
    _check_binding(record, analysis)
    analysis_id = analysis.id
    if record is None:
        db.add(ImagingTrashRecord(
            modality=modality,
            analysis_id=analysis_id,
            patient_id=analysis.patient_id,
            deleted_by=current_user.id,
        ))
        _commit_lifecycle(db, current_user, modality, analysis, "TRASH")
    return {"status": "trashed", "id": analysis_id, "recoverable": True}


def _restore(db: Session, current_user: models.User, modality: str, analysis):
    assert_patient_access(analysis.patient_id, current_user, db)
    record = _trash_record(db, modality, analysis.id)
    _check_binding(record, analysis)
    if record is None:
        raise HTTPException(status_code=404, detail="Analyse absente de la corbeille.")
    analysis_id = analysis.id
    # Conditional delete prevents a stale concurrent restore from logging success.
    try:
        removed = db.query(ImagingTrashRecord).filter(
            ImagingTrashRecord.id == record.id,
            ImagingTrashRecord.modality == modality,
            ImagingTrashRecord.analysis_id == analysis_id,
            ImagingTrashRecord.patient_id == analysis.patient_id,
        ).delete(synchronize_session=False)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=500, detail="Opération de corbeille non enregistrée.") from None
    if removed != 1:
        db.rollback()
        raise HTTPException(status_code=404, detail="Analyse absente de la corbeille.")
    _commit_lifecycle(db, current_user, modality, analysis, "RESTORE")
    return {"status": "restored", "id": analysis_id}


@router.delete("/panoramic/{analysis_id}")
def trash_panoramic(
    analysis_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("panoramic")),
):
    analysis = db.query(models.PanoramicAnalysis).filter(models.PanoramicAnalysis.id == analysis_id).first()
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analyse panoramique introuvable.")
    return _move_to_trash(db, current_user, "panoramic", analysis)


@router.post("/panoramic/{analysis_id}/restore")
def restore_panoramic(
    analysis_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("panoramic")),
):
    analysis = db.query(models.PanoramicAnalysis).filter(models.PanoramicAnalysis.id == analysis_id).first()
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analyse panoramique introuvable.")
    return _restore(db, current_user, "panoramic", analysis)


@router.get("/patients/{patient_id}/panoramic-trash", response_model=list[PanoramicTrashOut])
def list_panoramic_trash(
    patient_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("panoramic")),
):
    assert_patient_access(patient_id, current_user, db)
    records = (
        db.query(ImagingTrashRecord)
        .filter(
            ImagingTrashRecord.modality == "panoramic",
            ImagingTrashRecord.patient_id == patient_id,
        )
        .order_by(ImagingTrashRecord.deleted_at.desc(), ImagingTrashRecord.id.desc())
        .all()
    )
    ids = [record.analysis_id for record in records]
    analyses = db.query(models.PanoramicAnalysis).filter(
        models.PanoramicAnalysis.id.in_(ids), models.PanoramicAnalysis.patient_id == patient_id
    ).all() if ids else []
    by_id = {analysis.id: analysis for analysis in analyses}
    rows = []
    for record in records:
        analysis = by_id.get(record.analysis_id)
        if analysis is None:
            continue
        rows.append(PanoramicTrashOut(
            **schemas.PanoramicAnalysisOut.model_validate(analysis).model_dump(),
            deleted_at=record.deleted_at,
        ))
    return rows


@router.delete("/cephalo/{analysis_id}")
def trash_cephalo(
    analysis_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("cephalo")),
):
    analysis = db.query(models.CephaloAnalysis).filter(models.CephaloAnalysis.id == analysis_id).first()
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analyse céphalométrique introuvable.")
    return _move_to_trash(db, current_user, "cephalo", analysis)


@router.post("/cephalo/{analysis_id}/restore")
def restore_cephalo(
    analysis_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("cephalo")),
):
    analysis = db.query(models.CephaloAnalysis).filter(models.CephaloAnalysis.id == analysis_id).first()
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analyse céphalométrique introuvable.")
    return _restore(db, current_user, "cephalo", analysis)


@router.get("/patients/{patient_id}/cephalo-trash", response_model=list[CephaloTrashOut])
def list_cephalo_trash(
    patient_id: int,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("cephalo")),
):
    assert_patient_access(patient_id, current_user, db)
    records = (
        db.query(ImagingTrashRecord)
        .filter(
            ImagingTrashRecord.modality == "cephalo",
            ImagingTrashRecord.patient_id == patient_id,
        )
        .order_by(ImagingTrashRecord.deleted_at.desc(), ImagingTrashRecord.id.desc())
        .all()
    )
    ids = [record.analysis_id for record in records]
    analyses = db.query(models.CephaloAnalysis).filter(
        models.CephaloAnalysis.id.in_(ids), models.CephaloAnalysis.patient_id == patient_id
    ).all() if ids else []
    by_id = {analysis.id: analysis for analysis in analyses}
    rows = []
    for record in records:
        analysis = by_id.get(record.analysis_id)
        if analysis is None:
            continue
        rows.append(CephaloTrashOut(
            **schemas.CephaloAnalysisOut.model_validate(analysis).model_dump(),
            deleted_at=record.deleted_at,
        ))
    return rows
