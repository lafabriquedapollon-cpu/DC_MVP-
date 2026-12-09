"""Explicit R33-D rehearsal adapters. No implicit activation or global coverage."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import threading

from backend.services.backup_orchestration_lab import OperationQuiescence

FLAG="DC_R33_BOUNDARY_LAB"
_media_lock=threading.RLock()
_media_runtime=None
_media_active=0


@contextmanager
def media_writer(*,lease=None):
    """Guard only the explicit LAB context; no change to ordinary product calls."""
    global _media_active
    with _media_lock:
        runtime=_media_runtime
        if runtime is None:
            if os.environ.get(FLAG)=="1" or lease is not None:
                raise RuntimeError("R33_MEDIA_BOUNDARY_REQUIRED")
            scope=None
            token=None
        else:
            scope=runtime.writer("media",lease=lease)
            token=scope.__enter__()
            _media_active+=1
    try:
        yield token
    finally:
        if scope is not None:
            with _media_lock:
                try:
                    scope.__exit__(None,None,None)
                finally:
                    _media_active-=1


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
        with self.writer("media",lease=lease) as token:
            from backend.services.acte_attachment_storage import stage_attachment
            return stage_attachment(binding,data,_lease=token)

    def append_attachment(self,user,aid,data):
        # Hold one root lease across DB and media publication, including close.
        with self.writer("db") as lease:
            with self.db_session(lease=lease) as session:
                with self.writer("media",lease=lease) as token:
                    from backend.services.acte_attachment_storage import append_upload
                    return append_upload(session,user,aid,data,_lease=token)

    @contextmanager
    def protect_media_writers(self):
        """Register exactly one process-local LAB boundary for attachment entry points."""
        global _media_runtime
        self.require()
        with _media_lock:
            if _media_runtime is not None or _media_active:
                raise RuntimeError("R33_MEDIA_BOUNDARY_BUSY")
            _media_runtime=self
        try:
            yield
        finally:
            with _media_lock:
                if _media_runtime is not self or _media_active:
                    raise RuntimeError("R33_MEDIA_UNDRAINED")
                _media_runtime=None


    @contextmanager
    def protect_engine_checkouts(self):
        """Conservative, isolated pool boundary: any borrowed handle is a writer.

        Protect the exact application's engine, including direct connect(),
        raw_connection() and SessionLocal. Acquire before new DBAPI connection
        creation (which may run mutating connection PRAGMAs), or before reuse.
        Detached handles or failed initialization without checkin fail closed
        via a retained lease; direct sqlite3/SQLCipher and other engines are
        not covered. Never register this adapter at product startup.
        """
        from sqlalchemy import event
        import threading
        from backend import database
        self.require()
        engine=database.engine
        if (engine.dialect.name!="sqlite" or engine.dialect.driver!="pysqlcipher"
                or Path(engine.url.database).resolve(strict=True)!=self._root/"fresh-rehearsal.db"):
            raise ValueError("R33_BOUNDARY_ENGINE")
        lock=threading.RLock()
        leases={}
        def acquire(record):
            self.require()
            with lock:
                if record in leases:
                    return
                lease=self._gate.writer("db")
                lease.__enter__()
                leases[record]=lease
        def release(record):
            with lock:
                lease=leases.pop(record,None)
                if lease is not None:
                    lease.__exit__(None,None,None)
        def do_connect(dialect,record,cargs,cparams):
            acquire(record)
            try:
                return dialect.connect(*cargs,**cparams)
            except BaseException:
                release(record)
                raise
        def checkout(connection,record,proxy):
            acquire(record)
        def checkin(connection,record):
            release(record)
        registered=[]
        try:
            for name,listener,kwargs in (("do_connect",do_connect,{}),
                                         ("checkout",checkout,{"insert":True}),
                                         ("checkin",checkin,{})):
                event.listen(engine,name,listener,**kwargs)
                registered.append((name,listener))
            yield
        finally:
            for name,listener in reversed(registered):
                event.remove(engine,name,listener)
            with lock:
                # A detached or unreturned handle cannot be certified drained.
                if leases:
                    raise RuntimeError("R33_POOL_UNRETURNED_HANDLE")
