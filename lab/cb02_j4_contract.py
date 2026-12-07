"""J4 synthetic contract; direct import of the recovered pure parser."""
import ast
import copy
import dataclasses
import datetime
import importlib.util
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "backend/services/bot/guided_nlu_cb02.py"
CORPUS = json.loads((ROOT / "lab/cb02_synthetic_corpus_20261207.json").read_text(encoding="utf-8"))
TODAY = datetime.date.fromisoformat(CORPUS["cabinet_today"])
SCOPE = CORPUS["principal_scope"]
spec = importlib.util.spec_from_file_location("cb02_pure_under_test", SOURCE)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
QUESTIONS = {"patient": "Quel patient ?", "date": "Quelle date ?", "time": "À quelle heure ?", "motif": "Quel motif"}

def parse(message, scope=SCOPE, previous=None, today=TODAY):
    return module.parse_guided_french(message, cabinet_today=today, principal_scope=scope, previous=previous)

class Contract(unittest.TestCase):
    def safe(self, result):
        data = dataclasses.asdict(result)
        self.assertIs(data["executable"], False)
        self.assertFalse({"action_id", "pending_action_id", "proposal"} & data.keys())
        if result.status == "refused":
            self.assertTrue(result.reason)
            self.assertEqual(result.fields, {})
            self.assertIsNone(result.bound_scope)
        else:
            self.assertEqual(result.bound_scope, SCOPE)
        for f in result.fields.values():
            self.assertEqual(set(f), {"value", "source", "rule"})
            self.assertTrue(all(isinstance(v,str) and v for v in f.values()))

    def test_manifest(self):
        self.assertEqual(len(CORPUS["cases"]), 77)
        self.assertEqual(len({c["message"] for c in CORPUS["cases"]}), 77)
        self.assertEqual(len({c["id"] for c in CORPUS["cases"]}), 77)

    def test_stdlib(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        allowed = {"__future__", "dataclasses", "datetime", "re", "unicodedata"}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                self.assertTrue(all(a.name in allowed for a in n.names))
            if isinstance(n, ast.ImportFrom):
                self.assertIn(n.module, allowed)
        self.assertFalse(any(k.startswith(("backend", "sqlalchemy", "openai")) for k in sys.modules))

    def test_stateful(self):
        original = parse("Prépare RDV patient 101 demain 10h contrôle")
        snapshot = copy.deepcopy(dataclasses.asdict(original))
        self.assertEqual(original.status, "preview_only")
        for msg, key, value in [("Corrige la date 2026-12-10","date","2026-12-10"),("Corrige l'heure 11h30","time","11:30")]:
            with self.subTest(msg=msg):
                got = parse(msg, previous=original)
                self.safe(got)
                self.assertEqual(got.status,"preview_only")
                self.assertEqual(got.fields[key]["value"],value)
                self.assertEqual(got.fields[key]["source"],"explicit_correction")
                self.assertEqual(got.fields["patient"]["source"],"carried_unverified_patient")
                for k in original.fields:
                    if k != key:
                        self.assertEqual(got.fields[k]["value"],original.fields[k]["value"])
                self.assertEqual(dataclasses.asdict(original),snapshot)
        for msg,scope,prior in [
            ("Corrige l'heure 11h", "SYNTHETIC_TENANT_B:ACTOR_A",original),
            ("Corrige l'heure 11h", "SYNTHETIC_TENANT_A:ACTOR_B",original),
            ("Corrige l'heure 11h", SCOPE,None),
            ("Corrige date et heure demain 11h", SCOPE,original),
            ("Corrige l'heure 11h demain", SCOPE,original),
            ("Corrige la date demain 11h", SCOPE,original),
            ("Confirme le RDV", SCOPE,original),
            ("Corrige l'heure 11h aujourd'hui demain", SCOPE,original),
            ("Corrige la date demain 25h", SCOPE,original),
            ("Corrige l'heure 11h patient 202", SCOPE,original),
        ]:
            with self.subTest(msg=msg, scope=scope, prior=prior is not None):
                got = parse(msg,scope,prior)
                self.safe(got)
                self.assertEqual(got.status,"refused")
        self.assertEqual(dataclasses.asdict(original),snapshot)

    def test_invalid_inputs(self):
        for msg, scope, today in [(None,SCOPE,TODAY),("",SCOPE,TODAY),("a"*161,SCOPE,TODAY),("Agenda demain","",TODAY),("Agenda demain",SCOPE,None),("Agenda demain",SCOPE,datetime.datetime(2026,12,7))]:
            with self.subTest(msg=msg,scope=scope,today=today):
                got = parse(msg,scope,today=today)
                self.safe(got)
                self.assertEqual(got.status,"refused")

def make_case(case):
    def test(self):
        result = parse(case["message"])
        expected = case["expected"]
        self.safe(result)
        self.assertEqual(result.status, expected["status"])
        self.assertEqual(result.intent, expected["intent"])
        self.assertEqual({k:v["value"] for k,v in result.fields.items()}, expected["fields"])
        if result.status == "clarification":
            self.assertTrue(result.question.startswith(QUESTIONS[expected["missing_field"]]))
        else:
            self.assertIsNone(result.question)
        if "patient" in result.fields:
            self.assertEqual(result.fields["patient"]["source"],"explicit_unverified")
        self.assertEqual(dataclasses.asdict(parse(case["message"])),dataclasses.asdict(result))
    return test

for case in CORPUS["cases"]:
    setattr(Contract, "test_" + case["id"].replace("-","_"), make_case(case))

if __name__ == "__main__":
    unittest.main(verbosity=2)
