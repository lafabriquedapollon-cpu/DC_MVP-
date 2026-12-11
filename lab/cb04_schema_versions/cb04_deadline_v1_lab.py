"""CB04 versioned migration candidate, LAB only, not part of the product graph.

The parent is an isolated anchor for the operator-created neo000000033 snapshot.
The final revision ID/parent is deliberately NOT reserved in the shared graph.
"""
from alembic import op
import sqlalchemy as sa

revision = "cb04_deadline_v1_lab"
down_revision = "neo000000033"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    if op.get_context().config.attributes.get("cb04_schema_lab") is not True:
        raise RuntimeError("CB04_EXPLICIT_LAB_CONNECTION_REQUIRED")
    if bind.dialect.name not in ("postgresql", "sqlite"):
        raise RuntimeError("CB04_UNSUPPORTED_DB")
    columns = {c["name"] for c in sa.inspect(bind).get_columns("lab_jobs")}
    if not {"id", "deadline"} <= columns or "deadline_utc_v1" in columns:
        raise RuntimeError("CB04_SCHEMA_PRECONDITION")
    op.add_column("lab_jobs", sa.Column("deadline_utc_v1", sa.DateTime(timezone=False), nullable=True))
    if bind.dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION cb04_d3_invalidate_deadline() RETURNS trigger
            LANGUAGE plpgsql AS $cb04$ BEGIN
            IF NEW.deadline IS DISTINCT FROM OLD.deadline THEN NEW.deadline_utc_v1 := NULL; END IF;
            RETURN NEW; END; $cb04$""")
        op.execute("""CREATE TRIGGER cb04_d3_invalidate_deadline
            BEFORE UPDATE OF deadline ON lab_jobs FOR EACH ROW
            EXECUTE FUNCTION cb04_d3_invalidate_deadline()""")
    else:
        op.execute("""CREATE TRIGGER cb04_d3_invalidate_deadline
            AFTER UPDATE OF deadline ON lab_jobs WHEN NEW.deadline IS NOT OLD.deadline
            BEGIN UPDATE lab_jobs SET deadline_utc_v1=NULL WHERE id=NEW.id; END""")

def downgrade():
    # Removing the column would destroy established provenance.
    # Recovery must use a separately verified pre-upgrade backup, never DROP.
    raise RuntimeError("CB04_LOSSY_DOWNGRADE_FORBIDDEN")
