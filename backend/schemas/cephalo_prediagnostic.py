"""Versioned unvalidated manual observations, never diagnostic authority."""
from typing import Literal, Annotated, Optional
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictStr
Finite = Annotated[StrictFloat, Field(allow_inf_nan=False)]
NonNegative = Annotated[StrictFloat, Field(ge=0, allow_inf_nan=False)]
Note = Annotated[StrictStr, Field(max_length=1000)]
Ref = Annotated[StrictStr, Field(min_length=1,max_length=160)]
class StrictObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
class ArchObservation(StrictObservation):
    available_mm: Optional[NonNegative]=None
    required_mm: Optional[NonNegative]=None
    cephalo_estimate_mm: Optional[Finite]=None
    cephalo_method: Optional[Note]=None
    form: Optional[Literal["U_OVAL","V_TAPERED","SQUARE","BAYONET_ATYPICAL","ASYMMETRIC","NC"]]=None
    intercanine_mm: Optional[NonNegative]=None
    intermolar_mm: Optional[NonNegative]=None
    spee_mm: Optional[NonNegative]=None
    source_note: Optional[Note]=None
OcclusalClass=Literal["I","II","III","NC"]
class OcclusionObservation(StrictObservation):
    molar_right: Optional[OcclusalClass]=None
    molar_left: Optional[OcclusalClass]=None
    canine_right: Optional[OcclusalClass]=None
    canine_left: Optional[OcclusalClass]=None
    division: Optional[Literal["1","2","NC"]]=None
    overjet_mm: Optional[Finite]=None
    overbite_mm: Optional[Finite]=None
    midline_max_mm: Optional[Finite]=None
    midline_mand_mm: Optional[Finite]=None
    crossbite: Optional[Literal["NONE_OBSERVED","RIGHT","LEFT","BILATERAL","ANTERIOR","NC"]]=None
    note: Optional[Note]=None
class PhotoObservation(StrictObservation):
    observation: Optional[Note]=None
    quality: Optional[Literal["EVALUABLE","RETAKE","ABSENT","NC"]]=None
    source_ref: Optional[Ref]=None
class PreDiagnosticV1(StrictObservation):
    schema_version: Literal[1]
    source_kind: Literal["MANUAL_OBSERVATION_UNVALIDATED"]
    maxillary: Optional[ArchObservation]=None
    mandibular: Optional[ArchObservation]=None
    occlusion: Optional[OcclusionObservation]=None
    face: Optional[PhotoObservation]=None
    profile: Optional[PhotoObservation]=None
    smile: Optional[PhotoObservation]=None
    dentition: Optional[Literal["TEMPORAIRE","MIXTE","PERMANENTE","NC"]]=None
    bolton_anterior_max_mm: Optional[NonNegative]=None
    bolton_anterior_mand_mm: Optional[NonNegative]=None
    bolton_total_max_mm: Optional[NonNegative]=None
    bolton_total_mand_mm: Optional[NonNegative]=None
    gingival_display_mm: Optional[NonNegative]=None
    incisal_display_mm: Optional[NonNegative]=None
    functional_note: Optional[Note]=None
    notes: Optional[Note]=None
