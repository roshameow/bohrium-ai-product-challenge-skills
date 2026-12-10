#!/usr/bin/env python3
"""Auditable scientific visualization pipeline.

The script intentionally avoids pandas/seaborn so it can run in constrained scientific
Python environments. It reads CSV/TSV/JSON/SQLite data, records a lossless data-quality
profile, renders a task-specific multi-panel figure, and writes evidence that links every
visual encoding back to source columns and rows.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import statistics
import sys
import traceback
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors as mpl_colors

try:
    from scipy import stats as scipy_stats
except Exception:  # optional; descriptive plots still work
    scipy_stats = None

VERSION = "1.1.0"
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "missing", "."}
SUPPORTED = {".csv", ".tsv", ".tab", ".json", ".jsonl", ".db", ".sqlite", ".sqlite3"}
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000", "#F0E442"]
MARKERS = ["o", "s", "^", "D", "P", "X", "v", "<"]
# Colors and shapes are combined, so redundancy survives both grayscale printing and
# color-vision deficiency. The combined index space stays unique up to 64 groups.
MAX_ENCODED_GROUPS = 64
CJK_RANGE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")
SQL_WRITE_WORDS = re.compile(r"\b(insert|update|delete|replace|create|drop|alter|truncate|attach|detach|pragma|vacuum|reindex|begin|commit|rollback|savepoint|release)\b", re.I)
CJK_FONT_CANDIDATES = ["Noto Sans CJK SC", "Noto Sans SC", "Noto Sans CJK JP", "Source Han Sans SC", "Source Han Sans CN", "PingFang SC", "Hiragino Sans GB", "Heiti SC", "Microsoft YaHei", "SimHei", "WenQuanYi Zen Hei", "Droid Sans Fallback", "Arial Unicode MS"]


def style_for(i: int) -> Tuple[str, str]:
    """Return a unique (color, marker) pair for group index i.

    The first eight indices keep the historical palette/marker pairing; indices beyond
    that combine color and marker so more than eight groups stay distinguishable.
    """
    index = max(0, int(i))
    marker_i = index % len(MARKERS)
    colour_i = (marker_i + index // len(MARKERS)) % len(PALETTE)
    return PALETTE[colour_i], MARKERS[marker_i]


def ci95_method() -> str:
    return "Student t with n-1 df" if scipy_stats is not None else "normal approximation 1.96*SE (SciPy unavailable)"


def plural(count: Any, singular: str, plural_form: Optional[str] = None) -> str:
    """Render '1 row' / '2 rows' so captions stay grammatical."""
    try:
        n = int(count)
    except Exception:
        return f"{count} {singular}"
    return f"{n} {singular if abs(n) == 1 else (plural_form or singular + 's')}"


def scale_ok(scale: Optional[str], v: Optional[float]) -> bool:
    if scale not in {"log", "logit"}:
        return True
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return False
    return float(v) > 0.0 if scale == "log" else 0.0 < float(v) < 1.0


def apply_scales(records: Sequence[Dict[str, Any]], pairs: Sequence[Tuple[str, Optional[str]]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Drop values that a requested log/logit axis cannot represent, and say so.

    Nothing is dropped silently: every reduction is returned as a note that is written to
    statistics.json and to the figure caption. If no value can be represented, the axis
    falls back to linear and that fallback is recorded instead of producing a blank axis.
    """
    kept = list(records)
    notes: List[Dict[str, Any]] = []
    for col, requested in pairs:
        if not col or requested not in {"log", "logit"}:
            continue
        values = [to_float(r.get(col)) for r in kept]
        valid = [v for v in values if scale_ok(requested, v)]
        excluded = len(values) - len(valid)
        if excluded == 0:
            continue
        if not valid:
            notes.append({"column": col, "scale": requested, "effective": "linear", "excluded": excluded, "rows_remaining": len(kept), "reason": "no value is representable on a %s axis, so a linear axis was used" % requested})
            continue
        kept = [r for r in kept if scale_ok(requested, to_float(r.get(col)))]
        notes.append({"column": col, "scale": requested, "effective": requested, "excluded": excluded, "rows_remaining": len(kept), "reason": "%d value(s) are outside the %s domain and were excluded from this panel" % (excluded, requested)})
    return kept, notes


def effective_scale(requested: Optional[str], notes: Sequence[Dict[str, Any]], col: str) -> Optional[str]:
    for note in notes:
        if note.get("column") == col:
            return str(note.get("effective"))
    return requested


def transform_text(notes: Sequence[Dict[str, Any]]) -> str:
    parts = []
    for note in notes:
        if note.get("effective") == note.get("scale"):
            parts.append(f"{note['column']} uses a {note['scale']} axis and {note['excluded']} value(s) outside that domain were excluded from this panel.")
        else:
            parts.append(f"{note['column']}: a {note['scale']} axis was requested but {note.get('reason')}.")
    return " ".join(parts)


def glyph_coverage(text: str) -> Dict[str, Any]:
    """Measure whether the configured font stack can actually draw the label characters."""
    chars = sorted({ch for ch in text if ord(ch) > 127})
    if not chars:
        return {"non_ascii_chars": 0, "missing_chars": 0, "covered": True, "missing": [], "fonts": []}
    try:
        from matplotlib import font_manager
        from matplotlib.ft2font import FT2Font
        coded = set()
        used: List[str] = []
        families = list(matplotlib.rcParams.get("font.family", []))
        for entry in font_manager.fontManager.ttflist:
            if entry.name not in families:
                continue
            try:
                coded |= set(FT2Font(entry.fname).get_charmap())
                used.append(entry.name)
            except Exception:
                continue
        missing = [ch for ch in chars if ord(ch) not in coded]
        return {"non_ascii_chars": len(chars), "missing_chars": len(missing), "covered": not missing, "missing": missing[:20], "fonts": sorted(set(used))}
    except Exception as exc:  # measurement failure must not break rendering
        return {"non_ascii_chars": len(chars), "missing_chars": None, "covered": False, "undetermined": str(exc), "fonts": []}


def configure_fonts(label_texts: Sequence[str]) -> Dict[str, Any]:
    """Add an installed CJK-capable family when Chinese/CJK label characters are used."""
    try:
        from matplotlib import font_manager
        installed = {f.name for f in font_manager.fontManager.ttflist}
        chosen = [name for name in CJK_FONT_CANDIDATES if name in installed]
        family = list(matplotlib.rcParams.get("font.family", ["DejaVu Sans"]))
        added = [name for name in chosen if name not in family]
        matplotlib.rcParams["font.family"] = family + added
        return {"cjk_fonts_available": chosen, "font_family": list(matplotlib.rcParams["font.family"])}
    except Exception as exc:
        return {"cjk_fonts_available": [], "font_family": [], "undetermined": str(exc)}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def json_dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_text(path: Optional[Path]) -> str:
    if not path or not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def norm(s: Any) -> str:
    # Keep Unicode letters/digits so Chinese and other non-Latin column names can be
    # resolved and matched against task text instead of collapsing to an empty key.
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def safe_name(s: str) -> str:
    x = re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("._")
    return x or "value"


def is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in MISSING_TOKENS)


def to_float(v: Any) -> Optional[float]:
    if is_missing(v):
        return None
    if isinstance(v, bool):
        return None
    try:
        x = float(str(v).strip().replace(",", ""))
        return x if math.isfinite(x) else None
    except Exception:
        return None


def parse_date(v: Any) -> Optional[dt.datetime]:
    if is_missing(v):
        return None
    s = str(v).strip()
    for fmt in (None, "%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if fmt is None else dt.datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


class Table:
    def __init__(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], source: str, table_name: Optional[str] = None, query: Optional[str] = None):
        self.headers = [str(h) for h in headers]
        self.rows = [list(r) for r in rows]
        self.source = source
        self.table_name = table_name
        self.query = query
        self.index = {h: i for i, h in enumerate(self.headers)}

    def col(self, name: str) -> List[Any]:
        i = self.index[name]
        return [r[i] if i < len(r) else None for r in self.rows]

    def records(self) -> Iterable[Dict[str, Any]]:
        for r in self.rows:
            yield {h: (r[i] if i < len(r) else None) for i, h in enumerate(self.headers)}


def sniff_delimiter(path: Path) -> str:
    sample = path.read_text(encoding="utf-8-sig", errors="replace")[:8192]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except Exception:
        return "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","


