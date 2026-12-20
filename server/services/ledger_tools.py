"""Luna's money tools: record spending and income, move money, undo, budgets, and answers.

Ported from Budget Buddy's agent tools (server/modules/{expenses,ledger,budgets}/tools.ts) onto
services/ledger.py. Writes go through ledger.post/reverse, so validation and the append-only rule
live in one place. Each tool returns a short JSON string for the model; failures start with
"Error:" and say what to do next (ask which account, pick an existing category, ...).

Differences from Budget Buddy: one person (Luna has no family members or roles), amounts in
settings.budget_currency instead of rupees only, and structured report tools instead of
free-form SQL over the views.
"""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy.orm import Session

from server.config import settings
from server.models.database import LedgerAccount, LedgerEntry
from server.services import ledger
from server.services.ledger import LedgerError

WRITE_TOOLS = ("expenses_record", "ledger_income", "ledger_transfer", "ledger_undo", "ledger_add_account",
               "ledger_opening_balance", "budget_set")
READ_TOOLS = ("budget_status", "ledger_report", "ledger_balances", "ledger_entries")
TOOLS = WRITE_TOOLS + READ_TOOLS


def run(name: str, args: dict, db: Session, today: date | None = None) -> str:
    handler = _HANDLERS.get(name)
    if not handler:
        return f"Error: unknown money tool {name}."
    ledger.ensure_ledger(db)
    try:
        result = handler(db, args or {}, today or date.today())
    except LedgerError as e:
        db.rollback()
        return f"Error: {e.message}"
    return json.dumps({"currency": ledger.currency(), **result}, ensure_ascii=False)


# ── helpers ──────────────────────────────────────────────────────────────────

def _amount(args: dict, key: str = "amount") -> int:
    if args.get(key) in (None, ""):
        raise LedgerError("bad_request", f"Say how much ({key}).")
    return ledger.to_minor(args[key])


def _day(args: dict, today: date) -> str:
    return ledger.parse_day(args.get("date") or today.isoformat())


def _money_account(db: Session, name: str | None, what: str) -> LedgerAccount:
    """A money account (asset or liability) by name; the default account when none was said."""
    if not name:
        name = settings.budget_default_account or "Assets:Cash"
    acct = ledger.find_account(db, name) or ledger.find_account(db, ledger.full_name(name, "Assets")) \
        or ledger.find_account(db, ledger.full_name(name, "Liabilities"))
    if not acct:
        raise LedgerError("not_found", f"No account called {name}. Ask which account the money {what}, or add it "
                          "with ledger_add_account. Accounts: " + ", ".join(b["account"] for b in ledger.balances(db)))
    if acct.type not in ("asset", "liability"):
        raise LedgerError("bad_request", f"{acct.name} isn't a money account (Assets or Liabilities).")
    return acct


def _category(db: Session, name: str) -> LedgerAccount:
    name = (name or "").strip()
    if not name:
        raise LedgerError("bad_request", "Say which category it was.")
    return ledger.require_account(db, ledger.full_name(name, "Expenses"), types=("expense",))


def _needs_yes(amount_minor: int, args: dict) -> dict | None:
    limit = ledger.to_minor(settings.budget_confirm_above or 0, allow_zero=True)
    if limit and amount_minor > limit and not args.get("confirmed"):
        return {"saved": False, "needs_confirmation": True,
                "message": "Tell the user what you will save, and call again with confirmed: true once they say yes."}
    return None


def _entry_dict(db: Session, e: LedgerEntry) -> dict:
    lines = ledger.lines_of(db, e.id)
    out = {"entry_id": e.id, "date": e.date_str, "memo": e.memo,
           "lines": [{"account": a.name.split("~deleted-")[0], "amount": ledger.from_minor(amount)} for a, amount in lines]}
    if e.item:
        out["item"] = e.item
    return out


# ── writes ───────────────────────────────────────────────────────────────────

def _record_expense(db: Session, args: dict, today: date) -> dict:
    amount = _amount(args)
    category = _category(db, args.get("category", ""))
    paid_from = _money_account(db, args.get("paid_from"), "came from")
    if (ask := _needs_yes(amount, args)):
        return ask
    entry = ledger.post(db, day=_day(args, today), memo=args.get("note") or args.get("item") or "",
                        item=args.get("item"), source="chat", lines=[(category, amount), (paid_from, -amount)])
    out = {"saved": True, "entry_id": entry.id, "amount": ledger.from_minor(amount),
           "category": ledger.short_name(category), "paid_from": paid_from.name, "date": entry.date_str}
    status = ledger.category_budget(db, category, entry.date_str[:7])
    if status:
        out["budget_this_month"] = status
        out["note"] = ("Mention how much of this month's budget for the category is used; "
                       "say so plainly if it is over 100%.")
    return out


def _income(db: Session, args: dict, today: date) -> dict:
    amount = _amount(args)
    source = ledger.require_account(db, ledger.full_name(args.get("source") or "Other", "Income"), types=("income",))
    into = _money_account(db, args.get("into_account"), "went into")
    if (ask := _needs_yes(amount, args)):
        return ask
    entry = ledger.post(db, day=_day(args, today), memo=args.get("note") or "", source="chat",
                        lines=[(into, amount), (source, -amount)])
    return {"saved": True, "entry_id": entry.id, "amount": ledger.from_minor(amount), "source": source.name,
            "into_account": into.name, "date": entry.date_str}


def _transfer(db: Session, args: dict, today: date) -> dict:
    amount = _amount(args)
    src = _money_account(db, args.get("from_account") or "-", "came from")
    dst = _money_account(db, args.get("to_account") or "-", "went to")
    if src.id == dst.id:
        raise LedgerError("bad_request", "From and to are the same account.")
    if (ask := _needs_yes(amount, args)):
        return ask
    entry = ledger.post(db, day=_day(args, today), memo=args.get("note") or "", source="chat",
                        lines=[(dst, amount), (src, -amount)])
    return {"saved": True, "entry_id": entry.id, "amount": ledger.from_minor(amount), "from": src.name,
            "to": dst.name, "date": entry.date_str}


