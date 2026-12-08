"""Create the relational delivery schema and adopt supported previous installations."""

from migrations.baseline import install

revision = "delivery_rel_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    install("delivery")


def downgrade():
    raise NotImplementedError("Restore a pre-upgrade backup to return to the previous storage format.")
