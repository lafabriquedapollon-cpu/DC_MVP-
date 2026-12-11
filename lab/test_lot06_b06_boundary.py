"""Synthetic fixture checks. The witness is simulated, not a native authority."""
import dataclasses
import hashlib
import importlib.util
import io
import pathlib
import secrets
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import closing
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlcipher3 import dbapi2 as cipher

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_source(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


b = load_source("b06_denial_lab", "backend/services/imaging_acquisition_denial_proof_v15.py")


class LabWitness:
    """SQLCipher ledger + separate SQLite fixture anchor.
    Both are software-controlled: not independent hardware or native authority.
    No access to project runtime DB or credentials.
    """
    def __init__(self, root):
        self.ledger = root / "ledger.db"
        self.anchor = root / "anchor.db"
        self.key = secrets.token_hex(32)
        with closing(self.open_ledger()) as db:
            db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY, digest TEXT NOT NULL)")
            db.commit()
        with closing(sqlite3.connect(self.anchor)) as db:
            db.execute("CREATE TABLE witness(id INTEGER PRIMARY KEY, seq INTEGER, anchor TEXT, epoch INTEGER)")
            db.execute("INSERT INTO witness VALUES(1,0,?,1)", ("0"*64,))
            db.execute("CREATE TABLE used(nonce TEXT PRIMARY KEY)")
            db.commit()

    def open_ledger(self):
        db = cipher.connect(str(self.ledger))
        db.execute("PRAGMA key = \"x'%s'\"" % self.key)
        version = db.execute("PRAGMA cipher_version").fetchone()
        if not version or not version[0]:
            db.close()
            raise RuntimeError("SQLCipher required")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def publish(self, r, *, ledger=True, anchor=True):
        if ledger:
            with closing(self.open_ledger()) as db:
                db.execute("INSERT INTO audit VALUES(?,?)", (r.sequence,r.ledger_digest))
                db.commit()
        if anchor:
            with closing(sqlite3.connect(self.anchor)) as db:
                db.execute("UPDATE witness SET seq=?,anchor=?,epoch=? WHERE id=1",
                           (r.sequence,r.anchor,r.policy_epoch))
                db.commit()

    def consume(self, r):
        with closing(sqlite3.connect(self.anchor)) as w:
            w.execute("BEGIN IMMEDIATE")
            seq, anchor, epoch = w.execute("SELECT seq,anchor,epoch FROM witness WHERE id=1").fetchone()
            with closing(self.open_ledger()) as db:
                row = db.execute("SELECT seq,digest FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            if not row or seq != row[0] or not b.checkpoint_matches(
                    r, ledger_sequence=row[0],ledger_digest=row[1],observed_anchor=anchor,
                    policy_epoch=epoch):
                return False
            try:
                w.execute("INSERT INTO used VALUES(?)", (r.context.nonce,))
                w.commit()
                return True
            except sqlite3.IntegrityError:
                w.rollback()
                return False


class DenialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dc-b06-lab-")
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.w = LabWitness(self.root)
        self.sk = Ed25519PrivateKey.generate()
        self.ctx = b.Context(1,2,3,"lab-station","a"*64,"b"*64,"/lab/denial")
        self.r = self.receipt(self.ctx,1,"0"*64)

    def receipt(self,ctx,seq,previous):
        digest = hashlib.sha256(("synthetic-audit-"+str(seq)).encode()).hexdigest()
        return b.Receipt(ctx,1,seq,100,130,digest,previous,b.next_anchor(previous,seq,digest,1))

    def status(self,r=None,ctx=None,*,key=None,signature=None,now=101,callback=None):
        r = self.r if r is None else r
        payload = b.canonical(r)
        return b.denial_status_lab(self.ctx if ctx is None else ctx,payload,
                    self.sk.sign(payload) if signature is None else signature,
                    public_key=self.sk.public_key() if key is None else key,
                    now=now,verify_durable_and_consume=self.w.consume if callback is None else callback)

    def test_no_authority(self):
        self.assertEqual(b.denial_status_lab(self.ctx,b.canonical(self.r),
                self.sk.sign(b.canonical(self.r)),now=101),503)

    def test_durable_success_and_replay(self):
        self.w.publish(self.r)
        self.assertEqual(self.status(),403)
        self.assertEqual(self.status(),503)

    def test_all_binding_fields(self):
        self.w.publish(self.r)
        for name,value in {"tenant":9,"staff":9,"patient":9,"station":"other",
                           "session_hash":"c"*64,"nonce":"d"*64,"route":"/other"}.items():
            with self.subTest(name=name):
                self.assertEqual(self.status(ctx=dataclasses.replace(self.ctx,**{name:value})),503)
        self.assertEqual(self.status(),403)

    def test_wrong_signer(self):
        self.w.publish(self.r)
        self.assertEqual(self.status(key=Ed25519PrivateKey.generate().public_key()),503)
        self.assertEqual(self.status(),403)

    def test_tampered_signature(self):
        self.w.publish(self.r)
        self.assertEqual(self.status(signature=bytes(64)),503)

    def test_ttl(self):
        self.w.publish(self.r)
        for now in (99,130,131,True):
            self.assertEqual(self.status(now=now),503)
        self.assertEqual(self.status(now=129),403)

    def test_noncanonical_and_duplicate_json(self):
        payload=b.canonical(self.r)
        for modified in (payload+b" ",payload.replace(b'"sequence":1',b'"sequence":1,"sequence":1'),
                         payload.replace(b'"sequence":1',b'"sequence":true'),b"x"*4097):
            self.assertEqual(b.denial_status_lab(self.ctx,modified,self.sk.sign(modified),
                public_key=self.sk.public_key(),now=101,verify_durable_and_consume=self.w.consume),503)

    def test_prepared_only(self):
        self.assertEqual(self.status(),503)

    def test_ledger_durable_anchor_missing(self):
        self.w.publish(self.r,anchor=False)
        self.assertEqual(self.status(),503)

    def test_anchor_durable_ledger_missing(self):
        self.w.publish(self.r,ledger=False)
        self.assertEqual(self.status(),503)

    def test_anchor_tampered(self):
        self.w.publish(self.r)
        with closing(sqlite3.connect(self.w.anchor)) as db:
            db.execute("UPDATE witness SET anchor=?",("f"*64,))
            db.commit()
        self.assertEqual(self.status(),503)

    def test_revocation(self):
        self.w.publish(self.r)
        with closing(sqlite3.connect(self.w.anchor)) as db:
            db.execute("UPDATE witness SET epoch=2")
            db.commit()
        self.assertEqual(self.status(),503)

    def test_lost_ack(self):
        self.w.publish(self.r)
        self.assertEqual(self.status(),403)
        # Recreate readback connections, no second authority acceptance.
        self.assertEqual(self.status(),503)

    def test_old_encrypted_snapshot_refused(self):
        self.w.publish(self.r)
        old=self.root/"old.db"
        shutil.copyfile(self.w.ledger,old)
        second=self.receipt(dataclasses.replace(self.ctx,nonce="d"*64),2,self.r.anchor)
        self.w.publish(second)
        self.assertEqual(self.status(second,second.context),403)
        shutil.copyfile(old,self.w.ledger)
        self.assertEqual(self.status(),503)

    def test_cipher_is_not_plain_sqlite(self):
        self.w.publish(self.r)
        self.assertNotEqual(self.w.ledger.read_bytes()[:16],b"SQLite format 3\x00")
        with closing(sqlite3.connect(self.w.ledger)) as plain:
            with self.assertRaises(sqlite3.DatabaseError):
                plain.execute("SELECT * FROM audit").fetchall()

    def test_callback_error_and_nonbool(self):
        self.w.publish(self.r)
        def fail(r):
            raise RuntimeError("fixture unavailable")
        self.assertEqual(self.status(callback=fail),503)
        self.assertEqual(self.status(callback=lambda r:1),503)

    def test_red_software_signer_and_fake_witness(self):
        # Mandatory negative control: a compromised trust provider can lie.
        # This PASS reproduces a limitation; it MUST NOT certify SEC01/SEC02.
        self.assertEqual(self.status(callback=lambda r:True),403)
        self.assertEqual(self.status(),503)

    def test_real_media_parser_reused(self):
        # Load the actual parser source; stub only unrelated DB/storage imports.
        # No ingestion, no writes and no backend startup.
        from PIL import Image
        backend=types.ModuleType("backend")
        services=types.ModuleType("backend.services")
        models=types.ModuleType("backend.models_media_core")
        models.ClinicalAsset=object
        service=types.ModuleType("backend.services.clinical_asset_service")
        storage=types.ModuleType("backend.services.clinical_asset_storage")
        def forbidden(*args,**kwargs):
            raise AssertionError("preflight attempted persistence")
        service.create_clinical_asset=forbidden
        storage.store_clinical_asset_bytes=forbidden
        storage.ClinicalAssetStoreResult=object
        sqlalchemy=types.ModuleType("sqlalchemy")
        orm=types.ModuleType("sqlalchemy.orm")
        orm.Session=object
        modules={"backend":backend,"backend.services":services,
                 "backend.models_media_core":models,
                 "backend.services.clinical_asset_service":service,
                 "backend.services.clinical_asset_storage":storage,
                 "sqlalchemy":sqlalchemy,"sqlalchemy.orm":orm}
        with patch.dict(sys.modules,modules):
            parser=load_source("backend.services.clinical_asset_ingestion",
                "backend/services/clinical_asset_ingestion.py")
            image=io.BytesIO()
            Image.new("RGB",(8,8),"white").save(image,format="PNG")
            payload=image.getvalue()
            result=b.preflight_lab(payload,claimed_mime_type="image/png",original_filename="fixture.png")
            self.assertEqual(result,{"mime_type":"image/png","byte_size":len(payload),
                "upload_permitted":False,"server_confirmed":False,"status":"LAB_PREFLIGHT_ONLY"})
            with self.assertRaises(parser.ClinicalAssetIngestionError):
                b.preflight_lab(payload,claimed_mime_type="image/jpeg")
            with self.assertRaises(parser.ClinicalAssetIngestionError):
                b.preflight_lab(b"not an image")


if __name__ == "__main__":
    unittest.main(verbosity=2)
