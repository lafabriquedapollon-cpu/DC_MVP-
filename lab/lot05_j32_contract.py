"""J3.2 synthetic-only contract. No live application or target writes."""
import ast
from dataclasses import replace
import hashlib
import importlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from sqlalchemy import MetaData, Table, Column, Integer, String
from lab.lot05_j22_inspector_test import package, mod

def service(name):
    return importlib.import_module(package.__name__+"."+name)

m=service("legacy_sql_mapping_v15")
manifest=service("legacy_sql_target_manifest_v15")
cm=service("legacy_migration_csv_mapping_lab_v15")
preview=service("legacy_migration_csv_preview_v15")
envelope=service("legacy_migration_csv_envelope_lab_v15")
projection=service("legacy_migration_open_dental_projection_lab_v15")
snap=service("legacy_migration_csv_snapshot_lab_v15")
FLAGS=dict(lab_only_synthetic_fixture=True,attested_offline_copy=True)
ROOT=Path(__file__).resolve().parents[1]

class Contract(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(prefix="dc-j32-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(strict=True)
        self.csv=self.root/"fixture.csv"
        self.raw=b"legacy_id,given_name,family_name\nFAKE1,Synthetic,One\n"
        self.csv.write_bytes(self.raw)
        self.choices=tuple(m.ColumnDecision(c,c) for c in ("legacy_id","given_name","family_name"))
        self.sql=self.root/"fixture.sql"
        self.sql.write_text("CREATE TABLE patients (id INTEGER, label TEXT);",encoding="utf-8")
        self.source=mod.inspect_staged_copy(self.sql,self.root,dialect="sqlite",attested_offline_copy=True)
        self.target=m.TargetSnapshot("synthetic-v1",(m.TargetTable("patients",("id","label","password_hash")),))
        self.valid=(m.TableDecision("patients","patients",(m.ColumnDecision("id","id"),m.ColumnDecision("label","label"))),)
        self.draft=m.build_mapping_draft(self.source,self.target,self.valid,source_software="synthetic",source_version=None,profile_version=1)

    def resign(self, **changes):
        d=replace(self.draft,**changes)
        payload=m._payload(profile_version=d.profile_version,source_software=d.source_software,
            source_version=d.source_version,file_sha=d.source_file_sha256,source_sha=d.source_schema_sha256,
            target_sha=d.target_schema_sha256,target_revision=d.target_schema_revision,decisions=d.decisions)
        return replace(d,profile_sha256=m._digest(payload))

    def csv_draft(self):
        return cm.draft_synthetic_patient_mapping(self.csv,self.root,decisions=self.choices,source_software="synthetic",source_version="v1",**FLAGS)

    def simulate(self, draft):
        return cm.simulate_synthetic_patient_csv(self.csv,self.root,draft,**FLAGS)

    def envelope(self):
        return envelope.inspect_synthetic_csv_envelope(self.csv,self.root,syntax_profile="csv-comma-utf8",**FLAGS)

    def test_mapping_valid_canonical_and_unapproved(self):
        r=m.revalidate_mapping_draft(self.draft,self.source,self.target)
        self.assertTrue(r.exact_source_and_target)
        self.assertFalse(r.import_permitted)
        self.assertFalse(r.admin_approved)

    def test_mapping_resigned_invalid_destinations_and_coverage(self):
        for columns in ((m.ColumnDecision("id","unknown_destination"),),
                        (m.ColumnDecision("id","id"),),
                        (m.ColumnDecision("id","id"),m.ColumnDecision("label","id")),
                        (m.ColumnDecision("id","id"),m.ColumnDecision("label","password_hash")),
                        (m.ColumnDecision("id","id"),m.ColumnDecision("id","label")),
                        (m.ColumnDecision("id","id"),m.ColumnDecision("unknown","label"))):
            with self.subTest(columns=columns):
                forged=self.resign(decisions=(m.TableDecision("patients","patients",columns),))
                with self.assertRaises(m.MappingRejected):
                    m.revalidate_mapping_draft(forged,self.source,self.target)

    def test_mapping_resigned_noncanonical_order(self):
        forged=self.resign(decisions=(replace(self.valid[0],columns=tuple(reversed(self.valid[0].columns))),))
        with self.assertRaisesRegex(m.MappingRejected,"DRAFT_NOT_CANONICAL"):
            m.revalidate_mapping_draft(forged,self.source,self.target)

    def test_mapping_resigned_invalid_labels_and_version(self):
        for changes in (dict(profile_version=0),dict(profile_version=True),dict(source_software=""),dict(source_version="\n")):
            with self.subTest(changes=changes):
                with self.assertRaises(m.MappingRejected):
                    m.revalidate_mapping_draft(self.resign(**changes),self.source,self.target)

    def test_mapping_flags_and_drift(self):
        for flag in ("admin_approved","import_permitted","dry_run_completed"):
            for value in (True,0,None):
                with self.assertRaisesRegex(m.MappingRejected,"DRAFT_CANNOT_AUTHORIZE"):
                    m.revalidate_mapping_draft(replace(self.draft,**{flag:value}),self.source,self.target)
        r=m.revalidate_mapping_draft(self.draft,self.source,replace(self.target,schema_revision="changed"))
        self.assertFalse(r.exact_source_and_target)
        self.assertIn("TARGET_SCHEMA_CHANGED",r.mismatches)

    def test_manifest_canonical_revision(self):
        tree=ast.parse((ROOT/"backend/core/schema_runtime.py").read_text(encoding="utf-8"))
        heads=[ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="CURRENT_ALEMBIC_HEAD" for t in n.targets)]
        self.assertEqual(heads,[manifest.DECLARED_EXPECTED_ALEMBIC_HEAD])
        md=MetaData()
        Table("patients",md,Column("id",Integer,primary_key=True),Column("password_hash",String))
        r=manifest.build_declared_target_manifest(md,requested_tables=("patients",),declared_revision=heads[0])
        self.assertEqual(r.tables[0].columns,("id",))
        self.assertEqual(r.filtered_column_count,1)
        self.assertFalse(r.physical_schema_verified)
        self.assertFalse(r.import_permitted)
        with self.assertRaisesRegex(manifest.TargetManifestRefused,"DECLARED_ALEMBIC_REVISION_MISMATCH"):
            manifest.build_declared_target_manifest(md,requested_tables=("patients",),declared_revision="neo000000001")

    def test_csv_hash_counts_no_path_text_open_all_consumers(self):
        real_open=Path.open
        def deny_text(p,*args,**kw):
            mode=args[0] if args else kw.get("mode","r")
            if p==self.csv and "r" in mode and "b" not in mode:
                self.fail("source reopened as text")
            return real_open(p,*args,**kw)
        with patch.object(Path,"open",deny_text):
            d=self.csv_draft()
            r=self.simulate(d)
            v=preview.preview_synthetic_patient_csv(self.csv,self.root,**FLAGS)
            e=self.envelope()
            self.assertEqual(r.counts_by_entity,{"patients":1})
            self.assertEqual((v.row_count,e.row_count),(1,1))
            self.assertEqual({d.source_file_sha256,r.input_sha256,v.source_sha256,e.source_sha256},{hashlib.sha256(self.raw).hexdigest()})
            self.assertEqual(r.target_rows_written,0)
            self.assertFalse(r.import_permitted)
            self.assertIsNone(r.collisions)
            self.assertNotIn("FAKE1",str(r.to_public_dict()))
            self.assertEqual(self.csv.read_bytes(),self.raw)
            self.csv.write_bytes(b"PatNum,FName,LName\n1,FAKE_GIVEN_0001,FAKE_FAMILY_0001\n")
            p=projection.assess_synthetic_open_dental_patient_projection(self.csv,self.root,**FLAGS)
            self.assertEqual(p.candidate_patient_count,1)
            self.assertEqual(p.source_sha256,hashlib.sha256(self.csv.read_bytes()).hexdigest())
            self.assertFalse(p.import_permitted)

    def test_csv_mutation_refused_all_consumers(self):
        original_stream=snap._CsvSnapshot.stream
        for kind in ("mapping_draft","mapping_scan","preview","envelope","projection"):
            with self.subTest(kind=kind):
                raw=(b"PatNum,FName,LName\n1,FAKE_GIVEN_0001,FAKE_FAMILY_0001\n" if kind=="projection" else self.raw)
                self.csv.write_bytes(raw)
                draft=self.csv_draft() if kind=="mapping_scan" else None
                changed=[]
                def mutate(snapshot):
                    if not changed:
                        self.csv.write_bytes(raw+b"\n")
                        changed.append(True)
                    return original_stream(snapshot)
                cases={
                    "mapping_draft":(self.csv_draft,cm.SyntheticCsvMappingRefused),
                    "mapping_scan":(lambda:self.simulate(draft),cm.SyntheticCsvMappingRefused),
                    "preview":(lambda:preview.preview_synthetic_patient_csv(self.csv,self.root,**FLAGS),preview.CsvPatientPreviewRefused),
                    "envelope":(self.envelope,envelope.SyntheticExportEnvelopeRefused),
                    "projection":(lambda:projection.assess_synthetic_open_dental_patient_projection(self.csv,self.root,**FLAGS),projection.DocumentedDentalProjectionRefused),
                }
                fn,error=cases[kind]
                with patch.object(snap._CsvSnapshot,"stream",mutate):
                    with self.assertRaises(error):
                        fn()
                self.assertTrue(changed)

    def test_csv_same_bytes_replacement_refused(self):
        draft=self.csv_draft()
        original_stream=snap._CsvSnapshot.stream
        changed=[]
        def swap(snapshot):
            if not changed:
                p=self.root/"new.csv"
                p.write_bytes(self.raw)
                p.replace(self.csv)
                changed.append(True)
            return original_stream(snapshot)
        with patch.object(snap._CsvSnapshot,"stream",swap):
            with self.assertRaises(cm.SyntheticCsvMappingRefused):
                self.simulate(draft)
        self.assertTrue(changed)

    def test_csv_bom_tsv_formula_and_drift(self):
        self.csv.write_bytes(b"\xef\xbb\xbf"+self.raw)
        d=self.csv_draft()
        self.assertEqual(self.simulate(d).counts_by_entity,{"patients":1})
        self.csv.write_bytes(self.raw+b"FAKE2,Synthetic,Two\n")
        with self.assertRaises(cm.SyntheticCsvMappingRefused):
            self.simulate(d)
        tsv=self.root/"fixture.tsv"
        tsv.write_bytes(b"id\tlabel\nFAKE1\tSynthetic\n")
        v=envelope.inspect_synthetic_csv_envelope(tsv,self.root,syntax_profile="tsv-tab-utf8",**FLAGS)
        self.assertEqual((v.row_count,v.column_count),(1,2))
        self.csv.write_bytes(b"legacy_id,given_name,family_name\nFAKE1,=bad,One\n")
        with self.assertRaises(preview.CsvPatientPreviewRefused):
            preview.preview_synthetic_patient_csv(self.csv,self.root,**FLAGS)
        with self.assertRaises(envelope.SyntheticExportEnvelopeRefused):
            self.envelope()
        with self.assertRaises(cm.SyntheticCsvMappingRefused):
            self.simulate(self.csv_draft())

    def test_csv_flags_and_projection_fake_only(self):
        with self.assertRaises(cm.SyntheticCsvMappingRefused):
            cm.draft_synthetic_patient_mapping(self.csv,self.root,decisions=self.choices,source_software="synthetic",source_version="v1",attested_offline_copy=True)
        self.csv.write_bytes(b"PatNum,FName,LName\n1,Synthetic,One\n")
        with self.assertRaisesRegex(projection.DocumentedDentalProjectionRefused,"NON_FAKE_PATIENT_VALUES_FORBIDDEN"):
            projection.assess_synthetic_open_dental_patient_projection(self.csv,self.root,**FLAGS)

    def test_csv_duplicate_anomaly_no_target_claim(self):
        self.csv.write_bytes(self.raw+b"FAKE1,Synthetic,Two\n")
        r=self.simulate(self.csv_draft())
        self.assertEqual((r.counts_by_entity,r.duplicates,r.critical_count,r.accepted_candidate_rows),({"patients":2},1,1,1))
        self.assertIsNone(r.collisions)
        self.assertFalse(r.mapping_approved)
        self.assertFalse(r.import_permitted)

if __name__=="__main__":
    unittest.main()
