"""J2.2 synthetic-only adversarial contract tests; no network or clinical data."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
# Load exact service source and its real relative helper without executing
# backend/__init__.py, which imports ORM and unrelated application runtime.
# This is a service-level contract, not an application integration test.
import importlib
import sys
import types
services = Path(__file__).resolve().parents[1] / "backend" / "services"
package = types.ModuleType("dc_inspector_contract")
package.__path__ = [str(services)]
sys.modules[package.__name__] = package
mod = importlib.import_module(package.__name__ + ".legacy_sql_inspector_v15")


class InspectorContract(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="dc-j22-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve(strict=True)
        self.root = self.base / "staged"
        self.root.mkdir()
        self.sql = self.root / "fixture.sql"
        self.db = self.root / "fixture.db"

    def inspect(self, path=None, dialect="sqlite", attested=True):
        return mod.inspect_staged_copy(path or self.sql, self.root, dialect=dialect,
                                       attested_offline_copy=attested)

    def good(self, text, dialect):
        self.sql.write_text(text, encoding="utf-8")
        before = self.sql.read_bytes()
        r = self.inspect(dialect=dialect)
        self.assertEqual(r.sha256, hashlib.sha256(before).hexdigest())
        self.assertEqual(r.file_size_bytes, len(before))
        self.assertEqual(self.sql.read_bytes(), before)
        self.assertFalse(r.import_permitted)
        self.assertFalse(r.mapping_approved)
        self.assertFalse(r.dry_run_completed)
        self.assertIsNone(r.row_counts)
        return r

    def bad(self, text, dialect, marker):
        self.sql.write_text(text, encoding="utf-8")
        before = self.sql.read_bytes()
        with self.assertRaisesRegex(mod.UnsafeSource, marker):
            self.inspect(dialect=dialect)
        self.assertEqual(before, self.sql.read_bytes())

    def database(self, ddl):
        # sqlite3.Connection.__exit__ commits/rolls back but does not close.
        # Release the fixture handle before the production exclusive reader.
        with closing(sqlite3.connect(self.db)) as c:
            with c:
                c.execute(ddl)
        return self.db

    def test_pg(self):
        r = self.good('CREATE TABLE Public.Patient (ID INTEGER PRIMARY KEY, "Label" VARCHAR(40) NOT NULL, d UUID);',"postgresql")
        self.assertEqual(r.tables[0].source_name,"public.patient")
        self.assertEqual([c.name for c in r.tables[0].columns],["id","Label","d"])

    def test_mysql(self):
        r = self.good('CREATE TABLE '+chr(96)+'Patient'+chr(96)+' (id INT UNSIGNED, label VARCHAR(40));',"mysql")
        self.assertEqual(r.tables[0].columns[0].declared_type,"INT UNSIGNED")

    def test_mariadb(self):
        self.good("CREATE TABLE patient (id BIGINT, label LONGTEXT);","mariadb")

    def test_sqlite_ddl(self):
        self.good("CREATE TABLE patient (id INTEGER PRIMARY KEY, label TEXT, cost NUMERIC(8,2));","sqlite")

    def test_pg_backticks(self):
        self.bad("CREATE TABLE "+chr(96)+"patient"+chr(96)+" (id INTEGER);","postgresql","DIALECT_IDENTIFIER_UNSUPPORTED")

    def test_pg_unsigned(self):
        self.bad("CREATE TABLE patient (id INT UNSIGNED);","postgresql","DIALECT_TYPE_UNSUPPORTED")

    def test_mysql_uuid(self):
        self.bad("CREATE TABLE patient (id UUID);","mysql","DIALECT_TYPE_UNSUPPORTED")

    def test_mysql_double_quote(self):
        self.bad('CREATE TABLE "patient" (id INTEGER);',"mysql","DIALECT_IDENTIFIER_UNSUPPORTED")

    def test_pg_case_collision(self):
        self.bad("CREATE TABLE patient (x INTEGER, X INTEGER);","postgresql","DUPLICATE_SCHEMA_IDENTITY")

    def test_quoted_case_collision(self):
        self.bad('CREATE TABLE patient ("x" INTEGER, "X" INTEGER);',"postgresql","DUPLICATE_SCHEMA_IDENTITY")

    def test_table_case_collision(self):
        self.bad("CREATE TABLE patient (x INTEGER); CREATE TABLE Patient (x INTEGER);","mysql","DUPLICATE_SCHEMA_IDENTITY")

    def test_unknown_suffix(self):
        self.bad("CREATE TABLE patient (id INTEGER GARBAGE);","postgresql","UNSUPPORTED_COLUMN_TYPE_SUFFIX")

    def test_array(self):
        self.bad("CREATE TABLE patient (id INTEGER[]);","postgresql","UNSUPPORTED_COLUMN_TYPE_SUFFIX")

    def test_unknown_type(self):
        self.bad("CREATE TABLE patient (id MADEUP);","sqlite","UNSUPPORTED_COLUMN_TYPE")

    def test_invalid_precision(self):
        self.bad("CREATE TABLE patient (cost DECIMAL(2,5));","mysql","TYPE_PARAMETERS_UNSUPPORTED")

    def test_default_not_exported(self):
        r = self.good("CREATE TABLE patient (id INTEGER, label TEXT DEFAULT 'SYNTHETIC_PRIVATE_MARKER');","postgresql")
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER",str(r.to_dict()))

    def test_rows_not_exported(self):
        r = self.good("CREATE TABLE patient (id INTEGER, label TEXT); INSERT INTO patient VALUES (1,'SYNTHETIC_PRIVATE_MARKER');","sqlite")
        self.assertIn("OTHER_SQL_NOT_PARSED",r.warnings)
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER",str(r.to_dict()))

    def test_alter_refused(self):
        self.bad("CREATE TABLE patient (id INTEGER); ALTER TABLE patient ADD x TEXT;","sqlite","UNSUPPORTED_SQL_STATEMENT")

    def test_executable_comment_refused(self):
        self.bad("/*! CREATE TABLE hidden (id INTEGER) */; CREATE TABLE patient (id INTEGER);","mysql","UNSUPPORTED_SQL_LEXICAL_MODE")

    def test_dollar_quote_refused(self):
        self.bad("CREATE TABLE patient (label TEXT DEFAULT $$abc$$);","postgresql","UNSUPPORTED_SQL_LEXICAL_MODE")

    def test_malformed(self):
        self.bad("CREATE TABLE patient (id INTEGER;","sqlite","AMBIGUOUS_SQL_LEXING")

    def test_sqlite_native(self):
        p = self.database("CREATE TABLE patient (id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
        before = p.read_bytes()
        r = self.inspect(p)
        self.assertEqual(r.sha256,hashlib.sha256(before).hexdigest())
        self.assertEqual(r.tables[0].source_name,"patient")
        self.assertTrue(r.tables[0].columns[0].primary_key)
        self.assertEqual(before,p.read_bytes())
        self.assertEqual(list(self.root.iterdir()),[p])

    def test_sqlite_private_type_refused(self):
        p = self.database('CREATE TABLE patient (id "TEXT SYNTHETIC_PRIVATE_MARKER")')
        with self.assertRaises(mod.UnsafeSource) as cm:
            self.inspect(p)
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER",str(cm.exception))
        self.assertEqual(str(cm.exception),"UNSUPPORTED_SQLITE_DECLARED_TYPE")

    def test_sqlite_unsafe_identifier(self):
        p = self.database('CREATE TABLE "SYNTHETIC PRIVATE" (id TEXT)')
        with self.assertRaisesRegex(mod.UnsafeSource,"IDENTIFIER_OUTSIDE_SAFE_SUBSET"):
            self.inspect(p)

    def test_sqlite_generated_column(self):
        p = self.database("CREATE TABLE patient (id INTEGER, x INTEGER GENERATED ALWAYS AS (id+1))")
        with self.assertRaisesRegex(mod.UnsafeSource,"SQLITE_COLUMN_UNSUPPORTED"):
            self.inspect(p)

    def test_sqlite_sidecar(self):
        p = self.database("CREATE TABLE patient (id INTEGER)")
        p.with_name(p.name+"-wal").write_bytes(b"synthetic")
        with self.assertRaisesRegex(mod.UnsafeSource,"SQLITE_SIDECAR_REQUIRES_COLD_COPY"):
            self.inspect(p)

    def test_sqlite_bad_magic(self):
        self.db.write_bytes(b"not sqlite")
        with self.assertRaisesRegex(mod.UnsafeSource,"SQLITE_MAGIC_MISMATCH"):
            self.inspect(self.db)

    def test_attestation(self):
        self.sql.write_text("CREATE TABLE patient (id INTEGER);")
        with self.assertRaisesRegex(mod.UnsafeSource,"OFFLINE_COPY_ATTESTATION_REQUIRED"):
            self.inspect(attested=False)

    def test_outside(self):
        p = self.base / "outside.sql"
        p.write_text("CREATE TABLE patient (id INTEGER);")
        with self.assertRaisesRegex(mod.UnsafeSource,"OUTSIDE_STAGING_ROOT"):
            self.inspect(p)

    def test_hardlink(self):
        p = self.base / "outside.sql"
        p.write_text("CREATE TABLE patient (id INTEGER);")
        os.link(p,self.sql)
        with self.assertRaisesRegex(mod.UnsafeSource,"HARDLINK_SOURCE_FORBIDDEN"):
            self.inspect()

    @unittest.skipUnless(os.name=="posix","POSIX symbolic links; native Windows reader tested separately")
    def test_symlink(self):
        p = self.base / "outside.sql"
        p.write_text("CREATE TABLE patient (id INTEGER);")
        self.sql.symlink_to(p)
        with self.assertRaisesRegex(mod.UnsafeSource,"SYMLINK_FORBIDDEN"):
            self.inspect()

    @unittest.skipUnless(os.name=="posix","POSIX pinned descriptor mutation probe")
    def test_in_place_mutation(self):
        self.sql.write_text("CREATE TABLE patient (id INTEGER);")
        read = mod._bounded_read
        def mutate(fd,size):
            result = read(fd,size)
            self.sql.write_text("CREATE TABLE patient (id BOOLEAN);")
            return result
        with patch.object(mod,"_bounded_read",side_effect=mutate):
            with self.assertRaisesRegex(mod.UnsafeSource,"SOURCE_CHANGED_DURING_INSPECTION"):
                self.inspect()

    @unittest.skipUnless(os.name=="posix","POSIX pinned descriptor replacement probe")
    def test_path_replacement(self):
        self.sql.write_text("CREATE TABLE patient (id INTEGER);")
        other = self.root / "replacement.sql"
        other.write_bytes(self.sql.read_bytes())
        read = mod._bounded_read
        def mutate(fd,size):
            result = read(fd,size)
            os.replace(other,self.sql)
            return result
        with patch.object(mod,"_bounded_read",side_effect=mutate):
            with self.assertRaisesRegex(mod.UnsafeSource,"SOURCE_CHANGED_DURING_INSPECTION"):
                self.inspect()

    @unittest.skipUnless(os.name=="nt","Windows native exclusive reader probe")
    def test_windows_exclusive_read(self):
        self.sql.write_text("CREATE TABLE patient (id INTEGER);")
        read = os.read
        blocked = []
        def attempt(fd,size):
            if not blocked:
                try:
                    with self.sql.open("r+b"):
                        pass
                except PermissionError:
                    blocked.append(True)
                else:
                    self.fail("Concurrent writer was not denied")
            return read(fd,size)
        with patch.object(os,"read",side_effect=attempt):
            self.inspect()
        self.assertEqual(blocked,[True])


class OfflinePlanContract(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="dc-j23-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve(strict=True)
        self.db = self.root / "fixture.db"
        self.planner = importlib.import_module(package.__name__ + ".legacy_sql_offline_plan_v15")
        m = importlib.import_module(package.__name__ + ".legacy_sql_mapping_v15")
        with closing(sqlite3.connect(self.db)) as c:
            with c:
                c.execute("CREATE TABLE patients (id INTEGER, label TEXT)")
                c.execute("CREATE TABLE appointments (id INTEGER, patient_ref INTEGER)")
                c.executemany("INSERT INTO patients VALUES (?,?)", [(1,"SYNTHETIC_PRIVATE_MARKER"),(2,"fake")])
                c.executemany("INSERT INTO appointments VALUES (?,?)", [(11,1),(12,2),(13,99)])
        self.before = self.db.read_bytes()
        self.target = m.TargetSnapshot("synthetic-v1", (
            m.TargetTable("patients",("id","label")),
            m.TargetTable("appointments",("id","patient_ref")),
        ))
        inspection = mod.inspect_staged_copy(self.db,self.root,dialect="sqlite",attested_offline_copy=True)
        decisions = tuple(m.TableDecision(t.source_name,t.source_name,
                          tuple(m.ColumnDecision(c.name,c.name) for c in t.columns))
                          for t in inspection.tables)
        self.draft = m.build_mapping_draft(inspection,self.target,decisions,
                        source_software="synthetic",source_version=None,profile_version=1)

    def assess(self, **overrides):
        options = dict(draft=self.draft,target_snapshot=self.target,
            source_id_columns={"patients":"id","appointments":"id"},
            reference_rules=(self.planner.ReferenceRule("appointments","patient_ref","patients"),),
            attested_offline_copy=True)
        options.update(overrides)
        return self.planner.assess_cold_sqlite_copy(self.db,self.root,**options)

    def test_planner_memory_only(self):
        calls = []
        connect = sqlite3.connect
        def memory_only(*args, **kwargs):
            self.assertEqual(args[0],":memory:")
            calls.append(args[0])
            return connect(*args, **kwargs)
        with patch.object(sqlite3,"connect",side_effect=memory_only):
            r = self.assess()
        self.assertEqual(len(calls),2)
        self.assertEqual(r.source_sha256,hashlib.sha256(self.before).hexdigest())
        self.assertEqual(r.counts_by_entity,{"patients":2,"appointments":3})
        self.assertEqual((r.reference_count,r.orphan_references),(3,1))
        self.assertEqual((r.duplicate_legacy_ids,r.missing_legacy_ids),(0,0))
        self.assertEqual(r.target_rows_written,0)
        self.assertFalse(r.import_permitted)
        self.assertFalse(r.human_mapping_approved)
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER",str(r.to_dict()))
        self.assertEqual(self.before,self.db.read_bytes())
        self.assertEqual([self.db],list(self.root.iterdir()))
        self.assertEqual(r.plan_sha256,self.assess().plan_sha256)

    def mutate(self):
        with closing(sqlite3.connect(self.db)) as c:
            with c:
                c.execute("INSERT INTO patients VALUES (3,'fake')")

    def test_planner_changed_source(self):
        self.mutate()
        with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"SOURCE_OR_TARGET_DRAFT_CHANGED"):
            self.assess()

    def test_planner_mutation_during_scan(self):
        scan = self.planner._get_keys
        changed = []
        def change(connection,table,column):
            if not changed:
                self.mutate()
                changed.append(True)
            result = scan(connection,table,column)
            if table == "patients":
                self.assertEqual(result[1],2)
            return result
        with patch.object(self.planner,"_get_keys",side_effect=change):
            with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"SOURCE_CHANGED_DURING_PLAN"):
                self.assess()
        self.assertTrue(changed)

    def test_planner_replacement(self):
        scan = self.planner._get_keys
        changed = []
        def change(connection,table,column):
            if not changed:
                replacement = self.root / "replacement.db"
                replacement.write_bytes(self.before)
                os.replace(replacement,self.db)
                changed.append(True)
            return scan(connection,table,column)
        with patch.object(self.planner,"_get_keys",side_effect=change):
            with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"SOURCE_CHANGED_DURING_PLAN"):
                self.assess()
        self.assertTrue(changed)

    def test_planner_sidecar(self):
        scan = self.planner._get_keys
        def change(connection,table,column):
            self.db.with_name(self.db.name+"-wal").write_bytes(b"synthetic")
            return scan(connection,table,column)
        with patch.object(self.planner,"_get_keys",side_effect=change):
            with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"SOURCE_CHANGED_DURING_PLAN"):
                self.assess()

    def test_planner_no_attestation(self):
        with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"OFFLINE_COPY_ATTESTATION_REQUIRED"):
            self.assess(attested_offline_copy=False)

    def test_planner_missing_reference(self):
        with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"PATIENT_APPOINTMENT_REFERENCE_REQUIRED"):
            self.assess(reference_rules=())

    def test_planner_target_drift(self):
        from dataclasses import replace
        with self.assertRaisesRegex(self.planner.OfflinePlanRefused,"SOURCE_OR_TARGET_DRAFT_CHANGED"):
            self.assess(target_snapshot=replace(self.target,schema_revision="changed"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
