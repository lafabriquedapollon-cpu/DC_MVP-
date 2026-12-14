"""Extend the existing full Desktop SQLCipher rehearsal, using J4-C fixture geometry.

No new app, dependency overrides, clinical authority, patient data or package.
The CI workflow provides a private temp root and a loopback-only OS namespace.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ENV = "lot07_dev_projection_rehearsal"


def guard():
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    assert os.environ.get("DC_LOT07_DESKTOP_REHEARSAL") == "true"
    assert os.environ.get("DC_LOT07_J4D_ISOLATED_REHEARSAL") == "true"
    assert os.environ.get("ENVIRONMENT") == ENV
    root = Path(os.environ["DC_LOT07_DEV_V2_ROOT"])
    assert root.resolve(strict=True) == root and root.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert root.name.startswith("lot07-dev-v2-") and root.stat().st_mode & 0o077 == 0
    assert os.environ.get("DATABASE_URL") == f"sqlite:///{root / 'study.db'}"
    assert os.environ.get("MEDIA_ROOT") == str(root / "media")
    assert not (ROOT / "backend" / ".env").exists()
    assert not (ROOT / "backend" / ".env.local").exists()
    assert not (ROOT / "backend" / "ai_models").exists()
    from backend.core.runtime_safety import REHEARSAL_MIGRATION_ONLY, assert_runtime_startup_allowed
    from backend.config import settings
    assert assert_runtime_startup_allowed(settings) == REHEARSAL_MIGRATION_ONLY
    return root


def snapshot(root):
    from sqlcipher3 import dbapi2 as cipher
    from backend.core.key_material import sqlcipher_passphrase
    with cipher.connect(str(root / "study.db")) as conn:
        key = sqlcipher_passphrase()
        conn.execute("PRAGMA key = '" + key.replace("'", "''") + "'")
        assert conn.execute("PRAGMA cipher_version").fetchone()[0]
        conn.execute("PRAGMA query_only=ON")
        assert conn.execute("PRAGMA query_only").fetchone() == (1,)
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        tables = {}
        for table in ("patients", "dossiers_cliniques", "cephalo_analyses", "clinical_assets", "document_archives"):
            rows = conn.execute("SELECT * FROM " + table + " ORDER BY id").fetchall()
            tables[table] = hashlib.sha256(json.dumps(rows, default=str, sort_keys=True).encode()).hexdigest()
        tables["media"] = {str(p.relative_to(root / "media")): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in sorted((root / "media").rglob("*")) if p.is_file()}
        return tables


def provision(root):
    from backend.core.media_paths import get_media_root
    assert get_media_root() == root / "media"
    print("J4D_MEDIA_ROOT_GUARD_PASS", flush=True)
    from backend.main import app
    from backend import database, models
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
    from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
    from sqlalchemy import text, select, func
    from sqlalchemy.orm import Session
    from PIL import Image
    from hashlib import sha256
    from backend.services.clinical_asset_ingestion import ingest_clinical_asset_bytes
    from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY, EVIDENCE_SCHEMA_VERSION
    from backend.schemas.cephalo_evidence import LandmarkEvidence, AvailabilityStatus
    from backend.schemas.clinical import CephaloAnalysisResult
    from backend.services.cephalo_construction_evidence_adapter import materialize_craniom_constructions
    from backend.services.cephalo_measurement_adapter import (
        adapt_craniom_measurements, CRANIOM_LINEAR_CONSTRUCTION_DEFINITIONS)
    from backend.services.cephalo_runtime_chain import project_runtime_chain_read_path
    from backend.services.cephalo_typed_read import CephaloTypedReadError, CRANIOM_TYPED_READ_FIELDS
    from backend.services.cephalo_candidate_provenance_v2 import DEFAULT, ALTERNATE, VERSION, digest
    from backend.services.cephalo_dev_projection_v2 import SyntheticStudyBinding
    from backend.routers.auth import has_permission
    assert app is not None and database.engine.dialect.driver == "pysqlcipher"
    register_operator_baseline_metadata(models.Base.metadata)
    with database.engine.begin() as conn:
        assert conn.execute(text("PRAGMA cipher_version")).scalar()
        assert bootstrap_empty_sqlite_to_head(conn, models.Base.metadata, [CURRENT_ALEMBIC_HEAD])
    assert_database_at_current_head(database.engine)
    engine = database.engine
    media = root / "media"
    iso = "2026-01-01T00:00:00Z"
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(models.User)) == 0
        assert db.scalar(select(func.count()).select_from(models.Patient)) == 0
        password_hash = database.pwd_context.hash(os.environ["DC_SYNTH_PASSWORD"])
        u = models.User(email="j4d-owner@example.com", hashed_password=password_hash,
            role=models.UserRole.DENTISTE, is_active=True, is_licensed=True, nom_complet="CI Synthetic Owner")
        v = models.User(email="j4d-other@example.com", hashed_password=password_hash,
            role=models.UserRole.DENTISTE, is_active=True, is_licensed=True, nom_complet="CI Synthetic Other")
        db.add_all([u,v]); db.flush()
        owner, foreign = u.id, v.id
        denied = models.User(email="j4d-denied@example.com", hashed_password=password_hash,
            role=models.UserRole.DENTISTE, is_active=True, is_licensed=True, employer_id=owner,
            permissions={"cephalo":False,"patients":True}, nom_complet="CI Synthetic Restricted")
        db.add(denied); db.flush()
        assert has_permission(u,"cephalo") and not has_permission(denied,"cephalo")
        for user in (u,v):
            db.add(models.CabinetConfig(owner_id=user.id, is_initialized=True,
                nom_cabinet="CI SYNTHETIC CABINET", nom_praticien="CI SYNTHETIC OWNER"))
        p = models.Patient(nom="CI-SYNTHETIC", prenom="J4D", date_naissance=datetime(2000,1,1),
                           sexe="M", employer_id=owner)
        db.add(p); db.flush(); patient=p.id
        # Mirror the canonical patient-creation contract for an existing
        # synthetic orthodontic case; never call a clinical activation route.
        db.add(models.DossierClinique(patient_id=patient,is_ortho_active=True))
        db.commit()

    def fixture(method, plane, *, omit=None, generic_po=False, mirror=False):
        corpus = json.loads((ROOT / ("lab/lot07_d4_steiner_goldset.json" if method=="STEINER"
                      else "lab/lot07_d4_tweed_goldset.json")).read_text())
        points = corpus["cases"][0]["input"]
        if method=="TWEED":
            points=points["landmarks"]
        scope = dict(tenant=str(owner), patient=str(patient), study=str(sid), case=case, revision=3)
        src = dict(evidence_id=source_ref, patient_id=patient, kind="lateral_ceph",
                   source_record_id=source_path, recorded_at=iso, metadata={"case_id":case})
        orientation = dict(evidence_id="ORI1", source_image_ref=source_ref,
            anterior_x=1.0, anterior_y=0.0, superior_x=0.0, superior_y=-1.0,
            is_mirrored=mirror, origin="MANUAL_VERIFIED", provenance_ref=source_ref,
            validated_by=str(owner), validated_at=iso, evidence_refs=[source_ref])
        lms=[]
        for k,p in points.items():
            if k==omit:
                continue
            identity = "Po_anatomic" if k=="Po" and not generic_po else k
            lms.append(dict(evidence_id="REF:"+identity,landmark_id=identity,
                x=float(p[0]+200),y=float(p[1]+200),source_image_ref=source_ref,
                origin="MANUAL",evidence_refs=[source_ref],evidence_status="OBSERVED"))
        graph = dict(schema_version=EVIDENCE_SCHEMA_VERSION, case_id=case, revision=3,
            sources=[src],landmarks=lms,image_orientations=[orientation],
            current_landmark_refs=[lm["evidence_id"] for lm in lms])
        # R12's canonical GET rejects this sparse candidate-only graph. Prove
        # the existing clinical guard still rejects it before enriching the
        # synthetic fixture using the actual versioned CRANIOM adapters.
        try:
            project_runtime_chain_read_path({EVIDENCE_GRAPH_KEY:graph},patient_id=patient)
        except CephaloTypedReadError as exc:
            assert str(exc).startswith("Typed CRANIOM read authority is incomplete:")
        else:
            raise AssertionError("J4D_SPARSE_GRAPH_MUST_BE_REFUSED")
        typed={lm["landmark_id"]:LandmarkEvidence.model_validate(lm) for lm in lms}
        all_constructions=materialize_craniom_constructions(
            typed,construction_namespace=f"construction:{case}:r3")
        constructions={key:all_constructions[key] for key in CRANIOM_LINEAR_CONSTRUCTION_DEFINITIONS}
        # No metric calibration exists in this fixture. The real adapter must
        # produce NOT_COMPUTABLE, never a fabricated linear measurement.
        result=CephaloAnalysisResult.model_validate(dict(
            analysis_metadata=dict(cohort="SYNTHETIC",pixel_ratio=None),
            metrics={},visual_debug={},t1_projection={},t2_projection={},clinical_data={}))
        measurements=adapt_craniom_measurements(result,
            measurement_namespace=f"measurement:{case}:r3",
            constructions=constructions,calibration_ref=None)
        assert len(measurements)==4
        assert all(m.availability_status==AvailabilityStatus.NOT_COMPUTABLE and
                   m.value is None and m.calibration_ref is None for m in measurements)
        graph["constructions"]=[c.model_dump(mode="json") for c in constructions.values()]
        graph["measurements"]=[m.model_dump(mode="json") for m in measurements]
        projected=project_runtime_chain_read_path({EVIDENCE_GRAPH_KEY:graph},patient_id=patient)
        scientific=projected["scientific_read_path"]
        assert scientific["authority"]=="EVIDENCE_GRAPH_V1" and scientific["active_chain"]=="VERIFIED"
        assert scientific["revision"]==graph["revision"]
        for field in CRANIOM_TYPED_READ_FIELDS:
            row=projected["metrics"]["analyse_osseuse"][field]
            assert row["valeur"] is None and row["availability_status"]=="NOT_COMPUTABLE"
        print("J4D_CANONICAL_FIXTURE_CONTRACT_PASS",flush=True)
        source = dict(asset_id=str(aid),source_ref=source_ref,scope=scope.copy(),
            sha256=source_sha,byte_size=len(raw),width=1000,height=1000,
            frame="ORIGINAL_PIXELS",isotropy="VERIFIED_ISOTROPIC")
        orient = dict(ref="ORI1",source_ref=source_ref,source_sha256=source_sha,
            scope=scope.copy(),axes="ANTERIOR_RIGHT_Y_DOWN",mirrored=False,origin="MANUAL_VERIFIED")
        needed = ("S","N","A","B") if method=="STEINER" else (
            "Po_anatomic","Or","Me","L1_apex","L1_incisal","TangentPosterior" if plane==DEFAULT else "Go")
        active=[dict(ref=lm["evidence_id"],id="Po" if lm["landmark_id"]=="Po_anatomic" else lm["landmark_id"],
            source_ref=source_ref,source_sha256=source_sha,scope=scope.copy(),xy=[lm["x"],lm["y"]],origin="MANUAL")
            for lm in lms if lm["landmark_id"] in needed]
        bound=digest(dict(version=VERSION,scope=scope,source=source,orientation=orient,
            active=sorted(active,key=lambda r:r["id"]),method=method,plane=plane))
        receipt=dict(id="R1",actor=str(owner),scope=scope.copy(),action="VALIDATE_LAB_GEOMETRY",
            binding_sha256=bound,before_sha256="0"*64,after_sha256=bound,validated_at=iso,state="ACTIVE")
        bind=SyntheticStudyBinding(owner,owner,patient,sid,case,3,aid,source_ref,source_sha,
            digest(graph),1000,1000,method,plane,json.dumps(receipt))
        with Session(engine) as db:
            a=db.get(models.CephaloAnalysis,sid)
            a.angles_data={EVIDENCE_GRAPH_KEY:graph}
            a.landmarks_data=[dict(id=lm["landmark_id"], x=lm["x"], y=lm["y"], isAdjusted=True) for lm in lms]
            db.commit()
        return bind


    bindings = []
    cases = []
    variants = [
        ("STEINER", None, "STEINER_RAW", {"SNA":82,"SNB":80,"ANB":2}),
        ("TWEED", DEFAULT, "TWEED_TANGENT_ME", {"FMA":25,"IMPA":90,"FMIA":65}),
        ("TWEED", ALTERNATE, "TWEED_GO_ME", {"FMA":35,"IMPA":80,"FMIA":65}),
    ]
    for index, (method, plane, variant, expected) in enumerate(variants, 1):
        case = "SYNTHETIC-J4D-" + str(index)
        source_ref = "SRC" + str(index)
        image_buf = io.BytesIO()
        Image.new("RGB", (1000,1000), (22+index,44,66)).save(image_buf,format="PNG")
        raw = image_buf.getvalue()
        source_sha = sha256(raw).hexdigest()
        with Session(engine) as db:
            asset = ingest_clinical_asset_bytes(db, employer_id=owner, patient_id=patient,
                asset_type="RADIOGRAPH",source_kind="IMPORT",content=raw,
                claimed_mime_type="image/png",source_ref=source_ref,media_root=media).asset
            aid = asset.id
            study = models.CephaloAnalysis(patient_id=patient,image_original_path="synthetic-pending",
                landmarks_data=[],angles_data={})
            db.add(study); db.flush(); sid=study.id
            source_path = f"api/ia/analyses/{sid}/dev-candidate-v2/source"
            study.image_original_path = source_path
            db.commit()
        binding = fixture(method,plane)
        bindings.append(binding)
        cases.append({"study":sid,"patient":patient,"revision":3,"variant":variant,
                      "expected":expected})
    engine.dispose()
    try:
        with sqlite3.connect(root / "study.db") as plain:
            plain.execute("SELECT name FROM sqlite_master").fetchall()
    except sqlite3.DatabaseError:
        pass
    else:
        raise RuntimeError("J4D_PLAINTEXT_REFUSED")
    (root / "cases.json").write_text(json.dumps(cases))
    (root / "before.json").write_text(json.dumps(snapshot(root),sort_keys=True))
    print("J4D_REAL_SQLCIPHER_BASELINE_AND_FIXTURES_PASS",flush=True)
    return app, tuple(bindings)


def check_pdf(content, dto):
    import fitz
    with fitz.open(stream=content,filetype="pdf") as document:
        assert len(document)==1
        text=document[0].get_text()
        for value in (dto["notice"],dto["variant"],dto["presentation_sha256"],
                      dto["graph_sha256"],dto["source_sha256"]):
            assert value in text
        for row in dto["rows"]:
            assert row["label"]+" : "+row["display"] in text
            assert row["candidate_method_id"] in text
        assert "987654321" not in text


def http_checks(root):
    import httpx
    base="http://127.0.0.1:8008"
    cases=json.loads((root/"cases.json").read_text())
    first=cases[0]
    path=lambda c:f"/api/ia/analyses/{c['study']}/dev-candidate-v2"
    params=lambda c:dict(expected_patient=c["patient"],expected_revision=c["revision"])
    password=os.environ["DC_SYNTH_PASSWORD"]
    def login(client, label):
        assert client.post("/api/auth/login",data={"username":f"j4d-{label}@example.com",
                                                  "password":password}).status_code==200
    def enroll(client):
        r=client.post("/api/workstation/enroll",json={"accountPassword":password})
        assert r.status_code==200 and client.cookies.get("dc_workstation")
    with httpx.Client(base_url=base,trust_env=False,timeout=30) as owner, \
         httpx.Client(base_url=base,trust_env=False,timeout=30) as foreign, \
         httpx.Client(base_url=base,trust_env=False,timeout=30) as denied:
        def require_status(response, expected, case):
            # Safe diagnostics: fixed case label + numeric status only, never body or cookies.
            print("J4D_HTTP_STATUS",case,response.status_code,flush=True)
            assert response.status_code == expected
        require_status(owner.get(path(first),params=params(first)),401,"anonymous")
        login(owner,"owner")
        # The canonical Station contract permits initial access before any
        # workstation exists. Enroll first, then exercise actual refusal states.
        enroll(owner)
        pin=os.environ["DC_SYNTH_PIN"]
        require_status(owner.post("/api/workstation/owner-pin",json={"accountPassword":password,"newPin":pin}),200,"owner-pin")
        with httpx.Client(base_url=base,trust_env=False,timeout=30) as unregistered:
            login(unregistered,"owner")
            require_status(unregistered.get(path(first),params=params(first)),423,"missing-workstation")
        require_status(owner.post("/api/workstation/mode",json={"mode":"station","ownerPin":pin}),200,"station-mode")
        require_status(owner.get(path(first),params=params(first)),423,"station-locked")
        require_status(owner.post("/api/workstation/mode",json={"mode":"cabinet","ownerPin":pin}),200,"cabinet-mode")
        login(foreign,"other");enroll(foreign)
        assert foreign.get(path(first),params=params(first)).status_code in (403,404)
        login(denied,"denied")
        # Same tenant's legitimately enrolled workstation; not a forged token.
        denied.cookies.set("dc_workstation",owner.cookies.get("dc_workstation"))
        assert denied.get("/api/workstation/bootstrap").status_code==200
        assert denied.get(path(first),params=params(first)).status_code==403
        print("J4D_REAL_HTTP_AUTH_STATION_TENANT_PERMISSION_PASS",flush=True)
        profile=owner.get(f"/api/patients/{first['patient']}")
        require_status(profile,200,"synthetic-patient-profile")
        data=profile.json()
        assert data["id"]==first["patient"]
        assert data["dossier"]["is_ortho_active"] is True
        print("J4D_SYNTHETIC_ORTHO_DOSSIER_PASS",flush=True)
        # Fail early on the exact canonical read used by history selection.
        # Classify only a fixed known public error, never emit response bodies.
        for c in cases:
            detail=owner.get(f"/api/ia/analyses/{c['study']}")
            detail_tag="OK" if detail.status_code==200 else "OTHER"
            if detail.status_code==409:
                try:
                    if detail.json().get("detail")=="Agenda occupé par une autre opération. Vérifiez le rendez-vous avant de réessayer.":
                        detail_tag="DB_BUSY"
                except (ValueError, AttributeError):
                    pass
            print("J4D_CANONICAL_DETAIL_STATUS",c["variant"],detail.status_code,detail_tag,flush=True)
            assert detail.status_code==200
            canonical=detail.json()
            assert canonical["id"]==c["study"]
            assert canonical["angles_data"]["_evidence_graph_v1"]["revision"]==c["revision"]
            scientific=canonical["angles_data"]["scientific_read_path"]
            assert scientific["authority"]=="EVIDENCE_GRAPH_V1"
            assert scientific["active_chain"]=="VERIFIED" and scientific["revision"]==c["revision"]
        for c in cases:
            response=owner.get(path(c),params=params(c))
            assert response.status_code==200 and response.headers.get("cache-control")=="no-store"
            dto=response.json()
            assert dto["variant"]==c["variant"] and dto["scope"]["study"]==str(c["study"])
            assert dto["scope"]["patient"]==str(c["patient"]) and dto["scope"]["revision"]==3
            assert dto["clinical_authority"] is False and dto["clinical_release"] is False
            assert dto["classification_authority"] is False and dto["archive_permitted"] is False
            assert len(dto["rows"])==3
            for row in dto["rows"]:
                assert abs(row["value"]-c["expected"][row["label"]])<1e-8
            source=owner.get(path(c)+"/source")
            assert source.status_code==200 and hashlib.sha256(source.content).hexdigest()==dto["source_sha256"]
            pdf_params={**params(c),"expected_variant":c["variant"],"expected_digest":dto["presentation_sha256"]}
            result=owner.get(path(c)+"/pdf",params=pdf_params)
            assert result.status_code==200 and result.headers.get("cache-control")=="no-store"
            assert result.headers["x-dc-candidate-sha256"]==dto["presentation_sha256"]
            check_pdf(result.content,dto)
            assert owner.get(path(c),params={**params(c),"expected_revision":2}).status_code==409
            assert owner.get(path(c),params={**params(c),"expected_patient":c["patient"]+100}).status_code==404
            assert owner.get(path(c),params={**params(c),"coordinates":"client"}).status_code==400
            assert owner.get(path(c)+"/pdf",params={**pdf_params,"expected_variant":"wrong"}).status_code==409
            assert owner.get(path(c)+"/pdf",params={**pdf_params,"expected_digest":"0"*64}).status_code==409
            assert owner.post(path(c)+"/pdf",json={"archive":True}).status_code in (404,405)
            (root / ("api-"+str(c["study"])+".json")).write_text(json.dumps(dto))
        print("J4D_HTTP_PDF_THREE_VARIANTS_NEGATIVES_PASS",flush=True)


def main():
    root=guard()
    stage=sys.argv[1:]
    if stage==["serve"]:
        assert not (root/"study.db").exists()
        app,bindings=provision(root)
        from backend.services.cephalo_dev_desktop_v2 import mount_dev_candidate
        import uvicorn
        reader=mount_dev_candidate(app,bindings)
        # Diagnostic only: no retry, transaction, SQL text or parameter logging.
        from sqlalchemy import event
        from backend import database
        def classify_db_error(ctx):
            error=ctx.original_exception
            code=getattr(error,"sqlite_errorcode",None)
            reason=str(error).lower()
            if "locked" in reason or "busy" in reason:
                safe_code=code if isinstance(code,int) else -1
                print("J4D_SQL_BUSY_DIAGNOSTIC",safe_code,flush=True)
        event.listen(database.engine,"handle_error",classify_db_error)
        event.listen(reader,"handle_error",classify_db_error)
        try:
            uvicorn.run(app,host="127.0.0.1",port=8008,lifespan="on",
                        proxy_headers=False,access_log=False,log_level="warning",
                        timeout_graceful_shutdown=10)
        finally:
            reader.dispose()
    elif stage==["http"]:
        http_checks(root)
    elif stage==["verify"]:
        cases=json.loads((root/"cases.json").read_text())
        for c in cases:
            dto=json.loads((root/("api-"+str(c["study"])+".json")).read_text())
            check_pdf((root/("browser-"+str(c["study"])+".pdf")).read_bytes(),dto)
        assert snapshot(root)==json.loads((root/"before.json").read_text())
        print("J4D_INDEPENDENT_SQLCIPHER_MEDIA_NONMUTATION_AND_BROWSER_PDF_PASS",flush=True)
    else:
        raise RuntimeError("J4D_UNKNOWN_STAGE")


if __name__=="__main__":
    try:
        main()
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            if Path(frame.filename).name in {"ci_lot07_j4d_desktop.py","cephalo_dev_desktop_v2.py",
                    "main.py","media_paths.py","runtime_safety.py","env_loader.py","database.py",
                    "schema_runtime.py","sqlite_alembic_baseline.py","operator_baseline_metadata.py",
                    "workstation_mode.py","auth.py","clinical_asset_ingestion.py"}:
                print("J4D_SAFE_FRAME",Path(frame.filename).name,frame.lineno,flush=True)
        if isinstance(exc, RuntimeError) and str(exc) == "Unsafe MEDIA_ROOT for rehearsal":
            print("J4D_MEDIA_ROOT_GUARD_REFUSED",flush=True)
        print("J4D_FAILURE",type(exc).__name__,flush=True)
        raise SystemExit(1) from None
