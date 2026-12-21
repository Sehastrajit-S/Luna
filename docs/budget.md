# Budget: Luna's double-entry ledger

The Budget app (Apps → Budget) and Luna's money tools share one ledger, ported from
Budget Buddy (a separate, private household-ledger app). Code: `server/services/ledger.py`
(engine), `budget.py` (the Budget page's API), `ledger_tools.py` (chat tools), `ledger_import.py`
(Budget Buddy import), `ledger_legacy.py` (one-time move of the old Budget data).

## How it keeps the books

- **Accounts** are named `Type:Name`: `Assets:Cash`, `Assets:HDFC Savings`, `Liabilities:Credit Card`,
  `Income:Salary`, `Expenses:Groceries`. Spending categories are the `Expenses:*` accounts.
- **Entries** have two or more lines that add up to zero, in whole minor units (cents, paise). Spending
  200 on groceries in cash is `Expenses:Groceries +200 / Assets:Cash −200`, so every account always has
  a true balance and nothing is counted twice.
- **History is append-only.** Undoing an entry posts its mirror image; the original stays, marked as
  undone. Editing on the Budget page is an undo plus a corrected entry (the page keeps the same id).
  On SQLite, triggers refuse a raw `UPDATE`/`DELETE` on entries and their lines too.
- **Budgets** are monthly limits per category *from a month on*: changing one never rewrites past
  months. A category's first limit covers all months (as the single limit did before).

## Talking to Luna

When the conversation is about money, Luna loads these tools:

| Say | Tool |
|---|---|
| "spent 200 on milk", "paid 1,200 for petrol from my HDFC card" | `expenses_record` |
| "salary came in, 50,000", "got 2,000 interest" | `ledger_income` |
| "withdrew 5,000 cash", "paid the credit card bill" | `ledger_transfer` |
| "undo that", "undo entry 42" | `ledger_undo` |
| "add my HDFC savings account, it has 80,000" | `ledger_add_account`, `ledger_opening_balance` |
| "groceries budget 8,000 a month" | `budget_set` |
| "how much budget is left?", "what did I spend this month?", "my balances", "show my last entries" | `budget_status`, `ledger_report`, `ledger_balances`, `ledger_entries` |

Entries above `budget_confirm_above` wait for your yes. After spending in a budgeted category Luna says how
much of the month's budget is used.

## Settings (`.env`)

| Setting | Default | |
|---|---|---|
| `budget_currency` | `USD` | ISO code the app and tools show amounts in |
| `budget_default_account` | `Assets:Cash` | where money comes from / goes when you don't say |
| `budget_confirm_above` | `1000` | ask before saving larger entries from chat; `0` = never |

## Bringing your books over from Budget Buddy

Budget Buddy shows one household per database session (row-level security on `app.household_id`), so
the export below holds one family's books, with every entry and undo. On the Budget Buddy host, as its
app role (`kanaku_app`, not a superuser), with your household's id:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
  -c "SELECT set_config('app.household_id', '1', false)" \
  -c "\copy (SELECT t.id AS entry_id, t.txn_date AS date, coalesce(t.memo, '') AS memo, t.item, t.reverses, a.name AS account, p.amount FROM transactions t JOIN postings p ON p.transaction_id = t.id JOIN accounts a ON a.id = p.account_id ORDER BY t.id, p.id) TO 'lines.csv' WITH CSV HEADER" \
  -c "\copy (SELECT a.name AS account, to_char(b.from_month, 'YYYY-MM') AS from_month, b.monthly_paise AS monthly FROM budgets b JOIN accounts a ON a.id = b.account_id ORDER BY b.from_month) TO 'budgets.csv' WITH CSV HEADER"
```

Then, where Luna runs (Luna stopped, with `budget_currency=INR` in `.env`):

```bash
python scripts/import_budget_buddy.py lines.csv budgets.csv           # checks, writes nothing
python scripts/import_budget_buddy.py lines.csv budgets.csv --apply   # imports in one transaction
```

The import refuses a ledger that already has entries (so nothing is counted twice) and an export where
an entry doesn't balance. The CSVs hold your financial history: delete them afterwards.

Not ported yet (later PRs): family members and roles, statement and other-app imports, dashboards,
investments, property and rent, tax, lending, reminders, monthly reports, bank sync, Tamil.
