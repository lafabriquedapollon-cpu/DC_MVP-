"""Actual SQLCipher + Media Core, synthetic pixels and binding fixtures only."""
import copy
import hashlib
import io
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
assert os.environ.get("GITHUB_ACTIONS")=="true", "CI only"
assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
assert os.environ.get("ENVIRONMENT")=="lot07_source_rehearsal"
assert os.environ.get("RUNNER_TEMP")
runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
# Never use an app DB, credentials, or default media location.
with tempfile.TemporaryDirectory(prefix="lot07-source-rehearsal-",dir=runner) as tmp:
    root=Path(tmp).resolve()
    assert root.parent==runner and not list(root.iterdir())
    media=root/"media";media.mkdir()
    os.environ["MEDIA_ROOT"]=str(media)
    os.environ["CABINET_MASTER_KEY_HEX"]=secrets.token_hex(32)
    os.environ["SECRET_KEY"]=secrets.token_hex(32)
    os.environ["DATABASE_URL"]="sqlite:///:memory:" # no application engine used
    os.environ["DIGITALCROWN_ENV_FILE"]=str(root/"empty.env")
    (root/"empty.env").touch()
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    from PIL import Image
    from backend import models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_ingestion import ingest_clinical_asset_bytes, ClinicalAssetIngestionError
    from backend.services.clinical_asset_storage import read_clinical_asset_bytes, ClinicalAssetStorageError
    from backend.services.clinical_asset_service import ClinicalAssetInvariantError
    from backend.schemas.cephalo_evidence import SourceEvidence
    from cephalo_source_v2_lab import resolve_lab_source, SourceBlocked

    dbpath=root/"lab.db"
    key=secrets.token_hex(32)
    def connect():
        c=cipher.connect(str(dbpath))
        c.execute("PRAGMA key = '"+key+"'")
        c.execute("PRAGMA foreign_keys=ON")
        assert c.execute("PRAGMA cipher_version").fetchone()[0]
        assert c.execute("PRAGMA foreign_keys").fetchone()==(1,)
        return c
    engine=create_engine("sqlite://",module=cipher,creator=connect,poolclass=NullPool)
    tables=[models.User.__table__,models.Patient.__table__,models.CephaloAnalysis.__table__,ClinicalAsset.__table__]
    models.Base.metadata.create_all(engine,tables=tables)
    def png(exif=False):
        im=Image.new("RGB",(96,64),(17,44,83))
        im.putpixel((23,11),(241,171,91))
        buf=io.BytesIO()
        if exif:
            meta=Image.Exif();meta[274]=6
            im.save(buf,format="PNG",exif=meta)
        else:im.save(buf,format="PNG")
        return buf.getvalue()
    RAW=png()
    def ingest(db,tenant,patient,content=RAW,kind="RADIOGRAPH",ref="LAB-CLAIM"):
        return ingest_clinical_asset_bytes(db,employer_id=tenant,patient_id=patient,asset_type=kind,source_kind="IMPORT",content=content,claimed_mime_type="image/png",source_ref=ref,media_root=media)
    def graph(patient,case,path):
        s=SourceEvidence(evidence_id="SRC1",patient_id=patient,kind="lateral_ceph",source_record_id=path,recorded_at=datetime(2026,1,1,tzinfo=timezone.utc),metadata={"case_id":case})
        return {"case_id":case,"revision":3,"sources":[s.model_dump(mode="json")]}
    with Session(engine) as db:
        a=models.User(email="lab-a@example.invalid",hashed_password="disabled-lab",role=models.UserRole.DENTISTE)
        b=models.User(email="lab-b@example.invalid",hashed_password="disabled-lab",role=models.UserRole.DENTISTE)
        db.add_all([a,b]);db.flush();A,B=a.id,b.id
        ps=[models.Patient(nom="SYNTHETIC",prenom=n,date_naissance=datetime(2000,1,1),sexe="M",employer_id=t) for n,t in [("A1",A),("A2",A),("B1",B)]]
        db.add_all(ps);db.flush();P,Q,R=[p.id for p in ps]
        src=ingest(db,A,P);asset=src.asset.id;thumb=src.thumbnail_asset.id
        other=ingest(db,A,Q).asset.id;foreign=ingest(db,B,R).asset.id
        duplicate=ingest(db,A,P,ref="SRC1").asset.id
        rotated=ingest(db,A,P,content=png(True)).asset.id
        photo=ingest(db,A,P,kind="PHOTO").asset.id
        path="synthetic/legacy-never-read.png"
        study=models.CephaloAnalysis(patient_id=P,image_original_path=path,landmarks_data=[],angles_data={"lab_graph":graph(P,"CASE1",path)})
        db.add(study);db.flush();ST=study.id
        db.commit()
    SCOPE=dict(tenant=A,patient=P,study=ST,case="CASE1",revision=3)
    def binding(db,id=asset):
        a=db.get(ClinicalAsset,id)
        return dict(**SCOPE,source_ref="SRC1",asset_id=id,sha256=a.sha256,byte_size=a.byte_size,width=96,height=64)
    class Gate(unittest.TestCase):
        def setUp(self):
            self.db=Session(engine);self.b=binding(self.db);self.scope=dict(SCOPE)
        def tearDown(self):
            self.db.rollback();self.db.close()
        def resolve(self,bind=None,scope=None):
            return resolve_lab_source(self.db,**(self.scope if scope is None else scope),bindings=[self.b] if bind is None else bind,media_root=media)
        def blocked(self,reason,bind=None,scope=None):
            with self.assertRaisesRegex(SourceBlocked,"^"+reason+"$"): self.resolve(bind,scope)
        def mutate_graph(self,fn):
            a=self.db.get(models.CephaloAnalysis,ST);g=copy.deepcopy(a.angles_data);fn(g["lab_graph"]);a.angles_data=g;self.db.flush()
        def test_real_roundtrip(self):
            r=self.resolve();self.assertEqual(r["original_bytes"],RAW);self.assertEqual(r["sha256"],hashlib.sha256(RAW).hexdigest())
            self.assertEqual((r["width"],r["height"]),(96,64));self.assertFalse(r["clinical_authority"])
            a=self.db.get(ClinicalAsset,asset);encrypted=(media/a.storage_key).read_bytes()
            self.assertTrue(encrypted.startswith(b"DCM1"));self.assertNotEqual(encrypted,RAW);self.assertNotIn(RAW,encrypted)
            self.assertNotIn(a.sha256,a.storage_key)
        def test_tenant(self):self.blocked("PATIENT_SCOPE",scope={**self.scope,"tenant":B})
        def test_other_patient(self):self.blocked("STUDY_SCOPE",scope={**self.scope,"patient":Q})
        def test_wrong_study(self):self.blocked("STUDY_SCOPE",scope={**self.scope,"study":999999})
        def test_stale_revision(self):self.blocked("GRAPH_REVISION",scope={**self.scope,"revision":2})
        def test_wrong_case(self):self.blocked("GRAPH_REVISION",scope={**self.scope,"case":"OTHER"})
        def test_deleted_patient(self):
            self.db.get(models.Patient,P).deleted_at=datetime(2026,1,1);self.db.flush();self.blocked("PATIENT_SCOPE")
        def test_missing_binding(self):self.blocked("BINDING",bind=[])
        def test_duplicate_binding(self):self.blocked("BINDING",bind=[self.b,dict(self.b)])
        def test_client_claim_no_binding(self):
            self.assertEqual(self.db.get(ClinicalAsset,duplicate).source_ref,"SRC1");self.blocked("BINDING",bind=[])
        def test_foreign_asset(self):self.blocked("ASSET_SCOPE",bind=[binding(self.db,foreign)])
        def test_same_tenant_other_patient_asset(self):self.blocked("ASSET_SCOPE",bind=[binding(self.db,other)])
        def test_thumbnail(self):self.blocked("NOT_ORIGINAL_PNG",bind=[binding(self.db,thumb)])
        def test_photo(self):self.blocked("NOT_ORIGINAL_PNG",bind=[binding(self.db,photo)])
        def test_stale_source_ref(self):self.blocked("BINDING_SCOPE",bind=[{**self.b,"source_ref":"OLD"}])
        def test_wrong_digest(self):self.blocked("ASSET_DIGEST",bind=[{**self.b,"sha256":"0"*64}])
        def test_wrong_size(self):self.blocked("ASSET_DIGEST",bind=[{**self.b,"byte_size":1}])
        def test_wrong_dimensions(self):self.blocked("DIMENSIONS",bind=[{**self.b,"width":95}])
        def test_exif_rotation(self):self.blocked("TRANSFORM_UNQUALIFIED",bind=[binding(self.db,rotated)])
        def test_graph_foreign_source(self):
            self.mutate_graph(lambda g:g["sources"][0].update(patient_id=Q));self.blocked("GRAPH_INVALID")
        def test_graph_duplicate_source(self):
            self.mutate_graph(lambda g:g["sources"].append({**g["sources"][0],"evidence_id":"SRC2"}));self.blocked("GRAPH_SOURCE")
        def test_graph_path_mismatch(self):
            self.mutate_graph(lambda g:g["sources"][0].update(source_record_id="other"));self.blocked("GRAPH_SOURCE")
        def test_corrupt_ciphertext(self):
            a=self.db.get(ClinicalAsset,asset);p=media/a.storage_key;old=p.read_bytes()
            try:p.write_bytes(old[:-1]+bytes([old[-1]^1]));self.blocked("STORAGE_INTEGRITY")
            finally:p.write_bytes(old)
            self.assertEqual(self.resolve()["original_bytes"],RAW)
        def test_missing_ciphertext(self):
            a=self.db.get(ClinicalAsset,asset);p=media/a.storage_key;old=p.read_bytes()
            try:p.unlink();self.blocked("STORAGE_INTEGRITY")
            finally:p.write_bytes(old)
        def test_real_storage_scope(self):
            with self.assertRaises(ClinicalAssetStorageError):read_clinical_asset_bytes(self.db,employer_id=B,patient_id=R,asset_id=asset,media_root=media)
            with self.assertRaises(ClinicalAssetStorageError):read_clinical_asset_bytes(self.db,employer_id=A,patient_id=Q,asset_id=asset,media_root=media)
        def test_real_ingestion_invalid_bytes(self):
            count=self.db.query(ClinicalAsset).count()
            with self.assertRaises(ClinicalAssetIngestionError):ingest(self.db,A,P,content=b"not an image")
            self.assertEqual(self.db.query(ClinicalAsset).count(),count)
        def test_real_ingestion_cross_tenant(self):
            count=self.db.query(ClinicalAsset).count()
            with self.assertRaises(ClinicalAssetInvariantError):ingest(self.db,A,R)
            self.assertEqual(self.db.query(ClinicalAsset).count(),count)
        def test_tenant_dedupe(self):
            a=self.db.get(ClinicalAsset,asset);d=self.db.get(ClinicalAsset,duplicate);f=self.db.get(ClinicalAsset,foreign)
            self.assertEqual(a.sha256,d.sha256);self.assertEqual(a.sha256,f.sha256)
            self.assertEqual(a.storage_key,d.storage_key);self.assertNotEqual(a.storage_key,f.storage_key)
            self.assertNotEqual((media/a.storage_key).read_bytes(),(media/f.storage_key).read_bytes())
        def test_sqlcipher_integrity(self):
            self.assertEqual(self.db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one(),"ok")
            self.assertTrue(self.db.connection().exec_driver_sql("PRAGMA cipher_version").scalar_one())
            self.assertNotEqual(dbpath.read_bytes()[:16],b"SQLite format 3\x00")
            with sqlite3.connect(dbpath) as plain:
                with self.assertRaises(sqlite3.DatabaseError):plain.execute("SELECT * FROM patients").fetchall()
        def test_no_mutation_on_resolve(self):
            before=copy.deepcopy(self.db.get(models.CephaloAnalysis,ST).angles_data);count=self.db.query(ClinicalAsset).count()
            self.resolve();self.assertEqual(self.db.get(models.CephaloAnalysis,ST).angles_data,before);self.assertEqual(self.db.query(ClinicalAsset).count(),count);self.assertFalse(self.db.dirty)
    try:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
        assert result.wasSuccessful()
        print("SOURCE02_REAL_SQLCIPHER_MEDIA_CORE_LAB_PASS",flush=True)
    finally:
        engine.dispose()
assert not root.exists()
print("SOURCE02_TEMP_CLEANUP_PASS",flush=True)
