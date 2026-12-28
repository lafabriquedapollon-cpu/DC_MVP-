"""Add non-authorizing OIDC onboarding intent storage.

Revision ID: neo000000034
Revises: neo000000033
"""
from alembic import op
import sqlalchemy as sa

revision = "neo000000034"
down_revision = "neo000000033"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "oidc_owner_onboarding_intents",
        sa.Column("intent_id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("installation_id", sa.String(128), nullable=False),
        sa.Column("oidc_issuer", sa.String(255), nullable=False),
        sa.Column("oidc_subject", sa.String(255), nullable=False),
        sa.Column("installation_reference", sa.String(128), nullable=False),
        sa.Column("consent_version", sa.String(64), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_review"),
        sa.UniqueConstraint("installation_id", "oidc_issuer", "oidc_subject", name="uq_oidc_intent_install_identity"),
        sa.CheckConstraint("status IN ('pending_review', 'withdrawn')", name="ck_oidc_intent_non_authorizing_status"),
    )


def downgrade():
    conn = op.get_bind()
    count = conn.execute(sa.text("SELECT COUNT(*) FROM oidc_owner_onboarding_intents")).scalar_one()
    if count:
        raise RuntimeError("OIDC intent history exists; downgrade requires explicit data-preserving migration")
    op.drop_table("oidc_owner_onboarding_intents")
