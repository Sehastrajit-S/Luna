"""One-time move of the old Budget app's tables (budget_categories, budget_transactions) into the ledger.

Runs from ledger.ensure_ledger() while the ledger is still empty, in the same database transaction
as the seeding, so it happens exactly once. The old tables are left as they were (nothing is
deleted), so going back to an older Luna still finds its data.

- each category becomes Expenses:<name> with its icon and order; its limit becomes a budget for
  every month (the old app applied one limit to all months)
- an expense becomes Expenses:<category> ← default account; one without a category (its category
  was deleted) goes to the hidden Expenses:Uncategorized
- an income becomes default account ← Income:Other
"""
from __future__ import annotations

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from server.config import settings
from server.models.database import BudgetCategory, BudgetTransaction, LedgerAccount


def migrate(db: Session) -> bool:
    """Copy the old data in (no commit). False when there was no old Budget data to bring over."""
    from server.services import ledger

    tables = set(inspect(db.get_bind()).get_table_names())
    if "budget_categories" not in tables or not db.query(BudgetCategory.id).first():
        return False

    by_old_id: dict[int, LedgerAccount] = {}
    for cat in db.query(BudgetCategory).order_by(BudgetCategory.sort, BudgetCategory.id).all():
        name = f"Expenses:{(cat.name or 'Unnamed').replace(':', '-').strip()[:60]}"
        acct = db.query(LedgerAccount).filter(LedgerAccount.name == name).first()
        if not acct:
            acct = LedgerAccount(name=name, type="expense", icon=cat.icon or "", sort=cat.sort or 0)
            db.add(acct)
            db.flush()
        by_old_id[cat.id] = acct
        if cat.limit_cents:
            ledger.set_budget(db, acct, int(cat.limit_cents), ledger.ALL_HISTORY, commit=False)

    if "budget_transactions" in tables:
        default = ledger.require_account(db, settings.budget_default_account or "Assets:Cash")
        income = ledger.require_account(db, "Income:Other")
        for t in db.query(BudgetTransaction).order_by(BudgetTransaction.date_str, BudgetTransaction.id).all():
            if not t.amount_cents or t.amount_cents <= 0:
                continue
            if t.kind == "income":
                lines = [(default, int(t.amount_cents)), (income, -int(t.amount_cents))]
            else:
                category = by_old_id.get(t.category_id) or ledger.uncategorized(db)
                lines = [(category, int(t.amount_cents)), (default, -int(t.amount_cents))]
            ledger.post(db, day=t.date_str, memo=t.description or "", lines=lines,
                        source=t.source if t.source in ("manual", "receipt") else "manual", commit=False)
    return True
