"""add event status

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08 09:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add status column to events."""
    op.add_column(
        "events",
        sa.Column("status", sa.String(length=20), server_default="ACTIVE", nullable=False),
    )
    op.create_check_constraint("ck_events_status", "events", "status IN ('ACTIVE','CANCELLED')")


def downgrade() -> None:
    """Remove status column from events."""
    op.drop_constraint("ck_events_status", "events", type_="check")
    op.drop_column("events", "status")
