"""Candidate Alembic environment; no URL, engine construction or CLI fallback."""
from alembic import context

cfg = context.config
connection = cfg.attributes.get("connection")
materialize = cfg.attributes.get("materialize")
if connection is None or not callable(materialize):
    raise RuntimeError("CANDIDATE_EXPLICIT_LAB_CONNECTION_REQUIRED")
context.configure(connection=connection, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
