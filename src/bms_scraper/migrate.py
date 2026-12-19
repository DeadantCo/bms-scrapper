"""Apply pending Alembic migrations, so every run starts on the current schema."""

from pathlib import Path

from alembic import command
from alembic.config import Config

# The repository root: the service runs from a checkout (uv installs the package in editable mode).
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def upgrade_database(database_url: str) -> None:
    """Upgrade to the latest revision. On a current database this does nothing."""
    if not MIGRATIONS_DIR.is_dir():
        raise RuntimeError(f"migrations folder not found at {MIGRATIONS_DIR}")
    # No alembic.ini here: loading it would replace the service's logging setup.
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["dburl"] = database_url
    command.upgrade(config, "head")
