"""ticket availability, no-data run counter; event_ticket_summary gains ticket_availability

BookMyShow stopped publishing ticket counts (inventoryLevel); offers now only say
InStock / SoldOut. Pages without Event JSON-LD are counted separately from failures.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _view_0002() -> str:
    # Revision files start with a digit, so load the previous view definition by path.
    path = Path(__file__).with_name("0002_summary_view.py")
    spec = importlib.util.spec_from_file_location("revision_0002", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CREATE_VIEW


VIEW_0002 = _view_0002()
CREATE_VIEW = VIEW_0002.replace(
    "    o.inventory AS ticket_inventory,\n",
    "    o.inventory AS ticket_inventory,\n    o.availability AS ticket_availability,\n",
)
assert CREATE_VIEW != VIEW_0002, "0002 view text changed; update the replacement above"


def upgrade() -> None:
    op.add_column("ticket_offer", sa.Column("availability", sa.Text(), nullable=True))
    op.add_column(
        "scrape_run",
        sa.Column("urls_no_data", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.execute("DROP VIEW event_ticket_summary")
    op.execute(CREATE_VIEW)


def downgrade() -> None:
    op.execute("DROP VIEW event_ticket_summary")
    op.execute(VIEW_0002)
    op.drop_column("scrape_run", "urls_no_data")
    op.drop_column("ticket_offer", "availability")
