"""Personal budget: categories with monthly limits, expenses and income.

The Budget page's API (routers/budget.py), on top of Luna's double-entry ledger
(services/ledger.py, ported from Budget Buddy). Categories are Expenses:* accounts,
an expense is an entry from the default money account to a category, an income one
from Income:Other into it. History is append-only: editing an entry reverses it
and posts the corrected one, deleting reverses it. A transaction's id is the first
entry of that chain, so it stays the same across edits.

Amounts are stored as whole minor units so sums never drift; the API speaks currency
units (floats rounded to cents) in settings.budget_currency.

Also reads a receipt photo (on-device OCR) into a draft expense — merchant,
total, date and a guessed category — that the user reviews before saving.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from server.config import settings
from server.models.database import LedgerAccount, LedgerBudget, LedgerEntry, LedgerPosting
from server.services import ledger
from server.services.ledger import LedgerError as BudgetError  # noqa: F401  (routers/budget.py imports it from here)
from server.services.ledger import DEFAULT_CATEGORIES, parse_day, parse_month  # noqa: F401

KINDS = ("expense", "income")
MAX_CENTS = ledger.MAX_MINOR
TREND_MONTHS = 6
FIXED_CATEGORIES = {"housing", "bills"}     # paid once a month; not extrapolated by pace


# ── helpers ────────────────────────────────────────────────────────────────

def to_cents(amount: float) -> int:
    return ledger.to_minor(amount)


def dollars(cents: int) -> float:
    return ledger.from_minor(cents)


def _days_in(month: str) -> int:
    y, m = map(int, month.split("-"))
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - date(y, m, 1)).days


def ensure_categories(db: Session) -> None:
    ledger.ensure_ledger(db)


def _limit(db: Session, account: LedgerAccount, month: str | None = None) -> int:
    return ledger.limits_for_month(db, month or parse_month(None)).get(account.id, 0)


def category_dict(db: Session, c: LedgerAccount, month: str | None = None) -> dict:
    return {"id": c.id, "name": ledger.short_name(c), "icon": c.icon, "limit": dollars(_limit(db, c, month))}


def _category(db: Session, category_id: int | None) -> LedgerAccount | None:
    if category_id is None:
        return None
    acct = db.get(LedgerAccount, category_id)
    if not acct or acct.type != "expense" or acct.hidden:
        raise BudgetError("not_found", "That category doesn't exist any more.")
    return acct


def _default_account(db: Session) -> LedgerAccount:
    name = settings.budget_default_account or "Assets:Cash"
    acct = ledger.find_account(db, name)
    return acct or ledger.add_account(db, name, commit=False)


def _view(db: Session, entry: LedgerEntry) -> dict | None:
    """An entry as the Budget page shows it, or None for entries it doesn't list (transfers, balances)."""
    lines = ledger.lines_of(db, entry.id)
    spent = [(a, amount) for a, amount in lines if a.type == "expense" and amount > 0]
    earned = [(a, amount) for a, amount in lines if a.type == "income" and amount < 0]
    if spent:
        kind, amount = "expense", sum(amount for _, amount in spent)
        acct = spent[0][0]
        category_id = None if acct.hidden else acct.id
    elif earned:
        kind, amount, category_id = "income", -sum(amount for _, amount in earned), None
    else:
        return None
    return {"id": entry.root_id or entry.id, "kind": kind, "amount": dollars(amount),
            "description": entry.memo, "category_id": category_id, "date": entry.date_str,
            "source": entry.source if entry.source in ("manual", "receipt") else "manual"}


def _month_entries(db: Session, month: str, newest_first: bool = True) -> list[dict]:
    order = (LedgerEntry.date_str.desc(), LedgerEntry.id.desc()) if newest_first else \
            (LedgerEntry.date_str, LedgerEntry.id)
    entries = (db.query(LedgerEntry)
               .filter(LedgerEntry.date_str.like(f"{month}-%"), ledger.live_entries())
               .order_by(*order).all())
    views = [_view(db, e) for e in entries]
    return [v for v in views if v]


