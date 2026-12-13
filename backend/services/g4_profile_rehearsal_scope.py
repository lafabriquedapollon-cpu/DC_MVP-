"""Router-independent G4 rehearsal gate, shared by the writer and B06 review."""
import os
from fastapi import HTTPException
from sqlalchemy import text
from backend import database
from backend.config import settings
from backend.core.runtime_safety import is_explicitly_isolated

FLAG = "DC_G4_PROFILE_REHEARSAL"
TABLES = ("users", "patients", "clinical_assets", "audit_logs")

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


def _target(url):
    return (url.get_backend_name(), url.host, url.port, url.database)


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
