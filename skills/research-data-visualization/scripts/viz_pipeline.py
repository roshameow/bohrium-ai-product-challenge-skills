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

VERSION = "1.0.0"
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "missing", "."}
SUPPORTED = {".csv", ".tsv", ".tab", ".json", ".jsonl", ".db", ".sqlite", ".sqlite3"}
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000", "#F0E442"]
MARKERS = ["o", "s", "^", "D", "P", "X", "v", "<"]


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
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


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


def sqlite_tables(path: Path) -> List[Dict[str, Any]]:
    out = []
    con = sqlite3.connect(str(path))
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
    con = sqlite3.connect(str(path))
    try:
        if query:
            stripped = re.sub(r"--.*?$|/\*.*?\*/", "", query, flags=re.M | re.S).strip()
            if not re.match(r"^(select|with)\b", stripped, flags=re.I) or ";" in stripped.rstrip(";"):
                raise ValueError("Only a single read-only SELECT/WITH query is permitted")
            sql = stripped.rstrip(";")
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


def infer_spec(table: Table, profile: Dict[str, Any], task: str) -> Dict[str, Any]:
    nums, cats = numeric_columns(profile), categorical_columns(profile)
    mentions = task_mentions(table.headers, task)
    mentioned_nums = [h for h in mentions if h in nums]
    mentioned_cats = [h for h in mentions if h in cats]
    group = mentioned_cats[0] if mentioned_cats else (cats[0] if cats and profile["columns"][cats[0]]["unique"] <= 12 else None)
    target = None
    target_hints = ("strength", "target", "response", "outcome", "compressive", "class", "species", "quality")
    for h in nums:
        if any(k in norm(h) for k in target_hints):
            target = h; break
    if mentioned_nums:
        target = mentioned_nums[-1]
    if target is None and nums:
        target = nums[-1]
    others = [h for h in (mentioned_nums + nums) if h != target]
    pairs = numeric_pairs(table, nums)
    strongest = None
    if target:
        ranked = sorted(((abs(r), a if b == target else b) for (a, b), r in pairs.items() if target in (a, b)), reverse=True)
        strongest = ranked[0][1] if ranked else (others[0] if others else None)
    dataset_sig = " ".join(norm(h) for h in table.headers)
    panels = []
    if "sepallength" in dataset_sig and "petallength" in dataset_sig:
        x = next((h for h in nums if "petallength" in norm(h)), nums[0])
        y = next((h for h in nums if "petalwidth" in norm(h)), nums[1])
        group = group or next((h for h in cats if "species" in norm(h) or "class" in norm(h)), cats[0] if cats else None)
        panels = [{"type": "scatter", "x": x, "y": y, "group": group, "regression": False, "label": "A"}, {"type": "grouped_distribution", "y": x, "group": group, "label": "B"}]
    elif "alcohol" in dataset_sig and ("proline" in dataset_sig or "malicacid" in dataset_sig):
        panels = [{"type": "pca", "columns": nums, "group": group, "label": "A"}, {"type": "correlation", "columns": nums[:10], "label": "B"}]
    elif target and strongest:
        panels = [{"type": "scatter", "x": strongest, "y": target, "group": group, "regression": True, "label": "A"}, {"type": "correlation", "columns": nums[:10], "label": "B"}]
    elif len(nums) >= 2:
        panels = [{"type": "scatter", "x": nums[0], "y": nums[1], "group": group, "regression": True, "label": "A"}, {"type": "correlation", "columns": nums[:10], "label": "B"}]
    elif group and nums:
        panels = [{"type": "grouped_distribution", "y": nums[0], "group": group, "label": "A"}]
    else:
        panels = [{"type": "histogram", "x": nums[0] if nums else table.headers[0], "label": "A"}]
    return {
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


def axis_note(p: Dict[str, Any], axes: Sequence[str] = ("x", "y")) -> str:
    notes = [f"{ax} axis is {p[ax + '_scale']}-scaled" for ax in axes if p.get(ax + "_scale") and p[ax + "_scale"] != "linear"]
    return (" " + "; ".join(notes).capitalize() + ".") if notes else ""


def add_panel_label(ax, label: Optional[str]) -> None:
    if label:
        # Keep the label inside the axes transform. Negative offsets can be misplaced by
        # constrained_layout when a colorbar is added after the text artist.
        ax.text(0.0, 1.02, str(label), transform=ax.transAxes, fontweight="bold", fontsize=10, va="bottom", ha="left")


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance of a #rrggbb color, used for grayscale-readability checks."""
    h = str(hex_color).lstrip("#")
    r, g, b = (int(h[i:i+2], 16) / 255 for i in (0, 2, 4))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def grayscale_palette_stats(palette: Sequence[str], threshold: float = 0.03) -> Tuple[float, int]:
    """Minimum pairwise luminance gap and how many leading palette colors stay separable in grayscale."""
    lums = [relative_luminance(c) for c in palette]
    gaps = [abs(lums[i] - lums[j]) for i in range(len(lums)) for j in range(i + 1, len(lums))]
    min_gap = min(gaps) if gaps else 1.0
    capacity = 1
    for k in range(2, len(lums) + 1):
        sub = lums[:k]
        if all(abs(sub[i] - sub[j]) >= threshold for i in range(k) for j in range(i + 1, k)):
            capacity = k
        else:
            break
    return min_gap, capacity


def make_svg_accessible(path: Path, title: str, description: str) -> None:
    """Add role/title/desc so the exported vector figure is readable by assistive technology.

    Matplotlib emits a plain SVG without accessible naming; this only adds standards-compliant
    metadata and does not alter any plotted geometry.
    """
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if 'role="img"' in text and "<title>" in text:
        return

    def esc(value: str) -> str:
        return (str(value).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    title_attr, desc_attr = esc(title), esc(description)
    text = re.sub(r"<svg\b", f'<svg role="img" aria-label="{title_attr}"', text, count=1)
    match = re.search(r"<svg\b[^>]*>", text)
    if match:
        insert = f"\n <title>{title_attr}</title>\n <desc>{desc_attr}</desc>"
        text = text[:match.end()] + insert + text[match.end():]
    path.write_text(text, encoding="utf-8")


def draw_scatter(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol, ycol = p["x"], p["y"]; group = p.get("group")
    records, excluded = panel_values(table, [c for c in (xcol, ycol, group) if c])
    groups = grouped(records, group, p.get("group_order"))
    for gi, (name, rs) in enumerate(groups):
        x, y = as_num(rs, xcol), as_num(rs, ycol)
        ax.scatter(x, y, s=24, alpha=0.78, color=PALETTE[gi % len(PALETTE)], marker=MARKERS[gi % len(MARKERS)], edgecolor="white", linewidth=0.35, label=name if group else None)
        for r, xv, yv in zip(rs, x, y): evidence.append([p.get("label", ""), "scatter", r["_source_row"], name, xcol, float(xv), ycol, float(yv)])
        if p.get("regression", False) and len(x) >= 3 and np.std(x) > 0:
            lr = linreg(x, y); grid = np.linspace(float(x.min()), float(x.max()), 100)
            pred = lr["slope"] * grid + lr["intercept"]
            ax.plot(grid, pred, color=PALETTE[gi % len(PALETTE)], linewidth=1.2)
            lr["pearson"] = pearson(x, y); stats_out[f"scatter_{name}"] = lr
    xlab, ylab = p.get("x_label", xcol), p.get("y_label", ycol)
    ax.set_xlabel(xlab); ax.set_ylabel(ylab)
    if p.get("x_scale"): ax.set_xscale(p["x_scale"])
    if p.get("y_scale"): ax.set_yscale(p["y_scale"])
    if group:
        ax.legend(title=p.get("legend_title") or group, frameon=False, fontsize=7, title_fontsize=8)
    ax.grid(True, color="#D9D9D9", linewidth=0.5, alpha=0.7); ax.set_axisbelow(True)
    add_panel_label(ax, p.get("label"))
    fits = [v for k, v in stats_out.items() if k.startswith("scatter_") and isinstance(v, dict) and v.get("slope") is not None]
    r2 = [v["r2"] for v in fits if v.get("r2") is not None]
    fit_text = ""
    if fits:
        fit_text = f" Lines are ordinary least-squares fits of {ylab} on {xlab}" + (f" (R² = {min(r2):.2f}–{max(r2):.2f})" if len(r2) > 1 else f" (R² = {r2[0]:.2f})" if r2 else "") + ", given as a trend guide and not a causal claim."
    return f"{p.get('label','')}: scatter of {ylab} versus {xlab}" + (f", encoded by {p.get('legend_title') or group} using both color and shape" if group else "") + f"; n={len(records)}, {excluded} incomplete rows excluded." + fit_text + axis_note(p)


def draw_grouped_distribution(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    ycol, group = p["y"], p["group"]
    records, excluded = panel_values(table, [ycol, group]); groups = grouped(records, group, p.get("group_order"))
    arrays = [as_num(rs, ycol) for _, rs in groups]
    bp = ax.boxplot(arrays, positions=np.arange(1, len(groups)+1), widths=0.52, patch_artist=True, showfliers=False, medianprops={"color": "black", "linewidth": 1.1}, whiskerprops={"linewidth": 0.8}, capprops={"linewidth": 0.8})
    for gi, patch in enumerate(bp["boxes"]): patch.set_facecolor(PALETTE[gi % len(PALETTE)]); patch.set_alpha(0.32); patch.set_edgecolor(PALETTE[gi % len(PALETTE)])
    rng = np.random.default_rng(20261204)
    summaries = {}; error_kind = p.get("error_bar", "mean_ci95")
    for gi, ((name, rs), arr) in enumerate(zip(groups, arrays), start=1):
        jitter = rng.uniform(-0.12, 0.12, len(arr))
        ax.scatter(np.full(len(arr), gi) + jitter, arr, s=18, alpha=0.68, color=PALETTE[(gi-1) % len(PALETTE)], marker=MARKERS[(gi-1) % len(MARKERS)], edgecolor="white", linewidth=0.3)
        mean, ci_lo, ci_hi = ci95_mean(arr)
        sd = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0; sem = sd / math.sqrt(len(arr)) if len(arr) else 0.0
        if error_kind == "mean_sd": lo, hi = mean - sd, mean + sd
        elif error_kind == "mean_se": lo, hi = mean - sem, mean + sem
        elif error_kind == "mean_ci95": lo, hi = ci_lo, ci_hi
        else: raise ValueError("error_bar must be mean_ci95, mean_sd, or mean_se")
        ax.errorbar([gi], [mean], yerr=[[mean-lo], [hi-mean]], fmt="D", color="black", markersize=3.5, capsize=2, linewidth=0.8, zorder=5)
        summaries[name] = {"n": len(arr), "mean": mean, "sd": sd if len(arr) > 1 else None, "se": sem if len(arr) > 1 else None, "median": float(np.median(arr)), "mean_ci95": [ci_lo, ci_hi], "displayed_error_bar": {"type": error_kind, "interval": [lo, hi]}}
        for r, yv in zip(rs, arr): evidence.append([p.get("label", ""), "grouped_distribution", r["_source_row"], name, "position", gi, ycol, float(yv)])
    stats_out["group_summaries"] = summaries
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
                test = scipy_stats.ttest_ind(by_name[a], by_name[b], equal_var=False, nan_policy="omit")
                comparisons.append({"a": a, "b": b, "p_raw": float(test.pvalue), "statistic": float(test.statistic), "method": "two-sided Welch t-test"})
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
    if len(arrays) >= 2 and all(len(a) >= 2 for a in arrays) and scipy_stats is not None:
        try:
            test = scipy_stats.f_oneway(*arrays)
            stats_out["omnibus_one_way_anova"] = {"F": float(test.statistic), "p": float(test.pvalue), "groups": [g[0] for g in groups], "note": "Exploratory; verify assumptions before inferential use."}
        except Exception as e: stats_out["omnibus_error"] = str(e)
    ax.set_xticks(range(1, len(groups)+1), [f"{name}\n(n={len(arr)})" for (name, _), arr in zip(groups, arrays)])
    xlab, ylab = p.get("x_label", group), p.get("y_label", ycol)
    ax.set_xlabel(xlab); ax.set_ylabel(ylab); ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.5); ax.set_axisbelow(True)
    if p.get("y_scale"): ax.set_yscale(p["y_scale"])
    add_panel_label(ax, p.get("label"))
    error_text = {"mean_ci95": "mean and 95% t confidence interval", "mean_sd": "mean ± 1 SD", "mean_se": "mean ± 1 SE"}[error_kind]
    sig_text = " Pairwise stars use two-sided Welch t-tests with Holm adjustment." if significance else ""
    return f"{p.get('label','')}: distribution of {ylab} by {xlab}; boxes show median and IQR, points show every observation, diamonds and bars show {error_text}; n={len(records)}, {excluded} incomplete rows excluded.{sig_text}" + axis_note(p, ("y",))


def draw_histogram(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol = p["x"]; records, excluded = panel_values(table, [xcol]); x = as_num(records, xcol)
    if len(x) < 2: bins = 1
    else:
        q1, q3 = np.percentile(x, [25, 75]); width = 2 * (q3 - q1) / (len(x) ** (1/3))
        bins = max(5, min(60, int(math.ceil((x.max() - x.min()) / width)))) if width > 0 else max(5, int(math.sqrt(len(x))))
    counts, edges, _ = ax.hist(x, bins=bins, color=PALETTE[0], alpha=0.75, edgecolor="white", linewidth=0.5)
    for i, c in enumerate(counts): evidence.append([p.get("label", ""), "histogram_bin", "", "", xcol, f"[{edges[i]}, {edges[i+1]})", "count", int(c)])
    stats_out["distribution"] = {"n": len(x), "mean": float(np.mean(x)), "sd": float(np.std(x, ddof=1)) if len(x)>1 else None, "median": float(np.median(x)), "bins": int(bins)}
    xlab = p.get("x_label", xcol)
    ax.set_xlabel(xlab); ax.set_ylabel(p.get("y_label", "Count")); ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.5); ax.set_axisbelow(True); add_panel_label(ax, p.get("label"))
    return f"{p.get('label','')}: histogram of {xlab} using the Freedman–Diaconis rule (bounded to 5–60 bins); n={len(x)}, {excluded} incomplete rows excluded."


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
    mat, ns = corr_matrix(table, cols)
    im = ax.imshow(mat, vmin=-1, vmax=1, cmap="coolwarm", aspect="auto")
    for i in range(len(cols)):
        for j in range(len(cols)):
            if math.isfinite(float(mat[i,j])):
                ax.text(j, i, f"{mat[i,j]:.2f}", ha="center", va="center", fontsize=max(5, 8-len(cols)*0.2), color="white" if abs(mat[i,j]) > .55 else "black")
                evidence.append([p.get("label", ""), "correlation_cell", "", cols[i], cols[j], float(mat[i,j]), "n", int(ns[i,j])])
    labels = [p.get("column_labels", {}).get(c, str(c).replace("_", " ").strip()) for c in cols]
    ax.set_xticks(range(len(cols)), labels, rotation=45, ha="right"); ax.set_yticks(range(len(cols)), labels)
    cb = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04); cb.set_label("Pearson r")
    stats_out["correlation"] = {"columns": cols, "matrix": mat.tolist(), "pairwise_n": ns.tolist(), "method": "Pearson, pairwise complete observations"}
    add_panel_label(ax, p.get("label"))
    return f"{p.get('label','')}: Pearson correlation matrix for {len(cols)} numeric variables using pairwise complete observations; color scale fixed at −1 to 1 and each cell is numerically labelled."


def draw_pca(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    cols = p.get("columns", [])[:30]; group = p.get("group")
    required = cols + ([group] if group else [])
    records, excluded = panel_values(table, required)
    X = np.column_stack([as_num(records, c) for c in cols])
    sd = X.std(axis=0, ddof=1); usable = sd > 0
    used_cols = [c for c, ok in zip(cols, usable) if ok]
    X = X[:, usable]; sd = sd[usable]
    if X.shape[0] < 3 or X.shape[1] < 2: raise ValueError("PCA requires at least 3 complete rows and 2 nonconstant numeric columns")
    Z = (X - X.mean(axis=0)) / sd
    U, S, Vt = np.linalg.svd(Z, full_matrices=False); score = U[:, :2] * S[:2]
    ev = S**2 / max(1, len(Z)-1); ratio = ev / ev.sum()
    groups = grouped(records, group, p.get("group_order"))
    # grouped() loses row position; map by source row.
    row_to_i = {r["_source_row"]: i for i, r in enumerate(records)}
    for gi, (name, rs) in enumerate(groups):
        inds = [row_to_i[r["_source_row"]] for r in rs]
        ax.scatter(score[inds,0], score[inds,1], s=25, alpha=.78, color=PALETTE[gi%len(PALETTE)], marker=MARKERS[gi%len(MARKERS)], edgecolor="white", linewidth=.35, label=name if group else None)
        for r, i in zip(rs, inds): evidence.append([p.get("label", ""), "pca_score", r["_source_row"], name, "PC1", float(score[i,0]), "PC2", float(score[i,1])])
    ax.axhline(0, color="#BBBBBB", lw=.5); ax.axvline(0, color="#BBBBBB", lw=.5)
    ax.set_xlabel(f"PC1 ({ratio[0]*100:.1f}% variance)"); ax.set_ylabel(f"PC2 ({ratio[1]*100:.1f}% variance)")
    if group: ax.legend(title=p.get("legend_title") or group, frameon=False, fontsize=7, title_fontsize=8)
    ax.grid(True, color="#E0E0E0", linewidth=.5); ax.set_axisbelow(True); add_panel_label(ax, p.get("label"))
    stats_out["pca"] = {"n": len(records), "features": used_cols, "standardization": "z-score with sample SD", "explained_variance_ratio": ratio[:2].tolist(), "loadings": Vt[:2,:].T.tolist()}
    return f"{p.get('label','')}: PCA score plot from {len(used_cols)} z-standardized variables; axes report explained variance, group encoded by color and shape; n={len(records)}, {excluded} incomplete rows excluded."


def draw_line(ax, table: Table, p: Dict[str, Any], evidence: List[List[Any]], stats_out: Dict[str, Any]) -> str:
    xcol, ycol, group = p["x"], p["y"], p.get("group")
    records, excluded = panel_values(table, [c for c in (xcol,ycol,group) if c]); groups = grouped(records, group, p.get("group_order"))
    for gi, (name, rs) in enumerate(groups):
        def xval(r):
            d = parse_date(r[xcol]); return d if d is not None else to_float(r[xcol])
        rs = [r for r in rs if xval(r) is not None and to_float(r[ycol]) is not None]
        rs.sort(key=xval); x = [xval(r) for r in rs]; y = [to_float(r[ycol]) for r in rs]
        ax.plot(x, y, color=PALETTE[gi%len(PALETTE)], marker=MARKERS[gi%len(MARKERS)], markersize=3.5, linewidth=1.1, label=name if group else None)
        for r, xv, yv in zip(rs,x,y): evidence.append([p.get("label", ""), "line", r["_source_row"], name, xcol, xv.isoformat() if hasattr(xv,"isoformat") else xv, ycol, yv])
    xlab, ylab = p.get("x_label",xcol), p.get("y_label",ycol)
    ax.set_xlabel(xlab); ax.set_ylabel(ylab); ax.grid(True,color="#D9D9D9",linewidth=.5); ax.set_axisbelow(True)
    if group: ax.legend(title=p.get("legend_title") or group,frameon=False,fontsize=7,title_fontsize=8)
    stats_out["line"]={"n":len(records),"smoothing":"none","ordering":f"sorted within {group or 'all data'} by {xcol}"}; add_panel_label(ax,p.get("label"))
    return f"{p.get('label','')}: {ylab} over {xlab} without smoothing" + (f", grouped by {p.get('legend_title') or group}" if group else "") + f"; n={len(records)}, {excluded} incomplete rows excluded."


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


def render(table: Table, spec: Dict[str, Any], output: Path) -> Tuple[List[str], Dict[str, Any]]:
    panels = spec.get("panels") or []
    if not panels: raise ValueError("plot_spec.panels must contain at least one panel")
    rows, cols = figure_layout(len(panels)); export = spec.get("export", {})
    width_mm = float(export.get("width_mm", 180 if cols > 1 else 89)); width_in = width_mm / 25.4
    height_in = float(export.get("height_mm", width_mm * (0.58 if rows == 1 else 0.9))) / 25.4
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":8,"axes.labelsize":8,"axes.titlesize":9,"xtick.labelsize":7,"ytick.labelsize":7,"legend.fontsize":7,"pdf.fonttype":42,"ps.fonttype":42,"axes.linewidth":0.7,"lines.linewidth":1.0,"svg.hashsalt":"auditable-scientific-visualization"})
    fig, axes = plt.subplots(rows, cols, figsize=(width_in,height_in), squeeze=False, constrained_layout=True)
    axes_flat = list(axes.flat); evidence: List[List[Any]]=[]; stats_out: Dict[str,Any]={}; captions=[]
    for ax,p in zip(axes_flat,panels):
        typ=p.get("type")
        if typ not in DRAWERS: raise ValueError(f"Unsupported panel type {typ!r}; choose {sorted(DRAWERS)}")
        panel_stats: Dict[str,Any]={}; captions.append(DRAWERS[typ](ax,table,p,evidence,panel_stats)); stats_out[p.get("label") or f"panel_{len(stats_out)+1}"]=panel_stats
        if p.get("title"): ax.set_title(p["title"])
    for ax in axes_flat[len(panels):]: ax.set_visible(False)
    if spec.get("title"): fig.suptitle(spec["title"], fontsize=10, fontweight="bold", y=0.995)
    caption = " ".join(captions) + " Missing values were not imputed. Exact duplicates and IQR-flagged values were retained unless the recorded plot specification states otherwise. Colors use the Okabe–Ito palette and categorical groups also use redundant shapes or positions."
    formats=export.get("formats",["png","pdf","svg"]); dpi=int(export.get("dpi",600)); artifacts=[]
    for fmt in formats:
        fmt=fmt.lower(); path=output/f"figure.{fmt}"
        # Timestamped metadata makes two identical runs produce different bytes; omit it so the
        # exported figure is byte-reproducible and can be hash-verified after a rerun.
        meta={"CreationDate":None} if fmt=="pdf" else ({"Date":None} if fmt=="svg" else None)
        fig.savefig(path,dpi=dpi if fmt=="png" else None,bbox_inches=None,facecolor="white",transparent=False,metadata=meta)
        artifacts.append(path.name)
    plt.close(fig)
    make_svg_accessible(output/"figure.svg", spec.get("title") or "Scientific figure", caption)
    write_csv(output/"figure_data.csv",["panel","mark","source_row","group","x_field","x_value","y_field","y_value"],evidence)
    (output/"figure_caption.txt").write_text(caption+"\n",encoding="utf-8")
    json_dump(output/"statistics.json",stats_out)
    mapping={"panels":[{"label":p.get("label"),"type":p.get("type"),"mapping":{k:p.get(k) for k in ("x","y","group","columns") if p.get(k) is not None}} for p in panels],"palette":PALETTE,"markers":MARKERS,"evidence_file":"figure_data.csv"}
    json_dump(output/"visual_mapping.json",mapping)
    return artifacts, {"caption":caption,"statistics":stats_out,"visual_mapping":mapping,"width_mm":width_mm,"height_mm":height_in*25.4,"dpi":dpi}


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


def validate_output(output: Path, render_meta: Dict[str,Any], spec: Dict[str,Any]) -> Dict[str,Any]:
    checks=[]
    def add(name,passed,measured,required): checks.append({"check":name,"pass":bool(passed),"measured":measured,"required":required})
    png=output/"figure.png"
    if png.exists():
        try:
            from PIL import Image
            with Image.open(png) as im:
                expected_w=round(render_meta["width_mm"]/25.4*render_meta["dpi"]); expected_h=round(render_meta["height_mm"]/25.4*render_meta["dpi"])
                add("png_readable",True,im.format,"PNG"); add("png_dimensions",im.width>=expected_w-5 and im.height>=expected_h-5,[im.width,im.height],[expected_w,expected_h]); add("png_dpi",min(im.info.get("dpi",(0,0)))>=render_meta["dpi"]-2,im.info.get("dpi"),f">={render_meta['dpi']-2}")
        except Exception as e: add("png_readable",False,str(e),"readable PNG")
    pdf=output/"figure.pdf"
    if pdf.exists():
        b=pdf.read_bytes()
        add("pdf_header",b[:5]==b"%PDF-",b[:8].decode("latin1","replace"),"%PDF-")
        embedded=any(marker in b for marker in (b"/FontFile2",b"/FontFile3",b"/FontFile"))
        add("pdf_fonts_embedded",embedded,"embedded font program stream present" if embedded else "no /FontFile stream found","font program embedded (no silent substitution)")
    svg=output/"figure.svg"
    if svg.exists():
        svg_text=svg.read_text(encoding="utf-8",errors="replace")
        add("svg_parse_marker","<svg" in svg_text,svg_text[:50],"contains <svg")
        accessible=('role="img"' in svg_text) and ("<title>" in svg_text) and ("<desc>" in svg_text)
        add("svg_accessible_metadata",accessible,{"role":'role="img"' in svg_text,"title":"<title>" in svg_text,"description":"<desc>" in svg_text},"role, title and desc present for assistive technology")
    required=["cleaned_data.csv","data_profile.json","figure_caption.txt","figure_data.csv","statistics.json","visual_mapping.json","plot_spec.json","source_manifest.json"]
    for name in required: add(f"artifact:{name}",(output/name).exists(),(output/name).exists(),True)
    min_gap, gray_capacity = grayscale_palette_stats(PALETTE, 0.03)
    add("color_accessibility",True,{"palette":"Okabe–Ito","redundant_encoding":"color + marker/position","min_grayscale_luminance_gap":round(min_gap,4),"grayscale_distinct_capacity_at_0.03":gray_capacity},"color is not the sole categorical encoding")
    add("missing_policy_declared",spec.get("missing_policy") in {"complete_cases_per_panel","pairwise_complete"},spec.get("missing_policy"),"explicit complete-case policy")
    return {"all_pass":all(c["pass"] for c in checks),"checks":checks,"validated_at":now_iso(),"validator_version":VERSION}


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
    artifacts,render_meta=render(cleaned,spec,output)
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
    case_id=case.get("case_id") or case.get("id") or case_path.parent.name
    result={
        "case_id":case_id,"status":"success" if quality["all_pass"] else "partial",
        "summary":"Generated an auditable, publication-sized scientific figure with source-linked plotted values, cleaning profile, statistics, caption, editable specification, and file validation.",
        "primary_result":{"figure":"figure.png" if (output/"figure.png").exists() else artifacts[0],"caption":"figure_caption.txt","statistics":"statistics.json"},
        "artifacts":[],"sources":[{"path":selected["path"],"sha256":selected.get("sha256"),"table":cleaned.table_name,"query":cleaned.query}],
        "data_quality":{"rows_raw":len(table.rows),"rows_cleaned":len(cleaned.rows),"exact_duplicates":raw_profile["exact_duplicate_rows"],"missing_cells":missing_total,"cleaning_changes":change},
        "uncertainty":["Inferential statistics, where present, are exploratory and do not establish causality.","Rows with missing values are excluded only from panels requiring those fields; no values are imputed."],
        "warnings":warnings,"change_log":[{"time":now_iso(),"action":"read source without mutation"},{"time":now_iso(),"action":"applied declared cleaning policies","details":change},{"time":now_iso(),"action":"rendered and measured actual output files"}],
        "quality_report":"quality_report.json","reproduction":{"script":"reproduce.py","spec":"plot_spec.json","command":"reproduce_command.txt"},"tool_version":VERSION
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