def _undo(db: Session, args: dict, today: date) -> dict:
    ids = [int(i) for i in (args.get("entry_ids") or []) if str(i).isdigit()]
    if args.get("entry_id"):
        ids.append(int(args["entry_id"]))
    if not ids:
        last = ledger.last_undoable(db)
        if not last:
            raise LedgerError("not_found", "Nothing from the last day to undo. Ask for the entry id if it was earlier "
                              "(ledger_entries lists them).")
        ids = [last.id]
    done = []
    for entry_id in ids[:20]:
        original = db.get(LedgerEntry, entry_id)
        undo = ledger.reverse(db, entry_id, commit=False)
        done.append({"undone_entry_id": entry_id, "undo_entry_id": undo.id, "memo": original.memo,
                     "date": original.date_str})
    db.commit()
    return done[0] if len(done) == 1 else {"undone": done}


def _add_account(db: Session, args: dict, today: date) -> dict:
    acct = ledger.add_account(db, args.get("name", ""), commit=False)
    out = {"saved": True, "account": acct.name, "type": acct.type}
    if args.get("opening_balance"):
        if acct.type not in ("asset", "liability"):
            raise LedgerError("bad_request", "Only money accounts (Assets or Liabilities) have an opening balance.")
        entry = ledger.set_opening_balance(db, acct, ledger.to_minor(args["opening_balance"]), day=today.isoformat())
        out.update(opening_balance=args["opening_balance"], entry_id=entry.id if entry else None)
    db.commit()
    return out


def _opening_balance(db: Session, args: dict, today: date) -> dict:
    acct = _money_account(db, args.get("account") or "-", "is in")
    entry = ledger.set_opening_balance(db, acct, ledger.to_minor(args.get("balance", 0), allow_zero=True),
                                       day=today.isoformat())
    if not entry:
        return {"saved": False, "account": acct.name, "note": "Already at that balance."}
    return {"saved": True, "entry_id": entry.id, "account": acct.name, "balance": ledger.from_minor(ledger.balance(db, acct))}


def _set_budget(db: Session, args: dict, today: date) -> dict:
    category = _category(db, args.get("category", ""))
    monthly = ledger.to_minor(args.get("monthly", 0), allow_zero=True)
    month = ledger.parse_month(args.get("from_month") or today.strftime("%Y-%m"))
    ledger.set_budget(db, category, monthly, month)
    out = {"saved": True, "category": ledger.short_name(category), "monthly": ledger.from_minor(monthly),
           "from_month": month}
    status = ledger.category_budget(db, category, month)
    if status:
        out.update(spent_so_far=status["spent"], remaining=status["remaining"], percent_used=status["percent_used"])
    return out


# ── reads ────────────────────────────────────────────────────────────────────

def _budget_status(db: Session, args: dict, today: date) -> dict:
    month = ledger.parse_month(args.get("month") or today.strftime("%Y-%m"))
    rows = ledger.budget_status(db, month)
    return {"month": month, "budgets": rows} if rows else {"month": month, "budgets": [],
                                                            "note": "No budgets are set. budget_set adds one."}


def _report(db: Session, args: dict, today: date) -> dict:
    month = ledger.parse_month(args.get("month") or today.strftime("%Y-%m"))
    sums = ledger.sums_by_account(db, month, ("expense", "income"))
    accounts = {a.id: a for a in db.query(LedgerAccount).filter(LedgerAccount.id.in_(sums)).all()}
    spending, income = [], []
    for aid, total in sorted(sums.items(), key=lambda kv: -abs(kv[1])):
        a = accounts[aid]
        name = "Uncategorized" if a.hidden else ledger.short_name(a)
        if a.type == "expense":
            spending.append({"category": name, "spent": ledger.from_minor(total)})
        else:
            income.append({"source": name, "received": ledger.from_minor(-total)})
    spent = sum(t for aid, t in sums.items() if accounts[aid].type == "expense")
    received = -sum(t for aid, t in sums.items() if accounts[aid].type == "income")
    return {"month": month, "spent": ledger.from_minor(spent), "income": ledger.from_minor(received),
            "saved": ledger.from_minor(received - spent), "by_category": spending, "by_source": income}


def _balances(db: Session, args: dict, today: date) -> dict:
    return {"accounts": ledger.balances(db)}


def _entries(db: Session, args: dict, today: date) -> dict:
    q = db.query(LedgerEntry).filter(ledger.live_entries())
    if args.get("month"):
        q = q.filter(LedgerEntry.date_str.like(f"{ledger.parse_month(args['month'])}-%"))
    if args.get("category"):
        from server.models.database import LedgerPosting
        category = _category(db, args["category"])
        q = q.filter(LedgerEntry.id.in_(db.query(LedgerPosting.entry_id).filter(LedgerPosting.account_id == category.id)))
    limit = max(1, min(int(args.get("limit") or 20), 50))
    rows = q.order_by(LedgerEntry.date_str.desc(), LedgerEntry.id.desc()).limit(limit).all()
    return {"entries": [_entry_dict(db, e) for e in rows]}


_HANDLERS = {
    "expenses_record": _record_expense, "ledger_income": _income, "ledger_transfer": _transfer,
    "ledger_undo": _undo, "ledger_add_account": _add_account, "ledger_opening_balance": _opening_balance,
    "budget_set": _set_budget, "budget_status": _budget_status, "ledger_report": _report,
    "ledger_balances": _balances, "ledger_entries": _entries,
}
