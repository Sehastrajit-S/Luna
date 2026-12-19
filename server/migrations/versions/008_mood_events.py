"""Why Luna's mood is what it is: one row per message that set it.

Revision ID: 008
Revises: 007
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "mood_events" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "mood_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mood", sa.String(), nullable=False),
        sa.Column("previous", sa.String(), nullable=True),
        sa.Column("intensity", sa.Float(), nullable=False),
        sa.Column("energy", sa.Float(), nullable=False),
        sa.Column("cause", sa.String(), nullable=False),
        sa.Column("sentiment", sa.Float(), nullable=False),
        sa.Column("words", sa.JSON(), nullable=True),
        sa.Column("voice_emotion", sa.String(), nullable=True),
        sa.Column("time_mood", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_mood_events_created_at", "mood_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("mood_events")
