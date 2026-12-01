"""Candidate additive draft storage migration; never run at application startup.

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
        "document_drafts_v15",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("employer_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("patient_id", sa.Integer, sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("revision >= 1", name="ck_document_draft_revision"),
        sa.CheckConstraint("kind IN ('ordonnance','certificat','devis','honoraires','libre')", name="ck_document_draft_kind"),
        sa.UniqueConstraint("employer_id", "actor_id", "patient_id", "kind", name="uq_document_draft_scope"),
    )


def downgrade():
    # Never silently delete even a single clinical draft.
    count = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM document_drafts_v15")).scalar_one()
    if count:
        raise RuntimeError("DRAFT_DOWNGRADE_BLOCKED_NONEMPTY")
    op.drop_table("document_drafts_v15")
