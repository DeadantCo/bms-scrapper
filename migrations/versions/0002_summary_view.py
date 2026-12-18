"""event_ticket_summary view (replaces the notebook's BMS_EVENT_DAILY_CLEAN)

One row per ticket type of the latest snapshot of each (event_url, start_at),
with numeric min/max inventory and price across all snapshots of that ticket type.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CREATE_VIEW = """
CREATE VIEW event_ticket_summary AS
WITH ranked AS (
    SELECT
        s.*,
        row_number() OVER (
            PARTITION BY s.event_url, s.start_at
            ORDER BY s.scraped_at DESC, s.id DESC
        ) AS rn
    FROM event_snapshot s
),
latest AS (
    SELECT * FROM ranked WHERE rn = 1
),
ticket_stats AS (
    SELECT
        s.event_url,
        s.start_at,
        o.ticket_type,
        min(o.inventory) AS min_inventory,
        max(o.inventory) AS max_inventory,
        min(o.price) AS min_price,
        max(o.price) AS max_price
    FROM event_snapshot s
    JOIN ticket_offer o ON o.snapshot_id = s.id
    GROUP BY s.event_url, s.start_at, o.ticket_type
),
load_times AS (
    SELECT
        event_url,
        start_at,
        min(scraped_at) FILTER (WHERE load_state = 'initial') AS initial_scraped_at,
        max(scraped_at) FILTER (WHERE load_state = 'final') AS final_scraped_at
    FROM event_snapshot
    GROUP BY event_url, start_at
)
SELECT
    l.event_url,
    l.name,
    l.performers,
    l.start_at,
    l.end_at,
    l.venue_name,
    l.city,
    l.country,
    l.event_status,
    o.ticket_type,
    o.price AS ticket_price,
    o.currency AS ticket_currency,
    o.inventory AS ticket_inventory,
    ts.min_inventory,
    ts.max_inventory,
    ts.min_price,
    ts.max_price,
    lt.initial_scraped_at,
    lt.final_scraped_at,
    l.scraped_at
FROM latest l
LEFT JOIN ticket_offer o ON o.snapshot_id = l.id
LEFT JOIN ticket_stats ts
    ON ts.event_url = l.event_url
    AND ts.start_at IS NOT DISTINCT FROM l.start_at
    AND ts.ticket_type IS NOT DISTINCT FROM o.ticket_type
LEFT JOIN load_times lt
    ON lt.event_url = l.event_url
    AND lt.start_at IS NOT DISTINCT FROM l.start_at
"""


def upgrade() -> None:
    op.execute(CREATE_VIEW)


def downgrade() -> None:
    op.execute("DROP VIEW event_ticket_summary")
