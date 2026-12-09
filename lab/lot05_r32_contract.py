"""R32 first tranche: actual isolated filesystem capacity + dry-run policy.
No cabinet data, key material, purge or external storage.
"""
import hashlib
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
# Load only the standalone LAB contract; backend.services imports the real app.
# Full product dependencies and callback integration are a separate FUE-I gate.
import importlib.util
import sys
_spec=importlib.util.spec_from_file_location("backup_policy_lab",Path(__file__).resolve().parents[1]/"backend"/"services"/"backup_policy_lab.py")
_contract=importlib.util.module_from_spec(_spec)
sys.modules[_spec.name]=_contract
_spec.loader.exec_module(_contract)
destination=_contract.destination
revalidate=_contract.revalidate
capacity=_contract.capacity
validate_identity=_contract.validate_identity
Generation=_contract.Generation
retention_dry_run=_contract.retention_dry_run
observation=_contract.observation
MAX_BYTES=_contract.MAX_BYTES

class R32(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="dc-r32-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.allowed=self.root/"allowed"
        self.dest=self.allowed/"backup"
        self.source=self.root/"source"
        self.dest.mkdir(parents=True)
        self.source.mkdir()
        self.binding=destination(self.dest,self.allowed,[self.source])

    def test_destination_binding_and_scope(self):
        revalidate(self.binding,self.allowed,[self.source])
        with self.assertRaisesRegex(ValueError,"DESTINATION_SCOPE"):
            destination(self.source,self.allowed,[])
        with self.assertRaisesRegex(ValueError,"SOURCE_OVERLAP"):
            destination(self.dest,self.allowed,[self.allowed])
        with self.assertRaisesRegex(ValueError,"PATH"):
            destination(self.dest/"..",self.allowed,[])

    def test_destination_alias(self):
        alias=self.allowed/"alias"
        try:
            alias.symlink_to(self.dest,target_is_directory=True)
        except OSError:
            self.skipTest("OS symlink privilege unavailable")
        with self.assertRaisesRegex(ValueError,"ALIAS"):
            destination(alias,self.allowed,[self.source])

    def test_capacity_actual_filesystem_and_reserve(self):
        result=capacity(self.binding,snapshot_bytes=4096,media_bytes=2048,
                        workspace_bytes=4096,publication_bytes=6144,reserve_bytes=1024)
        self.assertEqual(result.required,17408)
        self.assertGreaterEqual(result.free,result.required)
        self.assertEqual(result.reserve,1024)
        with self.assertRaisesRegex(OSError,"INSUFFICIENT_CAPACITY"):
            capacity(self.binding,snapshot_bytes=MAX_BYTES,media_bytes=0,
                     workspace_bytes=0,publication_bytes=0,reserve_bytes=0)
        with self.assertRaisesRegex(ValueError,"BYTES"):
            capacity(self.binding,snapshot_bytes=MAX_BYTES,media_bytes=1,
                     workspace_bytes=0,publication_bytes=0,reserve_bytes=0)

    def test_destination_replacement(self):
        old=self.allowed/"old"
        self.dest.rename(old)
        self.dest.mkdir()
        with self.assertRaisesRegex(ValueError,"DESTINATION_CHANGED"):
            revalidate(self.binding,self.allowed,[self.source])

    def test_identity_exact_no_key_material(self):
        validate_identity("cabinet-a","cabinet-a","pair-a","pair-a","key-id-a","key-id-a")
        for actual in (("cabinet-b","pair-a","key-id-a"),("cabinet-a","pair-b","key-id-a"),("cabinet-a","pair-a","key-id-b")):
            with self.assertRaisesRegex(ValueError,"IDENTITY_MISMATCH"):
                validate_identity("cabinet-a",actual[0],"pair-a",actual[1],"key-id-a",actual[2])

    def test_retention_dry_run_preserves_files(self):
        rows=[Generation("old",1,"RECOVERABLE"),Generation("last",2,"RECOVERABLE"),
              Generation("new-unverified",3,"UNKNOWN"),Generation("failed",4,"FAILED")]
        for g in rows:
            (self.dest/g.pair_id).write_bytes(g.pair_id.encode())
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.dest.iterdir()}
        plan=retention_dry_run(rows,keep=1)
        self.assertEqual(plan["candidates"],("old",))
        self.assertEqual(set(plan["preserve"]),{"last","new-unverified","failed"})
        self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.dest.iterdir()})
        self.assertEqual(retention_dry_run(rows[2:],keep=1)["status"],"HOLD_NO_RECOVERABLE")
        with self.assertRaisesRegex(ValueError,"DUPLICATE"):
            retention_dry_run([rows[0],rows[0]],keep=1)
        with self.assertRaisesRegex(ValueError,"KEEP"):
            retention_dry_run(rows,keep=0)

    def test_measured_observation_no_threshold(self):
        point=time.time_ns()
        p=self.dest/"synthetic"
        p.write_bytes(b"synthetic")
        incident=time.time_ns()
        started=time.monotonic_ns()
        self.assertEqual(p.read_bytes(),b"synthetic")
        verified=time.monotonic_ns()
        metrics=observation(point_ns=point,incident_ns=incident,started_ns=started,verified_ns=verified)
        self.assertGreaterEqual(metrics["rpo_ns"],0)
        self.assertGreaterEqual(metrics["rto_ns"],0)
        with self.assertRaisesRegex(ValueError,"OBSERVATION"):
            observation(point_ns=2,incident_ns=1,started_ns=0,verified_ns=1)

if __name__=="__main__":
    unittest.main(verbosity=2)