def read_delimited(path: Path) -> Table:
    delim = sniff_delimiter(path)
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
        rows = list(csv.reader(f, delimiter=delim))
    if not rows:
        raise ValueError(f"Empty data file: {path}")
    width = max(len(r) for r in rows)
    first = rows[0]
    # Header heuristic: the first row is a header when it is mostly nonnumeric and unique.
    nonnumeric = sum(to_float(v) is None for v in first)
    header_like = nonnumeric >= max(1, len(first) // 2) and len(set(first)) == len(first)
    if header_like:
        headers, data = first, rows[1:]
    else:
        headers, data = [f"column_{i+1}" for i in range(width)], rows
    headers = [(h.strip() or f"column_{i+1}") for i, h in enumerate(headers)]
    return Table(headers, data, str(path))


def read_json_table(path: Path) -> Table:
    if path.suffix.lower() == ".jsonl":
        values = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        values = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(values, dict):
        for key in ("data", "records", "rows", "items", "values"):
            if isinstance(values.get(key), list):
                values = values[key]
                break
    if not isinstance(values, list) or not values:
        raise ValueError(f"JSON is not a non-empty tabular array: {path}")
    if all(isinstance(v, dict) for v in values):
        headers: List[str] = []
        for r in values:
            for k in r:
                if k not in headers:
                    headers.append(str(k))
        return Table(headers, [[r.get(h) for h in headers] for r in values], str(path))
    if all(isinstance(v, list) for v in values):
        return Table([f"column_{i+1}" for i in range(max(map(len, values)))], values, str(path))
    raise ValueError(f"Unsupported JSON table shape: {path}")


def sqlite_connect_readonly(path: Path) -> sqlite3.Connection:
    """Open an existing SQLite file without any write capability.

    Read-only is enforced by SQLite itself (URI mode=ro plus PRAGMA query_only), not only
    by string matching, so a WITH statement cannot be used to mutate the source database.
    """
    if not path.exists():
        raise FileNotFoundError(f"SQLite database not found: {path}")
    con = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
    except Exception:
        pass
    return con


def check_read_only_sql(query: str) -> str:
    """Validate and return the single read-only statement that will be executed."""
    stripped = re.sub(r"--.*?$|/\*.*?\*/", "", query, flags=re.M | re.S).strip()
    candidate = stripped.rstrip(";").strip()
    if not re.match(r"^(select|with)\b", candidate, flags=re.I):
        raise ValueError("Only a single read-only SELECT/WITH query is permitted")
    if ";" in candidate:
        raise ValueError("Only a single statement is permitted; found an embedded ';'")
    match = SQL_WRITE_WORDS.search(candidate)
    if match:
        raise ValueError(f"Query contains a write/administrative keyword ({match.group(0)!r}); only SELECT/WITH reads are allowed")
    return candidate


def sqlite_tables(path: Path) -> List[Dict[str, Any]]:
    out = []
    con = sqlite_connect_readonly(path)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for name in names:
            qname = name.replace('"', '""')
            count = con.execute(f'SELECT COUNT(*) FROM "{qname}"').fetchone()[0]
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{qname}")')]
            out.append({"table": name, "rows": count, "columns": cols})
    finally:
        con.close()
    return out


def read_sqlite(path: Path, table_name: Optional[str] = None, query: Optional[str] = None) -> Table:
    con = sqlite_connect_readonly(path)
    try:
        if query:
            sql = check_read_only_sql(query)
        else:
            tables = sqlite_tables(path)
            if not tables:
                raise ValueError(f"No user tables in {path}")
            if table_name is None:
                table_name = max(tables, key=lambda x: x["rows"])["table"]
            qname = table_name.replace('"', '""')
            sql = f'SELECT * FROM "{qname}"'
        cur = con.execute(sql)
        headers = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return Table(headers, rows, str(path), table_name=table_name, query=sql)
    finally:
        con.close()


def discover(input_dir: Path) -> List[Dict[str, Any]]:
    candidates = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file() or path.name in {"case.json"} or path.suffix.lower() not in SUPPORTED:
            continue
        try:
            info: Dict[str, Any] = {"path": str(path), "relative_path": str(path.relative_to(input_dir)), "bytes": path.stat().st_size, "sha256": sha256_file(path)}
            if path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
                info["kind"] = "sqlite"
                info["tables"] = sqlite_tables(path)
                info["rows"] = max([t["rows"] for t in info["tables"]] or [0])
            else:
                t = read_json_table(path) if path.suffix.lower() in {".json", ".jsonl"} else read_delimited(path)
                info.update({"kind": "table", "rows": len(t.rows), "columns": t.headers})
            candidates.append(info)
        except Exception as e:
            candidates.append({"path": str(path), "relative_path": str(path.relative_to(input_dir)), "kind": "unreadable", "error": str(e)})
    return candidates


def choose_candidate(candidates: List[Dict[str, Any]], task: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    readable = [c for c in candidates if c.get("kind") in {"table", "sqlite"}]
    if not readable:
        raise FileNotFoundError("No readable CSV/TSV/JSON/SQLite scientific data found under input directory")
    requested = spec.get("source", {}).get("path")
    if requested:
        for c in readable:
            if requested in {c["path"], c.get("relative_path"), Path(c["path"]).name}:
                return c
        raise FileNotFoundError(f"Requested source not found: {requested}")
    task_low = task.lower()
    mentioned = [c for c in readable if Path(c["path"]).name.lower() in task_low or str(c.get("relative_path", "")).lower() in task_low]
    if mentioned:
        readable = mentioned
    wants_sql = bool(re.search(r"\bsql\b|sqlite|database|数据库|查询", task_low))
    return max(readable, key=lambda c: (1 if (wants_sql and c["kind"] == "sqlite") else 0, int(c.get("rows", 0)), int(c.get("bytes", 0))))


def load_selected(candidate: Dict[str, Any], spec: Dict[str, Any]) -> Table:
    path = Path(candidate["path"])
    if candidate["kind"] == "sqlite":
        src = spec.get("source", {})
        return read_sqlite(path, table_name=src.get("table"), query=src.get("query"))
    return read_json_table(path) if path.suffix.lower() in {".json", ".jsonl"} else read_delimited(path)


def infer_type(values: Sequence[Any]) -> Dict[str, Any]:
    present = [v for v in values if not is_missing(v)]
    numeric = [to_float(v) for v in present]
    numeric_ok = [v for v in numeric if v is not None]
    dates = [parse_date(v) for v in present]
    date_ok = [v for v in dates if v is not None]
    if present and len(numeric_ok) / len(present) >= 0.9:
        arr = np.array(numeric_ok, dtype=float)
        return {"type": "numeric", "non_missing": len(present), "min": float(arr.min()), "max": float(arr.max()), "mean": float(arr.mean()), "median": float(np.median(arr)), "unique": len(set(numeric_ok))}
    if present and len(date_ok) / len(present) >= 0.9:
        return {"type": "datetime", "non_missing": len(present), "min": min(date_ok).isoformat(), "max": max(date_ok).isoformat(), "unique": len(set(date_ok))}
    levels = list(dict.fromkeys(str(v) for v in present))
    return {"type": "categorical" if len(levels) <= max(20, int(math.sqrt(max(1, len(present))) * 2)) else "text", "non_missing": len(present), "unique": len(levels), "levels": levels[:30], "levels_truncated": len(levels) > 30}


def profile_table(table: Table) -> Dict[str, Any]:
    cols = {}
    for h in table.headers:
        values = table.col(h)
        info = infer_type(values)
        info["missing"] = sum(is_missing(v) for v in values)
        info["missing_fraction"] = info["missing"] / max(1, len(values))
        if info["type"] == "numeric":
            arr = np.array([to_float(v) for v in values if to_float(v) is not None], dtype=float)
            if len(arr) >= 4:
                q1, q3 = np.percentile(arr, [25, 75]); iqr = q3 - q1
                info["iqr_outlier_count"] = int(np.sum((arr < q1 - 1.5 * iqr) | (arr > q3 + 1.5 * iqr)))
        cols[h] = info
    fingerprints = [json.dumps([str(v) if v is not None else None for v in row], ensure_ascii=False) for row in table.rows]
    duplicate_count = len(fingerprints) - len(set(fingerprints))
    return {
        "source": table.source, "table": table.table_name, "query": table.query,
        "row_count": len(table.rows), "column_count": len(table.headers), "columns": cols,
        "exact_duplicate_rows": duplicate_count,
        "policies": {"missing": "recognized tokens are excluded panel-wise; never imputed", "duplicates": "kept unless plot_spec explicitly requests drop_exact", "outliers": "retained and reported unless plot_spec explicitly requests exclusion"}
    }


def resolve_column(requested: Optional[str], headers: Sequence[str]) -> Optional[str]:
    if requested is None:
        return None
    if requested in headers:
        return requested
    n = norm(requested)
    exact = [h for h in headers if norm(h) == n]
    if len(exact) == 1:
        return exact[0]
    partial = [h for h in headers if n and (n in norm(h) or norm(h) in n)]
    return partial[0] if len(partial) == 1 else None


def task_mentions(headers: Sequence[str], task: str) -> List[str]:
    t = norm(task)
    return [h for h in headers if len(norm(h)) >= 3 and norm(h) in t]


def numeric_columns(profile: Dict[str, Any]) -> List[str]:
    return [h for h, d in profile["columns"].items() if d["type"] == "numeric"]


def categorical_columns(profile: Dict[str, Any]) -> List[str]:
    return [h for h, d in profile["columns"].items() if d["type"] == "categorical"]


def numeric_pairs(table: Table, cols: Sequence[str]) -> Dict[Tuple[str, str], float]:
    out = {}
    for i, a in enumerate(cols):
        for b in cols[i+1:]:
            vals = [(to_float(x), to_float(y)) for x, y in zip(table.col(a), table.col(b))]
            vals = [(x, y) for x, y in vals if x is not None and y is not None]
            if len(vals) >= 3 and np.std([x for x, _ in vals]) > 0 and np.std([y for _, y in vals]) > 0:
                out[(a, b)] = float(np.corrcoef(np.array(vals).T)[0, 1])
    return out


def identifier_like(name: str, info: Dict[str, Any]) -> bool:
    """Detect record identifiers from shape and generic naming, not from dataset identity."""
    n = norm(name)
    non_missing = int(info.get("non_missing", 0) or 0)
    unique = int(info.get("unique", 0) or 0)
    if non_missing < 3 or unique != non_missing:
        return False
    return n.endswith("id") or n in {"id", "index", "idx", "row", "rowid", "rank", "no", "num"} or any(t in n for t in ("编号", "序号", "索引"))


def infer_spec(table: Table, profile: Dict[str, Any], task: str) -> Dict[str, Any]:
    """Build a conservative fallback specification from measured data shape only.

    No dataset name, column-name signature for a known benchmark, or expected answer is
    consulted. The rules are ordinal: a task-mentioned measure with a grouping variable
    gives a comparison figure, many measures give a multivariable overview, and so on.
    """
    nums = numeric_columns(profile)
    cats = categorical_columns(profile)
    dates = [h for h, d in profile["columns"].items() if d["type"] == "datetime"]
    cols = profile["columns"]
    mentions = task_mentions(table.headers, task)
    mentioned_nums = [h for h in mentions if h in nums]
    mentioned_cats = [h for h in mentions if h in cats]
    mentioned_dates = [h for h in mentions if h in dates]
    group_name_hints = ("class", "group", "species", "category", "label", "treatment", "type", "类别", "分组", "组别", "品种")
    numeric_groups = [h for h in nums if 1 < int(cols[h].get("unique", 0) or 0) <= 12 and any(k in norm(h) for k in group_name_hints)]
    mentioned_numeric_groups = [h for h in mentioned_nums if h in numeric_groups]
    group_candidates = [h for h in cats if 1 < int(cols[h].get("unique", 0) or 0) <= 12] + numeric_groups
    group = (mentioned_cats or mentioned_numeric_groups or group_candidates or [None])[0]
    measures = [h for h in nums if h != group and not identifier_like(h, cols[h])]
    target: Optional[str] = None
    target_hints = ("strength", "response", "outcome", "target", "score", "yield")
    explicit_measures = [h for h in mentioned_nums if h != group]
    if explicit_measures:
        target = explicit_measures[-1]
    else:
        for h in measures:
            if any(k in norm(h) for k in target_hints):
                target = h
                break
        # With many unlabeled measurements, inventing a single outcome is less honest
        # than a standardized multivariable overview. Small tables still receive a
        # useful relationship draft when no task-specific specification was supplied.
        if target is None and 0 < len(measures) < 5:
            target = measures[-1]
    others = [h for h in (explicit_measures + measures) if h != target]
    pairs = numeric_pairs(table, measures) if len(measures) >= 2 else {}
    strongest = None
    if target and pairs:
        ranked = sorted(((abs(r), a if b == target else b) for (a, b), r in pairs.items() if target in (a, b)), reverse=True)
        strongest = ranked[0][1] if ranked else (others[0] if others else None)
    if not measures:
        raise ValueError("No numeric measurement column found; a quantitative panel cannot be inferred from this table")
    panels: List[Dict[str, Any]] = []
    if dates and measures:
        x = (mentioned_dates or dates)[0]
        y = target or measures[-1]
        panels.append({"type": "line", "x": x, "y": y, "group": group, "label": "A"})
    elif target and strongest:
        panels.append({"type": "scatter", "x": strongest, "y": target, "group": group, "regression": bool(not group), "label": "A"})
        if group:
            panels.append({"type": "grouped_distribution", "y": target, "group": group, "label": "B"})
        else:
            panels.append({"type": "correlation", "columns": measures[:10], "label": "B"})
    elif len(measures) >= 5:
        panels.append({"type": "pca", "columns": measures[:30], "group": group, "label": "A"})
        panels.append({"type": "correlation", "columns": measures[:10], "label": "B"})
    elif len(measures) >= 2:
        panels.append({"type": "scatter", "x": measures[0], "y": measures[1], "group": group, "regression": bool(not group), "label": "A"})
        panels.append({"type": "correlation", "columns": measures[:10], "label": "B"})
    elif group:
        panels.append({"type": "grouped_distribution", "y": measures[0], "group": group, "label": "A"})
    else:
        panels.append({"type": "histogram", "x": measures[0], "label": "A"})
    return {
        # A generic suptitle adds no scientific information and can collide with panel
        # labels; the Agent should supply a task-specific title when the case needs one.
        "duplicate_policy": "keep", "outlier_policy": "keep", "missing_policy": "complete_cases_per_panel",
        "export": {"width_mm": 180 if len(panels) > 1 else 89, "dpi": 600, "formats": ["png", "pdf", "svg"]},
        "panels": panels,
        "auto_inferred": True,
        "inference_note": "Fallback only. The Agent should replace this with a task-specific plot_spec after reading task.md and the data dictionary."
    }


def clean_rows(table: Table, spec: Dict[str, Any]) -> Tuple[Table, Dict[str, Any]]:
    rows = list(table.rows)
    before = len(rows)
    dropped_duplicates = 0
    if spec.get("duplicate_policy", "keep") == "drop_exact":
        seen, kept = set(), []
        for r in rows:
            fp = json.dumps([str(v) if v is not None else None for v in r], ensure_ascii=False)
            if fp in seen:
                dropped_duplicates += 1
            else:
                seen.add(fp); kept.append(r)
        rows = kept
    elif spec.get("duplicate_policy", "keep") not in {"keep", "report_only"}:
        raise ValueError("duplicate_policy must be keep, report_only, or drop_exact")
    if spec.get("outlier_policy", "keep") not in {"keep", "report_only"}:
        raise ValueError("Outlier exclusion must be implemented explicitly in a panel filter and justified; global silent deletion is forbidden")
    return Table(table.headers, rows, table.source, table.table_name, table.query), {"rows_before": before, "rows_after": len(rows), "duplicates_dropped": dropped_duplicates, "outliers_dropped": 0}


def write_csv(path: Path, headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(headers); w.writerows(rows)


def panel_values(table: Table, cols: Sequence[str]) -> Tuple[List[Dict[str, Any]], int]:
    values, excluded = [], 0
    for idx, rec in enumerate(table.records(), start=1):
        if any(is_missing(rec.get(c)) for c in cols):
            excluded += 1; continue
        values.append({**rec, "_source_row": idx})
    return values, excluded


def as_num(records: Sequence[Dict[str, Any]], col: str) -> np.ndarray:
    vals = [to_float(r[col]) for r in records]
    if any(v is None for v in vals):
        raise ValueError(f"Column is not numeric after complete-case filtering: {col}")
    return np.array(vals, dtype=float)


def grouped(records: Sequence[Dict[str, Any]], col: Optional[str], requested_order: Optional[Sequence[str]] = None) -> List[Tuple[str, List[Dict[str, Any]]]]:
    if not col:
        return [("All observations", list(records))]
    observed_order: List[str] = []
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for r in records:
        key = str(r[col])
        if key not in buckets:
            observed_order.append(key); buckets[key] = []
        buckets[key].append(r)
    if requested_order:
        requested = [str(x) for x in requested_order]
        unknown = [x for x in requested if x not in buckets]
        if unknown:
            raise ValueError(f"group_order contains absent levels: {unknown}; observed={observed_order}")
        order = requested + [x for x in observed_order if x not in requested]
    else:
        order = observed_order
    return [(k, buckets[k]) for k in order]


def ci95_mean(arr: np.ndarray) -> Tuple[float, float, float]:
    mean = float(np.mean(arr))
    if len(arr) < 2:
        return mean, mean, mean
    sem = float(np.std(arr, ddof=1) / math.sqrt(len(arr)))
    crit = float(scipy_stats.t.ppf(0.975, len(arr) - 1)) if scipy_stats is not None else 1.96
    return mean, mean - crit * sem, mean + crit * sem


def pearson(x: np.ndarray, y: np.ndarray) -> Dict[str, Any]:
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        return {"n": len(x), "r": None, "p": None, "reason": "fewer than 3 values or zero variance"}
    if scipy_stats is not None:
        r, p = scipy_stats.pearsonr(x, y)
        return {"n": len(x), "r": float(r), "p": float(p)}
    return {"n": len(x), "r": float(np.corrcoef(x, y)[0, 1]), "p": None, "reason": "scipy unavailable"}


def linreg(x: np.ndarray, y: np.ndarray) -> Dict[str, Any]:
    if len(x) < 3 or np.std(x) == 0:
        return {"n": len(x), "slope": None, "intercept": None, "r2": None}
    coef = np.polyfit(x, y, 1); pred = coef[0] * x + coef[1]
    ss_res = float(np.sum((y - pred) ** 2)); ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    return {"n": len(x), "slope": float(coef[0]), "intercept": float(coef[1]), "r2": 1 - ss_res / ss_tot if ss_tot else None}


def add_panel_label(ax, label: Optional[str]) -> None:
    if label:
        # Keep the label inside the axes transform. Negative offsets can be misplaced by
        # constrained_layout when a colorbar is added after the text artist.
        ax.text(0.0, 1.02, str(label), transform=ax.transAxes, fontweight="bold", fontsize=10, va="bottom", ha="left")


def draw_scatter(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol, ycol = p["x"], p["y"]; group = p.get("group")
    x_disp, y_disp = p.get("x_label") or xcol, p.get("y_label") or ycol
    records, excluded = panel_values(table, [c for c in (xcol, ycol, group) if c])
    records, scale_notes = apply_scales(records, [(xcol, p.get("x_scale")), (ycol, p.get("y_scale"))])
    if not records:
        raise ValueError(f"Panel {p.get('label', '')}: no plottable rows remain for {xcol} versus {ycol} after missing-value and axis-scale filtering")
    groups = grouped(records, group, p.get("group_order"))
    encodings: List[Dict[str, Any]] = []
    for gi, (name, rs) in enumerate(groups):
        x, y = as_num(rs, xcol), as_num(rs, ycol)
        colour, marker = style_for(gi)
        ax.scatter(x, y, s=24, alpha=0.78, color=colour, marker=marker, edgecolor="white", linewidth=0.35, label=name if group else None)
        encodings.append({"group": name, "color": colour, "marker": marker, "n": len(rs)})
        for r, xv, yv in zip(rs, x, y): evidence.append([p.get("label", ""), "scatter", r["_source_row"], name, xcol, float(xv), ycol, float(yv)])
        if p.get("regression", False) and len(x) >= 3 and np.std(x) > 0:
            lr = linreg(x, y); grid = np.linspace(float(x.min()), float(x.max()), 100)
            pred = lr["slope"] * grid + lr["intercept"]
            ax.plot(grid, pred, color=colour, linewidth=1.2)
            lr["pearson"] = pearson(x, y); lr["note"] = "ordinary least squares fit drawn for description only; not a causal or predictive claim"
            stats_out[f"scatter_{name}"] = lr
    stats_out["group_encoding"] = encodings
    if scale_notes: stats_out["scale_handling"] = scale_notes
    ax.set_xlabel(x_disp); ax.set_ylabel(y_disp)
    x_eff, y_eff = effective_scale(p.get("x_scale"), scale_notes, xcol), effective_scale(p.get("y_scale"), scale_notes, ycol)
    if x_eff: ax.set_xscale(x_eff)
    if y_eff: ax.set_yscale(y_eff)
    if group:
        ax.legend(title=p.get("legend_title") or group, frameon=False, fontsize=7, title_fontsize=8, ncol=1 if len(groups) <= 8 else 2)
    ax.grid(True, color="#D9D9D9", linewidth=0.5, alpha=0.7); ax.set_axisbelow(True)
    add_panel_label(ax, p.get("label"))
    regression_note = " An ordinary least squares line is drawn for description only; no causal claim is made." if p.get("regression", False) else ""
    return f"{p.get('label','')}: scatter plot of {y_disp} against {x_disp}" + (f", with {group} encoded by both color and shape ({len(groups)} groups)" if group else "") + f"; n={len(records)}, {plural(excluded, 'incomplete row')} excluded.{(' ' + transform_text(scale_notes)) if scale_notes else ''}{regression_note}"


def draw_grouped_distribution(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    ycol, group = p["y"], p["group"]
    y_disp = p.get("y_label") or ycol
    records, excluded = panel_values(table, [ycol, group])
    records, scale_notes = apply_scales(records, [(ycol, p.get("y_scale"))])
    if not records:
        raise ValueError(f"Panel {p.get('label', '')}: no plottable rows remain for {ycol} by {group} after missing-value and axis-scale filtering")
    all_groups = grouped(records, group, p.get("group_order"))
    dropped = [name for name, rs in all_groups if not rs]
    groups = [(name, rs) for name, rs in all_groups if rs]
    if not groups:
        raise ValueError(f"Panel {p.get('label', '')}: every group is empty after filtering")
    arrays = [as_num(rs, ycol) for _, rs in groups]
    bp = ax.boxplot(arrays, positions=np.arange(1, len(groups)+1), widths=0.52, patch_artist=True, showfliers=False, medianprops={"color": "black", "linewidth": 1.1}, whiskerprops={"linewidth": 0.8}, capprops={"linewidth": 0.8})
    encodings: List[Dict[str, Any]] = []
    for gi, patch in enumerate(bp["boxes"]):
        colour, _ = style_for(gi); patch.set_facecolor(colour); patch.set_alpha(0.32); patch.set_edgecolor(colour)
    rng = np.random.default_rng(20261204)
    summaries = {}; error_kind = p.get("error_bar", "mean_ci95")
    if error_kind not in {"mean_ci95", "mean_sd", "mean_se"}:
        raise ValueError("error_bar must be mean_ci95, mean_sd, or mean_se")
    for gi, ((name, rs), arr) in enumerate(zip(groups, arrays), start=1):
        jitter = rng.uniform(-0.12, 0.12, len(arr))
        colour, marker = style_for(gi-1)
        ax.scatter(np.full(len(arr), gi) + jitter, arr, s=18, alpha=0.68, color=colour, marker=marker, edgecolor="white", linewidth=0.3)
        encodings.append({"group": name, "color": colour, "marker": marker, "n": len(arr)})
        mean, ci_lo, ci_hi = ci95_mean(arr)
        sd = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0; sem = sd / math.sqrt(len(arr)) if len(arr) else 0.0
        if error_kind == "mean_sd": lo, hi = mean - sd, mean + sd
        elif error_kind == "mean_se": lo, hi = mean - sem, mean + sem
        else: lo, hi = ci_lo, ci_hi
        ax.errorbar([gi], [mean], yerr=[[mean-lo], [hi-mean]], fmt="D", color="black", markersize=3.5, capsize=2, linewidth=0.8, zorder=5)
        summaries[name] = {"n": len(arr), "mean": mean, "sd": sd if len(arr) > 1 else None, "se": sem if len(arr) > 1 else None, "median": float(np.median(arr)), "mean_ci95": [ci_lo, ci_hi] if len(arr) > 1 else None, "ci_method": ci95_method() if len(arr) > 1 else "not defined for a single observation", "displayed_error_bar": {"type": error_kind, "interval": [lo, hi]}, "n_missing_or_excluded": excluded}
        for r, yv in zip(rs, arr): evidence.append([p.get("label", ""), "grouped_distribution", r["_source_row"], name, "position", gi, ycol, float(yv)])
    stats_out["group_summaries"] = summaries
    stats_out["group_encoding"] = encodings
    stats_out["groups_without_observations"] = dropped
    stats_out["error_bar_definition"] = {"type": error_kind, "confidence_level": 0.95 if error_kind == "mean_ci95" else None, "ci_method": ci95_method(), "spread_definition": "sample standard deviation (n-1)" if error_kind in {"mean_sd", "mean_se", "mean_ci95"} else None}
    if scale_notes: stats_out["scale_handling"] = scale_notes
    significance = p.get("significance", False)
    if significance:
        cfg = significance if isinstance(significance, dict) else {}
        if scipy_stats is None:
            stats_out["pairwise_significance"] = {"status": "not_computed", "reason": "scipy unavailable"}
        else:
            names = [g[0] for g in groups]; by_name = {name: arr for name, arr in zip(names, arrays)}
            pairs = cfg.get("pairs") or [[names[i], names[j]] for i in range(len(names)) for j in range(i+1, len(names))]
            comparisons = []
            for a, b in pairs:
                if a not in by_name or b not in by_name: raise ValueError(f"Unknown significance pair {[a,b]}; groups={names}")
                if len(by_name[a]) < 2 or len(by_name[b]) < 2:
                    raise ValueError(f"Welch t-test requires at least two observations per group; got {a} n={len(by_name[a])}, {b} n={len(by_name[b])}")
                test = scipy_stats.ttest_ind(by_name[a], by_name[b], equal_var=False, nan_policy="omit")
                comparisons.append({"a": a, "b": b, "n_a": len(by_name[a]), "n_b": len(by_name[b]), "p_raw": float(test.pvalue), "statistic": float(test.statistic), "method": "two-sided Welch t-test"})
            ranked = sorted(range(len(comparisons)), key=lambda i: comparisons[i]["p_raw"]); running = 0.0; m = len(comparisons)
            for rank, idx in enumerate(ranked):
                adjusted = min(1.0, (m-rank) * comparisons[idx]["p_raw"]); running = max(running, adjusted); comparisons[idx]["p_holm"] = running
            span = max(float(np.max(a)) for a in arrays) - min(float(np.min(a)) for a in arrays); step = span * 0.08 if span > 0 else 1.0; base = max(float(np.max(a)) for a in arrays) + step
            for level, item in enumerate(comparisons):
                p_adj=item["p_holm"]; symbol="****" if p_adj<1e-4 else "***" if p_adj<1e-3 else "**" if p_adj<1e-2 else "*" if p_adj<.05 else "ns"
                if symbol == "ns" and not cfg.get("show_ns", False): continue
                x1, x2 = names.index(item["a"])+1, names.index(item["b"])+1; y=base+level*step
                ax.plot([x1,x1,x2,x2],[y,y+step*.2,y+step*.2,y],color="black",lw=.7); ax.text((x1+x2)/2,y+step*.25,symbol,ha="center",va="bottom",fontsize=7)
            stats_out["pairwise_significance"] = {"comparisons": comparisons, "correction": "Holm family-wise adjustment", "display": "adjusted p-value stars"}
    ax.set_xticks(range(1, len(groups)+1), [f"{name}\n(n={len(arr)})" for (name, _), arr in zip(groups, arrays)])
    ax.set_xlabel(p.get("x_label") or group); ax.set_ylabel(y_disp); ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.5); ax.set_axisbelow(True)
    y_eff = effective_scale(p.get("y_scale"), scale_notes, ycol)
    if y_eff: ax.set_yscale(y_eff)
    add_panel_label(ax, p.get("label"))
    error_text = {"mean_ci95": f"mean with a 95% confidence interval ({ci95_method()})", "mean_sd": "mean ± 1 sample SD (n−1 denominator)", "mean_se": "mean ± 1 standard error (SD/√n)"}[error_kind]
    sig_text = " Stars, where shown, are two-sided Welch t-tests with Holm family-wise adjustment across the full requested comparison family; group sample sizes are reported in statistics.json." if significance else ""
    single_note = " Groups with a single observation have no interval." if any(len(a) < 2 for a in arrays) else ""
    empty_note = f" Groups without observations after filtering: {', '.join(dropped)}." if dropped else ""
    many_note = f" {len(groups)} categories are separated by combined color and marker codes." if len(groups) > 8 else ""
    return f"{p.get('label','')}: distribution of {y_disp} by {p.get('x_label') or group}; boxes show median and interquartile range, points show every observation, diamonds and bars show {error_text}; n={len(records)} across {len(groups)} groups, {plural(excluded, 'incomplete row')} excluded.{single_note}{empty_note}{many_note}{sig_text}{(' ' + transform_text(scale_notes)) if scale_notes else ''}"


def draw_histogram(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol = p["x"]; x_disp = p.get("x_label") or xcol
    records, excluded = panel_values(table, [xcol])
    records, scale_notes = apply_scales(records, [(xcol, p.get("x_scale"))])
    if not records:
        raise ValueError(f"Panel {p.get('label', '')}: no plottable rows remain for {xcol} after missing-value and axis-scale filtering")
    x = as_num(records, xcol)
    if len(x) < 2: bins = 1
    else:
        q1, q3 = np.percentile(x, [25, 75]); width = 2 * (q3 - q1) / (len(x) ** (1/3))
        bins = max(5, min(60, int(math.ceil((x.max() - x.min()) / width)))) if width > 0 else max(5, int(math.sqrt(len(x))))
    if len(np.unique(x)) == 1:
        # A constant column would otherwise collapse to a single degenerate bar.
        bins = 1
    counts, edges, _ = ax.hist(x, bins=bins, color=PALETTE[0], alpha=0.75, edgecolor="white", linewidth=0.5)
    for i, c in enumerate(counts): evidence.append([p.get("label", ""), "histogram_bin", "", f"bin_{i+1}", xcol, f"[{float(edges[i])}, {float(edges[i+1])})", "count", int(c)])
    stats_out["distribution"] = {"n": len(x), "mean": float(np.mean(x)), "sd": float(np.std(x, ddof=1)) if len(x)>1 else None, "median": float(np.median(x)), "bins": int(bins), "bin_rule": "Freedman-Diaconis, bounded to 5-60 bins (1 bin when constant)", "bin_edges": [float(e) for e in edges], "bin_counts": [int(c) for c in counts], "bin_counts_sum": int(np.sum(counts))}
    y_requested = p.get("y_scale")
    y_eff = y_requested
    if y_requested in {"log", "logit"} and int(np.min(counts)) <= 0:
        y_eff = "linear"
        empty_bins = int(np.sum(np.asarray(counts) <= 0))
        scale_notes = list(scale_notes) + [{"column": "(bin counts)", "scale": y_requested, "effective": "linear", "excluded": empty_bins, "reason": "%d empty bin(s) cannot be shown on a %s count axis, so the count axis stayed linear" % (empty_bins, y_requested)}]
    if scale_notes: stats_out["scale_handling"] = scale_notes
    ax.set_xlabel(x_disp); ax.set_ylabel(p.get("y_label") or "Count (observations)"); ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.5); ax.set_axisbelow(True); add_panel_label(ax, p.get("label"))
    x_eff = effective_scale(p.get("x_scale"), scale_notes, xcol)
    if x_eff: ax.set_xscale(x_eff)
    if y_eff: ax.set_yscale(y_eff)
    rule = "a single bin because every value is identical" if bins == 1 else f"{bins} bins using the Freedman–Diaconis rule bounded to 5–60"
    return f"{p.get('label','')}: histogram of {x_disp} with {rule}; bars count individual rows, not a density; n={len(x)}, {plural(excluded, 'incomplete row')} excluded.{(' ' + transform_text(scale_notes)) if scale_notes else ''}"


def corr_matrix(table: Table, cols: Sequence[str]) -> Tuple[np.ndarray, np.ndarray]:
    n = len(cols); mat = np.full((n, n), np.nan); ns = np.zeros((n, n), dtype=int)
    for i, a in enumerate(cols):
        for j, b in enumerate(cols):
            vals = [(to_float(x), to_float(y)) for x, y in zip(table.col(a), table.col(b))]
            vals = [(x, y) for x, y in vals if x is not None and y is not None]
            ns[i, j] = len(vals)
            if len(vals) >= 2:
                x, y = np.array(vals).T
                mat[i, j] = 1.0 if i == j else (np.corrcoef(x, y)[0,1] if np.std(x)>0 and np.std(y)>0 else np.nan)
    return mat, ns


def draw_correlation(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    cols = p.get("columns", [])[:12]
    if len(cols) < 2: raise ValueError("correlation panel needs at least two numeric columns")
    labels = [p.get("column_labels", {}).get(c, c) for c in cols]
    mat, ns = corr_matrix(table, cols)
    im = ax.imshow(mat, vmin=-1, vmax=1, cmap="coolwarm", aspect="auto")
    cells = 0
    for i in range(len(cols)):
        for j in range(len(cols)):
            if math.isfinite(float(mat[i,j])):
                ax.text(j, i, f"{mat[i,j]:.2f}", ha="center", va="center", fontsize=max(5, 8-len(cols)*0.2), color="white" if abs(mat[i,j]) > .55 else "black")
                evidence.append([p.get("label", ""), "correlation_cell", "", "", f"{cols[i]}|{cols[j]}", float(mat[i,j]), "pairwise_n", int(ns[i,j])])
                cells += 1
    ax.set_xticks(range(len(cols)), labels, rotation=45, ha="right"); ax.set_yticks(range(len(cols)), labels)
    cb = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04); cb.set_label("Pearson r")
    off = ns[~np.eye(len(cols), dtype=bool)]
    n_range = [int(off.min()), int(off.max())] if off.size else [0, 0]
    stats_out["correlation"] = {"columns": cols, "labels": labels, "matrix": mat.tolist(), "pairwise_n": ns.tolist(), "pairwise_n_range": n_range, "cells_with_values": cells, "method": "Pearson product-moment r on pairwise complete observations; no p-values computed or displayed"}
    add_panel_label(ax, p.get("label"))
    undefined = len(cols) ** 2 - cells
    blank_note = f" {undefined} cell(s) involving zero-variance or otherwise undefined pairs are left blank." if undefined else ""
    return f"{p.get('label','')}: Pearson correlation matrix for {len(cols)} variables ({'; '.join(labels)}) computed on pairwise complete observations, so each cell can use a different n = {n_range[0]}–{n_range[1]}; the color scale is fixed at −1 to 1 and every defined cell is numerically labelled; no p-values are implied.{blank_note}"


def draw_pca(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    cols = p.get("columns", [])[:30]; group = p.get("group")
    required = cols + ([group] if group else [])
    records, excluded = panel_values(table, required)
    if not records:
        raise ValueError(f"Panel {p.get('label', '')}: no complete rows remain for the requested PCA features")
    X = np.column_stack([as_num(records, c) for c in cols])
    sd = X.std(axis=0, ddof=1); usable = sd > 0
    dropped_constant = [c for c, ok in zip(cols, usable) if not ok]
    used_cols = [c for c, ok in zip(cols, usable) if ok]
    X = X[:, usable]; sd = sd[usable]
    if X.shape[0] < 3 or X.shape[1] < 2: raise ValueError(f"PCA requires at least 3 complete rows and 2 nonconstant numeric columns; got {X.shape[0]} rows and {X.shape[1]} usable columns (constant columns dropped: {dropped_constant})")
    means = X.mean(axis=0)
    Z = (X - means) / sd
    U, S, Vt = np.linalg.svd(Z, full_matrices=False); score = U[:, :2] * S[:2]
    ev = S**2 / max(1, len(Z)-1); ratio = ev / ev.sum()
    groups = grouped(records, group, p.get("group_order"))
    # grouped() loses row position; map by source row.
    row_to_i = {r["_source_row"]: i for i, r in enumerate(records)}
    encodings: List[Dict[str, Any]] = []
    for gi, (name, rs) in enumerate(groups):
        inds = [row_to_i[r["_source_row"]] for r in rs]
        colour, marker = style_for(gi)
        ax.scatter(score[inds,0], score[inds,1], s=25, alpha=.78, color=colour, marker=marker, edgecolor="white", linewidth=.35, label=name if group else None)
        encodings.append({"group": name, "color": colour, "marker": marker, "n": len(rs)})
        for r, i in zip(rs, inds): evidence.append([p.get("label", ""), "pca_score", r["_source_row"], name, "PC1", float(score[i,0]), "PC2", float(score[i,1])])
    stats_out["group_encoding"] = encodings
    ax.axhline(0, color="#BBBBBB", lw=.5); ax.axvline(0, color="#BBBBBB", lw=.5)
    ax.set_xlabel(f"PC1 ({ratio[0]*100:.1f}% variance)"); ax.set_ylabel(f"PC2 ({ratio[1]*100:.1f}% variance)")
    if group: ax.legend(title=p.get("legend_title") or group, frameon=False, fontsize=7, title_fontsize=8, ncol=1 if len(groups) <= 8 else 2)
    ax.grid(True, color="#E0E0E0", linewidth=.5); ax.set_axisbelow(True); add_panel_label(ax, p.get("label"))
    loadings = Vt[:2,:].T
    stats_out["pca"] = {"n": len(records), "features": used_cols, "features_dropped_constant": dropped_constant, "standardization": "z-score using sample SD (n-1); feature means subtracted", "feature_means": means.tolist(), "feature_sds": sd.tolist(), "explained_variance_ratio": ratio[:2].tolist(), "loadings": loadings.tolist(), "scores": score[:, :2].tolist(), "recompute": "z = (x - feature_means) / feature_sds; [PC1, PC2] = z @ loadings", "interpretation": "Descriptive ordination only; axes are linear combinations, not measured variables."}
    label_list = ', '.join(p.get("column_labels", {}).get(c, c) for c in used_cols)
    constant_note = f" Constant column(s) {', '.join(dropped_constant)} were dropped from the ordination." if dropped_constant else ""
    return f"{p.get('label','')}: PCA score plot of {len(used_cols)} z-standardized variables ({label_list}); axes report the explained variance percentage of each component; PCs are linear combinations, so they have no physical unit and the plot is descriptive only; group encoded by color and shape; n={len(records)}, {plural(excluded, 'incomplete row')} excluded.{constant_note}"


def draw_line(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol, ycol, group = p["x"], p["y"], p.get("group")
    x_disp, y_disp = p.get("x_label") or xcol, p.get("y_label") or ycol
    records, excluded = panel_values(table, [c for c in (xcol,ycol,group) if c])
    records, scale_notes = apply_scales(records, [(xcol, p.get("x_scale")), (ycol, p.get("y_scale"))])
    if not records:
        raise ValueError(f"Panel {p.get('label', '')}: no plottable rows remain for {ycol} over {xcol} after missing-value and axis-scale filtering")
    groups = grouped(records, group, p.get("group_order"))
    encodings: List[Dict[str, Any]] = []
    for gi, (name, rs) in enumerate(groups):
        def xval(r):
            d = parse_date(r[xcol]); return d if d is not None else to_float(r[xcol])
        rs = [r for r in rs if xval(r) is not None and to_float(r[ycol]) is not None]
        if not rs: continue
        rs.sort(key=xval); x = [xval(r) for r in rs]; y = [to_float(r[ycol]) for r in rs]
        colour, marker = style_for(gi)
        ax.plot(x, y, color=colour, marker=marker, markersize=3.5, linewidth=1.1, label=name if group else None)
        encodings.append({"group": name, "color": colour, "marker": marker, "n": len(rs)})
        for r, xv, yv in zip(rs,x,y): evidence.append([p.get("label", ""), "line", r["_source_row"], name, xcol, xv.isoformat() if hasattr(xv,"isoformat") else xv, ycol, yv])
    if not encodings:
        raise ValueError(f"Panel {p.get('label', '')}: no row has both a parseable {xcol} coordinate and a numeric {ycol}")
    stats_out["line"]={"n":len(records),"smoothing":"none","ordering":f"sorted within {group or 'all data'} by {xcol}","group_encoding":encodings}
    if scale_notes: stats_out["scale_handling"] = scale_notes
    ax.set_xlabel(x_disp); ax.set_ylabel(y_disp); ax.grid(True,color="#D9D9D9",linewidth=.5); ax.set_axisbelow(True)
    x_eff = effective_scale(p.get("x_scale"), scale_notes, xcol)
    y_eff = effective_scale(p.get("y_scale"), scale_notes, ycol)
    if x_eff: ax.set_xscale(x_eff)
    if y_eff: ax.set_yscale(y_eff)
    if group: ax.legend(title=p.get("legend_title") or group,frameon=False,fontsize=7,title_fontsize=8, ncol=1 if len(encodings) <= 8 else 2)
    add_panel_label(ax,p.get("label"))
    return f"{p.get('label','')}: {y_disp} over {x_disp} as raw connected observations without smoothing" + (f", with {group} encoded by color and shape" if group else "") + f"; points are single rows; n={len(records)}, {plural(excluded, 'incomplete row')} excluded.{(' ' + transform_text(scale_notes)) if scale_notes else ''}"


DRAWERS = {"scatter": draw_scatter, "grouped_distribution": draw_grouped_distribution, "histogram": draw_histogram, "correlation": draw_correlation, "pca": draw_pca, "line": draw_line}


def resolve_spec_columns(spec: Dict[str, Any], headers: Sequence[str]) -> Dict[str, Any]:
    result = json.loads(json.dumps(spec))
    for p in result.get("panels", []):
        for key in ("x", "y", "group"):
            if p.get(key):
                resolved = resolve_column(p[key], headers)
                if not resolved: raise KeyError(f"Cannot uniquely resolve column {p[key]!r}; available: {list(headers)}")
                p[key] = resolved
        if p.get("columns"):
            resolved_cols = []
            for c in p["columns"]:
                resolved = resolve_column(c, headers)
                if not resolved: raise KeyError(f"Cannot uniquely resolve column {c!r}")
                resolved_cols.append(resolved)
            p["columns"] = resolved_cols
    return result


def figure_layout(n: int) -> Tuple[int,int]:
    if n <= 1: return 1,1
    if n == 2: return 1,2
    return 2, int(math.ceil(n/2))


def panel_label_pool(panels: Sequence[Dict[str, Any]], table: Table) -> List[str]:
    pool: List[str] = []
    for p in panels:
        for key in ("label", "title", "x_label", "y_label", "legend_title"):
            if p.get(key):
                pool.append(str(p[key]))
        for value in (p.get("column_labels") or {}).values():
            pool.append(str(value))
    pool.extend(str(h) for h in table.headers)
    for p in panels:
        group = p.get("group")
        if group and group in table.index:
            seen = []
            for value in table.col(group):
                text_value = "" if value is None else str(value)
                if text_value and text_value not in seen:
                    seen.append(text_value)
                if len(seen) >= 50:
                    break
            pool.extend(seen)
    return pool


def compose_caption(panel_captions: Sequence[str], spec: Dict[str, Any], context: Dict[str, Any], font_metrics: Dict[str, Any]) -> str:
    """Build a standalone caption: provenance, definitions, cleaning and export facts."""
    ctx = context or {}
    sentences: List[str] = []
    heading = "Figure."
    if spec.get("title"):
        heading += f" {spec['title']}."
    panels = spec.get("panels") or []
    letters = [str(p.get("label")) for p in panels if p.get("label")]
    if letters and len(letters) == len(panels):
        heading += f" Panels are labelled {' and '.join(letters)} in reading order."
    sentences.append(heading.strip())
    sentences.extend(panel_captions)
    source = ctx.get("source_name")
    if source:
        provenance = f"Source: {source}"
        if ctx.get("source_sha256"):
            provenance += f" (SHA-256 {str(ctx['source_sha256'])[:16]}…)"
        if ctx.get("table_name"):
            provenance += f", table {ctx['table_name']}"
        if ctx.get("query"):
            provenance += f", read with one read-only statement: {ctx['query']}"
        else:
            provenance += ", opened as a flat file without modifying it"
        provenance += f"; source shape {ctx.get('rows', '?')} rows × {ctx.get('columns', '?')} columns"
        if ctx.get("rows_after") is not None:
            provenance += f"; rows in the cleaned table {ctx.get('rows_after')}"
        sentences.append(provenance + ".")
    missing = ctx.get("missing_cells")
    duplicates = ctx.get("exact_duplicates")
    dropped = ctx.get("duplicates_dropped", 0)
    iqr = ctx.get("iqr_flags")
    cleaning = "Cleaning policy: "
    if missing is not None:
        if int(missing):
            verb = "was" if int(missing) == 1 else "were"
            cleaning += f"{plural(missing, 'missing cell')} {verb} treated as missing and never imputed (complete-case per panel, so each panel states its own n); "
        else:
            cleaning += "no missing cells were found and no value was imputed; "
    if duplicates is not None:
        if int(duplicates):
            verb = "was" if int(duplicates) == 1 else "were"
            action = "dropped by explicit policy" if dropped else "retained"
            cleaning += f"{plural(duplicates, 'exact duplicate row')} {verb} detected and {action} ({dropped} dropped); "
        else:
            cleaning += "no exact duplicate rows were detected; "
    if iqr is not None:
        if int(iqr):
            verb = "was" if int(iqr) == 1 else "were"
            cleaning += f"{plural(iqr, 'value lies', 'values lie')} outside 1.5xIQR but {verb} retained, because an extreme value is not by itself an error; "
        else:
            cleaning += "no value lies outside 1.5xIQR; "
    cleaning += "the source file was not modified and no row was filtered by an outcome-based rule."
    sentences.append(cleaning)
    haystack = " ".join(panel_captions).lower()
    if any(term in haystack for term in ("correlation", "pca")):
        sentences.append("Associations are descriptive: correlation cells are Pearson r on pairwise complete observations and PCA axes are linear combinations of standardized variables; neither implies causation and no p-value is displayed unless explicitly stated above.")
    sentences.append("All counts and intervals refer to the rows actually drawn, not to the original table size; error bars and tests are defined in the panel that uses them.")
    scale_bits = [f"panel {p.get('label') or '?'} {axis}-axis {p.get(axis + '_scale')}" for p in panels for axis in ("x", "y") if p.get(axis + "_scale") in ("log", "symlog", "logit")]
    if scale_bits:
        sentences.append("Axis transformations: " + "; ".join(scale_bits) + "; a log axis cannot show zero or negative values and a logit axis requires values strictly between 0 and 1, so any such value is excluded from that panel and the exclusion is recorded in statistics.json.")
    fmt = spec.get("export", {})
    export_bits = []
    if "png" in (fmt.get("formats") or []):
        export_bits.append(f"PNG at {ctx.get('dpi', fmt.get('dpi', 600))} dpi")
    if "pdf" in (fmt.get("formats") or []):
        export_bits.append("vector PDF")
    if "svg" in (fmt.get("formats") or []):
        export_bits.append("vector SVG")
    size = f"{ctx.get('width_mm', fmt.get('width_mm')):.0f} × {ctx.get('height_mm', fmt.get('height_mm')):.0f} mm" if ctx.get("width_mm") or fmt.get("width_mm") else "declared physical size"
    export_text = f"Export: {', '.join(export_bits) or 'declared formats'} at {size}, white background, no post-render editing."
    if font_metrics.get("non_ascii_chars"):
        export_text += " Font coverage: all non-ASCII label characters are present in the configured font stack." if font_metrics.get("covered") else f" Font coverage: {font_metrics.get('missing_chars')} non-ASCII character(s) are missing from the installed fonts, so those labels may render as empty boxes."
    export_text += f" Categories use the Okabe–Ito color palette together with distinct marker shapes, so color is never the only encoding. Rendering and validation used auditable-scientific-visualization {VERSION}."
    sentences.append(export_text)
    return " ".join(sentences)


def render(table: Table, spec: Dict[str, Any], output: Path, context: Optional[Dict[str, Any]] = None) -> Tuple[List[str], Dict[str, Any]]:
    panels = spec.get("panels") or []
    if not panels: raise ValueError("plot_spec.panels must contain at least one panel")
    rows, cols = figure_layout(len(panels)); export = spec.get("export", {})
    width_mm = float(export.get("width_mm", 180 if cols > 1 else 89)); width_in = width_mm / 25.4
    height_in = float(export.get("height_mm", width_mm * (0.58 if rows == 1 else 0.9))) / 25.4
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":8,"axes.labelsize":8,"axes.titlesize":9,"xtick.labelsize":7,"ytick.labelsize":7,"legend.fontsize":7,"pdf.fonttype":42,"ps.fonttype":42,"axes.linewidth":0.7,"lines.linewidth":1.0})
    font_info = configure_fonts(panel_label_pool(panels, table))
    font_metrics = glyph_coverage(" ".join(panel_label_pool(panels, table)))
    font_metrics.update({k: v for k, v in font_info.items() if k != "font_family"})
    font_metrics["font_family"] = list(matplotlib.rcParams.get("font.family", []))
    fig, axes = plt.subplots(rows, cols, figsize=(width_in,height_in), squeeze=False, constrained_layout=True)
    axes_flat = list(axes.flat); evidence: List[List[Any]]=[]; stats_out: Dict[str,Any]={}; captions=[]
    for ax,p in zip(axes_flat,panels):
        typ=p.get("type")
        if typ not in DRAWERS: raise ValueError(f"Unsupported panel type {typ!r}; choose {sorted(DRAWERS)}")
        needed = [c for c in (p.get("x"), p.get("y"), p.get("group")) if c] + list(p.get("columns") or [])
        if needed:
            available, _ = panel_values(table, needed)
            if not available:
                raise ValueError(f"Panel {p.get('label', '')}: no row has values for every required column {needed}")
        panel_stats: Dict[str,Any]={}; captions.append(DRAWERS[typ](ax,table,p,evidence,panel_stats)); stats_out[p.get("label") or f"panel_{len(stats_out)+1}"]=panel_stats
        if p.get("title"): ax.set_title(p["title"])
    for ax in axes_flat[len(panels):]: ax.set_visible(False)
    if spec.get("title"): fig.suptitle(spec["title"], fontsize=10, fontweight="bold", y=0.995)
    formats=export.get("formats",["png","pdf","svg"]); dpi=int(export.get("dpi",600)); artifacts=[]
    for fmt in formats:
        fmt=fmt.lower(); path=output/f"figure.{fmt}"
        fig.savefig(path,dpi=dpi if fmt=="png" else None,bbox_inches=None,facecolor="white",transparent=False)
        artifacts.append(path.name)
    plt.close(fig)
    write_csv(output/"figure_data.csv",["panel","mark","source_row","group","x_field","x_value","y_field","y_value"],evidence)
    ctx = dict(context or {})
    ctx.setdefault("width_mm", width_mm); ctx.setdefault("height_mm", height_in*25.4); ctx.setdefault("dpi", dpi)
    caption = compose_caption(captions, spec, ctx, font_metrics)
    (output/"figure_caption.txt").write_text(caption+"\n",encoding="utf-8")
    group_encoding: Dict[str, Any] = {}
    for key, value in stats_out.items():
        if not isinstance(value, dict):
            continue
        if value.get("group_encoding"):
            group_encoding[key] = value["group_encoding"]
            continue
        # Some panel statistics are namespaced by mark type (for example line), but
        # visual_mapping.json should still expose the exact categorical encoding.
        nested = next((v.get("group_encoding") for v in value.values() if isinstance(v, dict) and v.get("group_encoding")), None)
        if nested:
            group_encoding[key] = nested
    mapping={"panels":[{"label":p.get("label"),"type":p.get("type"),"mapping":{k:p.get(k) for k in ("x","y","group","columns","x_scale","y_scale","error_bar","group_order") if p.get(k) is not None}} for p in panels],"palette":PALETTE,"markers":MARKERS,"group_encoding":group_encoding,"font_metrics":font_metrics,"evidence_file":"figure_data.csv","note":"colors and markers are paired per group index; group_encoding lists the exact pairing used in statistics.json"}
    json_dump(output/"visual_mapping.json",mapping)
    stats_out["_panels"] = [{"label": p.get("label"), "type": p.get("type")} for p in panels]
    json_dump(output/"statistics.json",stats_out)
    scale_notes = [note for value in stats_out.values() if isinstance(value, dict) for note in (value.get("scale_handling") or [])]
    return artifacts, {"caption":caption,"statistics":stats_out,"visual_mapping":mapping,"width_mm":width_mm,"height_mm":height_in*25.4,"dpi":dpi,"font_metrics":font_metrics,"scale_notes":scale_notes}


def contract_fields(contract: Any) -> List[str]:
    if isinstance(contract,list): return [str(x) for x in contract if isinstance(x,(str,int,float))]
    if not isinstance(contract,dict): return []
    if isinstance(contract.get("required"),list): return [str(x) for x in contract["required"]]
    if isinstance(contract.get("properties"),dict): return list(contract["properties"])
    return [str(k) for k in contract if k not in {"type","description","schema","title"}]


def artifact_records(output: Path) -> List[Dict[str,Any]]:
    out=[]
    for p in sorted(output.iterdir()):
        if p.is_file() and p.name != "result.json":
            media = {".png": "image/png", ".pdf": "application/pdf", ".svg": "image/svg+xml", ".json": "application/json", ".csv": "text/csv", ".txt": "text/plain", ".py": "text/x-python"}.get(p.suffix.lower(), "application/octet-stream")
            out.append({"path": p.name, "bytes": p.stat().st_size, "sha256": sha256_file(p), "media_type": media})
    return out


def png_metrics(path: Path) -> Dict[str, Any]:
    """Measure PNG geometry from the file itself, without requiring Pillow."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    pos = 8
    info: Dict[str, Any] = {"width": None, "height": None, "dpi": None, "bit_depth": None, "color_type": None, "chunks": 0, "has_idat": False, "has_iend": False}
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        info["chunks"] += 1
        if ctype == b"IHDR":
            info["width"] = int.from_bytes(body[0:4], "big")
            info["height"] = int.from_bytes(body[4:8], "big")
            info["bit_depth"] = body[8] if len(body) > 8 else None
            info["color_type"] = body[9] if len(body) > 9 else None
        elif ctype == b"pHYs" and length >= 9:
            px = int.from_bytes(body[0:4], "big"); py = int.from_bytes(body[4:8], "big"); unit = body[8]
            if unit == 1 and px and py:
                info["dpi"] = (px * 0.0254, py * 0.0254)
        elif ctype == b"IDAT":
            info["has_idat"] = True
        elif ctype == b"IEND":
            info["has_iend"] = True
            break
    if not info["has_idat"]:
        raise ValueError("PNG has no image data chunk")
    return info


def png_ink_fraction(path: Path) -> Optional[float]:
    """Fraction of non-white pixels; only measurable when Pillow is installed."""
    try:
        from PIL import Image
        import numpy as np
        with Image.open(path) as im:
            arr = np.asarray(im.convert("L"), dtype=np.uint8)
        return float(np.mean(arr < 250))
    except Exception:
        return None


def pdf_media_size(path: Path) -> Optional[List[float]]:
    """Read the first /MediaBox in PDF points (1/72 in) as [width, height]."""
    try:
        raw = path.read_bytes()[:200000]
        match = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
        if not match:
            return None
        x0, y0, x1, y1 = (float(v) for v in match.groups())
        return [round(x1 - x0, 2), round(y1 - y0, 2)]
    except Exception:
        return None


def svg_metrics(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    width = re.search(r'<svg[^>]*\bwidth="([\d.]+)in"', text)
    height = re.search(r'<svg[^>]*\bheight="([\d.]+)in"', text)
    return {"bytes": len(text.encode("utf-8")), "has_svg_root": "<svg" in text, "has_path_data": "<path" in text or "<use" in text,
            "width_in": float(width.group(1)) if width else None, "height_in": float(height.group(1)) if height else None,
            "has_font_family": "font-family" in text or "<path" in text}


def ledger_audit(output: Path) -> List[Dict[str, Any]]:
    """Recompute plotted marks from cleaned_data.csv and compare with figure_data.csv."""
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, measured: Any) -> None:
        checks.append({"check": name, "pass": bool(passed), "measured": measured, "severity": "blocking", "required": "ledger recomputes from cleaned_data.csv"})

    try:
        spec = json.loads((output / "plot_spec.json").read_text(encoding="utf-8"))
        stats = json.loads((output / "statistics.json").read_text(encoding="utf-8"))
        cleaned = read_delimited(output / "cleaned_data.csv")
        ledger = read_delimited(output / "figure_data.csv")
    except Exception as exc:
        add("ledger_readable", False, f"cannot load ledger inputs: {type(exc).__name__}: {exc}")
        return checks

    header = ledger.headers
    rows = [dict(zip(header, (list(r) + [None] * len(header))[:len(header)])) for r in ledger.rows]
    if header[:8] != ["panel", "mark", "source_row", "group", "x_field", "x_value", "y_field", "y_value"]:
        add("ledger_schema", False, header)
        return checks
    add("ledger_schema", True, header)
    panels = spec.get("panels", [])
    meta = stats.get("_panels")
    if not isinstance(meta, list) or len(meta) != len(panels):
        meta = [{"label": p.get("label"), "type": p.get("type")} for p in panels]
    idx = {h: i for i, h in enumerate(cleaned.headers)}

    def cleaned_value(row_number: int, column: str) -> Any:
        if column not in idx:
            return None
        raw_row = cleaned.rows[row_number - 1]
        return raw_row[idx[column]] if idx[column] < len(raw_row) else None

    def close(a: Any, b: Any) -> bool:
        try:
            x, y = float(a), float(b)
        except Exception:
            return str(a) == str(b)
        return abs(x - y) <= 1e-6 * max(1.0, abs(x), abs(y))

    for position, panel in enumerate(panels):
        entry = meta[position] if position < len(meta) else {}
        label = entry.get("label") or ""
        typ = entry.get("type") or panel.get("type")
        selected = [r for r in rows if (r.get("panel") or "") == label]
        dup_label = sum(1 for p in panels if (p.get("label") or "") == label) > 1
        tag = f"panel[{label or position}:{typ}]"
        if dup_label and label:
            add(f"ledger_{tag}_rows", True, "skipped: panel label reused in the specification")
            continue
        try:
            if typ in {"scatter", "grouped_distribution", "line", "histogram", "correlation", "pca"}:
                marks = [r for r in selected if r.get("mark")]
                add(f"ledger_{tag}_marks_present", bool(marks), {"marks": len(marks)})
            if typ == "scatter":
                group = panel.get("group")
                needed = [c for c in (panel.get("x"), panel.get("y"), group) if c]
                expected, _ = panel_values(cleaned, needed)
                expected, _ = apply_scales(expected, [(panel.get("x"), panel.get("x_scale")), (panel.get("y"), panel.get("y_scale"))])
                ok_count = len(selected) == len(expected)
                bad = []
                for r in selected:
                    src = int(r["source_row"])
                    if not close(cleaned_value(src, panel["x"]), r["x_value"]) or not close(cleaned_value(src, panel["y"]), r["y_value"]):
                        bad.append(src)
                        if len(bad) >= 5:
                            break
                add(f"ledger_{tag}_row_count", ok_count, {"ledger": len(selected), "complete_cases": len(expected)})
                add(f"ledger_{tag}_values_match_source", not bad, {"mismatched_source_rows": bad})
            elif typ == "grouped_distribution":
                needed = [c for c in (panel.get("y"), panel.get("group")) if c]
                expected, _ = panel_values(cleaned, needed)
                expected, _ = apply_scales(expected, [(panel.get("y"), panel.get("y_scale"))])
                bad = [int(r["source_row"]) for r in selected if not close(cleaned_value(int(r["source_row"]), panel["y"]), r["y_value"])]
                add(f"ledger_{tag}_row_count", len(selected) == len(expected), {"ledger": len(selected), "complete_cases": len(expected)})
                add(f"ledger_{tag}_values_match_source", not bad, {"mismatched_source_rows": bad[:5]})
            elif typ == "line":
                needed = [c for c in (panel.get("x"), panel.get("y"), panel.get("group")) if c]
                expected, _ = panel_values(cleaned, needed)
                expected, _ = apply_scales(expected, [(panel.get("x"), panel.get("x_scale")), (panel.get("y"), panel.get("y_scale"))])
                bad = [int(r["source_row"]) for r in selected if not close(cleaned_value(int(r["source_row"]), panel["y"]), r["y_value"])]
                add(f"ledger_{tag}_row_count", 0 < len(selected) <= len(expected), {"ledger": len(selected), "complete_cases": len(expected)})
                add(f"ledger_{tag}_values_match_source", not bad, {"mismatched_source_rows": bad[:5]})
            elif typ == "histogram":
                expected, _ = panel_values(cleaned, [panel["x"]])
                expected, _ = apply_scales(expected, [(panel.get("x"), panel.get("x_scale"))])
                counts = [int(float(r["y_value"])) for r in selected]
                edges = []
                pattern = re.compile(r"^\[([-0-9.eE+]+),\s*([-0-9.eE+]+)\)$")
                for r in selected:
                    match = pattern.match(str(r["x_value"]))
                    if match:
                        edges.append((float(match.group(1)), float(match.group(2))))
                total = sum(counts)
                values = [to_float(cleaned_value(i, panel["x"])) for i in range(1, len(cleaned.rows) + 1)]
                values = [v for v in values if v is not None]
                lo_last = edges[-1][1] if edges else None
                covered = sum(1 for v in values if any((lo <= v < hi) or (lo_last is not None and hi == lo_last and v == hi) for lo, hi in edges))
                add(f"ledger_{tag}_bins_sum_to_n", total == len(expected), {"bin_count_sum": total, "complete_cases": len(expected)})
                add(f"ledger_{tag}_bins_cover_values", bool(edges) and covered == len(values), {"values_in_bins": covered, "numeric_values": len(values), "bins": len(edges)})
            elif typ == "correlation":
                recorded = (stats.get(entry.get("label") or "") or {}).get("correlation") if entry.get("label") else None
                if recorded is None:
                    for value in stats.values():
                        if isinstance(value, dict) and "correlation" in value:
                            recorded = value["correlation"]
                            break
                if not recorded:
                    add(f"ledger_{tag}_matrix", False, "statistics.json has no correlation record")
                else:
                    cols = recorded["columns"]
                    mat, ns = corr_matrix(cleaned, cols)
                    bad = []
                    for r in selected:
                        pair = str(r["x_field"]).split("|")
                        if len(pair) != 2 or pair[0] not in cols or pair[1] not in cols:
                            bad.append(str(r["x_field"]))
                            continue
                        i, j = cols.index(pair[0]), cols.index(pair[1])
                        if not close(mat[i, j], r["x_value"]) or int(float(r["y_value"])) != int(ns[i, j]):
                            bad.append(pair)
                    finite = int(np.sum(np.isfinite(mat)))
                    add(f"ledger_{tag}_cells_match_recomputation", not bad and len(selected) == finite, {"cells": len(selected), "expected_cells": finite, "undefined_cells": len(cols) ** 2 - finite, "mismatched": bad[:5]})
            elif typ == "pca":
                recorded = None
                for value in stats.values():
                    if isinstance(value, dict) and "pca" in value:
                        recorded = value["pca"]
                        break
                if not recorded:
                    add(f"ledger_{tag}_scores", False, "statistics.json has no pca record")
                else:
                    feats = recorded["features"]
                    means = recorded["feature_means"]
                    sds = recorded["feature_sds"]
                    loadings = recorded["loadings"]
                    bad, recomputed = [], 0
                    for r in selected:
                        src = int(r["source_row"])
                        vec = []
                        usable = True
                        for column in feats:
                            value = to_float(cleaned_value(src, column))
                            if value is None:
                                usable = False
                                break
                            vec.append(value)
                        if not usable:
                            bad.append(src)
                            continue
                        z = [(v - m) / s for v, m, s in zip(vec, means, sds)]
                        pc1 = sum(zi * li[0] for zi, li in zip(z, loadings))
                        pc2 = sum(zi * li[1] for zi, li in zip(z, loadings))
                        recomputed += 1
                        if not close(pc1, r["x_value"]) or not close(pc2, r["y_value"]):
                            bad.append(src)
                        if len(bad) >= 5:
                            break
                    add(f"ledger_{tag}_scores_match_recomputation", not bad and recomputed == len(selected), {"rows": len(selected), "recomputed": recomputed, "mismatched": bad[:5], "recompute_rule": "z=(x-mean)/sd; loadings applied from statistics.json"})
        except Exception as exc:
            add(f"ledger_{tag}_audit_error", False, f"{type(exc).__name__}: {exc}")
    return checks


def validate_output(output: Path, render_meta: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, measured: Any, required: Any, severity: str = "blocking") -> None:
        checks.append({"check": name, "pass": bool(passed), "measured": measured, "required": required, "severity": severity})

    expected_w = round(render_meta["width_mm"] / 25.4 * render_meta["dpi"])
    expected_h = round(render_meta["height_mm"] / 25.4 * render_meta["dpi"])
    png = output / "figure.png"
    if png.exists():
        try:
            info = png_metrics(png)
            add("png_readable", True, {"format": "PNG", "chunks": info["chunks"], "bit_depth": info["bit_depth"], "color_type": info["color_type"]}, "readable PNG with image data")
            add("png_dimensions", info["width"] is not None and info["height"] is not None and info["width"] >= expected_w - 5 and info["height"] >= expected_h - 5, [info["width"], info["height"]], [expected_w, expected_h])
            dpi = info.get("dpi")
            add("png_dpi", bool(dpi) and min(dpi) >= render_meta["dpi"] - 2, dpi, f">={render_meta['dpi'] - 2} dpi")
        except Exception as exc:
            add("png_readable", False, f"{type(exc).__name__}: {exc}", "readable PNG")
        ink = png_ink_fraction(png)
        if ink is None:
            add("png_content_ratio", True, "not measurable: Pillow unavailable; geometry measured from PNG chunks instead", "Pillow preflight when installed", severity="advisory")
        else:
            add("png_content_ratio", 0.002 <= ink <= 0.85, round(ink, 5), "0.002–0.85 non-white pixel fraction (guards blank or filled canvases)", severity="advisory")
    else:
        add("png_readable", False, "figure.png missing", "readable PNG")
    pdf = output / "figure.pdf"
    if pdf.exists():
        head = pdf.read_bytes()[:8]
        add("pdf_header", head[:5] == b"%PDF-", head.decode("latin1", "replace"), "%PDF-")
        size = pdf_media_size(pdf)
        expected_pt = [render_meta["width_mm"] / 25.4 * 72, render_meta["height_mm"] / 25.4 * 72]
        if size:
            add("pdf_media_size", abs(size[0] - expected_pt[0]) <= 2 and abs(size[1] - expected_pt[1]) <= 2, size, [round(v, 2) for v in expected_pt])
        else:
            add("pdf_media_size", True, "not measurable: no /MediaBox found", "vector page close to the declared size", severity="advisory")
    else:
        add("pdf_header", False, "figure.pdf missing", "%PDF-")
    svg = output / "figure.svg"
    if svg.exists():
        measured = svg_metrics(svg)
        add("svg_structure", measured["has_svg_root"] and measured["has_path_data"], {"root": measured["has_svg_root"], "vector_paths": measured["has_path_data"], "bytes": measured["bytes"]}, "SVG root plus vector path data")
        if measured.get("width_in") and measured.get("height_in"):
            add("svg_physical_size", abs(measured["width_in"] * 25.4 - render_meta["width_mm"]) <= 1.5 and abs(measured["height_in"] * 25.4 - render_meta["height_mm"]) <= 1.5, [round(measured["width_in"] * 25.4, 2), round(measured["height_in"] * 25.4, 2)], [round(render_meta["width_mm"], 2), round(render_meta["height_mm"], 2)])
    else:
        add("svg_structure", False, "figure.svg missing", "SVG root plus vector path data")
    required = ["cleaned_data.csv", "data_profile.json", "figure_caption.txt", "figure_data.csv", "statistics.json", "visual_mapping.json", "plot_spec.json", "source_manifest.json"]
    for name in required:
        exists = (output / name).exists() and (output / name).stat().st_size > 0
        add(f"artifact:{name}", exists, (output / name).stat().st_size if (output / name).exists() else 0, "non-empty file")
    checks.extend(ledger_audit(output))

    mapping: Dict[str, Any] = {}
    try:
        mapping = json.loads((output / "visual_mapping.json").read_text(encoding="utf-8"))
        stats = json.loads((output / "statistics.json").read_text(encoding="utf-8"))
    except Exception:
        stats = {}
    encoding = mapping.get("group_encoding") or {}
    if encoding:
        for key, items in encoding.items():
            pairs = [(item.get("color"), item.get("marker")) for item in items]
            groups = len(items)
            add(f"category_encoding:{key}", len(set(pairs)) == groups and groups <= MAX_ENCODED_GROUPS, {"groups": groups, "unique_color_marker_pairs": len(set(pairs)), "cap": MAX_ENCODED_GROUPS}, "one unique color+marker pair per group", severity="blocking" if groups <= MAX_ENCODED_GROUPS else "advisory")
    else:
        add("category_encoding", True, "no categorical grouping panel in this specification", "unique color+marker pairs when groups exist")

    caption_path = output / "figure_caption.txt"
    caption = caption_path.read_text(encoding="utf-8") if caption_path.exists() else ""
    manifest = {}
    try:
        manifest = json.loads((output / "source_manifest.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    selected = manifest.get("selected_source") or {}
    source_name = Path(str(selected.get("path", ""))).name
    add("caption_standalone_provenance", bool(caption) and "n=" in caption and "missing" in caption.lower() and (source_name == "" or source_name in caption) and ("SHA-256" in caption or selected.get("kind") == "sqlite"), {"source_named": source_name in caption if source_name else "no source recorded", "has_n": "n=" in caption, "has_missing_statement": "missing" in caption.lower(), "chars": len(caption)}, "caption states source, n and missingness without the main text")
    add("caption_cleaning_policy", ("imput" in caption.lower()) and ("duplicate" in caption.lower()), {"imputation_statement": "imput" in caption.lower(), "duplicate_statement": "duplicate" in caption.lower()}, "caption states imputation and duplicate handling")
    used_scales = sorted({str(p.get(f"{axis}_scale")) for p in spec.get("panels", []) for axis in ("x", "y") if p.get(f"{axis}_scale") in {"log", "symlog", "logit"}})
    if used_scales:
        add("caption_axis_transform", all(scale in caption for scale in used_scales), {"scales": used_scales, "documented": [s for s in used_scales if s in caption]}, "every transformed axis is named in the caption")
    used_error = sorted({str(p.get("error_bar", "mean_ci95")) for p in spec.get("panels", []) if p.get("type") == "grouped_distribution"})
    if used_error:
        words = {"mean_ci95": "confidence interval", "mean_sd": "sample SD", "mean_se": "standard error"}
        documented = {kind: words[kind] in caption for kind in used_error}
        add("caption_error_bar_definition", all(documented.values()), {"error_bars": used_error, "documented": documented}, "error bars are named as CI, SD or SE in the caption")
    requested = any(p.get("significance") for p in spec.get("panels", []))
    reported = [key for key, value in stats.items() if isinstance(value, dict) and "pairwise_significance" in value]
    if requested:
        comparisons = [c for value in stats.values() if isinstance(value, dict) for c in (value.get("pairwise_significance") or {}).get("comparisons", [])]
        add("inference_requested_and_adjusted", bool(comparisons) and all("p_holm" in c for c in comparisons), {"comparisons": len(comparisons), "adjusted": all("p_holm" in c for c in comparisons)}, "pairwise p-values carry a stated family-wise adjustment", severity="blocking" if scipy_stats is not None else "advisory")
    else:
        add("no_unrequested_inference", not reported, {"panels_with_pairwise_tests": reported}, "no pairwise test unless the specification explicitly requests it")
    add("missing_policy_declared", spec.get("missing_policy") in {"complete_cases_per_panel", "pairwise_complete"}, spec.get("missing_policy"), "explicit complete-case policy")
    add("duplicate_policy_declared", spec.get("duplicate_policy") in {"keep", "report_only", "drop_exact"}, spec.get("duplicate_policy"), "explicit duplicate policy")
    fonts = render_meta.get("font_metrics") or {}
    if fonts.get("non_ascii_chars"):
        add("font_glyph_coverage", bool(fonts.get("covered")), {"non_ascii_chars": fonts.get("non_ascii_chars"), "missing": fonts.get("missing"), "fonts": fonts.get("fonts")}, "every label character exists in the configured fonts", severity="advisory")
    else:
        add("font_glyph_coverage", True, "labels are ASCII; default DejaVu Sans covers them", "every label character exists in the configured fonts")
    blocking_failures = [c for c in checks if c["severity"] == "blocking" and not c["pass"]]
    advisory_failures = [c for c in checks if c["severity"] != "blocking" and not c["pass"]]
    gate_summary = {"total": len(checks), "passed": sum(1 for c in checks if c["pass"]), "blocking_failures": [c["check"] for c in blocking_failures], "advisory_failures": [c["check"] for c in advisory_failures]}
    return {"all_pass": not blocking_failures, "checks": checks, "gate_summary": gate_summary, "advisory_failures": advisory_failures, "validated_at": now_iso(), "validator_version": VERSION}


def run_pipeline(args) -> int:
    input_dir=Path(args.input_dir).resolve(); output=Path(args.output).resolve(); output.mkdir(parents=True,exist_ok=True)
    case_path=Path(args.case).resolve() if args.case else input_dir/"case.json"; task_path=Path(args.task).resolve() if args.task else input_dir/"task.md"
    case={}
    if case_path.exists():
        try: case=json.loads(case_path.read_text(encoding="utf-8"))
        except Exception as e: case={"_case_parse_error":str(e)}
    task=read_text(task_path)
    if not task:
        for key in ("task","prompt","instructions","content"):
            if isinstance(case.get(key),str): task=case[key]; break
    spec={}
    if args.spec:
        spec=json.loads(Path(args.spec).read_text(encoding="utf-8"))
    candidates=discover(input_dir); json_dump(output/"source_candidates.json",candidates)
    selected=choose_candidate(candidates,task,spec); table=load_selected(selected,spec); raw_profile=profile_table(table)
    if not spec: spec=infer_spec(table,raw_profile,task)
    spec=resolve_spec_columns(spec,table.headers)
    cleaned,change=clean_rows(table,spec); profile=profile_table(cleaned); profile["raw_profile"]=raw_profile; profile["change_record"]=change
    json_dump(output/"data_profile.json",profile); json_dump(output/"plot_spec.json",spec)
    write_csv(output/"cleaned_data.csv",cleaned.headers,cleaned.rows)
    source_manifest={"selected_source":selected,"selected_table":cleaned.table_name,"query":cleaned.query,"input_case":str(case_path) if case_path.exists() else None,"input_task":str(task_path) if task_path.exists() else None,"generated_at":now_iso()}
    json_dump(output/"source_manifest.json",source_manifest)
    iqr_flags=sum(int(d.get("iqr_outlier_count",0) or 0) for d in raw_profile["columns"].values() if isinstance(d,dict))
    caption_context={"source_name":Path(selected["path"]).name,"source_sha256":selected.get("sha256"),"table_name":cleaned.table_name,"query":cleaned.query,"rows":len(table.rows),"columns":len(table.headers),"rows_after":len(cleaned.rows),"missing_cells":sum(int(d["missing"]) for d in raw_profile["columns"].values()),"exact_duplicates":raw_profile["exact_duplicate_rows"],"duplicates_dropped":change.get("duplicates_dropped",0),"iqr_flags":iqr_flags,"dpi":int(spec.get("export",{}).get("dpi",600))}
    artifacts,render_meta=render(cleaned,spec,output,context=caption_context)
    shutil.copy2(Path(__file__),output/"reproduce.py")
    command=f"python reproduce.py run --input-dir {input_dir} --output {output}"
    if case_path.exists(): command+=f" --case {case_path}"
    if task_path.exists(): command+=f" --task {task_path}"
    command+=" --spec plot_spec.json"
    (output/"reproduce_command.txt").write_text(command+"\n",encoding="utf-8")
    quality=validate_output(output,render_meta,spec); json_dump(output/"quality_report.json",quality)
    warnings=[]
    if spec.get("auto_inferred"): warnings.append("Plot specification was auto-inferred; task-specific Agent review is recommended.")
    if raw_profile["exact_duplicate_rows"]: warnings.append(f"Source contains {raw_profile['exact_duplicate_rows']} exact duplicate rows; policy={spec.get('duplicate_policy','keep')}.")
    missing_total=sum(d["missing"] for d in raw_profile["columns"].values())
    if missing_total: warnings.append(f"Source contains {missing_total} missing cells; exclusions are panel-wise and recorded in the caption/statistics.")
    if iqr_flags: warnings.append(f"{iqr_flags} numeric values lie outside 1.5xIQR and were retained; they are reported, not removed.")
    for note in render_meta.get("scale_notes",[]):
        warnings.append(f"Axis scale: {note.get('column')} — {note.get('reason')}.")
    fonts=render_meta.get("font_metrics",{})
    if fonts.get("non_ascii_chars") and not fonts.get("covered"):
        warnings.append(f"Label font coverage is incomplete: {fonts.get('missing_chars')} non-ASCII character(s) are absent from the installed fonts ({', '.join(map(str, fonts.get('missing', [])[:10]))}). Labels are kept verbatim; install a CJK-capable font to render them.")
    for failure in quality.get("advisory_failures",[]):
        warnings.append(f"Quality advisory not met: {failure['check']} — {failure.get('measured')}.")
    case_id=case.get("case_id") or case.get("id") or case_path.parent.name

    def status_of(quality_report: Dict[str, Any]) -> str:
        if quality_report.get("all_pass"):
            return "success"
        return "partial"

    result={
        "case_id":case_id,"status":status_of(quality),
        "summary":"Generated an auditable, publication-sized scientific figure with source-linked plotted values, cleaning profile, statistics, caption, editable specification, and file validation.",
        "primary_result":{"figure":"figure.png" if (output/"figure.png").exists() else artifacts[0],"caption":"figure_caption.txt","statistics":"statistics.json"},
        "artifacts":[],"sources":[{"path":selected["path"],"sha256":selected.get("sha256"),"table":cleaned.table_name,"query":cleaned.query}],
        "data_quality":{"rows_raw":len(table.rows),"rows_cleaned":len(cleaned.rows),"exact_duplicates":raw_profile["exact_duplicate_rows"],"missing_cells":missing_total,"iqr_flagged_values":iqr_flags,"cleaning_changes":change},
        "uncertainty":["Inferential statistics, where present, are exploratory and do not establish causality.","Rows with missing values are excluded only from panels requiring those fields; no values are imputed.","Every plotted value is traceable to a source row or a named source variable through figure_data.csv."],
        "warnings":warnings,"change_log":[{"time":now_iso(),"action":"read source without mutation"},{"time":now_iso(),"action":"applied declared cleaning policies","details":change},{"time":now_iso(),"action":"rendered and measured actual output files"},{"time":now_iso(),"action":"audited plotted-value ledger against cleaned_data.csv","details":quality.get("gate_summary",{})}],
        "quality_report":"quality_report.json","quality_gates":quality.get("gate_summary",{}),"reproduction":{"script":"reproduce.py","spec":"plot_spec.json","command":"reproduce_command.txt"},"tool_version":VERSION
    }
    aliases={"analysis_result":result["primary_result"],"quality_and_reproduction_evidence":{"profile":"data_profile.json","mapping":"visual_mapping.json","plotted_values":"figure_data.csv","quality":"quality_report.json"},"exceptions":warnings,"main_result":result["primary_result"],"evidence":result["sources"],"run_status":result["status"],"uncertainties":result["uncertainty"]}
    contract=case.get("output_contract") or case.get("outputContract") or {}
    for field in contract_fields(contract):
        if field not in result: result[field]=aliases.get(field,aliases.get(norm(field),None))
    result["artifacts"]=artifact_records(output)
    json_dump(output/"result.json",result)
    print(json.dumps({"status":result["status"],"case_id":case_id,"output":str(output),"quality_all_pass":quality["all_pass"]},ensure_ascii=False))
    return 0 if quality["all_pass"] else 2


def inspect_command(args) -> int:
    input_dir=Path(args.input_dir).resolve(); out=Path(args.output).resolve(); out.mkdir(parents=True,exist_ok=True)
    candidates=discover(input_dir); json_dump(out/"source_candidates.json",candidates)
    summaries=[]
    for c in candidates:
        if c.get("kind")=="table":
            p=Path(c["path"]); t=read_json_table(p) if p.suffix.lower() in {".json",".jsonl"} else read_delimited(p); summaries.append(profile_table(t))
        elif c.get("kind")=="sqlite":
            for st in c.get("tables",[]):
                try: summaries.append(profile_table(read_sqlite(Path(c["path"]),table_name=st["table"])))
                except Exception as e: summaries.append({"source":c["path"],"table":st["table"],"error":str(e)})
    json_dump(out/"inspection.json",{"candidates":candidates,"profiles":summaries,"generated_at":now_iso()})
    print(json.dumps({"status":"success","inspection":str(out/"inspection.json"),"candidate_count":len(candidates)}))
    return 0


def validate_command(args) -> int:
    output=Path(args.output).resolve(); spec=json.loads((output/"plot_spec.json").read_text(encoding="utf-8"))
    # Recover requested geometry from PNG metadata/spec; dimensions are checked in the initial run.
    export=spec.get("export",{}); width=float(export.get("width_mm",180 if len(spec.get("panels",[]))>1 else 89)); height=float(export.get("height_mm",width*(.58 if len(spec.get("panels",[]))<=2 else .9)))
    report=validate_output(output,{"width_mm":width,"height_mm":height,"dpi":int(export.get("dpi",600))},spec); json_dump(output/"quality_report.json",report); print(json.dumps(report)); return 0 if report["all_pass"] else 2


def build_parser():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest="command",required=True)
    i=sub.add_parser("inspect",help="discover and profile input data without plotting"); i.add_argument("--input-dir",default="/input"); i.add_argument("--output",default="/app/work/inspection"); i.set_defaults(func=inspect_command)
    r=sub.add_parser("run",help="render figure and full audit bundle"); r.add_argument("--input-dir",default="/input"); r.add_argument("--case"); r.add_argument("--task"); r.add_argument("--spec"); r.add_argument("--output",default="/app/output"); r.set_defaults(func=run_pipeline)
    v=sub.add_parser("validate",help="re-check an existing output bundle"); v.add_argument("--output",default="/app/output"); v.set_defaults(func=validate_command)
    return p


def main() -> int:
    args=build_parser().parse_args()
    try: return args.func(args)
    except Exception as e:
        traceback.print_exc()
        # Honest partial failure record when an output directory is known.
        out=Path(getattr(args,"output","/app/output")); out.mkdir(parents=True,exist_ok=True)
        json_dump(out/"result.json",{"case_id":None,"status":"failed","summary":"Visualization pipeline failed before a valid figure could be produced.","error":{"type":type(e).__name__,"message":str(e)},"uncertainty":["No scientific conclusion should be drawn from this failed run."],"change_log":[{"time":now_iso(),"action":"failure recorded"}],"tool_version":VERSION})
        return 1


if __name__=="__main__":
    raise SystemExit(main())
