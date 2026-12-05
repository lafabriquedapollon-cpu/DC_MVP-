"""Independent source/target process rehearsal; no artifacts or key logs."""
from contextlib import closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch
import uuid
import zipfile

from lab import lot05_j43a_contract as a
from lab import lot05_j41_diagnostic as fixture


def load_recovery(case):
    # Platform adapter not used by the reused KDF/serialization helpers.
    platform = ModuleType("backend.core.platform")
    def unused(*args, **kwargs):
        raise AssertionError("Platform adapter outside LAB")
    platform.get_platform_adapter = unused
    p = patch.dict(sys.modules, {"backend.core.platform": platform})
    p.start()
    case.addCleanup(p.stop)
    services = sys.modules["backend.services"]
    for name in ("cabinet_bundle", "backup_recovery_lab"):
        fq = "backend.services." + name
        spec = importlib.util.spec_from_file_location(fq, fixture.ROOT / "backend/services" / (name + ".py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules[fq] = m
        setattr(services, name, m)
        spec.loader.exec_module(m)
    return services.backup_recovery_lab


def source_case(transfer, code):
    case = a.PairContract()
    try:
        case.setUp()
        recovery = load_recovery(case)
        result = case.build()
        shutil.copyfile(case.target(), transfer / case.target().name)
        (transfer / case.target().name).chmod(0o600)
        args = dict(cabinet_id=case.cabinet, pair_id=case.point, pair_sha256=result["sha256"])
        receipt = recovery.create_envelope(case.root, transfer, **args,
                                           passphrase=case.passphrase, recovery_code=code)
        if receipt["status"] != "LAB_RECOVERY_ENVELOPE_VERIFIED" or receipt["cabinet_recovery_verified"]:
            raise AssertionError("SOURCE_STATUS")
        # Only public identifiers and source directory basename, never keys.
        return {**args, "source_root": case.root.name}
    finally:
        case.doCleanups()


def target_case(transfer, code, receipt):
    if (Path(os.environ["RUNNER_TEMP"]) / receipt["source_root"]).exists():
        raise AssertionError("SOURCE_STILL_PRESENT")
    case = a.PairContract()
    try:
        case.setUp()
        recovery = load_recovery(case)
        # Remove only the disposable target fixture's unrelated data; new root
        # starts without backup key, DB or original media. Different process.
        shutil.rmtree(case.data)
        case.data.mkdir(mode=0o700)
        case.backups.mkdir(mode=0o700)
        case.media.mkdir(mode=0o700)
        os.environ.pop("CABINET_MASTER_KEY_HEX", None)
        os.environ.pop("SQLCIPHER_KEY_HEX", None)
        args = {k: receipt[k] for k in ("cabinet_id", "pair_id", "pair_sha256")}
        archive = transfer / ("pair-" + args["pair_id"] + ".zip")
        local = case.backups / archive.name
        shutil.copyfile(archive, local)
        local.chmod(0o600)
        try:
            case.service._load_existing_key()
        except RuntimeError as exc:
            if str(exc) != "BACKUP_KEY_MISSING":
                raise
        else:
            raise AssertionError("TARGET_KEY_PRESENT")
        material = recovery.open_envelope(transfer, **args, recovery_code=code)
        with os.fdopen(os.open(case.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(material.backup_key)
        os.environ["CABINET_MASTER_KEY_HEX"] = material.master_hex
        manifest = case.pair.verify_pair(case.root, cabinet_id=args["cabinet_id"],
                                         pair_id=args["pair_id"], passphrase=material.sqlcipher_passphrase)
        if manifest["bound_assets"] != 1 or len(manifest["inventory"]) != 2:
            raise AssertionError("TARGET_MANIFEST")
        # Independent row and plaintext asset oracle; actual SQLCipher + AESGCM.
        with TemporaryDirectory(dir=case.root) as tmp:
            scratch = Path(tmp)
            case.pair._unpack(local, scratch)
            db = scratch / "independent.db"
            db.write_bytes(case.service._load_existing_key().decrypt((scratch / "database.enc").read_bytes()))
            media = case.pair._recover_media(scratch / "media.enc", scratch, manifest["inventory"])
            with closing(case.pair._open_db(db, material.sqlcipher_passphrase)) as conn:
                if conn.execute("SELECT id,marker FROM synthetic").fetchall() != [(1,"FAKE_ROW_ONLY")]:
                    raise AssertionError("TARGET_DB_ORACLE")
                asset = conn.execute("SELECT employer_id,storage_key,sha256,byte_size FROM clinical_assets").fetchone()
            if case.storage._read_verified_path(media / asset[1], employer_id=asset[0],
                                               digest=asset[2], byte_size=asset[3]) != b"FAKE_ASSET":
                raise AssertionError("TARGET_MEDIA_ORACLE")
            if (media / "fake.txt").read_bytes() != b"FAKE_MEDIA_ONLY":
                raise AssertionError("TARGET_LEGACY_FILE_ORACLE")
        print("J43B_INDEPENDENT_NATIVE_DB_MEDIA_ORACLE_PASS")
    finally:
        case.doCleanups()


class RecoveryContract(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="dc-j43b-", dir=os.environ["RUNNER_TEMP"])
        self.addCleanup(temp.cleanup)
        self.transfer = Path(temp.name)
        self.code = secrets.token_hex(32)

    def child(self, stage, receipt=None):
        # No recovery code or key in argv, inherited environment, logs or files.
        env = {k: os.environ[k] for k in ("PATH", "RUNNER_TEMP", "GITHUB_ACTIONS", "PYTHONPATH")}
        data = json.dumps({"code": self.code, "receipt": receipt})
        p = subprocess.run([sys.executable, "-B", "-m", "lab.lot05_j43b_contract", stage, str(self.transfer)],
                           input=data, text=True, capture_output=True, env=env, timeout=120)
        self.assertEqual(p.returncode, 0, "CHILD_FAILED_" + stage + ": " + p.stderr[-1000:])
        return p.stdout

    def test_independent_process_total_source_loss(self):
        receipt = json.loads(self.child("source"))
        self.assertFalse((Path(os.environ["RUNNER_TEMP"]) / receipt["source_root"]).exists())
        self.assertEqual(set(p.name for p in self.transfer.iterdir()),
                         {"recovery.json", "pair-" + receipt["pair_id"] + ".zip"})
        self.assertIn("J43B_INDEPENDENT_NATIVE_DB_MEDIA_ORACLE_PASS", self.child("target", receipt))

    def prepare(self):
        self.case = a.PairContract()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.recovery = load_recovery(self.case)
        result = self.case.build()
        self.args = dict(cabinet_id=self.case.cabinet, pair_id=self.case.point, pair_sha256=result["sha256"])
        self.archive = self.transfer / self.case.target().name
        shutil.copyfile(self.case.target(), self.archive)
        self.archive.chmod(0o600)
        self.envelope = self.transfer / "recovery.json"

    def seal(self, code=None):
        return self.recovery.create_envelope(self.case.root, self.transfer, **self.args,
                                             passphrase=self.case.passphrase, recovery_code=code or self.code)

    def recover(self, **changes):
        return self.recovery.open_envelope(self.transfer, **{**self.args, "recovery_code": self.code, **changes})

    def test_original_keys_and_no_plaintext_in_envelope(self):
        self.prepare()
        original = self.case.key.read_bytes()
        self.seal()
        material = self.recover()
        self.assertTrue(material.backup_key == original)
        self.assertTrue(material.sqlcipher_passphrase == self.case.passphrase)
        self.assertTrue(material.master_hex == os.environ["CABINET_MASTER_KEY_HEX"])
        raw = self.envelope.read_bytes()
        for secret in (original, self.case.passphrase.encode(), material.master_hex.encode(), self.code.encode()):
            self.assertTrue(secret not in raw)
        self.assertTrue(self.case.key.read_bytes() == original)
        self.assertEqual(self.envelope.stat().st_mode & 0o777, 0o600)

    def test_wrong_recovery_code(self):
        self.prepare()
        self.seal()
        with self.assertRaisesRegex(ValueError, "RECOVERY_AUTHENTICATION"):
            self.recover(recovery_code=secrets.token_hex(32))

    def test_wrong_cabinet_and_point(self):
        self.prepare()
        self.seal()
        with self.assertRaisesRegex(ValueError, "RECOVERY_IDENTITY"):
            self.recover(cabinet_id=str(uuid.uuid4()))
        other = str(uuid.uuid4())
        path = self.transfer / ("pair-" + other + ".zip")
        shutil.copyfile(self.archive, path)
        path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "RECOVERY_IDENTITY"):
            self.recover(pair_id=other)

    def test_tampered_ciphertext(self):
        self.prepare()
        self.seal()
        doc = json.loads(self.envelope.read_bytes())
        ciphertext = bytearray(self.recovery._unb64(doc["ciphertext"]))
        ciphertext[-1] ^= 1
        doc["ciphertext"] = self.recovery._b64(ciphertext)
        self.envelope.write_bytes(self.recovery.bundle._canonical_json(doc))
        with self.assertRaisesRegex(ValueError, "RECOVERY_AUTHENTICATION"):
            self.recover()

    def test_pair_corruption(self):
        self.prepare()
        self.seal()
        with self.archive.open("ab") as f:
            f.write(b"FAKE_CORRUPTION")
        with self.assertRaisesRegex(ValueError, "RECOVERY_PAIR_MISMATCH"):
            self.recover()

    def test_envelope_no_clobber(self):
        self.prepare()
        self.seal()
        before = self.envelope.read_bytes()
        with self.assertRaisesRegex(FileExistsError, "RECOVERY_ENVELOPE_EXISTS"):
            self.seal()
        self.assertTrue(self.envelope.read_bytes() == before)

    def test_missing_original_key_no_regeneration(self):
        self.prepare()
        self.case.key.unlink()
        with self.assertRaises(FileNotFoundError):
            self.seal()
        self.assertFalse(self.case.key.exists())
        self.assertFalse(self.envelope.exists())

    def test_reused_master_as_recovery_code_refused(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "RECOVERY_CODE_NOT_INDEPENDENT"):
            self.seal(os.environ["CABINET_MASTER_KEY_HEX"])
        self.assertFalse(self.envelope.exists())

    def test_insecure_permissions_and_symlink_refused(self):
        self.prepare()
        self.seal()
        self.envelope.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "RECOVERY_PRIVATE_FILE"):
            self.recover()
        self.envelope.chmod(0o600)
        renamed = self.transfer / "renamed.json"
        self.envelope.rename(renamed)
        self.envelope.symlink_to(renamed)
        with self.assertRaisesRegex(ValueError, "RECOVERY_PRIVATE_FILE"):
            self.recover()

    def test_outside_lab_refused(self):
        self.prepare()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}):
            with self.assertRaisesRegex(ValueError, "PAIR_LAB_ONLY"):
                self.seal()
        self.assertFalse(self.envelope.exists())


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("source", "target"):
        # Strictly redact failures; no traceback of secret-bearing locals.
        try:
            data = json.loads(sys.stdin.read())
            transfer = Path(sys.argv[2])
            if sys.argv[1] == "source":
                print(json.dumps(source_case(transfer, data["code"]), sort_keys=True))
            else:
                target_case(transfer, data["code"], data["receipt"])
        except BaseException as exc:
            print("RECOVERY_CHILD_ERROR_" + type(exc).__name__, file=sys.stderr)
            sys.exit(1)
    else:
        unittest.main()
