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


# Conservative durable epochs, including A->B->A committed changes.
EPOCH_TABLE = "document_validation_context_epochs_v15"
CONTEXT_SOURCES = (
    ("patients", "patient", "id", ""),
    ("cabinet_configs", "cabinet", "owner_id", ""),
    ("users", "actor", "id",
     " OF id, email, employer_id, role, is_active, approval_status, is_archived, is_suspended, is_licensed, license_expires_at, nom_complet, specialites, adresse_complete, telephone_fixe, telephone_mobile, identifiants_legaux, permissions"),
)


def _bump(scope, expression):
    return (f"INSERT INTO {EPOCH_TABLE}(scope, subject_id, generation) "
            f"VALUES ('{scope}', {expression}, 1) "
            "ON CONFLICT(scope, subject_id) DO UPDATE SET generation=generation+1;")


def _install_context_epochs():
    op.create_table(
        EPOCH_TABLE,
        sa.Column("scope", sa.String(16), primary_key=True),
        sa.Column("subject_id", sa.Integer, primary_key=True),
        sa.Column("generation", sa.BigInteger, nullable=False),
        sa.CheckConstraint("generation > 0", name="ck_dv15_epoch_positive"),
    )
    for source, scope, identity, update_columns in CONTEXT_SOURCES:
        for event, refs in (("INSERT", ("NEW",)), ("UPDATE", ("OLD", "NEW")), ("DELETE", ("OLD",))):
            suffix = update_columns if event == "UPDATE" else ""
            body = " ".join(_bump(scope, f"{ref}.{identity}") for ref in refs)
            op.execute(f"CREATE TRIGGER dv15_epoch_{scope}_{event.lower()} AFTER {event}{suffix} "
                       f"ON {source} BEGIN {body} END")


def _drop_context_epochs():
    for _, scope, _, _ in CONTEXT_SOURCES:
        for event in ("insert", "update", "delete"):
            op.execute(f"DROP TRIGGER dv15_epoch_{scope}_{event}")
    op.drop_table(EPOCH_TABLE)


def upgrade():
    # Unmerged candidate for isolated SQLCipher only.
    if op.get_bind().dialect.driver != 'pysqlcipher':
        raise RuntimeError('VALIDATION_CONTEXT_DIALECT_NOT_QUALIFIED')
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
        sa.CheckConstraint("kind IN ('libre', 'certificat', 'ordonnance', 'devis', 'honoraires')", name="ck_document_validation_v15_kind"),
        sa.CheckConstraint("revision >= 1 AND preview_size > 0", name="ck_document_validation_v15_positive"),
    )
    _install_context_epochs()


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM document_validation_v15")).scalar_one():
        raise RuntimeError("VALIDATION_DOWNGRADE_BLOCKED_NONEMPTY")
    _drop_context_epochs()
    op.drop_table("document_validation_v15")
