"""Double-entry ledger: accounts, balanced append-only entries, monthly budgets, reports.

Ported from Budget Buddy (a private household-ledger app: its server/modules/ledger,
budgets and the views in db/migrations). Same rules, on Luna's own database:

- Accounts are named Type:Name, e.g. "Assets:Cash", "Expenses:Groceries", "Income:Salary".
  Spending categories are the Expenses:* accounts.
- Amounts are whole minor units (cents, paise). Positive = debit (money into that account),
  negative = credit (out of it). Every entry has two or more lines that sum to zero.
- Entries are append-only. A mistake is undone by posting its mirror image (a reversing
  entry); the original stays, marked as reversed. On SQLite triggers enforce this too.
- A budget is a monthly limit per category from a month onwards; the latest one on or before
  a month applies, so changing a budget never rewrites past months.

The Budget page (services/budget.py) and Luna's money tools (services/ledger_tools.py) both
sit on top of this module.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from server.config import settings
from server.models.database import LedgerAccount, LedgerBudget, LedgerEntry, LedgerPosting

ACCOUNT_NAME = re.compile(r"^(Assets|Liabilities|Income|Expenses|Equity)(:[^:]+)+$")
_TYPES = {"Assets": "asset", "Liabilities": "liability", "Income": "income", "Expenses": "expense", "Equity": "equity"}
MAX_MINOR = 100_000_000                 # 1,000,000 currency units per entry line
OPENING = "Equity:Opening Balances"
UNCATEGORIZED = "Expenses:Uncategorized"
UNDO_WINDOW = timedelta(hours=24)
ALL_HISTORY = "1970-01"                # from_month of a limit that covers every month

# Luna's default spending categories (icon names from the desktop UI's icons.js, lunaIcon.BUDGET).
DEFAULT_CATEGORIES = [
    ("Groceries", "cart"), ("Dining", "dining"), ("Transport", "car"), ("Housing", "home"),
    ("Bills", "bulb"), ("Shopping", "bag"), ("Health", "health"), ("Entertainment", "film"),
    ("Other", "box"),
]
DEFAULT_INCOME = ("Income:Salary", "Income:Other")


class LedgerError(Exception):
    """kind: bad_request | not_found | conflict (the Budget API maps these to HTTP codes)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ── amounts, dates, names ────────────────────────────────────────────────────

def currency() -> str:
    return (settings.budget_currency or "USD").strip().upper()[:3] or "USD"


def to_minor(amount: float, *, allow_zero: bool = False) -> int:
    try:
        minor = int(round(float(amount) * 100))
    except (TypeError, ValueError) as e:
        raise LedgerError("bad_request", "Amount must be a number.") from e
    if minor < 0 or (minor == 0 and not allow_zero):
        raise LedgerError("bad_request", "Amount must be more than zero.")
    if minor > MAX_MINOR:
        raise LedgerError("bad_request", "That amount is too large.")
    return minor


def from_minor(minor: int) -> float:
    return round((minor or 0) / 100, 2)


def parse_month(month: str | None) -> str:
    if not month:
        return date.today().strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise LedgerError("bad_request", "Month must look like 2026-11.")
    return month


def parse_day(value: str | None) -> str:
    if not value:
        return date.today().isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as e:
        raise LedgerError("bad_request", "Date must look like 2026-11-17.") from e


def shift_month(month: str, delta: int) -> str:
    y, m = map(int, month.split("-"))
    m += delta
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def account_type(name: str) -> str:
    return _TYPES[name.split(":", 1)[0]]


def short_name(account: LedgerAccount | str) -> str:
    """Expenses:Groceries → Groceries (the category name people use)."""
    name = account if isinstance(account, str) else account.name
    return name.split(":", 1)[1] if ":" in name else name


def full_name(name: str, prefix: str) -> str:
    """'Groceries' → 'Expenses:Groceries'; a name that already has a known prefix is kept."""
    name = (name or "").strip()
    return name if name.split(":", 1)[0] in _TYPES and ":" in name else f"{prefix}:{name}"


# ── accounts ─────────────────────────────────────────────────────────────────

