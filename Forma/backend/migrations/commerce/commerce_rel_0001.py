"""Create the relational commerce schema and adopt supported previous installations."""

from migrations.baseline import install

revision = "commerce_rel_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    install("commerce")


def downgrade():
    raise NotImplementedError("Restore a pre-upgrade backup to return to the previous storage format.")
