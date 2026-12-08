"""Shared setup called by each service's single root migration."""

import os
from pathlib import Path
from alembic import context, op
from psycopg import sql

from migrations import legacy

SCHEMA = Path(__file__).with_name("schema")
MUTABLE = {
    "commerce": ("categories", "products", "carts", "orders"),
    "identity": ("users",),
    "payments": ("jobs",),
    "delivery": ("jobs",),
}


def install(service):
    connection = op.get_bind().connection.driver_connection
    with connection.cursor() as cur:
        moved = legacy.stage(cur, service) if context.config.attributes.get("previous_revision") else ()
        cur.execute((SCHEMA / (service + ".sql")).read_text())
        cur.execute((SCHEMA / "messaging.sql").read_text())
        if moved:
            legacy.restore(cur, service, moved)
            context.config.attributes["previous_imported"] = True
        if (
            service == "commerce"
            and not cur.execute("SELECT 1 FROM seed_versions WHERE version=2").fetchone()
        ):
            cur.execute((SCHEMA / "catalog.sql").read_text())
        if service == "identity" and "users" not in moved:
            cur.execute(
                """INSERT INTO users(name,email,role) VALUES ('Администратор',%s,'admin')
                         ON CONFLICT(email) DO NOTHING""",
                (os.getenv("ADMIN_EMAIL", "admin@forma.local").lower(),),
            )
        cur.execute("""CREATE OR REPLACE FUNCTION public.forma_touch_updated_at() RETURNS trigger
            LANGUAGE plpgsql SET search_path=pg_catalog AS $$
            BEGIN NEW.updated_at=statement_timestamp(); RETURN NEW; END $$""")
        for table in MUTABLE[service]:
            cur.execute(
                sql.SQL(
                    "CREATE TRIGGER forma_touch_updated_at BEFORE UPDATE ON {} FOR EACH ROW "
                    "EXECUTE FUNCTION public.forma_touch_updated_at()"
                ).format(sql.Identifier(table))
            )
        role = os.environ["APP_ROLE"]
        ident = sql.Identifier(role)
        if not cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
            cur.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    ident, sql.Literal(os.environ["APP_PASSWORD"])
                )
            )
        for stmt in (
            "GRANT USAGE ON SCHEMA public TO {}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}",
            "REVOKE ALL ON TABLE alembic_version FROM {}",
        ):
            cur.execute(sql.SQL(stmt).format(ident))
