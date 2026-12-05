"""Native crypto/DB LAB, with only config and unused ORM imports injected."""
from contextlib import closing
import hashlib
import importlib.util
import os
from pathlib import Path
import secrets
import sys
from types import ModuleType
import unittest
from unittest.mock import patch
import uuid
import zipfile

from lab import lot05_j41_diagnostic as fixture


class PairContract(unittest.TestCase):
    setUp_fixture = fixture.Diagnostic.setUp

    def setUp(self):
        self.setUp_fixture()
        self.env = patch.dict(os.environ, {"CABINET_MASTER_KEY_HEX": secrets.token_hex(32)})
        self.env.start()
        self.addCleanup(self.env.stop)
        # The storage crypto implementation is the real source. No ORM calls
        # are exercised here; import-only dependencies are isolated.
        services = ModuleType("backend.services")
        services.__path__ = []
        backups = ModuleType("backend.services.backup_service")
        backups.BackupService = self.service
        paths = ModuleType("backend.core.media_paths")
        paths.get_media_root = lambda: self.media
        models = ModuleType("backend.models_media_core")
        models.ClinicalAsset = type("UnusedORM", (), {})
        models.CLINICAL_ASSET_STORAGE_FORMAT_AESGCM_V1 = "AESGCM_V1"
        access = ModuleType("backend.services.clinical_asset_service")
        def unused(*args, **kwargs):
            raise AssertionError("ORM out of scope")
        access.get_clinical_asset_for_patient = unused
        p = patch.dict(sys.modules, {"backend.services": services,
            "backend.services.backup_service": backups, "backend.core.media_paths": paths,
            "backend.models_media_core": models, "backend.services.clinical_asset_service": access})
        p.start()
        self.addCleanup(p.stop)
        def load(name):
            fq = "backend.services." + name
            spec = importlib.util.spec_from_file_location(fq, fixture.ROOT / "backend/services" / (name + ".py"))
            m = importlib.util.module_from_spec(spec)
            sys.modules[fq] = m
            setattr(services, name, m)
            spec.loader.exec_module(m)
            return m
        self.archive = load("guided_restore_archive")
        self.storage = load("clinical_asset_storage")
        self.pair = load("backup_pair_lab")
        self.cabinet = str(uuid.uuid4())
        self.point = str(uuid.uuid4())
        self.digest = hashlib.sha256(b"FAKE_ASSET").hexdigest()
        self.keypath = self.storage._storage_key(1, self.digest)
        self.blob = self.media / self.keypath
        self.blob.parent.mkdir(parents=True)
        self.blob.write_bytes(self.storage._encrypt_payload(b"FAKE_ASSET", 1, self.digest))
        with closing(self.pair._open_db(self.source, self.passphrase)) as db:
            db.executescript("""
                CREATE TABLE users(id INTEGER PRIMARY KEY);
                CREATE TABLE patients(id INTEGER PRIMARY KEY, employer_id INTEGER REFERENCES users(id));
                CREATE TABLE clinical_assets(id INTEGER PRIMARY KEY, employer_id INTEGER REFERENCES users(id),
                    patient_id INTEGER REFERENCES patients(id), storage_key TEXT, storage_format TEXT,
                    sha256 TEXT, byte_size INTEGER);
                INSERT INTO users VALUES(1);
                INSERT INTO patients VALUES(1,1);
            """)
            db.execute("INSERT INTO clinical_assets VALUES(1,1,1,?,?,?,?)",
                       (self.keypath, "AESGCM_V1", self.digest, len(b"FAKE_ASSET")))
            db.commit()

    def build(self, point=None):
        return self.pair.build_pair(self.root, cabinet_id=self.cabinet, pair_id=point or self.point,
                                    passphrase=self.passphrase)

    def verify(self, cabinet=None, point=None):
        return self.pair.verify_pair(self.root, cabinet_id=cabinet or self.cabinet,
                                     pair_id=point or self.point, passphrase=self.passphrase)

    def target(self, point=None):
        return self.backups / ("pair-" + (point or self.point) + ".zip")

    def test_roundtrip_exact_content(self):
        original = self.blob.read_bytes()
        r = self.build()
        self.assertEqual(r["status"], "LAB_PAIR_VERIFIED")
        self.assertFalse(r["cabinet_backup_verified"])
        self.assertEqual(r["bound_assets"], 1)
        self.assertEqual(r["files"], 2)
        self.assertEqual(self.verify()["inventory"][self.keypath],
                         [len(original), hashlib.sha256(original).hexdigest()])
        self.assertEqual(self.verify()["inventory"]["fake.txt"][1],
                         hashlib.sha256(b"FAKE_MEDIA_ONLY").hexdigest())
        self.assertEqual(self.blob.read_bytes(), original)
        self.assertEqual(r["sha256"], hashlib.sha256(self.target().read_bytes()).hexdigest())
        self.assertEqual(set(self.backups.iterdir()), {self.target()})
        self.assertEqual(self.target().stat().st_mode & 0o777, 0o600)
        # Independent expected DB row from the fixture, read from the actual
        # authenticated published archive, not copied from the manifest.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=self.root) as temp:
            restored = Path(temp) / 'restored.db'
            with zipfile.ZipFile(self.target()) as z:
                restored.write_bytes(self.service._load_existing_key().decrypt(z.read('database.enc')))
            self.assertEqual(fixture.Diagnostic.read_rows(self, restored), [(1, 'FAKE_ROW_ONLY')])

    def test_missing_referenced_media_refuses(self):
        self.blob.unlink()
        with self.assertRaises(Exception):
            self.build()
        self.assertFalse(self.target().exists())

    def test_bad_inner_media_tag_refuses(self):
        self.blob.write_bytes(self.blob.read_bytes()[:-1] + bytes([self.blob.read_bytes()[-1] ^ 1]))
        with self.assertRaises(Exception):
            self.build()
        self.assertFalse(self.target().exists())

    def test_wrong_cabinet_refuses(self):
        self.build()
        with self.assertRaisesRegex(ValueError, "PAIR_MANIFEST_IDENTITY"):
            self.verify(cabinet=str(uuid.uuid4()))

    def test_wrong_master_refuses(self):
        self.build()
        with patch.dict(os.environ, {"CABINET_MASTER_KEY_HEX": secrets.token_hex(32)}):
            with self.assertRaises(Exception):
                self.verify()

    def test_wrong_backup_key_refuses(self):
        from cryptography.fernet import Fernet
        self.build()
        original = self.key.read_bytes()
        self.key.write_bytes(Fernet.generate_key())
        with self.assertRaises(Exception):
            self.verify()
        self.key.write_bytes(original)
        self.verify()

    def test_mixed_media_refuses(self):
        self.build()
        other = str(uuid.uuid4())
        self.build(other)
        with zipfile.ZipFile(self.target()) as a, zipfile.ZipFile(self.target(other)) as b:
            parts = {n: a.read(n) for n in a.namelist()}
            parts["media.enc"] = b.read("media.enc")
        with zipfile.ZipFile(self.target(), "w") as z:
            for n, value in parts.items():
                z.writestr(n, value)
        with self.assertRaisesRegex(ValueError, "PAIR_COMPONENT_MISMATCH"):
            self.verify()

    def test_collision_old_point_preserved(self):
        self.build()
        old = self.target().read_bytes()
        key = self.key.read_bytes()
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(self.target().read_bytes(), old)
        self.assertEqual(self.key.read_bytes(), key)

    def test_concurrent_db_writer_refuses(self):
        with closing(self.pair._open_db(self.source, self.passphrase)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            with self.assertRaises(Exception):
                self.build()
            conn.rollback()
        self.assertFalse(self.target().exists())

    def test_observed_media_mutation_refuses(self):
        real = self.archive._encrypt_streaming_media_archive
        def changed(source, target):
            real(source, target)
            (self.media / "fake.txt").write_bytes(b"FAKE_CHANGED")
        with patch.object(self.archive, "_encrypt_streaming_media_archive", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "PAIR_SOURCE_CHANGED"):
                self.build()
        self.assertFalse(self.target().exists())

    def test_media_symlink_refuses(self):
        (self.media / "alias").symlink_to(self.blob)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.target().exists())

    def test_publication_corruption_refuses_and_old_preserved(self):
        self.build()
        old = self.target().read_bytes()
        other = str(uuid.uuid4())
        real = os.link
        def corrupt(src, dst, *args, **kwargs):
            real(src, dst, *args, **kwargs)
            if Path(dst) == self.target(other):
                with Path(dst).open("r+b") as fd:
                    fd.truncate(8)
        with patch.object(os, "link", side_effect=corrupt):
            with self.assertRaises(Exception):
                self.build(other)
        with self.assertRaises(Exception):
            self.verify(point=other)
        self.assertEqual(self.target().read_bytes(), old)

    def test_not_live(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}):
            with self.assertRaisesRegex(ValueError, "PAIR_LAB_ONLY"):
                self.build()
        self.assertFalse(self.target().exists())


if __name__ == "__main__":
    unittest.main()
