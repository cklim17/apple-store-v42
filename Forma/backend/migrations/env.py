"""One Alembic revision chain per service-owned database."""

import os

from alembic import context
from sqlalchemy import URL, create_engine, make_url, pool

service = context.config.config_ini_section
if service == "provider":
    url = URL.create("sqlite", database=os.getenv("PROVIDER_DB", "/data/provider.sqlite"))
else:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql+psycopg")
    if url.database != service:
        raise ValueError(f"{service} migrations require the {service} database")


def run(connection):
    previous = None
    context.config.attributes.pop("previous_revision", None)
    context.config.attributes.pop("previous_imported", None)
    if service == "provider":
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(810024)")
        from migrations.legacy import REVISIONS

        if connection.exec_driver_sql("SELECT to_regclass('public.alembic_version')").scalar():
            versions = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all()
            if len(versions) == 1 and versions[0] in REVISIONS[service]:
                previous = versions[0]
    if previous:
        from alembic import command
        from alembic.util import CommandError

        cli = getattr(context.config.cmd_opts, "cmd", (None,))[0]
        if cli is command.current:
            context.config.print_stdout("%s (previous schema)", previous)
            return
        try:
            target = context.get_revision_argument()
        except KeyError:
            target = None
        if cli not in (None, command.upgrade) or target != service + "_rel_0001":
            raise CommandError(f"Existing revision {previous}. Use upgrade head to import it.")
        context.config.attributes["previous_revision"] = previous
        connection.exec_driver_sql("DELETE FROM alembic_version WHERE version_num=%s", (previous,))
    context.configure(connection=connection, transactional_ddl=True)
    context.run_migrations()
    if previous and not context.config.attributes.pop("previous_imported", False):
        raise RuntimeError("The previous schema was not imported")
    context.config.attributes.pop("previous_revision", None)


engine = create_engine(url, poolclass=pool.NullPool)
with engine.begin() as connection:
    run(connection)
