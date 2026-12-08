"""D4-WRITE-02: synthetic transaction adapter; never mounted by application."""
import copy
import hashlib
import json
import math
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session
from backend import models
from backend.services.cephalo_document_lock import lock_selected_cephalo_for_archive

KEY = "lab_write_v2"
class Rejected(Exception):
    pass

def digest(a):
    g = a.angles_data[KEY]
    data = dict(patient=a.patient_id, study=a.id, case=g["case"], source=g["source"],
                image=a.image_original_path, method=g["method"], landmarks=a.landmarks_data,
                ratio=a.mm_per_pixel, calibrated=a.is_calibrated, calibration=a.calibration_data)
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def transact(engine, *, tenant, patient, study, actor, expected_revision, expected_digest,
             action, value=None, archive_fixture=None, fail_after_flush=False):
    # Dedicated clean session: no previous reads or pending ORM writes.
    # All supplied identities are lab fixture inputs, NOT runtime authentication.
    with Session(engine) as db:
        with db.begin():
            try:
                lock_selected_cephalo_for_archive(db,patient_id=patient,analysis_id=study)
            except HTTPException as exc:
                raise Rejected("CONFLICT" if exc.status_code==409 else "SCOPE") from exc
            p=db.get(models.Patient,patient)
            u=db.get(models.User,actor)
            a=db.get(models.CephaloAnalysis,study)
            if p is None or p.employer_id!=tenant or p.deleted_at is not None or a is None or a.patient_id!=patient:
                raise Rejected("SCOPE")
            if (u is None or u.get_employer_id()!=tenant or u.role!=models.UserRole.DENTISTE
                or not u.is_active or u.is_archived or u.is_suspended
                or u.approval_status!=models.ApprovalStatus.APPROVED.value):
                raise Rejected("ACTOR")
            payload=copy.deepcopy(a.angles_data)
            g=payload[KEY]
            before=digest(a)
            if type(expected_revision) is not int or g["revision"]!=expected_revision or before!=expected_digest:
                raise Rejected("STALE")
            if g["digest"]!=before:
                raise Rejected("INTEGRITY")
            if action=="archive":
                if g["dependent"]["status"]!="LAB_CURRENT" or g["receipt"]["status"]!="LAB_CURRENT":
                    raise Rejected("UNAVAILABLE")
                if archive_fixture is None:
                    raise Rejected("ARCHIVE_FIXTURE")
                # Synthetic immutable file prepared by harness; only DB metadata is written.
                path,sha,size=archive_fixture
                from pathlib import Path
                raw=Path(path).read_bytes()
                if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:
                    raise Rejected("ARCHIVE_INTEGRITY")
                exists=db.query(models.DocumentArchive).filter_by(analysis_id=study,patient_id=patient).all()
                if any(x.clinical_data.get("lab_revision")==expected_revision for x in exists):
                    raise Rejected("ALREADY_ARCHIVED")
                db.add(models.DocumentArchive(patient_id=patient,analysis_id=study,uploaded_by_id=actor,
                    document_type=models.DocumentType.RAPPORT_CEPHALO,filename="LAB.pdf",original_filename="LAB.pdf",
                    document_group_id=f"lab-{study}-{expected_revision}",file_hash=sha,file_size=size,file_path=path,
                    clinical_data={"lab_revision":expected_revision,"lab_digest":before,"clinical_authority":False}))
                db.flush()
                if fail_after_flush: raise Rejected("INJECTED")
                return expected_revision
            if action=="landmark":
                if (not isinstance(value,list) or len(value)!=2
                    or any(type(v) not in (int,float) or not math.isfinite(v) for v in value)
                    or not (0<=value[0]<96 and 0<=value[1]<64)):
                    raise Rejected("LANDMARK")
                a.landmarks_data={"S":value}
            elif action=="calibration":
                if type(value) not in (int,float) or not math.isfinite(value) or value<=0:
                    raise Rejected("CALIBRATION")
                a.mm_per_pixel=value
                # Candidate scale only, never assert verified calibration.
                a.is_calibrated=False
                a.calibration_data={"lab_candidate":value}
            elif action=="method":
                if value not in ("LAB_METHOD_A","LAB_METHOD_B"): raise Rejected("METHOD")
                g["method"]=value
            else:
                raise Rejected("ACTION")
            # Do not silently re-approve stale values. This bench demonstrates
            # invalidation, not the actual scientific dependency/recompute engine.
            g["revision"]+=1
            g["dependent"]={"status":"NOT_COMPUTABLE","value":None}
            g["receipt"]={"status":"INVALIDATED","previous_revision":expected_revision}
            a.angles_data=payload
            after=digest(a)
            g["digest"]=after
            g["audit"].append(dict(actor=actor,action=action,from_revision=expected_revision,
                                  to_revision=g["revision"],before=before,after=after,
                                  at=datetime.now(timezone.utc).isoformat()))
            a.angles_data=copy.deepcopy(payload)
            db.flush()
            if fail_after_flush: raise Rejected("INJECTED")
            return g["revision"]
