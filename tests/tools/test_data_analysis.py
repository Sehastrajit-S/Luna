import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CSV = b"""region,month,product,units,revenue
West,2026-01,Widget,10,"$1,000.50"
West,2026-02,Widget,5,500
East,2026-01,Gadget,8,1200
East,2026-02,Widget,,300
North,2026-01,Gadget,4,640
West,2026-03,Gadget,6,900
"""


def _table():
    from server.services.research.data_analysis import load_table
    return load_table(CSV, "sales.csv")


class LoadingTests(unittest.TestCase):
    def test_csv_shape_and_money_parsing(self):
        from server.services.research.data_analysis import _num
        t = _table()
        self.assertEqual(t.columns, ["region", "month", "product", "units", "revenue"])
        self.assertEqual(len(t.rows), 6)
        self.assertEqual(_num(t.rows[0][4]), 1000.5)

    def test_semicolon_csv_and_duplicate_headers(self):
        from server.services.research.data_analysis import load_table
        t = load_table(b"a;a;b\n1;2;3\n4;5;6\n", "x.csv")
        self.assertEqual(t.columns, ["a", "a (2)", "b"])

    def test_xlsx_picks_sheet_and_reports_others(self):
        from openpyxl import Workbook
        from server.services.research.data_analysis import AnalysisError, load_table
        wb = Workbook()
        wb.active.title = "Empty"
        ws = wb.create_sheet("Data")
        ws.append(["name", "score"])
        ws.append(["ann", 3])
        ws.append(["bob", 5])
        buf = io.BytesIO()
        wb.save(buf)
        t = load_table(buf.getvalue(), "book.xlsx")
        self.assertEqual((t.name, t.columns, len(t.rows)), ("book.xlsx › Data", ["name", "score"], 2))
        self.assertTrue(any("others: Empty" in n for n in t.notes))
        with self.assertRaises(AnalysisError) as cm:
            load_table(buf.getvalue(), "book.xlsx", sheet="Nope")
        self.assertIn("Sheets: Empty, Data", str(cm.exception))

    def test_json_records(self):
        from server.services.research.data_analysis import load_table
        t = load_table(b'{"items": [{"a": 1, "b": {"x": 1}}, {"a": 2, "c": "z"}]}', "r.json")
        self.assertEqual(t.columns, ["a", "b", "c"])
        self.assertEqual(t.rows[0][1], '{"x": 1}')

    def test_rejects_non_tables(self):
        from server.services.research.data_analysis import AnalysisError, load_table
        with self.assertRaises(AnalysisError):
            load_table(b"%PDF", "doc.pdf")


class QueryTests(unittest.TestCase):
    def test_group_sum_sorted_desc_by_default(self):
        from server.services.research.data_analysis import query
        out = query(_table(), group_by=["region"], aggregates=[{"func": "sum", "column": "revenue"}])
        lines = [line for line in out.splitlines() if line.startswith("| ") and "region" not in line]
        self.assertEqual([line.split("|")[1].strip() for line in lines], ["West", "East", "North"])
        self.assertIn("| West | 2,400.50 |", out)            # 1000.50 + 500 + 900, exact

    def test_filters_aliases_and_count(self):
        from server.services.research.data_analysis import query
        out = query(_table(), filters=[{"column": "Revenue", "op": "gte", "value": "900"},
                                       {"column": "product", "op": "contains", "value": "gad"}],
                    aggregates=["count", "avg:revenue"])
        self.assertIn("2 of 6 rows matched", out)
        self.assertIn("| 2 | 1,050 |", out)

    def test_empty_cells_skipped_in_mean_but_counted_rows(self):
        from server.services.research.data_analysis import query
        out = query(_table(), filters=[{"column": "product", "value": "Widget"}],
                    aggregates=[{"func": "mean", "column": "units"}, {"func": "count"}])
        self.assertIn("| 7.50 | 3 |", out)

    def test_plain_rows_with_columns_sort_and_limit(self):
        from server.services.research.data_analysis import query
        out = query(_table(), columns=["region", "units"], sort_by="units", descending=True, limit=2)
        self.assertIn("| West | 10 |\n| East | 8 |", out)
        self.assertIn("Showing 2 of 6 rows", out)

    def test_in_and_empty_filters(self):
        from server.services.research.data_analysis import apply_filters
        t = _table()
        self.assertEqual(len(apply_filters(t, [{"column": "region", "op": "in", "value": "east, north"}])), 3)
        self.assertEqual(len(apply_filters(t, [{"column": "units", "op": "empty"}])), 1)

    def test_text_vs_number_comparison_does_not_crash(self):
        from server.services.research.data_analysis import apply_filters
        self.assertEqual(apply_filters(_table(), [{"column": "region", "op": ">", "value": 5}]), [])

    def test_unknown_column_suggests_close_match(self):
        from server.services.research.data_analysis import AnalysisError, query
        with self.assertRaises(AnalysisError) as cm:
            query(_table(), group_by=["regoin"])
        self.assertIn("Did you mean “region”", str(cm.exception))

    def test_unknown_aggregate_and_op(self):
        from server.services.research.data_analysis import AnalysisError, query
        with self.assertRaises(AnalysisError):
            query(_table(), aggregates=[{"func": "stddev", "column": "units"}])
        with self.assertRaises(AnalysisError):
            query(_table(), filters=[{"column": "units", "op": "~", "value": 1}])


