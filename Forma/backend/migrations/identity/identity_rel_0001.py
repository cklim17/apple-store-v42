"""Create the relational identity schema and adopt supported previous installations."""

from migrations.baseline import install

revision = "identity_rel_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    install("identity")


def downgrade():
    raise NotImplementedError("Restore a pre-upgrade backup to return to the previous storage format.")
