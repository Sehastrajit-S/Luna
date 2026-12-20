"""Import a Budget Buddy ledger export into Luna (see server/services/ledger_import.py, docs/budget.md).

    python scripts/import_budget_buddy.py lines.csv [budgets.csv]           # check only, writes nothing
    python scripts/import_budget_buddy.py lines.csv [budgets.csv] --apply   # import
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import settings  # noqa: E402
from server.models.database import SessionLocal, init_db  # noqa: E402
from server.services.ledger import LedgerError  # noqa: E402
from server.services.ledger_import import apply_plan, read_plan  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a Budget Buddy ledger export into Luna.")
    parser.add_argument("lines", help="lines.csv: entry_id,date,memo,item,reverses,account,amount")
    parser.add_argument("budgets", nargs="?", help="budgets.csv: account,from_month,monthly")
    parser.add_argument("--apply", action="store_true", help="write to Luna's database (default: check only)")
    args = parser.parse_args()
    try:
        plan = read_plan(args.lines, args.budgets)
    except (LedgerError, OSError) as e:
        print(f"Can't import: {getattr(e, 'message', e)}", file=sys.stderr)
        return 1
    print(json.dumps(plan.summary(), indent=2))
    if settings.budget_currency.upper() != "INR":
        print(f"Note: Budget Buddy amounts are rupees; Luna's budget_currency is {settings.budget_currency}. "
              "Set budget_currency=INR in .env to show them as ₹.", file=sys.stderr)
    if not args.apply:
        print("Checked; nothing written. Run again with --apply to import.")
        return 0
    init_db()
    db = SessionLocal()
    try:
        print(json.dumps(apply_plan(db, plan), indent=2))
    except LedgerError as e:
        print(f"Can't import: {e.message}", file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