def ensure_ledger(db: Session) -> None:
    """Seed the chart of accounts the first time, and bring over the old Budget app's data once."""
    if db.query(LedgerAccount.id).first():
        return
    default = settings.budget_default_account or "Assets:Cash"
    names = {default, "Assets:Cash", OPENING, *DEFAULT_INCOME}
    for name in sorted(names):
        if ACCOUNT_NAME.match(name):
            db.add(LedgerAccount(name=name, type=account_type(name)))
    from server.services import ledger_legacy
    if not ledger_legacy.migrate(db):
        for i, (name, icon) in enumerate(DEFAULT_CATEGORIES):
            db.add(LedgerAccount(name=f"Expenses:{name}", type="expense", icon=icon, sort=i))
    db.commit()


def find_account(db: Session, name: str) -> LedgerAccount | None:
    """Exact name first, then case-insensitive; hidden (deleted) categories are never matched."""
    name = (name or "").strip()
    acct = db.query(LedgerAccount).filter(LedgerAccount.name == name, LedgerAccount.hidden.is_(False)).first()
    if acct:
        return acct
    return (db.query(LedgerAccount)
            .filter(func.lower(LedgerAccount.name) == name.lower(), LedgerAccount.hidden.is_(False)).first())


def require_account(db: Session, name: str, *, types: tuple[str, ...] = ()) -> LedgerAccount:
    acct = find_account(db, name)
    if not acct:
        hint = ""
        if types == ("expense",):
            hint = " Categories: " + ", ".join(short_name(a) for a in categories(db)) + "."
        raise LedgerError("not_found", f"No account called {name}.{hint} Add it first, or use an existing one.")
    if types and acct.type not in types:
        raise LedgerError("bad_request", f"{acct.name} isn't a {' or '.join(types)} account.")
    return acct


def add_account(db: Session, name: str, *, icon: str = "", commit: bool = True) -> LedgerAccount:
    clean = re.sub(r"\s+", " ", (name or "").strip())
    if not ACCOUNT_NAME.match(clean) or len(clean) > 80:
        raise LedgerError("bad_request",
                          'Account names look like "Assets:HDFC Savings" or "Expenses:School Fees", starting with '
                          "Assets, Liabilities, Income, Expenses or Equity.")
    clash = (db.query(LedgerAccount)
             .filter(func.lower(LedgerAccount.name) == clean.lower(), LedgerAccount.hidden.is_(False)).first())
    if clash:
        raise LedgerError("conflict", f"{clash.name} already exists.")
    last = db.query(func.max(LedgerAccount.sort)).scalar() or 0
    acct = LedgerAccount(name=clean, type=account_type(clean), icon=(icon or "").strip()[:8], sort=last + 1)
    db.add(acct)
    if commit:
        db.commit()
        db.refresh(acct)
    else:
        db.flush()
    return acct


def categories(db: Session) -> list[LedgerAccount]:
    """Visible spending categories, in the user's order."""
    return (db.query(LedgerAccount)
            .filter(LedgerAccount.type == "expense", LedgerAccount.hidden.is_(False),
                    LedgerAccount.name != UNCATEGORIZED)
            .order_by(LedgerAccount.sort, LedgerAccount.id).all())


def uncategorized(db: Session) -> LedgerAccount:
    acct = db.query(LedgerAccount).filter(LedgerAccount.name == UNCATEGORIZED).first()
    if not acct:
        acct = LedgerAccount(name=UNCATEGORIZED, type="expense", icon="tag", hidden=True)
        db.add(acct)
        db.flush()
    return acct


# ── entries ──────────────────────────────────────────────────────────────────

@dataclass
class Line:
    account: LedgerAccount
    amount: int


def post(db: Session, *, day: str, lines: list[tuple[LedgerAccount | str, int]], memo: str = "",
         item: str | None = None, source: str = "manual", reverses: int | None = None,
         root_id: int | None = None, commit: bool = True) -> LedgerEntry:
    """Post one balanced entry. Lines are (account or account name, amount in minor units)."""
    if len(lines) < 2:
        raise LedgerError("bad_request", "An entry needs at least two lines.")
    resolved: list[Line] = []
    for account, amount in lines:
        if not isinstance(amount, int) or isinstance(amount, bool) or amount == 0:
            raise LedgerError("bad_request", "Every line needs a non-zero whole number of minor units.")
        acct = account if isinstance(account, LedgerAccount) else require_account(db, account)
        resolved.append(Line(acct, amount))
    if sum(line.amount for line in resolved) != 0:
        raise LedgerError("bad_request", "Entry does not balance.")
    entry = LedgerEntry(date_str=parse_day(day), memo=(memo or "").strip()[:200],
                        item=((item or "").strip()[:80] or None), source=source,
                        reverses=reverses, root_id=root_id)
    db.add(entry)
    db.flush()
    for line in resolved:
        db.add(LedgerPosting(entry_id=entry.id, account_id=line.account.id, amount=line.amount))
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()
    return entry


