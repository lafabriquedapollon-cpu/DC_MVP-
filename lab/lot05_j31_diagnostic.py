"""J3.1 FUE-0: characterize defects on exact J2 product source, fake data only.

A passing diagnostic test reproduces a defect, NOT a successful security gate.
No product edits, runtime bootstrap, clinical DB, authorization or import.
"""
import ast
from dataclasses import replace
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import importlib
from sqlalchemy import MetaData, Table, Column, Integer
from lab.lot05_j22_inspector_test import package, mod

mapping = importlib.import_module(package.__name__+".legacy_sql_mapping_v15")
manifest = importlib.import_module(package.__name__+".legacy_sql_target_manifest_v15")
csv_mapping = importlib.import_module(package.__name__+".legacy_migration_csv_mapping_lab_v15")
ROOT = Path(__file__).resolve().parents[1]

class Diagnostic(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="dc-j31-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve(strict=True)

    def test_recomputed_digest_accepts_structurally_invalid_draft(self):
        path = self.root/"schema.sql"
        path.write_text("CREATE TABLE patients (id INTEGER, label TEXT);",encoding="utf-8")
        source=mod.inspect_staged_copy(path,self.root,dialect="sqlite",attested_offline_copy=True)
        target=mapping.TargetSnapshot("synthetic-v1",(mapping.TargetTable("patients",("id","label")),))
        choices=(mapping.TableDecision("patients","patients",(mapping.ColumnDecision("id","id"),mapping.ColumnDecision("label","label"))),)
        original=mapping.build_mapping_draft(source,target,choices,source_software="synthetic",source_version=None,profile_version=1)
        forged_choices=(mapping.TableDecision("patients","patients",(mapping.ColumnDecision("id","unknown_destination"),)),)
        with self.assertRaises(mapping.MappingRejected):
            mapping.build_mapping_draft(source,target,forged_choices,source_software="synthetic",source_version=None,profile_version=1)
        forged=replace(original,decisions=forged_choices)
        payload=mapping._payload(profile_version=forged.profile_version,source_software=forged.source_software,
            source_version=forged.source_version,file_sha=forged.source_file_sha256,source_sha=forged.source_schema_sha256,
            target_sha=forged.target_schema_sha256,target_revision=forged.target_schema_revision,decisions=forged.decisions)
        forged=replace(forged,profile_sha256=mapping._digest(payload))
        result=mapping.revalidate_mapping_draft(forged,source,target)
        self.assertTrue(result.exact_source_and_target)
        self.assertFalse(result.import_permitted)
        self.assertFalse(result.admin_approved)
        print("J31_OBSERVED_INVALID_DRAFT_REVALIDATED",flush=True)

    def test_declared_manifest_canonical_revision_refused(self):
        tree=ast.parse((ROOT/"backend/core/schema_runtime.py").read_text(encoding="utf-8"))
        heads=[ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="CURRENT_ALEMBIC_HEAD" for t in n.targets)]
        self.assertEqual(len(heads),1)
        head=heads[0]
        self.assertNotEqual(head,manifest.DECLARED_EXPECTED_ALEMBIC_HEAD)
        metadata=MetaData()
        Table("patients",metadata,Column("id",Integer,primary_key=True))
        with self.assertRaisesRegex(manifest.TargetManifestRefused,"DECLARED_ALEMBIC_REVISION_MISMATCH"):
            manifest.build_declared_target_manifest(metadata,requested_tables=("patients",),declared_revision=head)
        with self.assertRaisesRegex(manifest.TargetManifestRefused,"INVALID_DECLARED_REVISION"):
            manifest.build_declared_target_manifest(metadata,requested_tables=("patients",),declared_revision=manifest.DECLARED_EXPECTED_ALEMBIC_HEAD)
        print("J31_OBSERVED_CANONICAL_MANIFEST_REFUSED",flush=True)

    def test_csv_rows_differ_from_hashed_file(self):
        path=self.root/"fixture.csv"
        original=b"legacy_id,given_name,family_name\nFAKE1,Synthetic,One\n"
        changed=original+b"FAKE2,Synthetic,Two\n"
        path.write_bytes(original)
        choices=tuple(mapping.ColumnDecision(c,c) for c in ("legacy_id","given_name","family_name"))
        flags=dict(lab_only_synthetic_fixture=True,attested_offline_copy=True)
        draft=csv_mapping.draft_synthetic_patient_mapping(path,self.root,decisions=choices,source_software="synthetic",source_version="v1",**flags)
        control=csv_mapping.simulate_synthetic_patient_csv(path,self.root,draft,**flags)
        self.assertEqual(control.counts_by_entity,{"patients":1})
        real_open=Path.open
        opens=[]
        saved=self.root/"original.csv"
        replacement=self.root/"replacement.csv"
        replacement.write_bytes(changed)
        def interpose(p,*args,**kwargs):
            mode=args[0] if args else kwargs.get("mode","r")
            if p==path and mode=="r":
                opens.append(mode)
                if len(opens)==2:
                    # Deterministic scheduling of a path swap around actual open.
                    # Open real replacement bytes, restore original inode while
                    # that file descriptor stays pinned. No fake parser or hash.
                    os.replace(path,saved)
                    os.replace(replacement,path)
                    try:
                        stream=real_open(p,*args,**kwargs)
                    finally:
                        os.replace(path,replacement)
                        os.replace(saved,path)
                    return stream
            return real_open(p,*args,**kwargs)
        with patch.object(Path,"open",interpose):
            result=csv_mapping.simulate_synthetic_patient_csv(path,self.root,draft,**flags)
        self.assertEqual(len(opens),2)
        self.assertEqual(result.counts_by_entity,{"patients":2})
        self.assertEqual(result.input_sha256,hashlib.sha256(original).hexdigest())
        self.assertEqual(path.read_bytes(),original)
        self.assertFalse(result.import_permitted)
        self.assertEqual(result.target_rows_written,0)
        print("J31_OBSERVED_CSV_SCAN_HASH_MISMATCH",flush=True)

if __name__=="__main__":
    unittest.main()
