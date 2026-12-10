"""Independent empty-install candidate; no historical upgrade or downgrade."""
from alembic import context, op

revision = "dc_baseline_v1_candidate"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    context.config.attributes["materialize"](op.get_bind())

def downgrade():
    raise RuntimeError("CANDIDATE_DOWNGRADE_FORBIDDEN")