# ── summary ────────────────────────────────────────────────────────────────

def summary(db: Session, month: str | None = None, today: date | None = None) -> dict:
    """Everything the budget page shows for one month."""
    ensure_categories(db)
    month = parse_month(month)
    today = today or date.today()

    cats = ledger.categories(db)
    visible = {c.id for c in cats}
    by_account = ledger.sums_by_account(db, month, ("expense", "income"))
    expense_ids = {a.id for a in db.query(LedgerAccount).filter(LedgerAccount.type == "expense").all()}
    spent_by: dict[int | None, int] = {}
    spent = income = 0
    for aid, total in by_account.items():
        if aid in expense_ids:
            spent += total
            key = aid if aid in visible else None
            spent_by[key] = spent_by.get(key, 0) + total
        else:
            income -= total

    limits = ledger.limits_for_month(db, month)
    categories = [
        {"id": c.id, "name": ledger.short_name(c), "icon": c.icon, "limit": dollars(limits.get(c.id, 0)),
         "spent": dollars(spent_by.get(c.id, 0))}
        for c in cats
    ]
    if spent_by.get(None):
        categories.append({"id": None, "name": "Uncategorized", "icon": "tag", "limit": 0,
                           "spent": dollars(spent_by[None])})
    budget_cents = sum(limits.get(c.id, 0) for c in cats)

    # Pace: how far through the month we are. Fixed costs (rent, bills) are
    # paid once, so only everyday spending is averaged and extrapolated.
    days = _days_in(month)
    this_month = today.strftime("%Y-%m")
    elapsed = today.day if month == this_month else (days if month < this_month else 0)
    fixed = sum(spent_by.get(c.id, 0) for c in cats if ledger.short_name(c).lower() in FIXED_CATEGORIES)
    everyday = spent - fixed
    projected = fixed + round(everyday / elapsed * days) if elapsed and month == this_month else spent

    # Trend: spent and income for the last few months, oldest first.
    first = ledger.shift_month(month, -(TREND_MONTHS - 1))
    totals = ledger.totals_by_month(db, first, month)
    trend = [
        {"month": m, "spent": dollars(totals.get((m, "expense"), 0)),
         "income": dollars(totals.get((m, "income"), 0))}
        for m in (ledger.shift_month(first, i) for i in range(TREND_MONTHS))
    ]

    return {
        "month": month,
        "currency": ledger.currency(),
        "spent": dollars(spent),
        "income": dollars(income),
        "budget": dollars(budget_cents),
        "left": dollars(budget_cents - spent) if budget_cents else None,
        "saved": dollars(income - spent),
        "daily_average": dollars(round(everyday / elapsed)) if elapsed else 0,
        "projected": dollars(projected),
        "days_in_month": days,
        "days_elapsed": elapsed,
        "categories": categories,
        "transactions": _month_entries(db, month),
        "trend": trend,
    }


# ── transactions ───────────────────────────────────────────────────────────

def _lines(db: Session, kind: str, cents: int, category: LedgerAccount | None) -> list:
    money = _default_account(db)
    if kind == "income":
        return [(money, cents), (ledger.require_account(db, "Income:Other"), -cents)]
    return [(category or ledger.uncategorized(db), cents), (money, -cents)]


def add_transaction(db: Session, *, amount: float, kind: str = "expense", description: str = "",
                    category_id: int | None = None, day: str | None = None,
                    source: str = "manual") -> dict:
    ensure_categories(db)
    if kind not in KINDS:
        raise BudgetError("bad_request", "Kind must be expense or income.")
    cents = to_cents(amount)
    category = None if kind == "income" else _category(db, category_id)
    entry = ledger.post(db, day=parse_day(day), memo=description, lines=_lines(db, kind, cents, category),
                        source=source if source in ("manual", "receipt") else "manual")
    return _view(db, entry)