class ChartAndCorrelationTests(unittest.TestCase):
    def test_bar_chart_by_value(self):
        from server.services.research.data_analysis import chart
        out = chart(_table(), x="product", y="revenue")
        body = out.split("```")[1].strip().splitlines()
        self.assertTrue(body[0].startswith("Gadget") and body[0].endswith("2,740"))
        self.assertIn("sum of revenue by product", out)

    def test_time_axis_keeps_order_and_count_without_y(self):
        from server.services.research.data_analysis import chart
        body = chart(_table(), x="month").split("```")[1].strip().splitlines()
        self.assertEqual([line.split()[0] for line in body], ["2026-01", "2026-02", "2026-03"])
        self.assertTrue(body[0].endswith(" 3"))

    def test_correlation_finds_numeric_columns(self):
        from server.services.research.data_analysis import correlate
        out = correlate(_table())
        self.assertIn("| units | revenue |", out)
        self.assertIn("positive", out)

    def test_correlation_skips_constant_column(self):
        from server.services.research.data_analysis import correlate, load_table
        table = load_table(b"a,b,c\n1,5,2\n2,5,4\n3,5,7\n4,5,8\n", "const.csv")
        out = correlate(table)
        self.assertIn("| a | c |", out)
        self.assertNotIn("| b |", out)
        self.assertNotIn("| a | b |", out)


class RunAndResolveTests(unittest.TestCase):
    def test_run_summary_has_header_and_profile(self):
        from server.services.research.data_analysis import run
        out = run(_table(), {})
        self.assertTrue(out.startswith("**sales.csv** — 6 rows × 5 columns"))
        self.assertIn("revenue: numeric", out)

    def test_run_parses_json_string_args(self):
        from server.services.research.data_analysis import run
        out = run(_table(), {"operation": "query", "group_by": "region",
                             "aggregates": '[{"func": "sum", "column": "units"}]'})
        self.assertIn("| West | 21 |", out)

    def test_resolves_workspace_file_and_lists_options_when_missing(self):
        from server.services.research import data_analysis
        from server.services.workspaces import workspace
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "data").mkdir()
            (root / "data" / "sales.csv").write_bytes(CSV)
            with mock.patch.object(workspace, "WORKSPACE_DIR", root):
                out = asyncio.run(data_analysis.analyze_data(None, None, {"file": "data/sales.csv",
                                                                         "operation": "query",
                                                                         "aggregates": ["sum:units"]}))
                self.assertIn("| 33 |", out)
                missing = asyncio.run(data_analysis.analyze_data(None, None, {"file": "nope.csv"}))
                self.assertTrue(missing.startswith("error: No table called “nope.csv”"))
                self.assertIn("data/sales.csv", missing)
                escape = asyncio.run(data_analysis.analyze_data(None, None, {"file": "../../etc/passwd"}))
                self.assertTrue(escape.startswith("error:"))

    def test_uses_latest_table_attached_in_the_conversation(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from server.models.database import Attachment, Base, Conversation
        from server.services.research import data_analysis
        from server.services.files import service

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        db.add(Conversation(id=5, title="t"))
        aid = "a" * 32
        db.add(Attachment(id=aid, conversation_id=5, filename="Q1 Sales.csv", mime_type="text/csv", kind="csv",
                          size_bytes=len(CSV)))
        db.commit()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / aid).mkdir()
            (Path(d) / aid / "original.csv").write_bytes(CSV)
            with mock.patch.object(service, "UPLOAD_ROOT", Path(d)):
                latest = asyncio.run(data_analysis.analyze_data(db, 5, {"operation": "summary"}))
                by_name = asyncio.run(data_analysis.analyze_data(db, 5, {"file": "q1 sales"}))
        self.assertTrue(latest.startswith("**Q1 Sales.csv**"))
        self.assertTrue(by_name.startswith("**Q1 Sales.csv**"))

    def test_no_tables_anywhere(self):
        from server.services.research import data_analysis
        from server.services.workspaces import workspace
        with tempfile.TemporaryDirectory() as d, mock.patch.object(workspace, "WORKSPACE_DIR", Path(d)):
            out = asyncio.run(data_analysis.analyze_data(None, None, {}))
        self.assertIn("There's no table to analyze", out)


if __name__ == "__main__":
    unittest.main()
