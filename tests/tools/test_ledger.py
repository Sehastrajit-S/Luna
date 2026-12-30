"""Double-entry ledger (ported from Budget Buddy): engine rules, the Budget page on top of it,
the money tools, the one-time move of the old Budget data, and the Budget Buddy import."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from datetime import date

from tests.tools import _bootstrap  # noqa: F401

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.config import settings
from server.models.database import (Base, BudgetCategory, BudgetTransaction, LedgerAccount, LedgerEntry,
                                    LedgerPosting)
from server.apps.budget import service as budget
from server.services import ledger, ledger_import, ledger_tools
from server.services.ledger import LedgerError

TODAY = date(2026, 12, 20)


class LedgerTestCase(unittest.TestCase):
    SETTINGS = {"budget_currency": "INR", "budget_default_account": "Assets:Cash", "budget_confirm_above": 25000}

    def setUp(self) -> None:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self._saved = {k: getattr(settings, k) for k in self.SETTINGS}
        for k, v in self.SETTINGS.items():
            setattr(settings, k, v)

    def tearDown(self) -> None:
        self.db.close()
        for k, v in self._saved.items():
            setattr(settings, k, v)

    def tool(self, _tool: str, **args):
        out = ledger_tools.run(_tool, args, self.db, today=TODAY)
        return out if out.startswith("Error:") else json.loads(out)

    def acct(self, name: str) -> LedgerAccount:
        return self.db.query(LedgerAccount).filter_by(name=name).one()


class EngineTests(LedgerTestCase):
    def setUp(self) -> None:
        super().setUp()
        ledger.ensure_ledger(self.db)

    def test_seeds_accounts_and_categories_once(self) -> None:
        names = {a.name for a in self.db.query(LedgerAccount)}
        self.assertTrue({"Assets:Cash", "Equity:Opening Balances", "Income:Salary", "Income:Other",
                         "Expenses:Groceries", "Expenses:Other"} <= names)
        ledger.ensure_ledger(self.db)
        self.assertEqual(self.db.query(LedgerAccount).count(), len(names))

    def test_entries_must_balance_and_use_known_accounts(self) -> None:
        cases = [
            ([("Expenses:Groceries", 100)], "at least two lines"),
            ([("Expenses:Groceries", 100), ("Assets:Cash", -90)], "does not balance"),
            ([("Expenses:Groceries", 0), ("Assets:Cash", 0)], "non-zero"),
            ([("Expenses:Groceries", 10.5), ("Assets:Cash", -10.5)], "whole number"),
            ([("Expenses:Rockets", 100), ("Assets:Cash", -100)], "No account called Expenses:Rockets"),
        ]
        for lines, message in cases:
            with self.subTest(message), self.assertRaises(LedgerError) as e:
                ledger.post(self.db, day="2026-12-01", lines=lines)
            self.assertIn(message, e.exception.message)
        self.assertEqual(self.db.query(LedgerEntry).count(), 0)

    def test_history_is_append_only_in_sqlite_too(self) -> None:
        e = ledger.post(self.db, day="2026-12-01", lines=[("Expenses:Groceries", 500), ("Assets:Cash", -500)])
        for sql in (f"UPDATE ledger_entries SET memo = 'x' WHERE id = {e.id}",
                    f"DELETE FROM ledger_entries WHERE id = {e.id}",
                    f"UPDATE ledger_postings SET amount = 1 WHERE entry_id = {e.id}",
                    f"DELETE FROM ledger_postings WHERE entry_id = {e.id}"):
            with self.subTest(sql), self.assertRaises(DatabaseError):
                self.db.execute(text(sql))
            self.db.rollback()
        self.assertEqual(self.db.query(LedgerPosting).filter_by(entry_id=e.id).count(), 2)

    def test_undo_posts_the_mirror_image_once(self) -> None:
        e = ledger.post(self.db, day="2026-12-01", lines=[("Expenses:Groceries", 500), ("Assets:Cash", -500)])
        undo = ledger.reverse(self.db, e.id)
        self.assertEqual(undo.date_str, "2026-12-01")
        self.assertEqual(sorted(a for _, a in ledger.lines_of(self.db, undo.id)), [-500, 500])
        self.assertEqual(ledger.balance(self.db, self.acct("Expenses:Groceries")), 0)
        with self.assertRaises(LedgerError):
            ledger.reverse(self.db, e.id)                     # already undone
        with self.assertRaises(LedgerError):
            ledger.reverse(self.db, undo.id)                  # an undo can't be undone
        self.assertIsNone(ledger.live_entry_for(self.db, e.id))

    def test_budget_history_never_rewrites_past_months(self) -> None:
        groceries = self.acct("Expenses:Groceries")
        ledger.set_budget(self.db, groceries, 300_00, "2026-10")
        ledger.set_budget(self.db, groceries, 500_00, "2026-12")
        self.assertEqual(ledger.limits_for_month(self.db, "2026-09"), {})
        self.assertEqual(ledger.limits_for_month(self.db, "2026-11")[groceries.id], 300_00)
        self.assertEqual(ledger.limits_for_month(self.db, "2027-01")[groceries.id], 500_00)
        ledger.set_budget(self.db, groceries, 0, "2027-02")
        self.assertNotIn(groceries.id, ledger.limits_for_month(self.db, "2027-02"))
        self.assertEqual(ledger.limits_for_month(self.db, "2027-01")[groceries.id], 500_00)

    def test_a_first_limit_covers_every_month(self) -> None:
        dining = self.acct("Expenses:Dining")
        ledger.set_budget(self.db, dining, 50_00)
        self.assertEqual(ledger.limits_for_month(self.db, "2020-01")[dining.id], 50_00)


class BudgetPageTests(LedgerTestCase):
    def test_edit_keeps_the_id_and_the_history(self) -> None:
        t = budget.add_transaction(self.db, amount=10, description="Coffee", day="2026-12-02")
        edited = budget.update_transaction(self.db, t["id"], {"amount": 12.75})
        self.assertEqual((edited["id"], edited["amount"], edited["description"]), (t["id"], 12.75, "Coffee"))
        self.assertEqual(self.db.query(LedgerEntry).count(), 3, "original, its undo, the corrected entry")
        again = budget.update_transaction(self.db, t["id"], {"description": "Coffee x2"})
        self.assertEqual((again["id"], again["amount"]), (t["id"], 12.75))
        s = budget.summary(self.db, "2026-12", today=TODAY)
        self.assertEqual([(x["id"], x["amount"]) for x in s["transactions"]], [(t["id"], 12.75)])
        self.assertEqual(s["spent"], 12.75)

    def test_delete_is_an_undo_and_the_page_shows_the_currency(self) -> None:
        t = budget.add_transaction(self.db, amount=40, day="2026-12-03")
        budget.delete_transaction(self.db, t["id"])
        s = budget.summary(self.db, "2026-12", today=TODAY)
        self.assertEqual((s["spent"], s["transactions"], s["currency"]), (0, [], "INR"))
        self.assertEqual(self.db.query(LedgerEntry).count(), 2)

    def test_transfers_and_balances_stay_off_the_budget_page(self) -> None:
        ledger.ensure_ledger(self.db)
        self.tool("ledger_add_account", name="Assets:HDFC Savings", opening_balance=10000)
        self.tool("ledger_transfer", amount=2000, from_account="Assets:HDFC Savings", to_account="Assets:Cash")
        s = budget.summary(self.db, "2026-12", today=TODAY)
        self.assertEqual((s["spent"], s["income"], s["transactions"]), (0, 0, []))

    def test_a_deleted_category_frees_its_name(self) -> None:
        ledger.ensure_ledger(self.db)
        dining = self.acct("Expenses:Dining").id
        budget.add_transaction(self.db, amount=30, category_id=dining, day="2026-12-03")
        budget.delete_category(self.db, dining)
        new = budget.add_category(self.db, name="Dining")
        self.assertNotEqual(new["id"], dining)
        s = budget.summary(self.db, "2026-12", today=TODAY)
        by = {c["name"]: c["spent"] for c in s["categories"]}
        self.assertEqual((by["Dining"], by["Uncategorized"]), (0, 30))


class ToolTests(LedgerTestCase):
    def test_record_spending_with_budget_usage(self) -> None:
        self.tool("budget_set", category="groceries", monthly=8000)
        out = self.tool("expenses_record", amount=200, category="Groceries", item="milk")
        self.assertTrue(out["saved"])
        self.assertEqual((out["category"], out["paid_from"], out["date"], out["currency"]),
                         ("Groceries", "Assets:Cash", "2026-12-20", "INR"))
        self.assertEqual(out["budget_this_month"]["percent_used"], 2)
        self.assertEqual(self.db.get(LedgerEntry, out["entry_id"]).item, "milk")

    def test_unknown_category_or_account_says_what_exists(self) -> None:
        out = self.tool("expenses_record", amount=50, category="Rockets")
        self.assertTrue(out.startswith("Error: No account called Expenses:Rockets"))
        self.assertIn("Groceries", out)
        out = self.tool("expenses_record", amount=50, category="Groceries", paid_from="Assets:Swiss Bank")
        self.assertIn("Ask which account", out)
        self.assertEqual(self.db.query(LedgerEntry).count(), 0)

    def test_large_amounts_wait_for_a_yes(self) -> None:
        out = self.tool("expenses_record", amount=30000, category="Housing")
        self.assertEqual((out["saved"], out["needs_confirmation"]), (False, True))
        self.assertTrue(self.tool("expenses_record", amount=30000, category="Housing", confirmed=True)["saved"])

    def test_income_transfer_and_balances(self) -> None:
        self.tool("ledger_add_account", name="Assets:HDFC Savings", opening_balance=5000)
        self.tool("ledger_add_account", name="Liabilities:HDFC Credit Card", opening_balance=1200)
        out = self.tool("ledger_income", amount=50000, source="Salary", into_account="HDFC Savings", confirmed=True)
        self.assertEqual((out["source"], out["into_account"]), ("Income:Salary", "Assets:HDFC Savings"))
        self.tool("ledger_transfer", amount=1200, from_account="Assets:HDFC Savings",
                  to_account="Liabilities:HDFC Credit Card")
        self.tool("expenses_record", amount=300, category="Dining", paid_from="Liabilities:HDFC Credit Card")
        bal = {b["account"]: b["balance"] for b in self.tool("ledger_balances")["accounts"]}
        self.assertEqual(bal["Assets:HDFC Savings"], 5000 + 50000 - 1200)
        self.assertEqual(bal["Liabilities:HDFC Credit Card"], 300)
        report = self.tool("ledger_report")
        self.assertEqual((report["spent"], report["income"], report["saved"]), (300, 50000, 49700))

    def test_opening_balance_posts_only_the_difference(self) -> None:
        self.assertEqual(self.tool("ledger_opening_balance", account="Cash", balance=1500)["balance"], 1500)
        self.assertEqual(self.tool("ledger_opening_balance", account="Assets:Cash", balance=1000)["balance"], 1000)
        self.assertFalse(self.tool("ledger_opening_balance", account="Assets:Cash", balance=1000)["saved"])

    def test_undo_the_last_entry_or_a_given_one(self) -> None:
        first = self.tool("expenses_record", amount=100, category="Transport")["entry_id"]
        last = self.tool("expenses_record", amount=60, category="Dining")["entry_id"]
        self.assertEqual(self.tool("ledger_undo")["undone_entry_id"], last)
        self.assertEqual(self.tool("ledger_undo", entry_id=first)["undone_entry_id"], first)
        self.assertTrue(self.tool("ledger_undo").startswith("Error: Nothing from the last day"))
        self.assertTrue(self.tool("ledger_undo", entry_id=first).startswith("Error:"))
        self.assertEqual(self.tool("ledger_report")["spent"], 0)

    def test_budget_status_and_entries(self) -> None:
        self.tool("budget_set", category="Dining", monthly=1000)
        self.tool("expenses_record", amount=1200, category="Dining", item="dinner")
        self.tool("expenses_record", amount=80, category="Transport", date="2026-11-30")
        status = self.tool("budget_status")["budgets"]
        self.assertEqual(status, [{"category": "Dining", "budget": 1000, "spent": 1200, "remaining": -200,
                                   "percent_used": 120}])
        dec = self.tool("ledger_entries", month="2026-12")["entries"]
        self.assertEqual([e["item"] for e in dec], ["dinner"])
        self.assertEqual(len(self.tool("ledger_entries", category="Transport")["entries"]), 1)

    def test_executor_and_tool_selection(self) -> None:
        from server.services.agent_loop import tool_selection
        from server.services.tool_runner.executor import _execute_tool_call

        out = asyncio.run(_execute_tool_call({"tool": "expenses_record",
                                              "args": {"amount": 45, "category": "Groceries"}}, self.db, 0))
        self.assertTrue(json.loads(out)["saved"])
        for said in ("I spent 200 on milk", "paid ₹450 for petrol", "how much is left in my groceries budget?"):
            with self.subTest(said):
                self.assertIn("expenses_record", _loaded(tool_selection, said))
        self.assertNotIn("expenses_record", _loaded(tool_selection, "write a python function to sort a list"))


def _loaded(tool_selection, text: str) -> set[str]:
    return {name for pattern, tools in tool_selection.TOOL_GROUPS if pattern.search(text) for name in tools}


class LegacyBudgetTests(LedgerTestCase):
    SETTINGS = {**LedgerTestCase.SETTINGS, "budget_currency": "USD"}

    def test_old_budget_data_moves_over_once_and_adds_up_the_same(self) -> None:
        db = self.db
        groceries = BudgetCategory(name="Groceries", icon="cart", limit_cents=300_00, sort=0)
        pets = BudgetCategory(name="Pets", icon="🐶", limit_cents=0, sort=1)
        db.add_all([groceries, pets])
        db.flush()
        db.add_all([
            BudgetTransaction(kind="expense", amount_cents=120_10, description="Costco", category_id=groceries.id,
                              date_str="2026-11-03", source="receipt"),
            BudgetTransaction(kind="expense", amount_cents=40_00, description="Food", category_id=pets.id,
                              date_str="2026-11-04"),
            BudgetTransaction(kind="expense", amount_cents=9_99, description="Lost category", category_id=None,
                              date_str="2026-11-05"),
            BudgetTransaction(kind="income", amount_cents=2500_00, description="Paycheck", date_str="2026-11-01"),
        ])
        db.commit()

        s = budget.summary(db, "2026-11", today=TODAY)
        self.assertEqual((s["spent"], s["income"], s["budget"]), (170.09, 2500, 300))
        by = {c["name"]: c for c in s["categories"]}
        self.assertEqual((by["Groceries"]["spent"], by["Groceries"]["limit"]), (120.1, 300))
        self.assertEqual((by["Pets"]["spent"], by["Uncategorized"]["spent"]), (40, 9.99))
        self.assertNotIn("Dining", by, "an existing budget keeps its own categories")
        self.assertEqual(budget.summary(db, "2020-01", today=TODAY)["budget"], 300, "the old limit covered all months")
        self.assertEqual(sorted(t["source"] for t in s["transactions"]), ["manual", "manual", "manual", "receipt"])
        entries = db.query(LedgerEntry).count()
        budget.summary(db, "2026-11", today=TODAY)
        self.assertEqual(db.query(LedgerEntry).count(), entries, "moved once")
        self.assertEqual(db.query(BudgetTransaction).count(), 4, "old rows are left as they were")


class ImportTests(LedgerTestCase):
    LINES = """entry_id,date,memo,item,reverses,account,amount
