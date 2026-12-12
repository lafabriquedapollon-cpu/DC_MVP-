"""SOURCE-02 LAB ONLY: actual Media Core read; study binding is a simulated
server fixture, NOT an authenticated or persisted clinical association.
No production callers. No writes, no legacy path reads, no automatic lookup.
"""
from hashlib import sha256
from io import BytesIO
from PIL import Image
from backend.models import Patient, CephaloAnalysis
from backend.schemas.cephalo_evidence import SourceEvidence
from backend.services.cephalo_evidence_graph import EvidenceGraphSnapshot
from backend.services.cephalo_evidence_case_integrity import validate_case_evidence_graph
from backend.services.clinical_asset_service import get_clinical_asset_for_patient
from backend.services.clinical_asset_storage import read_clinical_asset_bytes, ClinicalAssetStorageError
from backend.services.clinical_asset_ingestion import validate_clinical_import_payload, ClinicalAssetIngestionError

class SourceBlocked(ValueError): pass

def require(ok, reason):
    if not ok: raise SourceBlocked(reason)

def resolve_lab_source(db, *, tenant, patient, study, case, revision, bindings, media_root):
    """Read real stored bytes using a trusted synthetic binding fixture.
    Caller must enforce isolation; does not authenticate actors or attest anatomy.
    """
    require(all(type(x) is int and x>0 for x in (tenant,patient,study,revision)) and type(case) is str and bool(case),"SCOPE")
    p=db.query(Patient).filter_by(id=patient,employer_id=tenant).one_or_none()
    require(p is not None and p.deleted_at is None,"PATIENT_SCOPE")
    a=db.query(CephaloAnalysis).filter_by(id=study,patient_id=patient).one_or_none()
    require(a is not None,"STUDY_SCOPE")
    graph=a.angles_data.get("lab_graph") if isinstance(a.angles_data,dict) else None
    require(isinstance(graph,dict) and graph.get("case_id")==case and type(graph.get("revision")) is int and graph["revision"]==revision,"GRAPH_REVISION")
    try:
        sources=[SourceEvidence.model_validate(x) for x in graph["sources"]]
        validate_case_evidence_graph(EvidenceGraphSnapshot(sources=sources),patient_id=patient,case_id=case)
    except (ValueError,KeyError,TypeError) as e:
        raise SourceBlocked("GRAPH_INVALID") from e
    originals=[s for s in sources if s.kind=="lateral_ceph"]
    require(len(originals)==1,"GRAPH_SOURCE")
    s=originals[0]
    require(s.source_record_id==a.image_original_path,"GRAPH_SOURCE")
    require(type(bindings) is list,"BINDING")
    found=[b for b in bindings if isinstance(b,dict) and b.get("study")==study]
    require(len(found)==1,"BINDING")
    b=found[0]
    require(set(b)=={"tenant","patient","study","case","revision","source_ref","asset_id","sha256","byte_size","width","height"},"BINDING")
    require(all(type(b[k]) is int for k in ("tenant","patient","study","revision","asset_id","byte_size","width","height")) and (b["tenant"],b["patient"],b["study"],b["case"],b["revision"],b["source_ref"])==(tenant,patient,study,case,revision,s.evidence_id),"BINDING_SCOPE")
    asset=get_clinical_asset_for_patient(db,employer_id=tenant,patient_id=patient,asset_id=b["asset_id"])
    require(asset is not None,"ASSET_SCOPE")
    require(asset.asset_type=="RADIOGRAPH" and asset.parent_asset_id is None and asset.source_kind in {"UPLOAD","IMPORT"} and asset.mime_type=="image/png","NOT_ORIGINAL_PNG")
    require(asset.sha256==b["sha256"] and asset.byte_size==b["byte_size"],"ASSET_DIGEST")
    try:
        raw=read_clinical_asset_bytes(db,employer_id=tenant,patient_id=patient,asset_id=asset.id,media_root=media_root)
    except (ClinicalAssetStorageError,OSError) as e:
        raise SourceBlocked("STORAGE_INTEGRITY") from e
    require(sha256(raw).hexdigest()==b["sha256"] and len(raw)==b["byte_size"],"ASSET_DIGEST")
    try:
        validated=validate_clinical_import_payload(raw,claimed_mime_type="image/png")
        with Image.open(BytesIO(raw)) as image:
            require(image.format=="PNG" and getattr(image,"n_frames",1)==1 and image.getexif().get(274,1)==1,"TRANSFORM_UNQUALIFIED")
            image.load()
            require(image.size==(b["width"],b["height"]) and image.size==(validated.width,validated.height),"DIMENSIONS")
    except ClinicalAssetIngestionError as e:
        raise SourceBlocked("DECODE") from e
    except OSError as e:
        raise SourceBlocked("DECODE") from e
    # Pixel dimensions are observed, anatomical orientation and isotropy NOT proven.
    return {"status":"LAB_SOURCE_ONLY","clinical_authority":False,"asset_id":asset.id,"source_ref":s.evidence_id,"sha256":sha256(raw).hexdigest(),"byte_size":len(raw),"width":validated.width,"height":validated.height,"original_bytes":raw}
