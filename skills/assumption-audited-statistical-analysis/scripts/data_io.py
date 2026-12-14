#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data_io -- dependency-free tabular readers and field profiling.

Reads the data formats a research case realistically ships (delimited text,
JSON arrays, JSONL, SQLite databases) and profiles every column without ever
executing a write statement.  Field type, unit, missingness and duplicate
structure are *measured*, then reported; nothing is coerced silently.

Standard library only (Python 3.9+).
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "missing", ".",
                  "-", "--", "?", "#n/a", "#value!"}
SUPPORTED_SUFFIXES = {".csv", ".tsv", ".tab", ".txt", ".json", ".jsonl",
                      ".ndjson", ".db", ".sqlite", ".sqlite3", ".sql"}

# Common unit suffixes we can lift off a header or a value.
_UNIT_ALIASES = {
    "mg": "mg", "g": "g", "kg": "kg", "ug": "ug", "µg": "ug", "ng": "ng",
    "ml": "mL", "l": "L", "mmol": "mmol", "umol": "umol", "mol": "mol",
    "mm": "mm", "cm": "cm", "m": "m", "nm": "nm", "km": "km",
    "s": "s", "sec": "s", "min": "min", "h": "h", "hr": "h", "day": "day",
    "c": "degC", "degc": "degC", "k": "K", "pa": "Pa", "kpa": "kPa",
    "mpa": "MPa", "gpa": "GPa", "n": "N", "kn": "kN", "j": "J", "kj": "kJ",
    "w": "W", "kw": "kW", "hz": "Hz", "khz": "kHz", "mhz": "MHz",
    "v": "V", "mv": "mV", "a": "A", "ma": "mA", "%": "%", "pct": "%",
    "percent": "%", "ratio": "ratio", "kg/m3": "kg/m3", "kg/m^3": "kg/m3",
    "g/cm3": "g/cm3", "years": "year", "year": "year", "yr": "year",
    "months": "month", "month": "month", "weeks": "week", "week": "week",
    "days": "day", "hours": "h", "minutes": "min", "seconds": "s",
}


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_missing(value):
    return value is None or (isinstance(value, str)
                             and value.strip().lower() in MISSING_TOKENS)


_NUM_RE = re.compile(
    r"^\s*[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?\s*$")

# A comma inside a number is only read as a thousands separator when the groups
# are exactly three digits ("1,234.5").  "3,1" is a decimal-comma value in a
# semicolon-delimited export, not 31, so it must stay unparsed (and be reported)
# instead of being silently multiplied by ten.
_GROUPED_RE = re.compile(
    r"^\s*[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?\s*$")


def ambiguous_numeric(value):
    """True when a value carries a comma that is not valid thousands grouping."""
    if is_missing(value) or isinstance(value, (int, float, bool)):
        return False
    text = str(value).strip()
    return "," in text and not _GROUPED_RE.match(text)


def to_float(value):
    if is_missing(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip()
    if "," in text:
        if not _GROUPED_RE.match(text):
            return None
        text = text.replace(",", "")
    if _NUM_RE.match(text):
        try:
            return float(text)
        except ValueError:
            return None
    return None


def to_number(value):
    """Numeric value of a cell that may carry an inline unit ("12.5 mg").

    ``to_float`` is deliberately strict: it is the rule the cleaning ledger uses
    and it must not silently accept an unparsed string.  Plotting and per-row
    rendering, however, need the same value the statistics already parsed, so
    this helper accepts ``to_float`` first and then a number plus unit suffix,
    and still returns ``None`` for a genuinely ambiguous string such as ``3,1``.
    """
    number = to_float(value)
    if number is not None:
        return number
    number, _unit = split_number_unit(value)
    return number


def split_number_unit(value):
    """Return ``(float, unit)`` when ``value`` is ``"12.5 mg"``-like.

    A purely numeric tail is part of the number, never a unit label: without
    this guard the last digit of a long decimal (``"42.27311808441355"``) is
    read as the unit ``"5"``, which truncates the value and invents a unit
    conflict in every purely numeric column.
    """
    if is_missing(value) or isinstance(value, (int, float)):
        return None, None
    text = str(value).strip()
    match = re.match(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µ/^0-9]+)$",
                     text)
    if not match:
        return None, None
    token = match.group(2)
    if token.isdigit():
        return to_float(text), None
    number = to_float(match.group(1))
    unit = canonical_unit(token)
    return number, unit