def lines_of(db: Session, entry_id: int) -> list[tuple[LedgerAccount, int]]:
    rows = (db.query(LedgerAccount, LedgerPosting.amount)
            .join(LedgerPosting, LedgerPosting.account_id == LedgerAccount.id)
            .filter(LedgerPosting.entry_id == entry_id).order_by(LedgerPosting.id).all())
    return [(a, int(amount)) for a, amount in rows]


def is_reversed(db: Session, entry_id: int) -> bool:
    return db.query(LedgerEntry.id).filter(LedgerEntry.reverses == entry_id).first() is not None


def reverse(db: Session, entry_id: int, *, commit: bool = True) -> LedgerEntry:
    """Undo an entry by posting its mirror image on the same date. The original stays, marked reversed."""
    entry = db.get(LedgerEntry, entry_id)
    if not entry:
        raise LedgerError("not_found", f"No entry #{entry_id}.")
    if entry.reverses:
        raise LedgerError("bad_request", f"Entry #{entry_id} is itself an undo and can't be undone.")
    if is_reversed(db, entry_id):
        raise LedgerError("not_found", f"Entry #{entry_id} was already undone.")
    return post(db, day=entry.date_str, memo=f"Undo of entry #{entry_id}", source=entry.source,
                reverses=entry_id, lines=[(a, -amount) for a, amount in lines_of(db, entry_id)], commit=commit)


def live_entries():
    """Filter for entries that count as 'what happened': not an undo, and not undone."""
    undo = aliased(LedgerEntry)
    undone = select(undo.reverses).where(undo.reverses.isnot(None))
    return and_(LedgerEntry.reverses.is_(None), LedgerEntry.id.not_in(undone))


def live_entry_for(db: Session, root: int) -> LedgerEntry | None:
    """The current version of an entry chain (see LedgerEntry.root_id)."""
    return (db.query(LedgerEntry)
            .filter(or_(LedgerEntry.id == root, LedgerEntry.root_id == root), live_entries())
            .order_by(LedgerEntry.id.desc()).first())


def last_undoable(db: Session, now: datetime | None = None) -> LedgerEntry | None:
    """The latest entry made in the last day that can still be undone."""
    since = (now or datetime.now(timezone.utc)) - UNDO_WINDOW
    return (db.query(LedgerEntry)
            .filter(live_entries(), LedgerEntry.created_at >= since.replace(tzinfo=None))
            .order_by(LedgerEntry.id.desc()).first())


def balance(db: Session, account: LedgerAccount) -> int:
    """Natural-sign balance: what's in an asset, owed on a liability, earned, spent."""
    raw = db.query(func.coalesce(func.sum(LedgerPosting.amount), 0)).filter(
        LedgerPosting.account_id == account.id).scalar() or 0
    return int(raw) if account.type in ("asset", "expense") else -int(raw)


def balances(db: Session) -> list[dict]:
    rows = (db.query(LedgerAccount, func.coalesce(func.sum(LedgerPosting.amount), 0))
            .outerjoin(LedgerPosting, LedgerPosting.account_id == LedgerAccount.id)
            .filter(LedgerAccount.type.in_(("asset", "liability")), LedgerAccount.hidden.is_(False))
            .group_by(LedgerAccount.id).order_by(LedgerAccount.name).all())
    return [{"account": a.name, "type": a.type,
             "balance": from_minor(int(raw) if a.type == "asset" else -int(raw))} for a, raw in rows]


def set_opening_balance(db: Session, account: LedgerAccount, target: int, *, day: str | None = None) -> LedgerEntry | None:
    """Post the difference between what the account shows and what is really in (or owed on) it."""
    if account.type not in ("asset", "liability"):
        raise LedgerError("bad_request", "Only money accounts (Assets or Liabilities) have a balance to set.")
    diff = target - balance(db, account)
    if diff == 0:
        return None
    sign = 1 if account.type == "asset" else -1
    return post(db, day=day or date.today().isoformat(), memo=f"Opening balance of {account.name}",
                lines=[(account, sign * diff), (OPENING, -sign * diff)])