11,2026-10-01,Opening balance of Assets:SBI Savings,,,Assets:SBI Savings,5000000
11,2026-10-01,Opening balance of Assets:SBI Savings,,,Equity:Opening Balances,-5000000
12,2026-10-02,milk,milk,,Expenses:Milk,4500
12,2026-10-02,milk,milk,,Assets:Cash,-4500
13,2026-10-03,,,,Expenses:Vegetables,12000
13,2026-10-03,,,,Assets:Cash,-12000
14,2026-10-03,Undo of entry #13,,13,Assets:Cash,12000
14,2026-10-03,Undo of entry #13,,13,Expenses:Vegetables,-12000
15,2026-10-05,pension,,,Assets:SBI Savings,2500000
15,2026-10-05,pension,,,Income:Pension,-2500000
"""
    BUDGETS = "account,from_month,monthly\nExpenses:Milk,2026-10,150000\n"

    def files(self, lines: str, budgets: str | None = None) -> tuple[str, str | None]:
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.remove(os.path.join(d, f)) for f in os.listdir(d)] and os.rmdir(d))
        paths = []
        for name, body in (("lines.csv", lines), ("budgets.csv", budgets)):
            if body is None:
                paths.append(None)
                continue
            path = os.path.join(d, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            paths.append(path)
        return paths[0], paths[1]

    def test_imports_entries_undos_and_budgets(self) -> None:
        plan = ledger_import.read_plan(*self.files(self.LINES, self.BUDGETS))
        self.assertEqual(plan.summary()["entries"], 5)
        self.assertEqual(self.db.query(LedgerEntry).count(), 0, "reading the export writes nothing")
        out = ledger_import.apply_plan(self.db, plan)
        self.assertEqual((out["entries"], out["undo_entries"], out["budgets"]), (5, 1, 1))
        bal = {b["account"]: b["balance"] for b in ledger.balances(self.db)}
        self.assertEqual((bal["Assets:SBI Savings"], bal["Assets:Cash"]), (75000, -45))
        report = ledger_tools.run("ledger_report", {"month": "2026-10"}, self.db, today=TODAY)
        self.assertEqual(json.loads(report)["by_category"], [{"category": "Milk", "spent": 45}])
        milk = self.acct("Expenses:Milk")
        self.assertEqual(ledger.limits_for_month(self.db, "2026-10")[milk.id], 1500_00)
        self.assertTrue(all(e.source == "import" for e in self.db.query(LedgerEntry)))
        with self.assertRaises(LedgerError) as e:
            ledger_import.apply_plan(self.db, plan)
        self.assertEqual(e.exception.kind, "conflict")

    def test_a_broken_export_is_refused_before_anything_is_written(self) -> None:
        broken = self.LINES.replace("Assets:Cash,-4500", "Assets:Cash,-4000")
        with self.assertRaises(LedgerError) as e:
            ledger_import.read_plan(*self.files(broken))
        self.assertIn("Entry 12 doesn't balance", e.exception.message)
        orphan = "\n".join(row for row in self.LINES.splitlines() if not row.startswith("13,")) + "\n"
        with self.assertRaises(LedgerError) as e:
            ledger_import.read_plan(*self.files(orphan))
        self.assertIn("isn't in the export", e.exception.message)


if __name__ == "__main__":
    unittest.main()