def canonical_unit(token):
    if token is None:
        return None
    text = str(token).strip().strip("()[]{}").strip()
    if not text:
        return None
    key = text.lower().replace(" ", "")
    return _UNIT_ALIASES.get(key, text)


def unit_from_header(header):
    """Lift a unit out of a header like ``strength (MPa)`` or ``dose_mg``."""
    if not header:
        return None
    match = re.search(r"[\(\[]\s*([^\)\]]+?)\s*[\)\]]\s*$", header)
    if match:
        return canonical_unit(match.group(1))
    match = re.match(r"^(.+?)[ _\-]\(?([A-Za-z%µ/^0-9]+)\)?$", header)
    if match:
        candidate = canonical_unit(match.group(2))
        if candidate is not None and candidate.lower() in _UNIT_ALIASES:
            return candidate
    return None


def parse_date(value):
    if is_missing(value):
        return None
    text = str(value).strip()
    for fmt in (None, "%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%m/%d/%Y", "%Y%m%d"):
        try:
            if fmt is None:
                return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.datetime.strptime(text, fmt)
        except (ValueError, TypeError):
            continue
    return None


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


class Table(object):
    def __init__(self, headers, rows, source, table_name=None, query=None,
                 comments=None):
        self.headers = [str(h) for h in headers]
        self.rows = [list(r) for r in rows]
        self.source = source
        self.table_name = table_name
        self.query = query
        # Non-tabular source lines ("# ..." provenance/units/operator notes) that
        # were removed before parsing.  Kept so the removal is reported, never
        # silent.
        self.comments = list(comments or [])

    def index(self):
        return {h: i for i, h in enumerate(self.headers)}

    def column(self, name):
        pos = self.headers.index(name)
        return [(row[pos] if pos < len(row) else None) for row in self.rows]

    def records(self):
        for row in self.rows:
            yield {h: (row[i] if i < len(row) else None)
                   for i, h in enumerate(self.headers)}

    @property
    def n_rows(self):
        return len(self.rows)


def _sniff_delimiter(path):
    try:
        sample = open(path, "r", encoding="utf-8-sig", errors="replace").read(8192)
    except OSError:
        return ","
    # Comment banners must not vote on the delimiter ("# meta, units: mg" would
    # otherwise advertise the wrong separator).
    lines = [line for line in sample.splitlines()
             if not line.lstrip().startswith("#")]
    if lines:
        sample = "\n".join(lines)
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except Exception:
        return "\t" if path.lower().endswith((".tsv", ".tab")) else ","


def _is_comment_cell(value):
    """True for a cell that marks its row as a source comment.

    ``#`` starts a comment unless it is immediately followed by digits only
    (``#1``, ``#42``), which is a record id rather than prose.
    """
    text = str(value).lstrip()
    if not text.startswith("#"):
        return False
    return not re.match(r"^#\d+$", text)


def _split_source_comments(rows):
    """Split parsed rows into ``(data_rows, comment_lines)``.

    A row is a source comment when its first cell carries a ``#`` comment marker,
    e.g. a provenance banner (``# UCI Concrete, snapshot 2024``), a units note or
    an operator note (``# rows 3-8 re-measured``).  Such a line is not tabular
    data: if it is left in place it becomes the header (and every declared
    column then "does not exist") or an extra observation.  Every removed line is
    returned so the caller can report it.

    Known limitation, documented rather than guessed at: a legitimate record id of
    the form ``#A12`` (hash plus non-digits) looks exactly like a comment marker
    and is treated as a comment.  ``#1``/``#42`` are kept as data.
    """
    if not rows:
        return rows, []
    data_rows, comments = [], []
    for row in rows:
        if row and _is_comment_cell(row[0]):
            text = " ".join(str(cell).strip() for cell in row if str(cell).strip())
            comments.append(text[:200])
            continue
        data_rows.append(row)
    return data_rows, comments


