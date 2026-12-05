"""J4.1 diagnostic only: exact backup_service source, real SQLCipher/Fernet,
synthetic isolated files. AppPaths and engine configuration injected only.
No application bootstrap, patient data, production or external storage.
OBSERVED means a defect reproduced, not a successful qualification.
"""
from contextlib import closing
import hashlib
import importlib.util
import os
from pathlib import Path
import secrets
import stat
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet, InvalidToken
from sqlcipher3 import dbapi2 as sqlcipher

ROOT=Path(__file__).resolve().parents[1]

class Diagnostic(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix="dc-j41-",dir=os.environ["RUNNER_TEMP"])
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(strict=True)
        self.assertEqual(self.root.parent,Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
        self.assertEqual(os.environ.get("GITHUB_ACTIONS"),"true")
        self.data=self.root/"data"
        self.data.mkdir(mode=0o700)
        self.backups=self.data/"backups"
        self.backups.mkdir()
        self.media=self.data/"media"
        self.media.mkdir()
        (self.media/"fake.txt").write_bytes(b"FAKE_MEDIA_ONLY")
        self.source=self.data/"cabinet.db"
        self.passphrase=secrets.token_hex(32)
        with closing(sqlcipher.connect(str(self.source))) as db:
            db.execute("PRAGMA key = '"+self.passphrase+"'")
            db.execute("CREATE TABLE synthetic(id INTEGER PRIMARY KEY, marker TEXT)")
            db.execute("INSERT INTO synthetic VALUES (1,'FAKE_ROW_ONLY')")
            db.commit()
        backend=ModuleType("backend")
        backend.__path__=[]
        core=ModuleType("backend.core")
        core.__path__=[]
        paths=ModuleType("backend.core.paths")
        paths.AppPaths=SimpleNamespace(get_user_data_dir=lambda:self.data)
        database=ModuleType("backend.database")
        database.engine=SimpleNamespace(dialect=SimpleNamespace(name="sqlite"),driver="pysqlcipher",
            url=SimpleNamespace(database=str(self.source),password=self.passphrase))
        backend.database=database
        self.modules=patch.dict(sys.modules,{"backend":backend,"backend.core":core,"backend.core.paths":paths,"backend.database":database})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec=importlib.util.spec_from_file_location("dc_j41_backup_service",ROOT/"backend/services/backup_service.py")
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.service=module.BackupService
        self.engine=database.engine
        self.key=self.data/"backup.key"

    def backup(self,stamp="synthetic-fixed"):
        result=self.service._backup_sqlite_family(self.backups,stamp,"pysqlcipher")
        self.assertEqual(result["status"],"SUCCESS",result["error_code"])
        path=self.backups/result["backup_filename"]
        self.assertEqual(result["checksum"],hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertGreater(result["size_bytes"],0)
        return result,path

    def read_rows(self,path):
        with closing(sqlcipher.connect(str(path))) as db:
            db.execute("PRAGMA key = '"+self.passphrase+"'")
            return db.execute("SELECT id,marker FROM synthetic ORDER BY id").fetchall()

    def test_native_roundtrip_and_wrong_sqlcipher_key(self):
        _,path=self.backup()
        target=self.data/"recovered.db"
        self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertEqual(self.read_rows(target),[(1,"FAKE_ROW_ONLY")])
        before=target.read_bytes()
        with self.assertRaises((sqlcipher.DatabaseError,RuntimeError)):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=secrets.token_hex(32))
        self.assertEqual(target.read_bytes(),before)
        self.assertEqual(self.read_rows(self.source),[(1,"FAKE_ROW_ONLY")])
        print("J41_CONTROL_NATIVE_SQLCIPHER_ROUNDTRIP_AND_WRONG_KEY_REFUSAL",flush=True)

    def test_wrong_fernet_key_and_tampered_ciphertext(self):
        _,path=self.backup()
        target=self.data/"recovered.db"
        self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        before=target.read_bytes()
        original=self.key.read_bytes()
        self.key.write_bytes(Fernet.generate_key())
        with self.assertRaises(InvalidToken):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.key.write_bytes(original)
        token=bytearray(path.read_bytes())
        token[len(token)//2]^=1
        altered=self.backups/"altered.enc"
        altered.write_bytes(token)
        with self.assertRaises(InvalidToken):
            self.service.restore_backup(altered,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertEqual(target.read_bytes(),before)
        print("J41_CONTROL_WRONG_FERNET_AND_TAMPER_REFUSED",flush=True)

    def test_key_file_not_wrapped_and_missing_key_regenerated(self):
        previous=os.umask(0o022)
        try:
            _,path=self.backup()
        finally:
            os.umask(previous)
        raw=self.key.read_bytes()
        # Key material is never printed or exported. Direct usable key on disk.
        self.assertTrue(Fernet(raw).decrypt(path.read_bytes()))
        if os.name=="posix":
            self.assertEqual(stat.S_IMODE(self.key.stat().st_mode),0o644)
        self.key.rename(self.data/"offline-test-key")
        target=self.data/"not-created.db"
        with self.assertRaises(InvalidToken):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertTrue(self.key.is_file())
        self.assertNotEqual(self.key.read_bytes(),raw)
        self.assertFalse(target.exists())
        print("J41_OBSERVED_RAW_KEY_AND_SILENT_REGENERATION_ON_RESTORE",flush=True)

    def test_database_success_without_media_pair(self):
        original_media=(self.media/"fake.txt").read_bytes()
        result,path=self.backup()
        self.assertEqual(result["status"],"SUCCESS")
        self.assertEqual(set(p.name for p in self.backups.iterdir()),{path.name})
        self.assertNotIn("media",result)
        self.assertNotIn("pair_attestation",result)
        self.assertEqual((self.media/"fake.txt").read_bytes(),original_media)
        print("J41_OBSERVED_DB_ONLY_SUCCESS_NO_MEDIA_PAIR",flush=True)

    def test_published_corruption_not_verified_before_success(self):
        publish=self.service._encrypt_file_atomic
        def corrupt(snapshot,target,cipher):
            publish(snapshot,target,cipher)
            data=bytearray(target.read_bytes())
            data[len(data)//2]^=1
            target.write_bytes(data)
        with patch.object(self.service,"_encrypt_file_atomic",side_effect=corrupt):
            result,path=self.backup()
        self.assertEqual(result["status"],"SUCCESS")
        target=self.data/"not-created.db"
        with self.assertRaises(InvalidToken):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertFalse(target.exists())
        print("J41_OBSERVED_CORRUPTED_PUBLICATION_REPORTED_SUCCESS",flush=True)

    def test_same_timestamp_overwrites_recovery_point(self):
        _,path=self.backup()
        original=path.read_bytes()
        with closing(sqlcipher.connect(str(self.source))) as db:
            db.execute("PRAGMA key = '"+self.passphrase+"'")
            db.execute("INSERT INTO synthetic VALUES (2,'FAKE_ROW_TWO')")
            db.commit()
        _,second=self.backup()
        self.assertEqual(second,path)
        self.assertNotEqual(path.read_bytes(),original)
        self.assertEqual(len(list(self.backups.glob("*.enc"))),1)
        target=self.data/"restored.db"
        self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertEqual(self.read_rows(target),[(1,"FAKE_ROW_ONLY"),(2,"FAKE_ROW_TWO")])
        print("J41_OBSERVED_SAME_TIMESTAMP_CLOBBER",flush=True)

    def test_default_retention_attempts_purge_without_approval(self):
        old=[]
        for i in range(8):
            p=self.backups/f"db_backup_old_{i}.db.enc"
            p.write_bytes(b"SYNTHETIC_RETENTION_PLACEHOLDER")
            os.utime(p,(1000+i,1000+i))
            old.append(p)
        attempted=[]
        actual_unlink=Path.unlink
        def intercept(path,*args,**kwargs):
            if path in old:
                attempted.append(path)
                return None
            return actual_unlink(path,*args,**kwargs)
        with patch.object(Path,"unlink",intercept):
            result=self.service.backup_active_database()
        self.assertEqual(result["status"],"SUCCESS")
        self.assertEqual(set(attempted),set(old[:2]))
        self.assertTrue(all(p.exists() for p in old))
        print("J41_OBSERVED_DEFAULT_PURGE_ATTEMPT_NO_DELETION",flush=True)

    def test_referentially_invalid_snapshot_success_restore_refused(self):
        with closing(sqlcipher.connect(str(self.source))) as db:
            db.execute("PRAGMA key = '"+self.passphrase+"'")
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("CREATE TABLE child(id INTEGER PRIMARY KEY,parent INTEGER REFERENCES synthetic(id))")
            db.execute("INSERT INTO child VALUES(1,999)")
            db.commit()
        result,path=self.backup()
        self.assertEqual(result["status"],"SUCCESS")
        target=self.data/"not-created.db"
        with self.assertRaisesRegex(RuntimeError,"foreign_key_check"):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        self.assertFalse(target.exists())
        print("J41_OBSERVED_ORPHAN_SNAPSHOT_SUCCESS_NOT_RESTORABLE",flush=True)

if __name__=="__main__":
    unittest.main()
