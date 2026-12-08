"""Create the relational payments schema and adopt supported previous installations."""

from migrations.baseline import install

revision = "payments_rel_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    install("payments")


def downgrade():
    raise NotImplementedError("Restore a pre-upgrade backup to return to the previous storage format.")