# ── monthly sums ─────────────────────────────────────────────────────────────

def _month_filter(month: str):
    return LedgerEntry.date_str.like(f"{month}-%")


def sums_by_account(db: Session, month: str, types: tuple[str, ...]) -> dict[int, int]:
    """Net posting per account in a month (undo entries cancel what they undo)."""
    rows = (db.query(LedgerPosting.account_id, func.sum(LedgerPosting.amount))
            .join(LedgerEntry, LedgerEntry.id == LedgerPosting.entry_id)
            .join(LedgerAccount, LedgerAccount.id == LedgerPosting.account_id)
            .filter(_month_filter(month), LedgerAccount.type.in_(types))
            .group_by(LedgerPosting.account_id).all())
    return {aid: int(total) for aid, total in rows if total}


def totals_by_month(db: Session, first: str, last: str) -> dict[tuple[str, str], int]:
    """{(YYYY-MM, 'expense'|'income'): natural-sign total} for the months first..last."""
    month = func.substr(LedgerEntry.date_str, 1, 7)
    rows = (db.query(month, LedgerAccount.type, func.sum(LedgerPosting.amount))
            .join(LedgerEntry, LedgerEntry.id == LedgerPosting.entry_id)
            .join(LedgerAccount, LedgerAccount.id == LedgerPosting.account_id)
            .filter(LedgerEntry.date_str >= f"{first}-01", LedgerEntry.date_str <= f"{last}-31",
                    LedgerAccount.type.in_(("expense", "income")))
            .group_by(month, LedgerAccount.type).all())
    return {(m, t): (int(v) if t == "expense" else -int(v)) for m, t, v in rows}


# ── budgets ──────────────────────────────────────────────────────────────────

def set_budget(db: Session, account: LedgerAccount, monthly: int, from_month: str | None = None,
               *, commit: bool = True) -> None:
    """Monthly limit for a category from a month on (0 removes it from then on). The very first limit
    a category gets covers its whole history, as a single limit did before budgets had dates."""
    if account.type != "expense":
        raise LedgerError("bad_request", f"{account.name} isn't a spending category.")
    has_any = db.query(LedgerBudget.id).filter(LedgerBudget.account_id == account.id).first() is not None
    if from_month is None:
        from_month = parse_month(None) if has_any else ALL_HISTORY
    elif from_month != ALL_HISTORY:
        from_month = parse_month(from_month)
    row = (db.query(LedgerBudget)
           .filter(LedgerBudget.account_id == account.id, LedgerBudget.from_month == from_month).first())
    if row:
        row.monthly = monthly
    else:
        db.add(LedgerBudget(account_id=account.id, from_month=from_month, monthly=monthly))
    if commit:
        db.commit()
    else:
        db.flush()


def limits_for_month(db: Session, month: str) -> dict[int, int]:
    """{account_id: limit} in force for a month (accounts without a limit are left out)."""
    latest = (db.query(LedgerBudget.account_id, func.max(LedgerBudget.from_month).label("from_month"))
              .filter(LedgerBudget.from_month <= month).group_by(LedgerBudget.account_id).subquery())
    rows = (db.query(LedgerBudget.account_id, LedgerBudget.monthly)
            .join(latest, and_(LedgerBudget.account_id == latest.c.account_id,
                               LedgerBudget.from_month == latest.c.from_month)).all())
    return {aid: int(monthly) for aid, monthly in rows if monthly > 0}


def budget_status(db: Session, month: str | None = None) -> list[dict]:
    """Budget vs actual for every budgeted category in a month, most used first."""
    month = parse_month(month)
    limits = limits_for_month(db, month)
    if not limits:
        return []
    spent = sums_by_account(db, month, ("expense",))
    names = {a.id: a for a in db.query(LedgerAccount).filter(LedgerAccount.id.in_(limits)).all()}
    out = []
    for aid, limit in limits.items():
        acct = names.get(aid)
        if not acct or acct.hidden:
            continue
        used = spent.get(aid, 0)
        out.append({"category": short_name(acct), "budget": from_minor(limit), "spent": from_minor(used),
                    "remaining": from_minor(limit - used), "percent_used": round(100 * used / limit)})
    return sorted(out, key=lambda r: -r["percent_used"])


def category_budget(db: Session, account: LedgerAccount, month: str) -> dict | None:
    return next((r for r in budget_status(db, month) if r["category"] == short_name(account)), None)