def _live(db: Session, txn_id: int) -> tuple[LedgerEntry, dict]:
    entry = ledger.live_entry_for(db, txn_id)
    view = _view(db, entry) if entry else None
    if not entry or not view:
        raise BudgetError("not_found", "That entry doesn't exist any more.")
    return entry, view


def update_transaction(db: Session, txn_id: int, changes: dict) -> dict:
    """Edit = reverse the current version and post the corrected one (same transaction id)."""
    entry, view = _live(db, txn_id)
    kind = changes.get("kind", view["kind"])
    if kind not in KINDS:
        raise BudgetError("bad_request", "Kind must be expense or income.")
    cents = to_cents(changes["amount"]) if "amount" in changes else to_cents(view["amount"])
    description = (changes["description"] or "") if "description" in changes else view["description"]
    day = parse_day(changes["date"]) if "date" in changes else view["date"]
    category_id = changes["category_id"] if "category_id" in changes else view["category_id"]
    category = None if kind == "income" else _category(db, category_id)
    lines = _lines(db, kind, cents, category)
    ledger.reverse(db, entry.id, commit=False)
    new = ledger.post(db, day=day, memo=description.strip()[:200], lines=lines, source=entry.source,
                      item=entry.item, root_id=entry.root_id or entry.id, commit=False)
    db.commit()
    return _view(db, new)


def delete_transaction(db: Session, txn_id: int) -> None:
    """Delete = reverse: the entry stays in history, marked as undone."""
    entry, _ = _live(db, txn_id)
    ledger.reverse(db, entry.id)


# ── categories ─────────────────────────────────────────────────────────────

def _clean_name(db: Session, name: str, skip_id: int | None = None) -> str:
    name = (name or "").strip()[:40]
    if not name:
        raise BudgetError("bad_request", "Give the category a name.")
    if ":" in name:
        raise BudgetError("bad_request", "A category name can't contain ':'.")
    clash = (db.query(LedgerAccount)
             .filter(func.lower(LedgerAccount.name) == f"expenses:{name}".lower(),
                     LedgerAccount.hidden.is_(False)).first())
    if clash and clash.id != skip_id:
        raise BudgetError("conflict", f"There's already a {ledger.short_name(clash)} category.")
    return name


def _limit_cents(limit: float | None) -> int:
    cents = int(round(float(limit or 0) * 100))
    if cents < 0 or cents > MAX_CENTS:
        raise BudgetError("bad_request", "Limit must be between 0 and 1,000,000.")
    return cents


def add_category(db: Session, *, name: str, icon: str = "", limit: float = 0) -> dict:
    ensure_categories(db)
    acct = ledger.add_account(db, f"Expenses:{_clean_name(db, name)}", icon=icon, commit=False)
    cents = _limit_cents(limit)
    if cents:
        ledger.set_budget(db, acct, cents, commit=False)
    db.commit()
    db.refresh(acct)
    return category_dict(db, acct)


def update_category(db: Session, cat_id: int, changes: dict) -> dict:
    c = _category(db, cat_id)
    if "name" in changes:
        c.name = f"Expenses:{_clean_name(db, changes['name'], skip_id=c.id)}"
    if "icon" in changes:
        c.icon = (changes["icon"] or "").strip()[:8]
    if "limit" in changes:
        ledger.set_budget(db, c, _limit_cents(changes["limit"]), changes.get("from_month"), commit=False)
    db.commit()
    db.refresh(c)
    return category_dict(db, c)


def delete_category(db: Session, cat_id: int) -> None:
    """Delete a category; its expenses stay (history is append-only), shown as Uncategorized."""
    c = _category(db, cat_id)
    db.query(LedgerBudget).filter(LedgerBudget.account_id == c.id).delete()
    if db.query(LedgerPosting.id).filter(LedgerPosting.account_id == c.id).first():
        c.hidden = True
        c.name = f"{c.name}~deleted-{c.id}"      # frees the name for a new category
    else:
        db.delete(c)
    db.commit()


