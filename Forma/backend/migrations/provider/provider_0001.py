"""Create the simulated provider operation ledger."""

from alembic import op

revision = 'provider_0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS operations (
            kind text, key text, payload text, token text UNIQUE, created real, settled real, status text,
            PRIMARY KEY(kind,key))
        """, execution_options={"no_parameters": True}
    )


def downgrade():
    raise NotImplementedError("Restoring a pre-Alembic database requires its backup.")
