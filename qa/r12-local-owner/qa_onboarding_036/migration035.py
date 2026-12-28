"""Stage an explicitly non-authorizing OIDC clinical relation.

Revision ID: neo000000035
Revises: neo000000034
"""
from alembic import op
import sqlalchemy as sa

revision = "neo000000035"
down_revision = "neo000000034"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "oidc_clinical_relation_reviews",
        sa.Column("intent_id", sa.String(36), sa.ForeignKey("oidc_owner_onboarding_intents.intent_id", ondelete="RESTRICT"), primary_key=True, nullable=False),
        sa.Column("cabinet_id", sa.String(36), sa.ForeignKey("cabinet_configs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("practitioner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("state", sa.String(32), nullable=False, server_default="pending_review"),
        sa.UniqueConstraint("cabinet_id", "practitioner_id", name="uq_oidc_relation_candidate"),
        sa.CheckConstraint("state IN ('pending_review', 'withdrawn')", name="ck_oidc_relation_review_only"),
    )


def downgrade():
    conn = op.get_bind()
    count = conn.execute(sa.text("SELECT COUNT(*) FROM oidc_clinical_relation_reviews")).scalar_one()
    if count:
        raise RuntimeError("OIDC relation review history exists; downgrade refused")
    op.drop_table("oidc_clinical_relation_reviews")
