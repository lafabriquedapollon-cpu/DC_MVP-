"""Router-independent G4 rehearsal gate, shared by the writer and B06 review."""
import os
from backend import database
from backend.config import settings
from backend.core.runtime_safety import is_explicitly_isolated

FLAG = "DC_G4_PROFILE_REHEARSAL"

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
