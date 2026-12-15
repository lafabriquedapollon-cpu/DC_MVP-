"""D4 PARITY-03 isolated PDF provenance, no product mount or clinical authority."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from fastapi import HTTPException, Response
from cephalo_parity_v2_lab import app_for, build, Request, Blocked
from backend.services.generators.bilan_ortho_gen import BilanOrthoPDFGenerator

class LabProvenanceRenderer(BilanOrthoPDFGenerator):
    @staticmethod
    def _measurement_display(row):
        return dict(measurement_id=row["label"],value=row["display"],
                    availability_status=row["availability_status"],method=row["label"]+" V2",
                    source="LAB NON CLINIQUE",calibration="non requise")

def stage(tag, fields):
    # Explicit visible nonclinical records. Use bounded tokens so neither PDF
    # engine must split a single long digest or list of references.
    assert all(isinstance(v,str) and v and not any(c.isspace() for c in v) for v in fields.values())
    return dict(stage_id="LAB-"+tag,title="Provenance non clinique",presentation_state="LAB_ONLY",
                authoritative_status="NOT_CLINICAL",summary="D4BEGIN_"+tag+" "+
                " ".join(k+"="+v for k,v in fields.items())+" D4END_"+tag)

def render(engine,media,actor,request,folder,renderer):
    """Re-resolve persisted source for each request; no client projection accepted."""
    p=build(engine,media,actor,request)
    if p["status"]!="LAB_ONLY" or p["clinical_authority"] is not False:
        raise Blocked("AUTHORITY")
    s=p["scope"]
    records=[stage("SCOPE",dict(tenant=s["tenant"],patient=s["patient"],study=s["study"],
        case=s["case"],revision=str(s["revision"]),method=p["method"],plane=p["plane"] or "NONE",
        receipt=p["receipt_id"],contract=p["contract"],format=p["format"],clinical_authority="false")),
        stage("HASH",dict(source1=p["source_sha256"][:32],source2=p["source_sha256"][32:],
            binding1=p["binding_sha256"][:32],binding2=p["binding_sha256"][32:]))]
    for row in p["rows"]:
        fields=dict(method_id=row["method_id"],version=row["version"],unit=row["unit"],
            status=row["availability_status"],raw=repr(row["value"]),shown=row["display"].split()[0],
            ref_count=str(len(row["landmark_refs"])))
        fields.update({"ref"+str(i):r for i,r in enumerate(row["landmark_refs"])})
        records.append(stage(row["label"],fields))
    vm=SimpleNamespace(patient_nom="SYNTHETIC LAB NON CLINIQUE",patient_prenom="fixture",
        patient_age="0",cabinet_config={"qr_code_enabled":False},doctor_name="LAB",
        date_generation="2026-01-02",is_pre_bilan=True,validation_warnings=[])
    document=dict(contract_version="LAB_D4_PARITY_V1",document_state="INCOMPLETE",
        authority="LAB_ONLY_NO_CLINICAL_AUTHORITY",active_runtime_chain_verified=False,
        evidence_graph_present=False,clinical_validation_available=False,
        clinical_validation_reason="LAB NON CLINIQUE | "+p["method"]+" | "+(p["plane"] or "NONE"),
        patient_id=int(s["patient"]),analysis_id=int(s["study"]),analysis_revision=s["revision"],
        blocking_gates=["LAB NON CLINIQUE","CLINICAL_AUTHORITY_FALSE"],stages=records,
        measurements=p["rows"],protocol_profiles={})
    gen=LabProvenanceRenderer(str(folder))
    target=folder/(renderer+".pdf")
    if renderer=="weasyprint":gen._generate_weasyprint(vm,str(target),projection=document)
    elif renderer=="reportlab":gen._generate_reportlab(vm,str(target),projection=document)
    else:raise Blocked("RENDERER")
    return p,target.read_bytes()

def provenance_app(engine,media,actor,root):
    app=app_for(engine,media,actor)
    @app.post("/lab/pdf/{renderer}")
    def pdf(renderer:str,req:Request):
        if renderer not in ("weasyprint","reportlab"):
            raise HTTPException(404,detail="RENDERER")
        try:
            with TemporaryDirectory(prefix="provenance-pdf-",dir=root) as temp:
                p,raw=render(engine,media,actor,req,Path(temp),renderer)
        except Blocked as exc:
            raise HTTPException(409,detail=str(exc)) from exc
        except (ValueError,TypeError,KeyError,OverflowError) as exc:
            raise HTTPException(409,detail="MALFORMED") from exc
        return Response(raw,media_type="application/pdf",headers={
            "X-Lab-Revision":str(p["scope"]["revision"]),
            "X-Lab-Binding":p["binding_sha256"],
            "Cache-Control":"no-store",
        })
    return app
