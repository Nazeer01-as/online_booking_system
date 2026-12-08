"""add numeric booking_number to bookings

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08 11:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add sequential numeric booking_number column and backfill existing bookings."""
    op.execute("CREATE SEQUENCE IF NOT EXISTS bookings_booking_number_seq START WITH 1001")
    op.add_column("bookings", sa.Column("booking_number", sa.BigInteger(), nullable=True))
    op.execute(
        """
        WITH ordered AS (
            SELECT id, row_number() OVER (ORDER BY created_at ASC, id ASC) AS rn
            FROM bookings
        )
        UPDATE bookings b
        SET booking_number = 1000 + o.rn
        FROM ordered o
        WHERE b.id = o.id
        """
    )
    op.execute(
        "SELECT setval('bookings_booking_number_seq', "
        "GREATEST(1000, COALESCE((SELECT MAX(booking_number) FROM bookings), 1000)), true)"
    )
    op.alter_column(
        "bookings",
        "booking_number",
        nullable=False,
        server_default=sa.text("nextval('bookings_booking_number_seq')"),
    )
    op.create_unique_constraint("uq_bookings_booking_number", "bookings", ["booking_number"])


def downgrade() -> None:
    """Remove booking_number column and sequence."""
    op.drop_constraint("uq_bookings_booking_number", "bookings", type_="unique")
    op.drop_column("bookings", "booking_number")
    op.execute("DROP SEQUENCE IF EXISTS bookings_booking_number_seq")
