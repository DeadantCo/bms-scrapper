"""Alembic environment.

The database URL comes from, in order: `config.attributes["dburl"]` (tests),
`-x dburl=...` on the command line, then DATABASE_URL via Settings.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from bms_scraper.config import get_settings, normalize_database_url
from bms_scraper.db import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    url = config.attributes.get("dburl") or context.get_x_argument(as_dictionary=True).get("dburl")
    return normalize_database_url(url) if url else get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
