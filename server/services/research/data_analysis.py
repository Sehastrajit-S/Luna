"""Exact analysis of a table (CSV, TSV, Excel, JSON) for the analyze_data tool.

A small model reading rows pasted into its prompt miscounts and misadds. Here
the model only chooses *what* to compute (filters, groups, aggregates, sort,
chart) and Luna computes it exactly. No generated code is ever executed.

Where the table comes from, in order:
  1. a file attached in this conversation, by name (or the latest table attached)
  2. a path inside Luna's workspace (data/workspace)
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import math
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from server.services.files.extract import MAX_TABLE_ROWS, _decode, _number

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_LIMIT = 200
DEFAULT_LIMIT = 20
OUTPUT_CHARS = 6000
CELL_CHARS = 40
BAR_WIDTH = 28
TABLE_EXTS = (".csv", ".tsv", ".xlsx", ".xlsm", ".json")
OPERATIONS = ("summary", "query", "chart", "correlate")
AGG_FUNCS = ("count", "sum", "mean", "median", "min", "max", "distinct")
FILTER_OPS = ("=", "!=", ">", ">=", "<", "<=", "contains", "not_contains", "in", "empty", "not_empty")
_AGG_ALIASES = {"avg": "mean", "average": "mean", "total": "sum", "nunique": "distinct", "unique": "distinct",
                "count_distinct": "distinct", "cnt": "count"}
_OP_ALIASES = {"==": "=", "eq": "=", "equals": "=", "ne": "!=", "<>": "!=", "gt": ">", "gte": ">=", "ge": ">=",
               "lt": "<", "lte": "<=", "le": "<=", "includes": "contains", "has": "contains", "is_empty": "empty",
               "not_null": "not_empty", "is_not_empty": "not_empty", "one_of": "in"}


class AnalysisError(ValueError):
    """A problem the user or model can act on; the message says how."""


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[list]
    notes: list[str] = field(default_factory=list)


# ── loading ───────────────────────────────────────────────────────────────────

def load_table(data: bytes, filename: str, sheet: str = "") -> Table:
    if len(data) > MAX_FILE_BYTES:
        raise AnalysisError(f"{filename} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    ext = Path(filename).suffix.lower()
    if ext in (".csv", ".tsv", ".txt"):
        return _load_csv(data, filename, ext)
    if ext in (".xlsx", ".xlsm"):
        return _load_xlsx(data, filename, sheet)
    if ext == ".json":
        return _load_json(data, filename)
    raise AnalysisError(f"{filename} isn't a table. analyze_data reads CSV, TSV, Excel (.xlsx) and JSON.")


def _finish(name: str, header: list, body: list[list], notes: list[str]) -> Table:
    width = len(header)
    columns, seen = [], set()
    for i, h in enumerate(header):
        col = str(h).strip() if h not in (None, "") else f"column {i + 1}"
        base, n = col, 2
        while col.lower() in seen:
            col, n = f"{base} ({n})", n + 1
        seen.add(col.lower())
        columns.append(col)
    rows = [(list(r) + [""] * width)[:width] for r in body]
    return Table(name, columns, rows, notes)


def _load_csv(data: bytes, filename: str, ext: str) -> Table:
    text = _decode(data)
    if ext == ".tsv":
        dialect = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
    rows, notes = [], []
    for i, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if i > MAX_TABLE_ROWS:
            notes.append(f"Only the first {MAX_TABLE_ROWS:,} rows were read.")
            break
        if any(cell.strip() for cell in row):
            rows.append(row)
    if not rows:
        raise AnalysisError(f"{filename} is empty.")
    return _finish(filename, rows[0], rows[1:], notes)


def _load_xlsx(data: bytes, filename: str, sheet: str) -> Table:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 — openpyxl raises many types for bad files
        raise AnalysisError(f"{filename} couldn't be opened as Excel ({exc}).") from exc
    try:
        names = [ws.title for ws in wb.worksheets]
        if sheet:
            match = next((n for n in names if n.lower() == sheet.strip().lower()), None)
            if not match:
                raise AnalysisError(f"{filename} has no sheet “{sheet}”. Sheets: {', '.join(names)}.")
            candidates = [wb[match]]
        else:
            candidates = wb.worksheets
        for ws in candidates:
            rows, notes = [], []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i > MAX_TABLE_ROWS:
                    notes.append(f"Only the first {MAX_TABLE_ROWS:,} rows were read.")
                    break
                if any(v not in (None, "") for v in row):
                    rows.append(["" if v is None else v for v in row])
            if rows:
                if len(names) > 1:
                    notes.append(f"Sheet “{ws.title}” (others: {', '.join(n for n in names if n != ws.title)}).")
                return _finish(f"{filename} › {ws.title}", rows[0], rows[1:], notes)
    finally:
        wb.close()
    raise AnalysisError(f"{filename} has no data.")


def _load_json(data: bytes, filename: str) -> Table:
    try:
        obj = json.loads(_decode(data))
    except ValueError as exc:
        raise AnalysisError(f"{filename} isn't valid JSON ({exc}).") from exc
    if isinstance(obj, dict):
        obj = next((v for v in obj.values() if isinstance(v, list) and v and isinstance(v[0], dict)), None)
    if not (isinstance(obj, list) and obj and all(isinstance(r, dict) for r in obj[:50])):
        raise AnalysisError(f"{filename} isn't a list of records, so it can't be read as a table.")
    columns: list[str] = []
    for rec in obj[:1000]:
        columns.extend(k for k in rec if k not in columns)
    body = [[_cell(rec.get(c, "")) for c in columns] for rec in obj[:MAX_TABLE_ROWS] if isinstance(rec, dict)]
    return _finish(filename, columns, body, [])


def _cell(v):
    return json.dumps(v) if isinstance(v, (dict, list)) else ("" if v is None else v)


# ── finding the file ──────────────────────────────────────────────────────────

def _table_attachments(db, conversation_id: int | None) -> list:
    if db is None or not conversation_id:
        return []
    from server.models.database import Attachment

    return (db.query(Attachment)
            .filter(Attachment.conversation_id == conversation_id, Attachment.kind.in_(("csv", "spreadsheet", "text")))
            .order_by(Attachment.created_at.desc()).all())


def _workspace_tables() -> list[str]:
    from server.services.workspaces.workspace import WORKSPACE_DIR

    found = []
    for p in sorted(WORKSPACE_DIR.rglob("*")):
        if p.is_file() and p.suffix.lower() in TABLE_EXTS:
            found.append(p.relative_to(WORKSPACE_DIR).as_posix())
        if len(found) >= 30:
            break
    return found


def resolve_file(db, conversation_id: int | None, file: str) -> tuple[bytes, str]:
    """The bytes and display name of the table the user means."""
    from server.services.workspaces.workspace import _resolve_workspace_path

    wanted = (file or "").strip()
    attachments = [a for a in _table_attachments(db, conversation_id)
                   if Path(a.filename).suffix.lower() in TABLE_EXTS + (".txt",)]
    if attachments:
        from server.services.files.service import original_path

        pick = None
        if not wanted:
            pick = attachments[0]
        else:
            low = wanted.lower()
            pick = (next((a for a in attachments if a.filename.lower() == low), None)
                    or next((a for a in attachments if Path(a.filename).stem.lower() == Path(low).stem), None)
                    or next((a for a in attachments if low in a.filename.lower()), None))
        if pick is not None:
            path = original_path(pick)
            if path.is_file():
                return path.read_bytes(), pick.filename

    if wanted:
        try:
            path = _resolve_workspace_path(wanted)
        except ValueError as exc:
            raise AnalysisError(str(exc)) from exc
        if path.is_file():
            return path.read_bytes(), path.name

    names = [a.filename for a in attachments] + _workspace_tables()
    if not names:
        raise AnalysisError("There's no table to analyze. Attach a CSV or Excel file in chat, "
                            "or put one in Luna's workspace.")
    what = f"No table called “{wanted}”." if wanted else "Which table?"
    raise AnalysisError(f"{what} Available: {', '.join(names[:20])}.")


# ── columns, values, formatting ───────────────────────────────────────────────

def _col(table: Table, name: str) -> int:
    name = str(name or "").strip()
    lowered = [c.lower() for c in table.columns]
    if name.lower() in lowered:
        return lowered.index(name.lower())
    squashed = [re.sub(r"[\s_]+", "", c) for c in lowered]
    key = re.sub(r"[\s_]+", "", name.lower())
    if key in squashed:
        return squashed.index(key)
    close = difflib.get_close_matches(name, table.columns, n=3, cutoff=0.6)
    hint = f" Did you mean {' or '.join(f'“{c}”' for c in close)}?" if close else ""
    raise AnalysisError(f"There's no column “{name}”.{hint} Columns: {', '.join(table.columns)}.")


def _num(v) -> float | None:
    n = _number(v)
    return n if n is not None and math.isfinite(n) else None


def _is_numeric(values: list) -> bool:
    filled = [v for v in values if v not in (None, "")]
    return bool(filled) and sum(_num(v) is not None for v in filled) >= 0.8 * len(filled)


def _fmt(v) -> str:
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return f"{int(v):,}"
        return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.4g}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    text = str(v).replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= CELL_CHARS else text[:CELL_CHARS - 1] + "…"


def _markdown(columns: list[str], rows: list[list]) -> str:
    head = "| " + " | ".join(_fmt(c) for c in columns) + " |"
    rule = "|" + "|".join("---" for _ in columns) + "|"
    return "\n".join([head, rule, *("| " + " | ".join(_fmt(v) for v in r) + " |" for r in rows)])


def _sort_key(v):
    n = _num(v)
    return (0, n, "") if n is not None else (1, 0.0, str(v).casefold())


# ── filters and aggregates ────────────────────────────────────────────────────

def _matches(cell, op: str, value) -> bool:
    if op == "empty":
        return cell in (None, "")
    if op == "not_empty":
        return cell not in (None, "")
    if op == "in":
        options = value if isinstance(value, list) else [v.strip() for v in str(value).split(",")]
        return any(_matches(cell, "=", o) for o in options)
    if op in ("contains", "not_contains"):
        hit = str(value).casefold() in str(cell).casefold()
        return hit if op == "contains" else not hit
    a, b = _num(cell), _num(value)
    if a is not None and b is not None:
        left, right = a, b
    else:
        left, right = str(cell).strip().casefold(), str(value).strip().casefold()
        if op in (">", ">=", "<", "<=") and (a is None) != (b is None):
            return False                       # comparing text with a number: no match, not a crash
    return {"=": left == right, "!=": left != right, ">": left > right, ">=": left >= right,
            "<": left < right, "<=": left <= right}[op]


def apply_filters(table: Table, filters: list | None) -> list[list]:
    rows = table.rows
    for f in filters or []:
        if not isinstance(f, dict):
            raise AnalysisError("Each filter is an object: {\"column\": ..., \"op\": ..., \"value\": ...}.")
        op = str(f.get("op") or "=").strip().lower()
        op = _OP_ALIASES.get(op, op)
        if op not in FILTER_OPS:
            raise AnalysisError(f"Unknown filter op “{op}”. Use one of: {', '.join(FILTER_OPS)}.")
        c = _col(table, f.get("column", ""))
        rows = [r for r in rows if _matches(r[c], op, f.get("value", ""))]
    return rows


def _aggregate(func: str, values: list):
    if func == "count":
        return len(values)
    filled = [v for v in values if v not in (None, "")]
    if func == "distinct":
        return len({str(v).strip().casefold() for v in filled})
    nums = [n for n in (_num(v) for v in filled) if n is not None]
    if not nums:
        if func in ("min", "max") and filled:
            return (min if func == "min" else max)(filled, key=lambda v: str(v).casefold())
        return ""
    return {"sum": math.fsum(nums), "mean": statistics.fmean(nums), "median": statistics.median(nums),
            "min": min(nums), "max": max(nums)}[func]


def _parse_aggs(table: Table, aggregates: list | None) -> list[tuple[str, int | None, str]]:
    out = []
    for a in aggregates or []:
        if isinstance(a, str):                               # "sum:sales" or "count"
            func, _, col = a.partition(":")
            a = {"func": func, "column": col}
        func = str(a.get("func") or "count").strip().lower()
        func = _AGG_ALIASES.get(func, func)
        if func not in AGG_FUNCS:
            raise AnalysisError(f"Unknown aggregate “{func}”. Use one of: {', '.join(AGG_FUNCS)}.")
        col = str(a.get("column") or "").strip()
        if not col and func != "count":
            raise AnalysisError(f"“{func}” needs a column.")
        idx = _col(table, col) if col else None
        label = func if idx is None else f"{func} of {table.columns[idx]}"
        out.append((func, idx, label))
    return out


def _grouped(table: Table, rows: list[list], group_by: list[str], aggs) -> tuple[list[str], list[list]]:
    keys = [_col(table, g) for g in group_by]
    aggs = aggs or [("count", None, "count")]
    groups: dict[tuple, list[list]] = {}
    for r in rows:
        k = tuple(str(r[i]).strip() for i in keys)
        groups.setdefault(k, []).append(r)
    out_rows = []
    for k, members in groups.items():
        vals = [_aggregate(func, members if idx is None else [m[idx] for m in members]) for func, idx, _ in aggs]
        out_rows.append([*k, *vals])
    return [table.columns[i] for i in keys] + [label for *_, label in aggs], out_rows


def _sort(columns: list[str], rows: list[list], sort_by: str, descending: bool | None, default_desc: bool):
    lowered = [c.lower() for c in columns]
    key = (sort_by or "").strip().lower()
    if key not in lowered:
        match = next((i for i, c in enumerate(lowered) if c.endswith(f"of {key}") or key in c), None)
        if match is None:
            raise AnalysisError(f"Can't sort by “{sort_by}”. Sort by one of: {', '.join(columns)}.")
        idx = match
    else:
        idx = lowered.index(key)
    desc = default_desc if descending is None else bool(descending)
    nums = [r for r in rows if _num(r[idx]) is not None]
    rest = [r for r in rows if _num(r[idx]) is None]
    nums.sort(key=lambda r: _num(r[idx]), reverse=desc)
    rest.sort(key=lambda r: str(r[idx]).casefold(), reverse=desc)
    return nums + rest


# ── operations ────────────────────────────────────────────────────────────────

def summarize(table: Table) -> str:
    from server.services.files.extract import profile_table

    profile = profile_table(table.columns, table.rows)
    preview = _markdown(table.columns[:12], [r[:12] for r in table.rows[:5]])
    more = f"\n(first 12 of {len(table.columns)} columns shown)" if len(table.columns) > 12 else ""
    return f"{profile}\n\nFirst rows:\n{preview}{more}"


def query(table: Table, *, filters=None, group_by=None, aggregates=None, columns=None, sort_by="",
          descending=None, limit=DEFAULT_LIMIT) -> str:
    rows = apply_filters(table, filters)
    aggs = _parse_aggs(table, aggregates)
    group_by = [g for g in (group_by or []) if str(g).strip()]
    if group_by or aggs:
        if group_by:
            out_cols, out_rows = _grouped(table, rows, group_by, aggs)
        else:
            out_cols = [label for *_, label in aggs]
            out_rows = [[_aggregate(f, rows if i is None else [r[i] for r in rows]) for f, i, _ in aggs]]
        default_desc, total_label = True, "groups"
        if not sort_by and len(out_cols) > len(group_by):
            sort_by = out_cols[len(group_by)]
    else:
        idx = [_col(table, c) for c in columns] if columns else list(range(len(table.columns)))
        out_cols = [table.columns[i] for i in idx]
        out_rows = [[r[i] for i in idx] for r in rows]
        default_desc, total_label = False, "rows"
    if sort_by:
        out_rows = _sort(out_cols, out_rows, sort_by, descending, default_desc)
    shown = out_rows[:limit]
    head = f"{len(rows):,} of {len(table.rows):,} rows matched" if filters else f"{len(table.rows):,} rows"
    tail = f"\nShowing {len(shown)} of {len(out_rows):,} {total_label}." if len(out_rows) > len(shown) else ""
    return f"{head}.\n\n{_markdown(out_cols, shown)}{tail}"


def chart(table: Table, *, x: str, y: str = "", agg: str = "sum", filters=None, limit=15,
          sort_by_value: bool | None = None) -> str:
    rows = apply_filters(table, filters)
    xi = _col(table, x)
    func = _AGG_ALIASES.get((agg or "sum").lower(), (agg or "sum").lower())
    if not y:
        func = "count"
    if func not in AGG_FUNCS:
        raise AnalysisError(f"Unknown aggregate “{agg}”. Use one of: {', '.join(AGG_FUNCS)}.")
    yi = _col(table, y) if y else None
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(str(r[xi]).strip() or "(blank)", []).append(r if yi is None else r[yi])
    points = [(k, _aggregate(func, v)) for k, v in groups.items()]
    points = [(k, v) for k, v in points if isinstance(v, (int, float))]
    if not points:
        raise AnalysisError(f"Nothing to chart: “{y}” has no numbers." if y else "Nothing to chart.")
    ordered_x = all(_num(k) is not None for k, _ in points) or all(re.match(r"\d{4}-\d{2}", k) for k, _ in points)
    by_value = (not ordered_x) if sort_by_value is None else sort_by_value
    points.sort(key=(lambda p: -p[1]) if by_value else (lambda p: _sort_key(p[0])))
    shown = points[:limit] if by_value else points[-limit:]
    top = max(abs(v) for _, v in shown) or 1
    label_w = min(24, max(len(k) for k, _ in shown))
    lines = [f"{k[:label_w]:<{label_w}} {'█' * max(1 if v else 0, round(abs(v) / top * BAR_WIDTH)):<{BAR_WIDTH}} {_fmt(float(v))}"
             for k, v in shown]
    what = f"{func} of {table.columns[yi]}" if yi is not None else "count of rows"
    note = f"\nShowing {len(shown)} of {len(points)} values of {table.columns[xi]}." if len(points) > len(shown) else ""
    return f"{what} by {table.columns[xi]}:\n```\n" + "\n".join(lines) + f"\n```{note}"


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    try:
        return statistics.correlation(xs, ys)
    except statistics.StatisticsError:  # a constant column has no correlation
        return None


def correlate(table: Table, *, columns=None, filters=None) -> str:
    rows = apply_filters(table, filters)
    idx = ([_col(table, c) for c in columns] if columns
           else [i for i in range(len(table.columns)) if _is_numeric([r[i] for r in rows])])
    if len(idx) < 2:
        raise AnalysisError("Correlation needs at least two numeric columns.")
    pairs = []
    for a_pos, a in enumerate(idx):
        for b in idx[a_pos + 1:]:
            both = [(_num(r[a]), _num(r[b])) for r in rows]
            both = [(p, q) for p, q in both if p is not None and q is not None]
            r = _pearson([p for p, _ in both], [q for _, q in both])
            if r is not None:
                pairs.append((table.columns[a], table.columns[b], r, len(both)))
    if not pairs:
        return "No pair of columns had enough numbers in common to correlate."
    pairs.sort(key=lambda p: -abs(p[2]))

    def strength(r: float) -> str:
        a = abs(r)
        word = "very strong" if a >= .8 else "strong" if a >= .6 else "moderate" if a >= .4 else "weak" if a >= .2 else "none"
        return word if word == "none" else f"{word} {'positive' if r > 0 else 'negative'}"

    body = [[a, b, f"{r:+.2f}", strength(r), n] for a, b, r, n in pairs[:15]]
    return ("Pearson correlation (−1 to +1; correlation isn't causation):\n\n"
            + _markdown(["column A", "column B", "r", "strength", "rows"], body))


def run(table: Table, args: dict) -> str:
    op = str(args.get("operation") or "summary").strip().lower()
    if op not in OPERATIONS:
        raise AnalysisError(f"Unknown operation “{op}”. Use one of: {', '.join(OPERATIONS)}.")
    limit = max(1, min(MAX_LIMIT, int(args.get("limit") or DEFAULT_LIMIT)))
    filters = _as_list(args.get("filters"))
    if op == "summary":
        out = summarize(table)
    elif op == "query":
        out = query(table, filters=filters, group_by=_as_list(args.get("group_by")),
                    aggregates=_as_list(args.get("aggregates")), columns=_as_list(args.get("columns")),
                    sort_by=str(args.get("sort_by") or ""), descending=args.get("descending"), limit=limit)
    elif op == "chart":
        if not args.get("x"):
            raise AnalysisError("A chart needs x: the column to group by (e.g. region, month).")
        out = chart(table, x=str(args["x"]), y=str(args.get("y") or ""), agg=str(args.get("agg") or "sum"),
                    filters=filters, limit=min(limit, 30))
    else:
        out = correlate(table, columns=_as_list(args.get("columns")), filters=filters)
    header = f"**{table.name}** — {len(table.rows):,} rows × {len(table.columns)} columns"
    notes = "".join(f"\nNote: {n}" for n in table.notes)
    text = f"{header}{notes}\n\n{out}"
    return text if len(text) <= OUTPUT_CHARS else text[:OUTPUT_CHARS] + "\n… (cut short; use filters or a smaller limit)"


def _as_list(v) -> list:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        try:
            parsed = json.loads(v)
            return parsed if isinstance(parsed, list) else [parsed]
        except ValueError:
            return [p.strip() for p in v.split(",") if p.strip()]
    return v if isinstance(v, list) else [v]


async def analyze_data(db, conversation_id: int | None, args: dict) -> str:
    """Entry point for the analyze_data tool. Errors come back as 'error: …' text the model can act on."""
    import asyncio

    try:
        data, name = resolve_file(db, conversation_id, str(args.get("file") or ""))
        table = await asyncio.to_thread(load_table, data, name, str(args.get("sheet") or ""))
        return await asyncio.to_thread(run, table, args)
    except AnalysisError as exc:
        return f"error: {exc}"
