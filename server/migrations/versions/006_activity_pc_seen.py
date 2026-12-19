"""Activities the PC can see: when it last showed them happening

Revision ID: 006
Revises: 005
Create Date: 2026-12-06
"""

from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "activities" in inspector.get_table_names():
        columns = {c["name"] for c in inspector.get_columns("activities")}
        if "pc_seen_at" not in columns:
            op.add_column("activities", sa.Column("pc_seen_at", sa.DateTime, nullable=True))


def downgrade() -> None:
    op.drop_column("activities", "pc_seen_at")
