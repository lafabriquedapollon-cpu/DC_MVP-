"""Shared R12 metadata for the existing mobile resource bridge; no routes or runtime."""
from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table
from backend import models

BRIDGE_CONTEXT_TABLE = Table(
    "mobile_bridge_contexts",
    models.Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("context_key", String(64), unique=True, index=True, nullable=False),
    Column("pairing_id", Integer, ForeignKey("zka_pairing_tokens.id", ondelete="CASCADE"), unique=True, index=True, nullable=False),
    Column("employer_id", Integer, index=True, nullable=False),
    Column("target_user_id", Integer, index=True, nullable=False),
    Column("device_id", String(64), index=True, nullable=True),
    Column("resource_type", String(32), nullable=False),
    Column("resource_id", Integer, nullable=False),
    Column("created_at", DateTime, nullable=False, default=datetime.utcnow),
    extend_existing=True,
)
