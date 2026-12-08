"""D4 parity candidate. Dedicated LAB only; never mounted by product."""
from decimal import Decimal, ROUND_HALF_UP
import copy
import math
from datetime import datetime, timezone
from cephalo_provenance_v2_lab import project_lab, digest, DEFAULT, ALTERNATE, VERSION
from backend import models
from backend.models_media_core import ClinicalAsset
from backend.services.clinical_asset_storage import read_clinical_asset_bytes,ClinicalAssetStorageError
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

KEY="lab_parity_v2"
FORMAT="LAB_DECIMAL_1_HALF_UP_V1"
class Blocked(Exception): pass

def display(v):
    if type(v) not in (float,int) or not math.isfinite(v):raise Blocked("INVALID_VALUE")
    d=Decimal(str(v)).quantize(Decimal("0.1"),rounding=ROUND_HALF_UP)
    if d==0:d=abs(d)
    return format(d,".1f").replace(".",",")

class Request(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    patient:StrictInt
    study:StrictInt
    revision:StrictInt
    binding_sha256:StrictStr
    method:StrictStr
    plane:StrictStr|None=None

def build(engine,media,actor,req):
    with Session(engine) as db:
        u=db.get(models.User,actor)
        p=db.get(models.Patient,req.patient)
        a=db.get(models.CephaloAnalysis,req.study)
        if u is None or not u.is_active or u.is_suspended or u.is_archived or u.role!=models.UserRole.DENTISTE or u.approval_status!=models.ApprovalStatus.APPROVED.value:
            raise Blocked("ACTOR")
        tenant=u.get_employer_id()
        if p is None or p.employer_id!=tenant or p.deleted_at is not None or a is None or a.patient_id!=p.id:
            raise Blocked("SCOPE")
        entry=(a.angles_data or {}).get(KEY)
        if not isinstance(entry,dict):raise Blocked("MISSING")
        scope=dict(tenant=str(tenant),patient=str(p.id),study=str(a.id),case="LAB",revision=req.revision)
        snapshot=entry["snapshot"]
        if snapshot["scope"]!=scope:raise Blocked("STALE")
        if entry["method"]!=req.method or entry["plane"]!=req.plane:raise Blocked("METHOD_PLANE")
        if snapshot["receipt"]["binding_sha256"]!=req.binding_sha256:raise Blocked("DIGEST")
        asset=db.get(ClinicalAsset,entry["asset_id"])
        if (asset is None or asset.employer_id!=tenant or asset.patient_id!=p.id
            or asset.asset_type!="RADIOGRAPH" or asset.mime_type!="image/png"
            or asset.parent_asset_id is not None or str(asset.id)!=snapshot["source"]["asset_id"]
            or asset.sha256!=snapshot["source"]["sha256"]):
            raise Blocked("SOURCE")
        try:raw=read_clinical_asset_bytes(db,employer_id=tenant,patient_id=p.id,asset_id=asset.id,media_root=media)
        except ClinicalAssetStorageError as exc:raise Blocked("SOURCE") from exc
        principal=dict(tenant=str(tenant),actor=str(actor),role="DENTISTE",active=True,cephalo_allowed=True,patient_allowed=True)
        q=dict(scope=scope,method=req.method,plane=req.plane,receipt_id=snapshot["receipt"]["id"])
        result=project_lab(q,snapshot,raw,principal,datetime(2026,1,2,tzinfo=timezone.utc))
        if result["status"]!="LAB_ONLY":raise Blocked(result["reason"])
        rows=[]
        expected={"STEINER":{"ANB","SNA","SNB"},"TWEED":{"FMA","IMPA","FMIA"}}[req.method]
        for row in result["measurements"]:
            label=row["method_id"].split("_")[-2]
            if label not in expected or row["method_id"]!="DC_LAB_"+req.method+"_"+label+"_V2" or row["version"]!=VERSION or row["unit"]!="deg" or not row["landmark_refs"]:
                raise Blocked("ROW")
            expected.remove(label)
            rows.append(dict(**row,label=label,availability_status="AVAILABLE",display=display(row["value"])+" deg"))
        if expected:raise Blocked("ROW")
        return dict(contract="LAB_D4_PARITY_V1",format=FORMAT,clinical_authority=False,status="LAB_ONLY",
            scope=result["scope"],method=result["method"],plane=result["plane"],source_sha256=result["source_sha256"],
            binding_sha256=result["binding_sha256"],receipt_id=result["receipt_id"],rows=rows)

HTML="""<!doctype html><html lang="fr"><meta charset="utf-8"><title>D4 LAB</title>
<h1>LAB NON CLINIQUE</h1><p id="state">Chargement</p><p id="identity"></p>
<table><thead><tr><th>Mesure</th><th>Valeur</th><th>Méthode</th><th>Version</th><th>Statut</th></tr></thead><tbody id="rows"></tbody></table>
<script>
async function load(){
 const req=JSON.parse(new URLSearchParams(location.search).get('request'));
 const response=await fetch('/lab/projection',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(req)});
 const data=await response.json();
 const tbody=document.getElementById('rows');tbody.replaceChildren();
 if(!response.ok || data.clinical_authority!==false || data.status!=='LAB_ONLY'){
  document.getElementById('state').textContent='BLOCKED';return;
 }
 if(data.scope.patient!==String(req.patient)||data.scope.study!==String(req.study)||data.scope.revision!==req.revision||data.binding_sha256!==req.binding_sha256||data.method!==req.method||data.plane!==req.plane){
  document.getElementById('state').textContent='BLOCKED';return;
 }
 document.getElementById('identity').textContent=[data.scope.tenant,data.scope.patient,data.scope.study,data.scope.case,data.scope.revision,data.binding_sha256,data.source_sha256,data.method,data.plane??'NONE'].join(' | ');
 for(const row of data.rows){
  const tr=document.createElement('tr');
  for(const item of [row.label,row.display,row.method_id,row.version,row.availability_status]){
   const td=document.createElement('td');td.textContent=item;tr.append(td);
  }
  tbody.append(tr);
 }
 document.getElementById('state').textContent='LAB_ONLY';
}
load().catch(()=>{document.getElementById('rows').replaceChildren();document.getElementById('state').textContent='BLOCKED';});
</script></html>"""

def app_for(engine,media,actor):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    @app.get("/lab",response_class=HTMLResponse)
    def ui():return HTML
    @app.post("/lab/projection")
    def api(req:Request):
        try:return build(engine,media,actor,req)
        except Blocked as exc:raise HTTPException(409,detail=str(exc)) from exc
        except (ValueError,TypeError,KeyError,OverflowError) as exc:raise HTTPException(409,detail="MALFORMED") from exc
    return app

def render_lab_pdf(projection,folder,renderer):
    """Use real renderer via explicitly nonclinical adapter, not product route.
    No V1 protocol rows or fake typed runtime authority supplied."""
    from types import SimpleNamespace
    from backend.services.generators.bilan_ortho_gen import BilanOrthoPDFGenerator
    class LabRenderer(BilanOrthoPDFGenerator):
        @staticmethod
        def _measurement_display(row):
            # Existing renderers use shared context; only LAB format/labels override.
            return dict(measurement_id=row["label"],value=row["display"],
                        availability_status="LAB_ONLY",method=row["label"]+" V2",
                        source="LAB NON CLINIQUE",calibration="non requise")
    scope=projection["scope"]
    assert projection["clinical_authority"] is False and projection["status"]=="LAB_ONLY"
    vm=SimpleNamespace(patient_nom="SYNTHETIC LAB NON CLINIQUE",patient_prenom="fixture",
        patient_age="0",cabinet_config={"qr_code_enabled":False},doctor_name="LAB",
        date_generation="2026-01-02",is_pre_bilan=True,validation_warnings=[])
    document=dict(contract_version="LAB_D4_PARITY_V1",document_state="INCOMPLETE",
        authority="LAB_ONLY_NO_CLINICAL_AUTHORITY",active_runtime_chain_verified=False,
        evidence_graph_present=False,clinical_validation_available=False,
        clinical_validation_reason="LAB NON CLINIQUE | "+projection["method"]+" | "+(projection["plane"] or "NONE"),
        patient_id=int(scope["patient"]),analysis_id=int(scope["study"]),analysis_revision=scope["revision"],
        blocking_gates=["LAB NON CLINIQUE","CLINICAL_AUTHORITY_FALSE"],stages=[],
        measurements=projection["rows"],protocol_profiles={})
    gen=LabRenderer(str(folder))
    # Do not let generate() silently fallback: explicitly exercise each engine.
    target=folder/(renderer+".pdf")
    if renderer=="weasyprint":gen._generate_weasyprint(vm,str(target),projection=document)
    elif renderer=="reportlab":gen._generate_reportlab(vm,str(target),projection=document)
    else:raise ValueError("renderer")
    return target
