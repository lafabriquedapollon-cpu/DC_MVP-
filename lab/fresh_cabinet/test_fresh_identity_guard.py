"""Contract slice: execute the candidate setup preflight, never import a DB.

Dependencies are stubs for this preflight only. No Windows/runtime/SQLCipher proof.
"""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

TARGET = Path(os.environ.get("DC_FRESH_TARGET", Path(__file__).with_name("new_cabinet_setup.py"))).resolve()

class FreshIdentityGuard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dc-fresh-contract-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"ENVIRONMENT":"cabinet"}, clear=True)
        self.env.start(); self.addCleanup(self.env.stop)
        self.config = types.ModuleType("backend.config")
        self.config.settings = types.SimpleNamespace(SUPERADMIN_EMAIL="platform@example.invalid")
        backend = types.ModuleType("backend"); backend.__path__ = []
        sqlalchemy = types.ModuleType("sqlalchemy"); sqlalchemy.__path__ = []
        engine = types.ModuleType("sqlalchemy.engine")
        def deny_db(*args):
            raise AssertionError("DB path resolution reached before admission")
        engine.make_url = deny_db
        modules = patch.dict(sys.modules, {"backend": backend, "backend.config": self.config,
                                          "sqlalchemy": sqlalchemy, "sqlalchemy.engine": engine})
        modules.start(); self.addCleanup(modules.stop)
        spec = importlib.util.spec_from_file_location("fresh_candidate", TARGET)
        self.module = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.module)
        self.password = "synthetic-not-a-real-password"

    def tearDown(self):
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn("backend.database", sys.modules)

    def check(self, email, message, *, resume=False, error=RuntimeError):
        with self.assertRaisesRegex(error, message):
            self.module.provision_new_cabinet(email, self.password, resume=resume)

    def test_reserved_exact(self):
        self.check("platform@example.invalid", "Platform identity cannot")

    def test_reserved_normalized(self):
        self.check(" PLATFORM@EXAMPLE.INVALID ", "Platform identity cannot")

    def test_reserved_resume_denied(self):
        self.check("platform@example.invalid", "Platform identity cannot", resume=True)

    def test_missing_configuration(self):
        self.config.settings.SUPERADMIN_EMAIL = " "
        self.check("dentist@example.invalid", "Explicit platform identity required")

    def test_invalid_configuration(self):
        self.config.settings.SUPERADMIN_EMAIL = "not-an-email"
        self.check("dentist@example.invalid", "Explicit platform identity required")

    def test_different_clinical_identity_reaches_existing_path_gate(self):
        self.check("dentist@example.invalid", "Every new cabinet path must be explicit")

    def test_environment_guard_preserved(self):
        os.environ["ENVIRONMENT"] = "development"
        self.check("dentist@example.invalid", "requires ENVIRONMENT=cabinet")

    def test_credentials_guard_preserved(self):
        self.check("invalid", "owner email and password", error=ValueError)


if __name__ == "__main__":
    unittest.main(verbosity=2)
