"""Bring a Budget Buddy ledger into Luna's: accounts, every entry (undos included) and budgets.

Budget Buddy (a private household-ledger app) keeps the same double-entry model in
Postgres, in paise; Luna keeps minor units, so amounts copy over as they are. Its row-level
security shows one household per session, so an export holds one family's books. Export, on
the Budget Buddy host (docs/budget.md has the full commands):

    lines.csv    entry_id,date,memo,item,reverses,account,amount   (one row per posting)
    budgets.csv  account,from_month,monthly                        (optional)

Then: python scripts/import_budget_buddy.py lines.csv [budgets.csv]           (dry run)
      python scripts/import_budget_buddy.py lines.csv [budgets.csv] --apply

The import refuses a Luna ledger that already has entries, so it can't double-count, and
checks every entry balances before writing anything. All of it is one transaction.
"""
from __future__ import annotations

import csv
from collections import OrderedDict
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from server.models.database import LedgerAccount, LedgerEntry
from server.services import ledger
from server.services.ledger import LedgerError


@dataclass
class ImportPlan:
    entries: "OrderedDict[int, dict]" = field(default_factory=OrderedDict)
    accounts: set[str] = field(default_factory=set)
    budgets: list[tuple[str, str, int]] = field(default_factory=list)

    def summary(self) -> dict:
        undos = sum(1 for e in self.entries.values() if e["reverses"])
        dates = sorted(e["date"] for e in self.entries.values())
        return {"entries": len(self.entries), "undo_entries": undos, "accounts": len(self.accounts),
                "budgets": len(self.budgets), "first_date": dates[0] if dates else None,
                "last_date": dates[-1] if dates else None}


def _int(value: str, what: str) -> int:
    try:
        return int(str(value).strip())
    except ValueError as e:
        raise LedgerError("bad_request", f"{what} must be a whole number, got {value!r}.") from e


def read_plan(lines_csv: str, budgets_csv: str | None = None) -> ImportPlan:
    """Parse and check the export. Raises LedgerError naming the first bad row."""
    plan = ImportPlan()
    with open(lines_csv, newline="", encoding="utf-8") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            try:
                eid = _int(row["entry_id"], "entry_id")
                account = (row["account"] or "").strip()
                amount = _int(row["amount"], "amount")
                day = ledger.parse_day((row["date"] or "")[:10])
            except KeyError as e:
                raise LedgerError("bad_request", f"lines.csv has no {e} column.") from e
            except LedgerError as e:
                raise LedgerError("bad_request", f"lines.csv row {n}: {e.message}") from e
            if not ledger.ACCOUNT_NAME.match(account):
                raise LedgerError("bad_request", f"lines.csv row {n}: {account!r} isn't an account name.")
            entry = plan.entries.setdefault(eid, {"date": day, "memo": row.get("memo") or "",
                                                  "item": row.get("item") or None,
                                                  "reverses": _int(row["reverses"], "reverses") if row.get("reverses") else None,
                                                  "lines": []})
            entry["lines"].append((account, amount))
            plan.accounts.add(account)
    for eid, e in plan.entries.items():
        if len(e["lines"]) < 2 or sum(a for _, a in e["lines"]) != 0:
            raise LedgerError("bad_request", f"Entry {eid} doesn't balance; the export is incomplete.")
        if e["reverses"] and e["reverses"] not in plan.entries:
            raise LedgerError("bad_request", f"Entry {eid} undoes entry {e['reverses']}, which isn't in the export.")
    if budgets_csv:
        with open(budgets_csv, newline="", encoding="utf-8") as f:
            for n, row in enumerate(csv.DictReader(f), start=2):
                account = (row.get("account") or "").strip()
                if not account.startswith("Expenses:"):
                    raise LedgerError("bad_request", f"budgets.csv row {n}: {account!r} isn't a spending category.")
                plan.budgets.append((account, ledger.parse_month((row.get("from_month") or "")[:7]),
                                     _int(row.get("monthly", ""), "monthly")))
                plan.accounts.add(account)
    return plan


def apply_plan(db: Session, plan: ImportPlan) -> dict:
    """Write the plan in one transaction. Raises LedgerError (and writes nothing) on any problem."""
    ledger.ensure_ledger(db)
    if db.query(LedgerEntry.id).first():
        raise LedgerError("conflict", "Luna's ledger already has entries; import into an empty one so nothing is "
                          "counted twice.")
    try:
        by_name = {a.name: a for a in db.query(LedgerAccount).all()}
        for name in sorted(plan.accounts):
            if name not in by_name:
                by_name[name] = ledger.add_account(db, name, commit=False)
        new_id: dict[int, int] = {}
        for eid, e in sorted(plan.entries.items()):      # ascending ids: an undo always follows what it undoes
            entry = ledger.post(db, day=e["date"], memo=e["memo"], item=e["item"], source="import",
                                reverses=new_id[e["reverses"]] if e["reverses"] else None,
                                lines=[(by_name[a], amount) for a, amount in e["lines"]], commit=False)
            new_id[eid] = entry.id
        for account, month, monthly in plan.budgets:
            ledger.set_budget(db, by_name[account], monthly, month, commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"imported": True, **plan.summary()}
