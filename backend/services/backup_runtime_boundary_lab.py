"""Explicit R33-D rehearsal adapters. No implicit activation or global coverage."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys

from backend.services.backup_orchestration_lab import OperationQuiescence

FLAG="DC_R33_BOUNDARY_LAB"

class RehearsalRuntimeBoundary:
    def __init__(self):
        self._gate=OperationQuiescence()
        self._root=self._guard()

    def _guard(self):
        from backend.core.runtime_safety import is_explicitly_isolated
        from backend.core.paths import AppPaths
        if (os.environ.get(FLAG)!="1" or os.environ.get("GITHUB_ACTIONS")!="true"
                or os.environ.get("ENVIRONMENT")!="e2e_install_rehearsal"
                or getattr(sys,"frozen",False)):
            raise ValueError("R33_BOUNDARY_GUARD")
        root=Path(os.environ["DC_LAB_ROOT"])
        if (root.parent!=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
                or root.resolve(strict=True)!=root
                or not root.name.startswith(("dc-j41-r22-r28-r30-c-final-","dc-j41-win-r22-r28-r30-c-final-"))):
            raise ValueError("R33_BOUNDARY_ROOT")
        source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
        if (os.environ.get("DATABASE_URL")!=f"sqlite:///{source}"
                or os.environ.get("MEDIA_ROOT")!=str(media)
                or os.environ.get("DIGITALCROWN_USER_DATA_DIR")!=str(data)
                or os.environ.get("DIGITALCROWN_RUNTIME_DIR")!=str(root/"runtime")
                or AppPaths.get_user_data_dir()!=data
                or AppPaths.get_runtime_dir()!=root/"runtime"
                or not is_explicitly_isolated(os.environ["DATABASE_URL"])
                or os.environ.get("PATIENT_COMPANION_RELAY_URL")
                or os.environ.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET")):
            raise ValueError("R33_BOUNDARY_CONFIG")
        return root

    def require(self):
        if self._guard()!=self._root:
            raise ValueError("R33_BOUNDARY_CHANGED")

    @property
    def gate(self):
        return self._gate

    @contextmanager
    def writer(self,kind,*,lease=None):
        self.require()
        with self._gate.writer(kind,lease=lease) as token:
            yield token

    @contextmanager
    def db_session(self,*,lease=None):
        with self.writer("db",lease=lease):
            from backend import database
            engine=database.engine
            if (engine.dialect.name!="sqlite" or engine.dialect.driver!="pysqlcipher"
                    or Path(engine.url.database).resolve(strict=True)!=self._root/"fresh-rehearsal.db"):
                raise ValueError("R33_BOUNDARY_ENGINE")
            with database.SessionLocal() as session:
                yield session

    def stage_attachment(self,binding,data,*,lease=None):
        with self.writer("media",lease=lease):
            from backend.services.acte_attachment_storage import stage_attachment
            return stage_attachment(binding,data)

    def append_attachment(self,user,aid,data):
        # Hold one root lease across DB and media publication, including close.
        with self.writer("db") as lease:
            with self.db_session(lease=lease) as session:
                with self.writer("media",lease=lease):
                    from backend.services.acte_attachment_storage import append_upload
                    return append_upload(session,user,aid,data)