def read_delimited(path, delimiter=None):
    delim = delimiter or _sniff_delimiter(path)
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        rows = list(csv.reader(handle, delimiter=delim))
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    rows, comments = _split_source_comments(rows)
    if not rows:
        if comments:
            raise ValueError("delimited file holds only comment lines (%d): %s"
                             % (len(comments), path))
        raise ValueError("empty delimited file: %s" % path)
    width = max(len(r) for r in rows)
    first = rows[0]
    nonnumeric = sum(to_float(v) is None for v in first)
    header_like = (nonnumeric >= max(1, len(first) // 2)
                   and len(set(first)) == len(first))
    if header_like:
        headers, data = first, rows[1:]
    else:
        headers, data = ["column_%d" % (i + 1) for i in range(width)], rows
    headers = [(str(h).strip() or "column_%d" % (i + 1)) for i, h in enumerate(headers)]
    return Table(headers, data, path, comments=comments)


def read_json_table(path):
    if path.lower().endswith((".jsonl", ".ndjson")):
        values = [json.loads(line) for line in
                  open(path, "r", encoding="utf-8-sig").read().splitlines()
                  if line.strip()]
    else:
        values = json.loads(open(path, "r", encoding="utf-8-sig").read())
    if isinstance(values, dict):
        for key in ("data", "records", "rows", "items", "values", "observations"):
            if isinstance(values.get(key), list):
                values = values[key]
                break
        else:
            raise ValueError("JSON object has no tabular array (data/records/rows): %s" % path)
    if not isinstance(values, list) or not values:
        raise ValueError("JSON is not a non-empty tabular array: %s" % path)
    if all(isinstance(v, dict) for v in values):
        headers = []
        for record in values:
            for key in record:
                if str(key) not in headers:
                    headers.append(str(key))
        return Table(headers, [[r.get(h) for h in headers] for r in values], path)
    if all(isinstance(v, list) for v in values):
        width = max(len(v) for v in values)
        return Table(["column_%d" % (i + 1) for i in range(width)], values, path)
    raise ValueError("unsupported JSON table shape: %s" % path)


def sqlite_tables(path):
    con = sqlite3.connect(path)
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        out = []
        for name in names:
            qname = name.replace('"', '""')
            count = con.execute('SELECT COUNT(*) FROM "%s"' % qname).fetchone()[0]
            cols = [r[1] for r in con.execute('PRAGMA table_info("%s")' % qname)]
            out.append({"table": name, "rows": count, "columns": cols})
        return out
    finally:
        con.close()


def read_sqlite(path, table_name=None, query=None):
    con = sqlite3.connect(path)
    try:
        if query:
            stripped = re.sub(r"--.*?$|/\*.*?\*/", "", query, flags=re.M | re.S).strip()
            if not re.match(r"^(select|with)\b", stripped, flags=re.I):
                raise ValueError("only a single read-only SELECT/WITH query is allowed")
            if ";" in stripped.rstrip(";"):
                raise ValueError("multiple SQL statements are not allowed")
            cursor = con.execute(stripped.rstrip(";"))
            headers = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
            return Table(headers, rows, path, table_name=table_name, query=stripped)
        tables = sqlite_tables(path)
        if not tables:
            raise ValueError("database has no user tables: %s" % path)
        chosen = table_name or tables[0]["table"]
        if chosen not in [t["table"] for t in tables]:
            raise ValueError("table %r not in %s" % (chosen, [t["table"] for t in tables]))
        qname = chosen.replace('"', '""')
        cursor = con.execute('SELECT * FROM "%s"' % qname)
        headers = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
        return Table(headers, rows, path, table_name=chosen)
    finally:
        con.close()


def load_table(path, table_name=None, query=None, delimiter=None):
    lower = path.lower()
    if lower.endswith((".csv", ".tsv", ".tab", ".txt")):
        return read_delimited(path, delimiter)
    if lower.endswith((".json", ".jsonl", ".ndjson")):
        return read_json_table(path)
    if lower.endswith((".db", ".sqlite", ".sqlite3")):
        return read_sqlite(path, table_name, query)
    raise ValueError("unsupported data file: %s" % path)


# ---------------------------------------------------------------------------
# Field profiling
# ---------------------------------------------------------------------------


def profile_column(values):
    """Measure a column's type, unit, missingness and distinctness."""
    total = len(values)
    missing = sum(1 for v in values if is_missing(v))
    present = [v for v in values if not is_missing(v)]
    numeric = [to_float(v) for v in present]
    numeric_ok = [x for x in numeric if x is not None]
    suffixed = [split_number_unit(v) for v in present]
    suffixed_ok = [s for s in suffixed if s[0] is not None]
    dates = [parse_date(v) for v in present]
    date_ok = [d for d in dates if d is not None]

    units = {}
    for _, unit in suffixed_ok:
        if unit:
            units[unit] = units.get(unit, 0) + 1

    distinct = []
    seen = set()
    for v in present:
        key = str(v).strip()
        if key not in seen:
            seen.add(key)
            distinct.append(v)

    binary = len(seen) == 2
    all_integer = bool(numeric_ok) and all(abs(x - round(x)) < 1e-12 for x in numeric_ok)

    if present and len(numeric_ok) == len(present):
        kind = "integer" if all_integer else "number"
    elif present and len(date_ok) == len(present):
        kind = "date"
    elif present and len(suffixed_ok) == len(present):
        kind = "number_with_unit"
    elif not present:
        kind = "empty"
    elif binary:
        kind = "binary"
    else:
        kind = "text"

    profile = {
        "name": None,
        "n_total": total,
        "n_missing": missing,
        "missing_fraction": (missing / total) if total else None,
        "n_present": len(present),
        "n_distinct": len(distinct),
        "kind": kind,
        "all_integer": all_integer,
        "binary": binary,
        "units_seen": sorted(units),
        "unit_conflict": len(units) > 1,
        "values_as_text": bool(present) and len(numeric_ok) < len(present)
        and len(suffixed_ok) == len(present),
        "examples": [str(v) for v in present[:5]],
        "implicit_numeric": bool(suffixed_ok),
    }
    ambiguous = [str(v) for v in present if ambiguous_numeric(v)]
    if ambiguous:
        # "3,1" is neither a valid thousands group nor a dot decimal: it is
        # reported as an unparsed numeric-looking value instead of being coerced.
        profile["ambiguous_numeric_examples"] = ambiguous[:5]
        profile["n_ambiguous_numeric"] = len(ambiguous)
    if kind in ("number", "integer", "number_with_unit"):
        numbers = [x if x is not None else s[0]
                   for x, s in zip(numeric, suffixed)]
        numbers = [x for x in numbers if x is not None]
        if numbers:
            numbers_sorted = sorted(numbers)
            profile["min"] = numbers_sorted[0]
            profile["max"] = numbers_sorted[-1]
            profile["n_negative"] = sum(1 for x in numbers if x < 0)
            profile["n_zero"] = sum(1 for x in numbers if x == 0)
    return profile


def profile_table(table):
    profiles = []
    for name in table.headers:
        prof = profile_column(table.column(name))
        prof["name"] = name
        prof["unit_from_header"] = unit_from_header(name)
        profiles.append(prof)
    return profiles


def detect_exact_duplicates(table):
    """Count exact duplicate data rows (all columns identical)."""
    seen = set()
    duplicates = 0
    for row in table.rows:
        key = tuple("" if is_missing(v) else str(v).strip() for v in row)
        if key in seen:
            duplicates += 1
        else:
            seen.add(key)
    return {"n_duplicate_rows": duplicates,
            "n_unique_rows": table.n_rows - duplicates,
            "n_rows": table.n_rows}


def discover_data_files(input_dir, max_files=40):
    """List candidate data files, case metadata excluded and data first."""
    blocked = {"case.json", "config.json", "environment.json", "inspection.json",
               "spec.json", "result.json", "analysis_log.json", "manifest.json"}
    priority = {".csv": 0, ".tsv": 1, ".tab": 1, ".txt": 2, ".sqlite": 3,
                ".sqlite3": 3, ".db": 3, ".json": 4, ".jsonl": 5, ".ndjson": 5}
    found = []
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in ("work", "out",
                                                              "output", ".git",
                                                              "__pycache__"))
        for name in sorted(filenames):
            if name in blocked:
                continue
            lower = name.lower()
            if any(lower.endswith(s) for s in SUPPORTED_SUFFIXES):
                found.append(os.path.join(dirpath, name))
    found.sort(key=lambda p: (priority.get(os.path.splitext(p)[1].lower(), 9), p))
    return found[:max_files]