# ── export ─────────────────────────────────────────────────────────────────

def export_csv(db: Session, month: str | None = None) -> str:
    month = parse_month(month)
    names = {a.id: ledger.short_name(a) for a in db.query(LedgerAccount).filter(LedgerAccount.type == "expense")}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Date", "Type", "Category", "Description", "Amount"])
    for t in _month_entries(db, month, newest_first=False):
        w.writerow([t["date"], t["kind"], names.get(t["category_id"], "") if t["kind"] == "expense" else "",
                    _csv_safe(t["description"]), f"{t['amount']:.2f}"])
    return out.getvalue()


def _csv_safe(text: str) -> str:
    # Spreadsheet apps run cells starting with these as formulas.
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


# ── receipts ───────────────────────────────────────────────────────────────

_AMOUNT = r"\$?\s*(\d{1,6}(?:,\d{3})*[.,]\d{2})(?!\d)"
_TOTAL_LINE = re.compile(
    r"(?i)\b(grand\s*total|total\s*due|amount\s*due|balance\s*due|total\s*amount|total)\b(?!\s*(savings|saved|items?|tax|discount))")
_NOT_TOTAL = re.compile(r"(?i)sub\s*-?\s*total|savings|you\s*saved|tax\b|tip\b|change\b|cash\b|tender")
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

# Merchant keyword → category name (matched against the default categories).
_MERCHANT_CATEGORY = [
    (("walmart", "costco", "safeway", "kroger", "aldi", "trader joe", "whole foods", "sam's club",
      "publix", "h-e-b", "heb", "wegmans", "sprouts", "albertsons", "grocery", "market", "foods"), "Groceries"),
    (("starbucks", "mcdonald", "chipotle", "subway", "restaurant", "cafe", "coffee", "pizza",
      "grill", "kitchen", "burger", "taco", "diner", "bar ", "bistro", "doordash", "uber eats"), "Dining"),
    (("shell", "chevron", "exxon", "mobil", "bp ", "valero", "arco", "fuel", "gas", "uber", "lyft",
      "parking", "transit"), "Transport"),
    (("cvs", "walgreens", "rite aid", "pharmacy", "clinic", "dental"), "Health"),
    (("target", "amazon", "best buy", "home depot", "lowe's", "ikea", "macy"), "Shopping"),
    (("cinema", "theatre", "theater", "amc", "netflix", "spotify", "steam"), "Entertainment"),
    (("electric", "energy", "water", "internet", "comcast", "verizon", "at&t", "t-mobile"), "Bills"),
]
_CHAINS = [
    ("walmart", "Walmart"), ("costco", "Costco"), ("safeway", "Safeway"), ("kroger", "Kroger"),
    ("aldi", "Aldi"), ("trader joe", "Trader Joe's"), ("whole foods", "Whole Foods"),
    ("sam's club", "Sam's Club"), ("publix", "Publix"), ("wegmans", "Wegmans"), ("target", "Target"),
    ("starbucks", "Starbucks"), ("mcdonald", "McDonald's"), ("chipotle", "Chipotle"),
    ("cvs", "CVS"), ("walgreens", "Walgreens"), ("home depot", "The Home Depot"),
    ("best buy", "Best Buy"), ("ikea", "IKEA"), ("shell", "Shell"), ("chevron", "Chevron"),
]
_SKIP_MERCHANT = re.compile(r"(?i)receipt|welcome|thank|store\s*#|^\W*$|tel|phone|www\.|http")


@dataclass
class ReceiptDraft:
    amount: float | None
    merchant: str
    date: str | None
    category: str | None
    text: str

    def to_dict(self) -> dict:
        return {"amount": self.amount, "merchant": self.merchant, "date": self.date,
                "category": self.category, "text": self.text}


