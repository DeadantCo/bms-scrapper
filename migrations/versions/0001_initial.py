"""initial schema: scrape_run, event_snapshot, ticket_offer

Revision ID: 0001
Revises:
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scrape_run",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("urls_found", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("urls_scraped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("urls_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("urls_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="ck_scrape_run_status"),
    )
    op.create_table(
        "event_snapshot",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("scrape_run.id"), nullable=False),
        sa.Column("event_url", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("door_time", sa.Text(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event_status", sa.Text(), nullable=True),
        sa.Column("venue_name", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column(
            "performers",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("raw_location", postgresql.JSONB(), nullable=True),
        sa.Column("raw_offers", postgresql.JSONB(), nullable=True),
        sa.Column("raw_performers", postgresql.JSONB(), nullable=True),
        sa.Column("load_state", sa.Text(), nullable=False),
        sa.Column("scraped_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("load_state IN ('initial', 'final')", name="ck_event_snapshot_load_state"),
    )
    op.create_index(
        "ix_event_snapshot_event_url_start_at", "event_snapshot", ["event_url", "start_at"]
    )
    op.create_table(
        "ticket_offer",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("event_snapshot.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ticket_type", sa.Text(), nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("inventory", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("ticket_offer")
    op.drop_index("ix_event_snapshot_event_url_start_at", table_name="event_snapshot")
    op.drop_table("event_snapshot")
    op.drop_table("scrape_run")
