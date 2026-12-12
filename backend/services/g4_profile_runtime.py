"""G4 candidate: opt-in, isolated profile-photo data sessions; no cabinet enrollment."""
import os
from types import MappingProxyType

from fastapi import Depends, HTTPException, Request
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from backend import database
from backend.config import settings
from backend.core.runtime_safety import is_explicitly_isolated
from backend.routers.auth import require_permission
from backend.utils.access_control import assert_patient_access

FLAG = "DC_G4_PROFILE_REHEARSAL"
TABLES = ("users", "patients", "clinical_assets", "audit_logs")
patient_permission = require_permission("patients")


def _target(url):
    return (url.get_backend_name(), url.host, url.port, url.database)


def _allowed():
    return (
        os.environ.get(FLAG) == "1"
        and os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
        and settings.ENVIRONMENT == "e2e_install_rehearsal"
        and is_explicitly_isolated(settings.DATABASE_URL)
        and database.engine.dialect.name == "postgresql"
        and database.engine.url.host == "127.0.0.1"
        and database.engine.url.database == "dc_g4_profile_rehearsal"
    )


class ProfileWriterBindings:
    """Trusted startup binding, never an HTTP argument or caller-set role/GUC."""
    def __init__(self, urls):
        if not _allowed() or not urls:
            raise ValueError("G4_PROFILE_SCOPE")
        bindings = {}
        role_names = set()
        for tenant, raw in urls.items():
            url = make_url(raw)
            if (type(tenant) is not int or tenant <= 0
                    or _target(url) != _target(database.engine.url)
                    or url.query or not url.username or not url.password
                    or url.username == database.engine.url.username or url.username in role_names):
                raise ValueError("G4_PROFILE_BINDING")
            role_names.add(url.username)
            bindings[tenant] = create_engine(url, poolclass=NullPool, hide_parameters=True)
        self.engines = MappingProxyType(bindings)

    def dispose(self):
        for engine in self.engines.values():
            engine.dispose()


def _verify_writer(db, engine):
    role = db.execute(text(
        "SELECT current_user, session_user, NOT (rolsuper OR rolbypassrls "
        "OR rolcreaterole OR rolcreatedb OR rolinherit) "
        "FROM pg_roles WHERE rolname=current_user")).one()
    if tuple(role) != (engine.url.username, engine.url.username, True):
        raise HTTPException(503, "G4_PROFILE_ROLE_INVALID")
    count = db.execute(text(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname IN "
        "('users','patients','clinical_assets','audit_logs') "
        "AND c.relrowsecurity AND c.relforcerowsecurity "
        "AND NOT pg_has_role(current_user,c.relowner,'MEMBER')")).scalar_one()
    if count != len(TABLES):
        raise HTTPException(503, "G4_PROFILE_RLS_INVALID")


def profile_photo_db(request: Request, patient_id: int,
                     user=Depends(patient_permission), iam=Depends(database.get_db)):
    # Default product/SQLCipher path remains the same request session.
    if os.environ.get(FLAG) is None:
        yield iam
        return
    if not _allowed():
        raise HTTPException(503, "G4_PROFILE_UNAVAILABLE")
    registry = getattr(request.app.state, "g4_profile_writers", None)
    if type(registry) is not ProfileWriterBindings:
        raise HTTPException(503, "G4_PROFILE_UNAVAILABLE")
    # Server-authenticated account only. IAM retains the existing 403/audit path.
    tenant = int(user.get_employer_id())
    engine = registry.engines.get(tenant)
    if engine is None:
        raise HTTPException(503, "G4_PROFILE_UNAVAILABLE")
    try:
        assert_patient_access(patient_id, user, iam)
        # The IAM login itself must not have direct media authority.
        forbidden = iam.execute(text(
            "SELECT has_any_column_privilege(current_user,'public.clinical_assets','SELECT') "
            "OR has_any_column_privilege(current_user,'public.clinical_assets','INSERT') "
            "OR has_any_column_privilege(current_user,'public.clinical_assets','UPDATE') "
            "OR has_table_privilege(current_user,'public.clinical_assets','DELETE,TRUNCATE') "
            "OR pg_has_role(current_user,:writer,'MEMBER')"),
            {"writer": engine.url.username}).scalar_one()
        if forbidden:
            raise HTTPException(503, "G4_PROFILE_IAM_PRIVILEGED")
        with Session(engine) as db:
            _verify_writer(db, engine)
            db.info["g4_profile_rehearsal"] = True
            yield db
    except SQLAlchemyError:
        # No role fallback, credentials, raw SQL or bound values in the response.
        raise HTTPException(503, "G4_PROFILE_STORAGE_UNAVAILABLE") from None
