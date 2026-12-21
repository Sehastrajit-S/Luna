"""Double-entry ledger (ported from Budget Buddy): accounts, entries, postings, budgets

The old budget tables stay; their data is copied into the ledger once, by
server/services/ledger_legacy.py, the first time the ledger is used.

Revision ID: 010
Revises: 009
Create Date: 2026-12-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # Skip tables create_all() already made (the app creates tables on startup).
    existing = set(sa.inspect(bind).get_table_names())
    if "ledger_accounts" not in existing:
        op.create_table(
            "ledger_accounts",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.String, nullable=False, unique=True),
            sa.Column("type", sa.String, nullable=False),
            sa.Column("icon", sa.String, nullable=False, server_default=""),
            sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
            sa.Column("hidden", sa.Boolean, nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime, nullable=True),
        )
    if "ledger_entries" not in existing:
        op.create_table(
            "ledger_entries",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("date_str", sa.String, nullable=False, index=True),
            sa.Column("memo", sa.String, nullable=False, server_default=""),
            sa.Column("item", sa.String, nullable=True),
            sa.Column("source", sa.String, nullable=False, server_default="manual"),
            sa.Column("reverses", sa.Integer, sa.ForeignKey("ledger_entries.id"), nullable=True, unique=True),
            sa.Column("root_id", sa.Integer, nullable=True, index=True),
            sa.Column("created_at", sa.DateTime, nullable=True),
        )
    if "ledger_postings" not in existing:
        op.create_table(
            "ledger_postings",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("entry_id", sa.Integer, sa.ForeignKey("ledger_entries.id"), nullable=False, index=True),
            sa.Column("account_id", sa.Integer, sa.ForeignKey("ledger_accounts.id"), nullable=False, index=True),
            sa.Column("amount", sa.Integer, nullable=False),
        )
        if bind.dialect.name == "sqlite":
            from server.models.database import LEDGER_SQLITE_TRIGGERS
            for ddl in LEDGER_SQLITE_TRIGGERS:
                op.execute(ddl)
    if "ledger_budgets" not in existing:
        op.create_table(
            "ledger_budgets",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("account_id", sa.Integer, sa.ForeignKey("ledger_accounts.id"), nullable=False, index=True),
            sa.Column("from_month", sa.String, nullable=False),
            sa.Column("monthly", sa.Integer, nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=True),
            sa.UniqueConstraint("account_id", "from_month", name="uq_ledger_budget_month"),
        )


def downgrade() -> None:
    op.drop_table("ledger_budgets")
    op.drop_table("ledger_postings")
    op.drop_table("ledger_entries")
    op.drop_table("ledger_accounts")
