"""What Luna read in the message, the user's correction, and everything weighed for her mood.

Revision ID: 009
Revises: 008
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {"message_id": sa.Integer, "feeling": sa.String, "confidence": sa.Float, "sure": sa.Boolean,
           "read_by": sa.String, "felt": sa.String, "inputs": sa.JSON}


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("mood_events")}
    for name, kind in COLUMNS.items():
        if name not in have:
            op.add_column("mood_events", sa.Column(name, kind(), nullable=True))


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("mood_events", name)
