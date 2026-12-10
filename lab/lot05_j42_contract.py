"""J4.2 scoped database backup contract; real native crypto, fake data.
Configuration-only injection from J4.1. No clinical DB or application start.
"""
from contextlib import closing
import hashlib
import importlib.util
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet, InvalidToken
from sqlcipher3 import dbapi2 as sqlcipher
from lab import lot05_j41_diagnostic as fixture

class Contract(unittest.TestCase):
    setUp=fixture.Diagnostic.setUp
    backup=fixture.Diagnostic.backup
    read_rows=fixture.Diagnostic.read_rows

    def result(self,stamp="synthetic-fixed"):
        return self.service._backup_sqlite_family(self.backups,stamp,"pysqlcipher")

    def test_native_roundtrip_wrong_sqlcipher_key(self):
        fixture.Diagnostic.test_native_roundtrip_and_wrong_sqlcipher_key(self)

    def test_wrong_fernet_and_alteration(self):
        fixture.Diagnostic.test_wrong_fernet_key_and_tampered_ciphertext(self)

    def test_new_key_permissions_existing_key_preserved(self):
        before=os.umask(0o022)
        try:
            self.backup()
        finally:
            os.umask(before)
        raw=self.key.read_bytes()
        if os.name=="posix":
            self.assertEqual(stat.S_IMODE(self.key.stat().st_mode),0o600)
        self.backup("other")
        self.assertEqual(self.key.read_bytes(),raw)

    def test_missing_key_no_regeneration_on_restore_or_backup(self):
        _,path=self.backup()
        old=path.read_bytes()
        self.key.rename(self.data/"offline-test-key")
        target=self.data/"not-created.db"
        with self.assertRaisesRegex(RuntimeError,"BACKUP_KEY_MISSING"):
            self.service.restore_backup(path,target,verify_sqlcipher=True,passphrase=self.passphrase)
        result=self.result("other")
        self.assertEqual(result["status"],"FAILED")
        self.assertFalse(self.key.exists())
        self.assertFalse(target.exists())
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(len(list(self.backups.glob("*.enc"))),1)

    def test_guided_decrypt_requires_existing_key(self):
        _,path=self.backup()
        target=self.data/"guided.db"
        service_module=ModuleType("backend.services.backup_service")
        service_module.BackupService=self.service
        services=ModuleType("backend.services")
        services.__path__=[]
        spec=importlib.util.spec_from_file_location("dc_guided_archive_j42",fixture.ROOT/"backend/services/guided_restore_archive.py")
        archive=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"backend.services":services,"backend.services.backup_service":service_module}):
            spec.loader.exec_module(archive)
        archive._decrypt_backup_key(path,target)
        self.assertEqual(self.read_rows(target),[(1,"FAKE_ROW_ONLY")])
        before=target.read_bytes()
        self.key.rename(self.data/"offline-test-key")
        with self.assertRaisesRegex(RuntimeError,"BACKUP_KEY_MISSING"):
            archive._decrypt_backup_key(path,target)
        self.assertEqual(target.read_bytes(),before)
        self.assertFalse(self.key.exists())

    def test_db_only_status_not_cabinet_success(self):
        result,path=self.backup()
        self.assertEqual(result["backup_scope"],"DATABASE_ONLY")
        self.assertTrue(result["database_verified"])
        self.assertFalse(result["media_pair_verified"])
        self.assertFalse(result["cabinet_backup_verified"])
        self.assertEqual(set(p.name for p in self.backups.iterdir()),{path.name})
        self.assertEqual((self.media/"fake.txt").read_bytes(),b"FAKE_MEDIA_ONLY")

    def test_corrupt_published_bytes_fail(self):
        publish=self.service._encrypt_file_atomic
        def corrupt(snapshot,target,cipher):
            publish(snapshot,target,cipher)
            b=bytearray(target.read_bytes())
            b[len(b)//2]^=1
            target.write_bytes(b)
        with patch.object(self.service,"_encrypt_file_atomic",side_effect=corrupt):
            r=self.result()
        self.assertEqual(r["status"],"FAILED")
        self.assertFalse(r["database_verified"])
        self.assertIsNone(r["backup_filename"])
        self.assertEqual(r["error_code"],"DB_BACKUP_VERIFICATION_FAILED")

    def test_valid_but_wrong_authenticated_payload_fails(self):
        publish=self.service._encrypt_file_atomic
        def substitute(snapshot,target,cipher):
            publish(snapshot,target,cipher)
            target.write_bytes(cipher.encrypt(b"FAKE_WRONG_PAYLOAD"))
        with patch.object(self.service,"_encrypt_file_atomic",side_effect=substitute):
            r=self.result()
        self.assertEqual(r["status"],"FAILED")
        self.assertFalse(r["database_verified"])

    def test_same_timestamp_and_race_preserve_original(self):
        _,path=self.backup()
        original=path.read_bytes()
        r=self.result()
        self.assertEqual(r["error_code"],"BACKUP_POINT_EXISTS")
        self.assertEqual(path.read_bytes(),original)
        link=os.link
        concurrent=b"FAKE_EXISTING_POINT"
        def race(source,destination,*args,**kwargs):
            if Path(destination).name=="db_backup_race.db.enc":
                Path(destination).write_bytes(concurrent)
            return link(source,destination,*args,**kwargs)
        with patch.object(os,"link",race):
            r=self.result("race")
        self.assertEqual(r["status"],"FAILED")
        self.assertEqual((self.backups/"db_backup_race.db.enc").read_bytes(),concurrent)
        self.assertEqual(path.read_bytes(),original)

    def test_no_default_purge_preserves_all_bytes(self):
        self.service._get_or_create_key()
        old={}
        for i in range(8):
            p=self.backups/f"db_backup_old_{i}.db.enc"
            old[p]=f"FAKE_EXISTING_{i}".encode()
            p.write_bytes(old[p])
            os.utime(p,(1000+i,1000+i))
        r=self.service.backup_active_database()
        self.assertEqual(r["status"],"SUCCESS")
        self.service._cleanup_old_backups(self.backups,"db_backup_",keep=1)
        self.assertEqual({p:p.read_bytes() for p in old},old)
        self.assertEqual(len(list(self.backups.glob("*.enc"))),9)

    def test_orphan_snapshot_never_success_or_published(self):
        with closing(sqlcipher.connect(str(self.source))) as db:
            db.execute("PRAGMA key = '"+self.passphrase+"'")
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("CREATE TABLE child(id INTEGER PRIMARY KEY,parent INTEGER REFERENCES synthetic(id))")
            db.execute("INSERT INTO child VALUES(1,999)")
            db.commit()
        r=self.result()
        self.assertEqual(r["status"],"FAILED")
        self.assertFalse(r["database_verified"])
        self.assertEqual(list(self.backups.glob("*.enc")),[])

    def test_plain_sqlite_roundtrip_strict(self):
        source=self.data/"plain.db"
        with closing(sqlite3.connect(source)) as db:
            db.execute("CREATE TABLE fake(id INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO fake VALUES (1)")
            db.commit()
        self.engine.url.database=str(source)
        r=self.service._backup_sqlite_family(self.backups,"plain","pysqlite")
        self.assertEqual(r["status"],"SUCCESS")
        target=self.data/"plain-restored.db"
        self.service.restore_backup(self.backups/r["backup_filename"],target)
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(db.execute("SELECT * FROM fake").fetchall(),[(1,)])
        self.assertEqual(r["checksum"],hashlib.sha256((self.backups/r["backup_filename"]).read_bytes()).hexdigest())

    def test_destination_failure_no_success_and_preserve_key(self):
        _,path=self.backup()
        old=path.read_bytes()
        key=self.key.read_bytes()
        with patch.object(os,"link",side_effect=OSError("synthetic destination failure")):
            r=self.result("unavailable")
        self.assertEqual(r["status"],"FAILED")
        self.assertFalse(r["database_verified"])
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(self.key.read_bytes(),key)
        self.assertEqual(list(self.backups.glob(".tmp*")),[])

if __name__=="__main__":
    unittest.main()
