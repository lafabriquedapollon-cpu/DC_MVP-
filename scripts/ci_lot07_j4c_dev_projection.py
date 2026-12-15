"""Exact product-model/SQLCipher/Media Core reader proof, NOT Desktop FUE."""
import copy
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import io
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME") == "true"
assert os.environ.get("ENVIRONMENT") == "lot07_dev_projection_rehearsal"

with tempfile.TemporaryDirectory(prefix="lot07-dev-v2-", dir=runner) as tmp:
    root = Path(tmp).resolve()
    assert root.parent == runner and not list(root.iterdir())
    media = root / "media"
    media.mkdir(mode=0o700)
    (root / "empty.env").touch(mode=0o600)
    os.environ.update(DC_LOT07_DEV_V2_ROOT=str(root), MEDIA_ROOT=str(media),
        DATABASE_URL="sqlite:///:memory:", DIGITALCROWN_ENV_FILE=str(root / "empty.env"),
        CABINET_MASTER_KEY_HEX=secrets.token_hex(32), SECRET_KEY=secrets.token_hex(32))
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from sqlalchemy.orm import Session
    from sqlcipher3 import dbapi2 as cipher
    from PIL import Image
    from backend import models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_ingestion import ingest_clinical_asset_bytes
    from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY, EVIDENCE_SCHEMA_VERSION
    from backend.services.cephalo_candidate_provenance_v2 import DEFAULT, ALTERNATE, VERSION, digest
    from backend.services.cephalo_dev_projection_v2 import SyntheticStudyBinding, project_dev_candidate

    # Service-level proof only: execute the exact canonical auth module, without
    # booting the unrelated router composition (vision, mobile, network services).
    # No substitute permission function, no fake package, no dependency override.
    auth_name = "backend.routers.auth"
    auth_path = ROOT / "backend" / "routers" / "auth.py"
    auth_raw = auth_path.read_bytes()
    from hashlib import sha1
    assert sha1(b"blob " + str(len(auth_raw)).encode() + b"\0" + auth_raw).hexdigest() == "65b5cfc4a426a426419e92b97ed546500aa90b79"
    assert auth_name not in sys.modules and "backend.routers" not in sys.modules
    spec = importlib.util.spec_from_file_location(auth_name, auth_path)
    assert spec is not None and spec.loader is not None
    auth = importlib.util.module_from_spec(spec)
    sys.modules[auth_name] = auth
    spec.loader.exec_module(auth)
    from backend.routers.auth import has_permission
    assert has_permission is auth.has_permission
    assert "backend.routers" not in sys.modules
    print("J4C_CANONICAL_AUTH_MODULE_EXACT_NO_ROUTER_BOOT", flush=True)

    path = root / "study.db"
    key = secrets.token_hex(32)
    def connect():
        c = cipher.connect(str(path))
        c.execute("PRAGMA key = '" + key + "'")
        c.execute("PRAGMA foreign_keys=ON")
        assert c.execute("PRAGMA cipher_version").fetchone()[0]
        return c
    engine = create_engine("sqlite://", module=cipher, creator=connect, poolclass=NullPool)
    models.Base.metadata.create_all(engine, tables=[models.User.__table__, models.Patient.__table__,
        models.CephaloAnalysis.__table__, ClinicalAsset.__table__])
    image_buf = io.BytesIO()
    Image.new("RGB", (1000, 1000), (22, 44, 66)).save(image_buf, format="PNG")
    raw = image_buf.getvalue()
    source_sha = sha256(raw).hexdigest()
    case = "SYNTHETIC-J4C"
    source_ref = "SRC1"
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    iso = "2026-01-01T00:00:00Z"

    with Session(engine) as db:
        u = models.User(email="owner@example.invalid", hashed_password="disabled-fixture", role=models.UserRole.DENTISTE)
        v = models.User(email="foreign@example.invalid", hashed_password="disabled-fixture", role=models.UserRole.DENTISTE)
        db.add_all([u,v]); db.flush()
        owner, foreign = u.id, v.id
        denied = models.User(email="denied@example.invalid", hashed_password="disabled-fixture",
            role=models.UserRole.DENTISTE, employer_id=owner, permissions={"cephalo":False})
        db.add(denied); db.flush(); denied_actor=denied.id
        assert has_permission(u, "cephalo") is True
        assert has_permission(denied, "cephalo") is False
        p = models.Patient(nom="SYNTHETIC", prenom="J4C", date_naissance=datetime(2000,1,1), sexe="M", employer_id=owner)
        db.add(p); db.flush(); patient=p.id
        asset = ingest_clinical_asset_bytes(db, employer_id=owner, patient_id=patient,
            asset_type="RADIOGRAPH", source_kind="IMPORT", content=raw,
            claimed_mime_type="image/png", source_ref=source_ref, media_root=media).asset
        aid = asset.id
        encrypted_path = media / asset.storage_key
        study = models.CephaloAnalysis(patient_id=patient, image_original_path="synthetic-not-read",
            landmarks_data={}, angles_data={})
        db.add(study); db.flush(); sid=study.id; db.commit()

    def fixture(method="STEINER", plane=None, *, omit=None, generic_po=False, mirror=False):
        corpus = json.loads((ROOT / ("lab/lot07_d4_steiner_goldset.json" if method=="STEINER"
                      else "lab/lot07_d4_tweed_goldset.json")).read_text())
        points = corpus["cases"][0]["input"]
        if method=="TWEED":
            points=points["landmarks"]
        scope = dict(tenant=str(owner), patient=str(patient), study=str(sid), case=case, revision=3)
        src = dict(evidence_id=source_ref, patient_id=patient, kind="lateral_ceph",
                   source_record_id="synthetic-not-read", recorded_at=iso, metadata={"case_id":case})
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
            a.angles_data={EVIDENCE_GRAPH_KEY:graph,"metrics":{"legacy":{"value":987654321}}}
            db.commit()
        return bind

    def invoke(binding, actor=owner, readonly=True):
        with Session(engine) as db:
            if readonly:
                db.connection().exec_driver_sql("PRAGMA query_only=ON")
            before=(sha256(path.read_bytes()).hexdigest(),sha256(encrypted_path.read_bytes()).hexdigest())
            result=project_dev_candidate(db,binding=binding,actor_id=actor,now=now)
            after=(sha256(path.read_bytes()).hexdigest(),sha256(encrypted_path.read_bytes()).hexdigest())
            assert before==after and not (db.new or db.dirty or db.deleted)
            return result

    class Gate(unittest.TestCase):
        def blocked(self, result, reason=None):
            self.assertEqual(result["status"],"BLOCKED",result)
            self.assertEqual(result["rows"],[])
            self.assertIs(result["clinical_authority"],False)
            self.assertIs(result["clinical_release"],False)
            if reason:self.assertEqual(result["reason"],reason)
        def positive(self,method,plane,expected,variant):
            b=fixture(method,plane)
            r=invoke(b)
            self.assertEqual(r["status"],"LAB_ONLY",r)
            self.assertEqual(r["variant"],variant)
            self.assertEqual(r["final_gate"],"OPEN")
            self.assertIs(r["clinical_authority"],False)
            self.assertIs(r["clinical_release"],False)
            self.assertIs(r["classification_authority"],False)
            self.assertEqual(r["source_sha256"],source_sha)
            self.assertEqual(r["graph_sha256"],b.graph_sha256)
            self.assertEqual(len(r["rows"]),3)
            for row in r["rows"]:
                label=row["method_id"].split("_")[-2]
                self.assertAlmostEqual(row["value"],expected[label],places=8)
                self.assertEqual(row["candidate_method_id"],"DC_DEV_"+variant+"_"+label+"_V2")
                self.assertEqual(row["plane"],plane)
                self.assertIs(row["classification_authority"],False)
                self.assertTrue(row["landmark_refs"])
            self.assertEqual(invoke(b),r)
        def test_steiner(self):
            self.positive("STEINER",None,dict(SNA=82,SNB=80,ANB=2),"STEINER_RAW")
        def test_tangent(self):
            self.positive("TWEED",DEFAULT,dict(FMA=25,IMPA=90,FMIA=65),"TWEED_TANGENT_ME")
        def test_go_me(self):
            self.positive("TWEED",ALTERNATE,dict(FMA=35,IMPA=80,FMIA=65),"TWEED_GO_ME")
        def test_no_fallback(self):
            self.blocked(invoke(fixture("TWEED",DEFAULT,omit="TangentPosterior")),"LANDMARK_UNQUALIFIED")
        def test_generic_po(self):
            self.blocked(invoke(fixture("TWEED",DEFAULT,generic_po=True)),"LANDMARK_UNQUALIFIED")
        def test_mirror(self):
            self.blocked(invoke(fixture(mirror=True)),"ORIENTATION_UNQUALIFIED")
        def test_stale(self):
            self.blocked(invoke(replace(fixture(),revision=2)),"STALE_GRAPH")
        def test_wrong_graph_digest(self):
            self.blocked(invoke(replace(fixture(),graph_sha256="0"*64)),"STALE_GRAPH")
        def test_foreign_actor(self):
            self.blocked(invoke(fixture(),actor=foreign),"BINDING_SCOPE")
        def test_cephalo_permission_denied(self):
            self.blocked(invoke(replace(fixture(),actor=denied_actor),actor=denied_actor),"ACTOR_DENIED")
        def test_wrong_tenant(self):
            self.blocked(invoke(replace(fixture(),tenant=foreign)),"ACTOR_DENIED")
        def test_wrong_receipt(self):
            b=fixture();r=json.loads(b.receipt_json);r["binding_sha256"]="0"*64
            self.blocked(invoke(replace(b,receipt_json=json.dumps(r))),"RECEIPT_BINDING")
        def test_wrong_media_digest(self):
            self.blocked(invoke(replace(fixture(),source_sha256="0"*64)),"ASSET_SCOPE")
        def test_tampered_encrypted_media(self):
            b=fixture();before=encrypted_path.read_bytes()
            try:
                altered=bytearray(before);altered[-1]^=1;encrypted_path.write_bytes(altered)
                self.blocked(invoke(b))
            finally:
                encrypted_path.write_bytes(before)
        def test_requires_query_only(self):
            self.blocked(invoke(fixture(),readonly=False),"DEV_SCOPE_BLOCKED")
        def test_disabled(self):
            b=fixture();saved=os.environ.pop("DC_LOT07_DEV_V2_ROOT")
            try:self.blocked(invoke(b),"DEV_SCOPE_BLOCKED")
            finally:os.environ["DC_LOT07_DEV_V2_ROOT"]=saved
        def test_no_dict_binding(self):
            self.blocked(invoke({"actor":owner}),"BINDING_SCOPE")
        def test_plane_explicit(self):
            self.blocked(invoke(replace(fixture("TWEED",DEFAULT),plane=None)),"METHOD_PLANE")
        def test_inactive_actor(self):
            b=fixture()
            with Session(engine) as db:
                u=db.get(models.User,owner);u.is_suspended=True;db.commit()
            try:self.blocked(invoke(b),"ACTOR_DENIED")
            finally:
                with Session(engine) as db:
                    u=db.get(models.User,owner);u.is_suspended=False;db.commit()

    try:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
        assert result.wasSuccessful() and result.testsRun==19, "J4C candidate qualification incomplete"
        print("J4C_DEV_TYPED_SQLCIPHER_MEDIA_PASS 19 clinical=false desktop=false",flush=True)
    finally:
        engine.dispose()
