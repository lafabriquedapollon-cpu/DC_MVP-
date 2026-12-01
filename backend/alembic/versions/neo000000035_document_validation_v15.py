"""LAB-only validation evidence candidate; no issuance authority.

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
        "document_validation_v15",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("draft_id", sa.String(36), sa.ForeignKey("document_drafts_v15.id"), nullable=False),
        sa.Column("employer_id", sa.Integer, nullable=False),
        sa.Column("actor_id", sa.Integer, nullable=False),
        sa.Column("author_id", sa.Integer, nullable=False),
        sa.Column("patient_id", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("draft_sha256", sa.String(64), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("context_sha256", sa.String(64), nullable=False),
        sa.Column("preview_path", sa.String(1024), nullable=False),
        sa.Column("preview_sha256", sa.String(64), nullable=False),
        sa.Column("preview_size", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.Integer, nullable=False),
        sa.Column("confirmed_at", sa.Integer, nullable=True),
        sa.CheckConstraint("kind = 'libre'", name="ck_document_validation_v15_kind"),
        sa.CheckConstraint("revision >= 1 AND preview_size > 0", name="ck_document_validation_v15_positive"),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM document_validation_v15")).scalar_one():
        raise RuntimeError("VALIDATION_DOWNGRADE_BLOCKED_NONEMPTY")
    op.drop_table("document_validation_v15")