def _money(s: str) -> float | None:
    s = s.replace(" ", "")
    # 1,234.56 → 1234.56; 12,34 (comma decimals) → 12.34
    if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d{2}", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"\d+,\d{2}", s):
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _find_total(lines: list[str]) -> float | None:
    # The last "total" line that isn't a subtotal/tax/savings line; the amount
    # can sit on the same line or the next one.
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i]
        if not _TOTAL_LINE.search(line) or _NOT_TOTAL.search(line):
            continue
        for candidate in (line, lines[i + 1] if i + 1 < len(lines) else ""):
            amounts = [a for a in (_money(m) for m in re.findall(_AMOUNT, candidate)) if a]
            if amounts:
                return amounts[-1]
    # No total line: the largest amount on the receipt.
    amounts = [a for line in lines for a in (_money(m) for m in re.findall(_AMOUNT, line)) if a]
    return max(amounts) if amounts else None


def _find_date(text: str, today: date) -> str | None:
    def ok(y: int, m: int, d: int) -> str | None:
        if y < 100:
            y += 2000
        try:
            found = date(y, m, d)
        except ValueError:
            return None
        return found.isoformat() if found <= today and found.year >= today.year - 5 else None

    for y, m, d in re.findall(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text):
        if (v := ok(int(y), int(m), int(d))):
            return v
    for m, d, y in re.findall(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b", text):
        if (v := ok(int(y), int(m), int(d))):
            return v
    for mon, d, y in re.findall(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", text):
        if (v := ok(int(y), _MONTHS[mon.lower()], int(d))):
            return v
    return None


def _find_merchant(lines: list[str]) -> str:
    # Known chains by name first: the receipt header is often a logo OCR can't read.
    lowered = " ".join(lines).lower()
    squashed = re.sub(r"[^a-z0-9]", "", lowered)          # OCR often drops spaces: "TRADERJOE'S"
    for key, name in _CHAINS:
        key_squashed = re.sub(r"[^a-z0-9]", "", key)
        if re.search(rf"\b{re.escape(key)}", lowered) or (len(key_squashed) >= 7 and key_squashed in squashed):
            return name
    for line in lines[:6]:
        letters = sum(ch.isalpha() for ch in line)
        if letters >= 3 and letters >= len(line) * 0.5 and not _SKIP_MERCHANT.search(line):
            return line.strip()[:60]
    return ""


def _guess_category(merchant: str, text: str) -> str | None:
    hay = f"{merchant} {text[:400]}".lower()
    for keywords, category in _MERCHANT_CATEGORY:
        if any(k in hay for k in keywords):
            return category
    return None


def parse_receipt_text(text: str, today: date | None = None) -> ReceiptDraft:
    today = today or date.today()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    merchant = _find_merchant(lines)
    return ReceiptDraft(
        amount=_find_total(lines),
        merchant=merchant,
        date=_find_date(text, today),
        category=_guess_category(merchant, text),
        text=text[:4000],
    )


def read_receipt(image_bytes: bytes) -> ReceiptDraft:
    """OCR a receipt photo into a draft expense. Raises BudgetError."""
    from server.services.files.ocr import OcrUnavailable, ocr_image

    try:
        import cv2
        import numpy as np

        img = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is None:
        raise BudgetError("bad_image", "That file isn't a photo Luna can read.")
    # Big phone photos: shrink so OCR stays quick; receipts stay legible at 2000 px.
    h, w = img.shape[:2]
    if max(h, w) > 2000:
        scale = 2000 / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    try:
        result = ocr_image(img[:, :, ::-1].copy())     # BGR → RGB
    except OcrUnavailable as e:
        raise BudgetError("not_configured", str(e)) from e
    if not result.text.strip():
        raise BudgetError("no_text", "Couldn't read any text. Try a flatter, brighter photo of the receipt.")
    return parse_receipt_text(result.text)


def month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")
