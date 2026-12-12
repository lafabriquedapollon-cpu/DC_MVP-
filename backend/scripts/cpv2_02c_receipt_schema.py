"""Fresh synthetic schema candidate for typed Desktop or Pocket issuance; not an Alembic migration."""
from alembic import op
import sqlalchemy as sa




def _require_sqlcipher():
    if op.get_bind().dialect.driver != "pysqlcipher":
        raise RuntimeError("DOCUMENT_RECEIPTS_REQUIRE_SQLCIPHER")


def upgrade():
    _require_sqlcipher()
    import os
    from backend.services.document_issue_receipts_v15 import settings
    from backend.core.runtime_safety import is_explicitly_isolated
    from pathlib import Path
    bind = op.get_bind()
    root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS") != "true" or settings.ENVIRONMENT != "e2e_install_rehearsal"
            or not is_explicitly_isolated(str(settings.DATABASE_URL))
            or root.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            or Path(bind.engine.url.database).resolve() != root / "fresh-rehearsal.db"):
        raise RuntimeError("CPV2_FRESH_LAB_ONLY")
    inspector = sa.inspect(bind)
    if any(inspector.has_table(n) for n in ("document_issue_receipts_v15", "document_issue_receipt_keys_v15")):
        raise RuntimeError("CPV2_EXISTING_REGISTRY_FORBIDDEN")
    op.create_table(
        "document_issue_receipts_v15",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("intent_id", sa.String(36), nullable=False),
        sa.Column("employer_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("workstation_id", sa.String(36), sa.ForeignKey("workstation_modes.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("mobile_device_id", sa.String(36), sa.ForeignKey("mobile_paired_devices.device_id", ondelete="RESTRICT"), nullable=True),
        sa.CheckConstraint("(workstation_id IS NULL) <> (mobile_device_id IS NULL)", name="ck_cpv2_endpoint_xor"),
        sa.Column("patient_id", sa.Integer, sa.ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("proof_id", sa.String(36), sa.ForeignKey("document_validation_v15.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("document_kind", sa.String(20), nullable=False),
        sa.Column("document_revision", sa.Integer, nullable=False),
        sa.Column("document_version", sa.Integer, nullable=False),
        sa.Column("document_sha256", sa.String(64), nullable=False),
        sa.Column("document_size", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("archive_id", sa.Integer, sa.ForeignKey("document_archives.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("archive_group_id", sa.String(64), nullable=True),
        sa.Column("archive_version", sa.Integer, nullable=True),
        sa.Column("review_code", sa.String(40), nullable=True),
        sa.Column("created_at", sa.Integer, nullable=False),
        sa.Column("updated_at", sa.Integer, nullable=False),
        sa.Column("completed_at", sa.Integer, nullable=True),
        sa.UniqueConstraint("intent_id", name="uq_doir15_intent"),
        sa.UniqueConstraint("proof_id", name="uq_doir15_proof"),
        sa.UniqueConstraint(
            "employer_id", "actor_id", "patient_id", "document_kind", "document_version",
            name="uq_doir15_document_version",
        ),
        sa.UniqueConstraint("archive_id", name="uq_doir15_archive"),
        sa.CheckConstraint(
            "document_kind IN ('libre','certificat','ordonnance','devis','honoraires')",
            name="ck_doir15_kind",
        ),
        sa.CheckConstraint(
            "document_revision > 0 AND document_version > 0 AND document_size > 0 "
            "AND created_at > 0 AND updated_at > 0",
            name="ck_doir15_positive",
        ),
        sa.CheckConstraint(
            "status IN ('PROCESSING','COMPLETED','REVIEW_REQUIRED')",
            name="ck_doir15_status",
        ),
        sa.CheckConstraint(
            "length(document_sha256) = 64 AND document_sha256 NOT GLOB '*[^0-9a-f]*'",
            name="ck_doir15_document_hash",
        ),
        sa.CheckConstraint(
            "review_code IS NULL OR review_code IN ('UNKNOWN_OUTCOME','ARCHIVE_MISMATCH','OPERATOR_HOLD')",
            name="ck_doir15_review_code",
        ),
        sa.CheckConstraint(
            "(status = 'PROCESSING' AND archive_id IS NULL AND archive_group_id IS NULL "
            "AND archive_version IS NULL AND completed_at IS NULL AND review_code IS NULL) OR "
            "(status = 'COMPLETED' AND archive_id IS NOT NULL AND archive_group_id IS NOT NULL "
            "AND archive_version > 0 AND completed_at IS NOT NULL AND review_code IS NULL) OR "
            "(status = 'REVIEW_REQUIRED' AND archive_id IS NULL AND archive_group_id IS NULL "
            "AND archive_version IS NULL AND completed_at IS NULL AND review_code IS NOT NULL)",
            name="ck_doir15_state_shape",
        ),
        sa.Index("ix_doir15_scope_status", "employer_id", "actor_id", "workstation_id", "status"),
        sa.Index("ix_doir15_patient_kind", "employer_id", "patient_id", "document_kind"),
    )
    op.create_table(
        "document_issue_receipt_keys_v15",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("receipt_id", sa.String(36),
                  sa.ForeignKey("document_issue_receipts_v15.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("employer_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("workstation_id", sa.String(36),
                  sa.ForeignKey("workstation_modes.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("mobile_device_id", sa.String(36), sa.ForeignKey("mobile_paired_devices.device_id", ondelete="RESTRICT"), nullable=True),
        sa.CheckConstraint("(workstation_id IS NULL) <> (mobile_device_id IS NULL)", name="ck_cpv2_endpoint_xor"),
        sa.Column("idempotency_key_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.Integer, nullable=False),
        sa.UniqueConstraint(
            "employer_id", "actor_id", "workstation_id", "idempotency_key_sha256",
            name="uq_doir15_scoped_key",
        ),
        sa.UniqueConstraint("employer_id", "actor_id", "mobile_device_id", "idempotency_key_sha256", name="uq_cpv2_mobile_key"),
        sa.UniqueConstraint("receipt_id", "idempotency_key_sha256", name="uq_doir15_receipt_key"),
        sa.CheckConstraint("length(idempotency_key_sha256) = 64", name="ck_doir15_key_hash_length"),
    )
    op.execute("""
        CREATE TRIGGER doir15_identity_immutable
        BEFORE UPDATE OF id, intent_id, employer_id, actor_id, author_id, workstation_id, mobile_device_id,
            patient_id, proof_id, document_kind, document_revision, document_version,
            document_sha256, document_size, created_at
        ON document_issue_receipts_v15
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_IDENTITY_IMMUTABLE'); END
    """)
    op.execute("""
        CREATE TRIGGER doir15_transition_monotone
        BEFORE UPDATE OF status ON document_issue_receipts_v15
        WHEN NOT (OLD.status = NEW.status OR
            (OLD.status = 'PROCESSING' AND NEW.status IN ('COMPLETED','REVIEW_REQUIRED')))
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_TRANSITION_INVALID'); END
    """)
    op.execute("""
        CREATE TRIGGER doir15_terminal_immutable
        BEFORE UPDATE OF status, archive_id, archive_group_id, archive_version,
            review_code, completed_at, updated_at
        ON document_issue_receipts_v15
        WHEN OLD.status IN ('COMPLETED','REVIEW_REQUIRED') AND
            (NEW.status IS NOT OLD.status OR NEW.archive_id IS NOT OLD.archive_id OR
             NEW.archive_group_id IS NOT OLD.archive_group_id OR
             NEW.archive_version IS NOT OLD.archive_version OR
             NEW.review_code IS NOT OLD.review_code OR
             NEW.completed_at IS NOT OLD.completed_at OR NEW.updated_at IS NOT OLD.updated_at)
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_TERMINAL_IMMUTABLE'); END
    """)
    op.execute("""
        CREATE TRIGGER doir15_receipt_no_delete
        BEFORE DELETE ON document_issue_receipts_v15
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_DELETE_FORBIDDEN'); END
    """)
    op.execute("""
        CREATE TRIGGER doir15_key_no_change
        BEFORE UPDATE ON document_issue_receipt_keys_v15
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_KEY_IMMUTABLE'); END
    """)
    op.execute("""
        CREATE TRIGGER doir15_key_no_delete
        BEFORE DELETE ON document_issue_receipt_keys_v15
        BEGIN SELECT RAISE(ABORT, 'DOCUMENT_RECEIPT_KEY_DELETE_FORBIDDEN'); END
    """)

