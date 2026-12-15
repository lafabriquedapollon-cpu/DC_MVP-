"""LOT07 R5/07-D: DEV-only, database-persisted, nonclinical UI preferences.

The server does NOT trust client-provided tenant/user/station IDs. No patient data,
bearer tokens or mutable module permissions are accepted. Cookie workstation scope
and authenticated user are resolved independently on every request.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.routers.auth import get_current_user
from backend.routers.workstation_mode import _find_workstation
from backend.routers.workstation_mode import _employer_id, _add_audit_entry

router = APIRouter()
get_db = database.get_db
MODULES = {"dossier","agenda","imagerie","galerie","cephalo","photos","traitement","suivi","documents","presentation"}
GEOMETRIES = {"single":1,"two-columns":2,"two-rows":2,"three-columns":3,"hero-two":3,"grid-2x2":4,"focus-rail":3}
PRESET_DEFINITIONS = {
    "vue-ensemble": ("hero-two", ("dossier","agenda","imagerie")),
    "consultation": ("two-columns", ("dossier","agenda")),
    "agenda-cabinet": ("two-columns", ("agenda","dossier")),
    "imagerie": ("two-columns", ("imagerie","galerie")),
    "comparaison-orthodontique": ("three-columns", ("cephalo","cephalo","photos")),
    "planification-traitements": ("hero-two", ("traitement","dossier","imagerie")),
    "suivi-clinique": ("two-rows", ("suivi","photos")),
    "gestion-administrative": ("two-columns", ("agenda","documents")),
    "presentation-patient": ("single", ("presentation",)),
}

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class SlotPreference(Strict):
    id: str = Field(pattern=r"^slot-[1-4]$",max_length=6)
    module: Literal["dossier","agenda","imagerie","galerie","cephalo","photos","traitement","suivi","documents","presentation"]

class LayoutPreference(Strict):
    version: Literal[1]
    userId: str = Field(min_length=1,max_length=40)
    workstationId: str = Field(min_length=1,max_length=36)
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    geometry: Literal["single","two-columns","two-rows","three-columns","hero-two","grid-2x2","focus-rail"]
    slots: list[SlotPreference] = Field(min_length=1,max_length=4)
    ratio: int = Field(ge=37,le=63)

class PreferencePayload(Strict):
    version: Literal[1]
    tenantId: str = Field(min_length=1,max_length=40)
    userId: str = Field(min_length=1,max_length=40)
    workstationId: str = Field(min_length=1,max_length=36)
    signature: Literal["core","iconic"]
    layout: Optional[LayoutPreference]

class Appearance(Strict):
    theme: Literal["elite","emerald","rose","prestige","ocean","graphite","dark","high-contrast"]
    density: Literal["comfortable","compact"]

class PreferencePayloadV2(PreferencePayload):
    version: Literal[2]
    appearance: Appearance

PreferenceRecord = Annotated[PreferencePayload | PreferencePayloadV2, Field(discriminator="version")]
_record_adapter = TypeAdapter(PreferenceRecord)
DEFAULT_APPEARANCE = {"theme":"elite","density":"comfortable"}

class PutPreference(Strict):
    expectedRevision: int = Field(ge=0)
    record: PreferenceRecord

class UndoPreference(Strict):
    expectedRevision: int = Field(ge=1)

def _scope(request: Request, db: Session, user: models.User) -> models.WorkstationMode:
    if str(getattr(settings,"ENVIRONMENT","")).lower() not in {"development","test"}:
        raise HTTPException(status_code=404,detail="R5 development lab unavailable")
    if not getattr(user,"is_active",False):
        raise HTTPException(status_code=403,detail="Account inactive")
    row = _find_workstation(request,db,_employer_id(user))
    if row is None or row.revoked_at is not None:
        raise HTTPException(status_code=423,detail="VERIFIED_WORKSTATION_REQUIRED")
    if row.default_experience not in (None,"cabinet"):
        raise HTTPException(status_code=423,detail="CABINET_WORKSTATION_REQUIRED")
    return row

def _validate_payload(record: PreferencePayload | PreferencePayloadV2, user: models.User, row: models.WorkstationMode) -> dict:
    if (record.tenantId != str(_employer_id(user)) or record.userId != str(user.id)
            or record.workstationId != row.id):
        raise HTTPException(status_code=403,detail="SCOPE_MISMATCH")
    data=record.model_dump()
    layout=record.layout
    if layout is not None:
        if layout.userId != str(user.id) or layout.workstationId != row.id:
            raise HTTPException(status_code=403,detail="LAYOUT_SCOPE_MISMATCH")
        modules=[s.module for s in layout.slots]
        if len(modules) != GEOMETRIES[layout.geometry] or [s.id for s in layout.slots] != [
            f"slot-{i+1}" for i in range(len(modules))
        ]:
            raise HTTPException(status_code=422,detail="INVALID_LAYOUT_SLOTS")
        if len(set(modules)) != len(modules):
            # Only real independently-mounted duplicate Céphalo will be certified later.
            raise HTTPException(status_code=422,detail="DUPLICATE_MODULE")
        preset=PRESET_DEFINITIONS.get(layout.id)
        expected_id=f"custom-{layout.geometry}-" + "-".join(modules)
        if preset is None:
            if layout.id != expected_id:
                raise HTTPException(status_code=422,detail="INVALID_LAYOUT_ID")
        elif preset != (layout.geometry,tuple(modules)):
            raise HTTPException(status_code=422,detail="PRESET_MISMATCH")
    return data

def _record(db: Session, user: models.User, station: models.WorkstationMode):
    return db.query(models.R5DesktopPreference).filter(
        models.R5DesktopPreference.employer_id == _employer_id(user),
        models.R5DesktopPreference.user_id == user.id,
        models.R5DesktopPreference.workstation_id == station.id,
    ).first()

def _revision_conflict(db: Session):
    db.rollback()
    raise HTTPException(status_code=409,detail="REVISION_CONFLICT")

def _write_preference(db: Session, user: models.User, station: models.WorkstationMode,
                      expected: int, clean: dict, previous: Optional[dict],
                      action: str, request: Request):
    """CAS on the independently authenticated principal; audit in the same transaction."""
    table=models.R5DesktopPreference.__table__
    scope=dict(employer_id=_employer_id(user),user_id=user.id,workstation_id=station.id)
    try:
        if expected == 0:
            dialect=db.get_bind().dialect.name
            if dialect == "sqlite":
                insert=sqlite_insert
            elif dialect == "postgresql":
                insert=postgres_insert
            else:
                raise RuntimeError("Unsupported R5 persistence dialect")
            # Only a collision on this exact unique scope is a revision conflict.
            # Other integrity/storage errors propagate and roll back.
            statement=insert(table).values(**scope,payload=clean,previous_payload=None,revision=1)
            statement=statement.on_conflict_do_nothing(
                index_elements=[table.c.employer_id,table.c.user_id,table.c.workstation_id])
        else:
            statement=update(table).where(
                table.c.employer_id==scope["employer_id"],
                table.c.user_id==scope["user_id"],
                table.c.workstation_id==scope["workstation_id"],
                table.c.revision==expected,
            ).values(payload=clean,previous_payload=previous,revision=expected+1)
        result=db.execute(statement)
        if result.rowcount == 0:
            _revision_conflict(db)
        if result.rowcount != 1:
            raise RuntimeError("Unexpected R5 write cardinality")
        _add_audit_entry(db,user=user,action=action,resource_type="R5DesktopPreference",
                         resource_id=scope["workstation_id"],
                         details=("Nonclinical preference rollback; payload omitted."
                                  if action=="R5_PREF_ROLLBACK" else
                                  "Nonclinical preference changed; payload omitted."),
                         request=request)
        # Capture the committed mutation's response, not a later concurrent read
        # of an expired ORM instance after commit.
        reply={"revision":expected+1,"record":clean,"canRollback":previous is not None}
        db.commit()
        return reply
    except Exception:
        db.rollback()
        raise

def _stored(raw, user, station):
    if raw is None:
        return None
    try:
        return _validate_payload(_record_adapter.validate_python(raw), user, station)
    except (ValidationError, HTTPException):
        # Corrupt or foreign persisted state is not silently overwritten.
        raise HTTPException(status_code=409,detail="INVALID_STORED_PREFERENCE") from None

def _appearance(record):
    return record["appearance"] if record and record["version"] == 2 else DEFAULT_APPEARANCE

def _project(record, version):
    if record is None:
        return None
    if version == "2":
        return {**record, "version":2, "appearance":dict(_appearance(record))}
    return {**{k:v for k,v in record.items() if k != "appearance"}, "version":1}

def _can_rollback(record, previous, version):
    return previous is not None and (version == "2" or _appearance(record) == _appearance(previous))

def _reply(revision, record, previous, version):
    return {"revision":revision, "record":_project(record, version),
            "canRollback":_can_rollback(record, previous, version)}

def _row_records(row, user, station):
    if row is None:
        return None, None
    return _stored(row.payload, user, station), _stored(row.previous_payload, user, station)

@router.get("")
def read_preference(request: Request, db: Session = Depends(get_db),
                    current_user: models.User = Depends(get_current_user),
                    contractVersion: Literal["1","2"] = "1"):
    station=_scope(request,db,current_user)
    row=_record(db,current_user,station)
    current, previous = _row_records(row,current_user,station)
    return _reply(row.revision if row else 0,current,previous,contractVersion)

@router.put("")
def put_preference(payload: PutPreference, request: Request, db: Session = Depends(get_db),
                   current_user: models.User = Depends(get_current_user),
                   contractVersion: Literal["1","2"] = "1"):
    station=_scope(request,db,current_user)
    if str(payload.record.version) != contractVersion:
        raise HTTPException(status_code=422,detail="CONTRACT_VERSION_MISMATCH")
    clean=_validate_payload(payload.record,current_user,station)
    old=_record(db,current_user,station)
    revision=old.revision if old else 0
    if payload.expectedRevision != revision:
        _revision_conflict(db)
    current, _ = _row_records(old,current_user,station)
    # Preserve a v2 appearance on every legacy write, under the same CAS.
    if contractVersion == "1" and current and current["version"] == 2:
        clean={**clean,"version":2,"appearance":dict(_appearance(current))}
    result=_write_preference(db,current_user,station,revision,clean,current,"R5_PREF_SAVED",request)
    return _reply(result["revision"],clean,current,contractVersion)

@router.post("/rollback")
def rollback_preference(payload: UndoPreference,request: Request,db: Session = Depends(get_db),
                        current_user: models.User = Depends(get_current_user),
                        contractVersion: Literal["1","2"] = "1"):
    station=_scope(request,db,current_user)
    row=_record(db,current_user,station)
    if row is None or row.revision != payload.expectedRevision:
        _revision_conflict(db)
    current, previous = _row_records(row,current_user,station)
    if previous is None:
        raise HTTPException(status_code=409,detail="NO_PREVIOUS_PREFERENCE")
    if not _can_rollback(current,previous,contractVersion):
        raise HTTPException(status_code=409,detail="APPEARANCE_REQUIRES_V2")
    # Once v2 is present, a rollback to a v1 snapshot restores its safe defaults
    # without losing the versioned storage shape.
    clean=_project(previous,"2") if contractVersion=="2" or current["version"]==2 else previous
    result=_write_preference(db,current_user,station,payload.expectedRevision,clean,
                             current,"R5_PREF_ROLLBACK",request)
    return _reply(result["revision"],clean,current,contractVersion)
