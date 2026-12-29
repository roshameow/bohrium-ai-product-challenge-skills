#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""expio.py -- deterministic, standard-library-only readers for experiment outputs.

Supported inputs, all read without third-party packages:

    delimited text   .csv .tsv .txt .dat .asc .prn  (comma / tab / semicolon / pipe / space)
    spreadsheets     .xlsx (zip + XML: sharedStrings, inlineStr, numeric, boolean)
    MATLAB level 5   .mat  (miMATRIX numeric arrays, optionally zlib-compressed)
    JSON             .json (list of records, dict of records, or dict of arrays)
    everything else  classified as unsupported; the reason is recorded instead of guessing

Guiding rules (published in references/data-shapes.md):

* A ``#``-prefixed first cell marks a provenance/comment line; it is counted and
  skipped before the header is detected, never promoted to a header or a record.
* Numbers are parsed, never coerced: a comma is a thousands separator only in
  valid three-digit groups, so ``3,1`` stays unparsed instead of becoming 31.
* Units are read from the header (``Load (N)``, ``位移/mm``, ``stress [MPa]``) and
  the raw tokens are preserved so a unit conflict can be reported.
* Nothing here decides what the data *mean*; that is anomalies.py/curves.py.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import struct
import zlib
import zipfile
from xml.etree import ElementTree as ET

# --------------------------------------------------------------------------- #
# constants
# --------------------------------------------------------------------------- #

DELIMITED_EXT = {".csv", ".tsv", ".txt", ".dat", ".asc", ".prn", ".tab"}
SUPPORTED_EXT = DELIMITED_EXT | {".xlsx", ".xlsm", ".mat", ".json"}
BINARY_EXT = {".xls", ".xlsb", ".h5", ".hdf5", ".nc", ".png", ".jpg", ".jpeg",
              ".tif", ".tiff", ".pdf", ".docx", ".zip", ".gz", ".7z"}
MAT_MAGIC = b"MATLAB 5.0 MAT-file"
HDF5_MAGIC = b"\x89HDF\r\n\x1a\n"

NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
# European convention: 1.234,5  (dot groups of three, comma decimal). Only applied
# when the whole column is consistent with it, so '3,1' in a US-style column stays
# ambiguous and unparsed.
EURO_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+)$")
THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
UNIT_RE = re.compile(r"^(?P<name>.*?)\s*(?:[\(\[]\s*(?P<u1>[^\)\]]+?)\s*[\)\]]|/(?P<u2>[A-Za-z%°µμ]+))\s*$")
# units that may be written as an underscore suffix: load_N, displacement_mm, time_s
KNOWN_UNITS = {
    "n", "kn", "mn", "nn", "gf", "kgf", "lbf", "n_m", "nm2", "pa", "kpa", "mpa",
    "gpa", "bar", "mbar", "atm", "psi", "mm", "cm", "m", "um", "nm", "in", "inch",
    "s", "ms", "us", "ns", "min", "mins", "h", "hr", "d", "day", "days", "y", "year",
    "c", "degc", "k", "f", "degf", "a", "ma", "ua", "v", "mv", "kv", "ohm", "hz",
    "khz", "mhz", "rpm", "rad", "deg", "deg_c", "g", "mg", "ug", "ng", "pg",
    "kg", "mol", "mmol", "umol", "m", "molar", "l", "ml", "ul", "na", "ppm",
    "ppb", "pct", "percent", "j", "kj", "mj", "w", "kw", "mj_m2", "ev", "",
}
SUFFIX_UNIT_RE = re.compile(r"^(?P<name>.+?)_(?P<u>[A-Za-zµμ%]{1,6}(?:_?[A-Za-z0-9]{1,2})?)$")
# a unit token: letters, %, /, °, µ, digits in exponents such as m^2 or cm-1
UNIT_TOKEN_RE = re.compile(r"^[A-Za-zµμ°%][A-Za-zµμ°%0-9^\-/\.\s]*$")


# --------------------------------------------------------------------------- #
# primitives
# --------------------------------------------------------------------------- #

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_number(token) -> tuple:
    """Return (value, ok). Rejects ambiguous tokens instead of coercing them."""
    if token is None:
        return (None, False)
    if isinstance(token, bool):
        return (None, False)
    if isinstance(token, (int, float)):
        v = float(token)
        return (v, True) if math.isfinite(v) else (None, False)
    s = str(token).strip()
    if not s or s in {"NA", "N/A", "na", "n/a", "NaN", "nan", "-", "--", "null", "None", "ND", "nd"}:
        return (None, False)
    s = s.replace("\u2212", "-").replace("\u2013", "-")  # unicode minus / en dash
    if NUM_RE.match(s):
        return (float(s), True)
    if THOUSANDS_RE.match(s):
        return (float(s.replace(",", "")), True)
    # percentage / unit suffix kept out of the number on purpose
    return (None, False)


def split_unit(header: str) -> tuple:
    """Split 'Load (N)' / 'Load [N]' / 'displacement/mm' into (name, unit)."""
    if header is None:
        return ("", None)
    h = str(header).strip().strip('"')
    m = UNIT_RE.match(h)
    if m:
        unit = (m.group("u1") or m.group("u2") or "").strip()
        name = (m.group("name") or "").strip()
        if unit and name and UNIT_TOKEN_RE.match(unit) and len(unit) <= 24:
            return (name, unit)
    # underscore suffix, only when the token is a known unit (load_N, time_s)
    m2 = SUFFIX_UNIT_RE.match(h)
    if m2:
        u = m2.group("u").lower()
        if u in KNOWN_UNITS or u.replace("_", "") in KNOWN_UNITS:
            return (m2.group("name").strip(), m2.group("u"))
    return (h, None)


def effective_decimals(tokens) -> int:
    """Max number of decimal places seen in the raw numeric tokens (resolution)."""
    best = 0
    for t in tokens:
        v, ok = parse_number(t)
        if not ok:
            continue
        s = str(t).strip().replace("\u2212", "-")
        if "e" in s.lower():
            continue
        if "." in s:
            best = max(best, len(s.split(".")[1]))
    return best


def column_kind(values) -> str:
    """numeric | categorical | empty (ignoring blank and declared missing tokens)."""
    n_num = n_txt = 0
    for v in values:
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        _, ok = parse_number(v)
        if ok:
            n_num += 1
        else:
            n_txt += 1
    if n_num == 0 and n_txt == 0:
        return "empty"
    if n_num >= max(1, int(0.8 * (n_num + n_txt))):
        return "numeric"
    return "categorical"


def euro_number(token):
    s = str(token).strip().replace("\u2212", "-")
    if not EURO_RE.match(s):
        return (None, False)
    s = s.replace(".", "").replace(",", ".")
    v = float(s)
    return (v, True) if math.isfinite(v) else (None, False)


def column_uses_euro_decimal(tokens):
    """True only when every parseable-looking token follows the European convention."""
    candidates = [str(t).strip() for t in tokens
                  if t is not None and str(t).strip() and not parse_number(t)[1]]
    if not candidates:
        return False
    euro = [t for t in candidates if EURO_RE.match(t.replace("\u2212", "-"))]
    if not euro:
        return False
    # require at least one token with a comma decimal or both separators
    strong = [t for t in euro if ("," in t)]
    return len(euro) == len(candidates) and bool(strong)


def is_comment_line(cells) -> bool:
    if not cells:
        return False
    first = (cells[0] or "").strip()
    return first.startswith("#")


# --------------------------------------------------------------------------- #
# table container
# --------------------------------------------------------------------------- #

class Table(object):
    """One rectangular block of readings plus everything needed to cite a cell."""

    def __init__(self, name, file, sheet=None, header_row=1, columns=None,
                 rows=None, delimiter=None, encoding="utf-8", notes=None):
        self.name = name                    # stable identifier used in pointers
        self.file = file                    # path as given on the command line
        self.sheet = sheet                  # sheet name for workbooks, else None
        self.header_row = header_row        # 1-based row of the header in the sheet
        self.columns = list(columns or [])
        self.rows = list(rows or [])        # list of raw string lists
        self.delimiter = delimiter
        self.encoding = encoding
        self.notes = list(notes or [])
        self.comment_lines = 0
        self.comment_samples = []
        self.columns_units = {}
        self.columns_decimals = {}
        self.truncated = False
        self.euro_columns = set()
        self._distinct_cache = {}
        self._refresh_meta()

    # -- meta ------------------------------------------------------------- #
    def _refresh_meta(self):
        """Materialise each column once: the rules re-read columns many times, and
        rebuilding them from rows made large tables quadratic."""
        self.columns_units = {}
        self.columns_decimals = {}
        self.euro_columns = set()
        self._columns_raw = {}
        self._columns_num = {}
        self._columns_labels = {}
        self._distinct_cache = {}
        for i, name in enumerate(self.columns):
            raw = [r[i] if i < len(r) else "" for r in self.rows]
            self._columns_raw[i] = raw
            if column_uses_euro_decimal(raw):
                self.euro_columns.add(i)
            euro = i in self.euro_columns
            nums = []
            for token in raw:
                v, ok = parse_number(token)
                if not ok and euro:
                    v, ok = euro_number(token)
                nums.append(v if ok else None)
            self._columns_num[i] = nums
            self._columns_labels[i] = [str(v).strip() if v is not None else "" for v in raw]
            base, unit = split_unit(name)
            self.columns_units[i] = unit
            self.columns_decimals[i] = effective_decimals(raw)

    # -- access ----------------------------------------------------------- #
    @property
    def n_rows(self):
        return len(self.rows)

    @property
    def n_cols(self):
        return len(self.columns)

    def col_index(self, name):
        if isinstance(name, int):
            return name if 0 <= name < self.n_cols else None
        for i, c in enumerate(self.columns):
            if str(c).strip() == str(name).strip():
                return i
        low = str(name).strip().lower()
        for i, c in enumerate(self.columns):
            if str(c).strip().lower() == low:
                return i
        return None

    def numeric(self, idx):
        if idx in self._columns_num:
            return self._columns_num[idx]
        out = []
        for r in self.rows:
            v, ok = parse_number(r[idx]) if idx < len(r) else (None, False)
            out.append(v if ok else None)
        return out

    def raw(self, idx):
        if idx in self._columns_raw:
            return self._columns_raw[idx]
        return [r[idx] if idx < len(r) else "" for r in self.rows]

    def labels(self, idx):
        if idx in self._columns_labels:
            return self._columns_labels[idx]
        return [str(r[idx]).strip() if idx < len(r) and r[idx] is not None else ""
                for r in self.rows]

    def distinct(self, idx):
        cache = getattr(self, "_distinct_cache", None)
        if cache is None:
            cache = self._distinct_cache = {}
        if idx in cache:
            return cache[idx]
        seen, seen_set = [], set()
        for v in self.labels(idx):
            if v not in seen_set:
                seen_set.add(v)
                seen.append(v)
        cache[idx] = seen
        return seen

    def row_number(self, row_index):
        """1-based spreadsheet row for a 0-based data row."""
        physical = getattr(self, 'source_rows', None)
        if physical is not None and 0 <= row_index < len(physical):
            return physical[row_index]
        return self.header_row + 1 + row_index

    def pointer(self, row_index=None, column=None, row_span=None):
        p = {"file": self.file}
        if self.sheet is not None:
            p["sheet"] = self.sheet
        p["decimals"] = self.columns_decimals.get(
            self.col_index(column)) if column is not None else None
        if row_span:
            p["rows"] = [self.row_number(row_span[0]), self.row_number(row_span[1])]
        elif row_index is not None:
            p["rows"] = [self.row_number(row_index), self.row_number(row_index)]
        else:
            p["rows"] = [self.row_number(0), self.row_number(max(0, self.n_rows - 1))]
        if column is not None:
            ci = self.col_index(column) if not isinstance(column, int) else column
            p["column"] = self.columns[ci] if ci is not None and ci < self.n_cols else str(column)
            p["column_index"] = (ci + 1) if ci is not None else None
        return p

    def describe(self):
        return {"name": self.name, "file": self.file, "sheet": self.sheet,
                "header_row": self.header_row, "rows": self.n_rows, "columns": self.n_cols,
                "column_names": self.columns,
                "units": {self.columns[i]: self.columns_units.get(i) for i in range(self.n_cols)},
                "decimals": {self.columns[i]: self.columns_decimals.get(i) for i in range(self.n_cols)},
                "euro_decimal_columns": sorted(self.columns[i] for i in self.euro_columns),
                "comment_lines": self.comment_lines,
                "comment_samples": self.comment_samples[:5],
                "truncated": self.truncated,
                "notes": self.notes}


# --------------------------------------------------------------------------- #
# delimited text
# --------------------------------------------------------------------------- #

def _detect_delimiter(lines):
    sample = [ln for ln in lines[:40] if ln.strip()][:20]
    if not sample:
        return ","
    counts = {}
    for d in (",", "\t", ";", "|"):
        counts[d] = [ln.count(d) for ln in sample]
    best, best_score = ",", -1.0
    for d, cs in counts.items():
        nz = [c for c in cs if c > 0]
        if not nz:
            continue
        mode = max(set(nz), key=nz.count)
        agreement = sum(1 for c in nz if c == mode) / float(len(cs))
        score = mode * agreement
        if score > best_score:
            best, best_score = d, score
    if best_score <= 0:
        # whitespace-separated numeric columns
        first = sample[0]
        if re.match(r"^\s*[+-]?[\d.]", first) and len(re.split(r"\s+", first.strip())) > 1:
            return " "
    return best


def _split_line(line, delimiter):
    if delimiter == " ":
        return [c for c in re.split(r"\s+", line.strip()) if c != ""]
    if delimiter == ",":
        return _split_csv(line)
    return line.split(delimiter)


def _split_csv(line):
    out, cur, in_q = [], [], False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_q:
            if ch == '"':
                if i + 1 < len(line) and line[i + 1] == '"':
                    cur.append('"')
                    i += 1
                else:
                    in_q = False
            else:
                cur.append(ch)
        else:
            if ch == '"':
                in_q = True
            elif ch == ",":
                out.append("".join(cur))
                cur = []
            else:
                cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def read_delimited(path, max_rows=200000, name=None):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = None
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            encoding = enc
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("undecodable text file")
    lines = text.splitlines()
    delimiter = _detect_delimiter(lines)

    comments, header_cells, header_line_idx = [], None, 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        cells = _split_line(line, delimiter)
        if is_comment_line(cells):
            comments.append(line.strip())
            continue
        header_cells = cells
        header_line_idx = i
        break
    if not header_cells:
        raise ValueError("no header row found (file is empty or comments only)")

    # strip a trailing empty artefact of the delimiter, keep interior blanks
    while len(header_cells) > 1 and not str(header_cells[-1]).strip():
        header_cells.pop()
    columns = [str(c).strip() for c in header_cells]

    rows = []
    positions = []
    for physical, line in enumerate(lines[header_line_idx + 1:], start=header_line_idx+2):
        if not line.strip():
            continue
        cells = _split_line(line, delimiter)
        if is_comment_line(cells):
            comments.append(line.strip())
            continue
        if len(cells) < len(columns):
            cells = cells + [""] * (len(columns) - len(cells))
        elif len(cells) > len(columns):
            cells = cells[:len(columns)]
        positions.append(physical)
        rows.append([c.strip() for c in cells])
        if len(rows) >= max_rows:
            break

    tbl = Table(name=name or os.path.basename(path), file=path, sheet=None,
                header_row=header_line_idx + 1, columns=columns, rows=rows,
                delimiter=delimiter, encoding=encoding)
    tbl.source_rows = positions
    tbl.comment_lines = len(comments)
    tbl.comment_samples = comments[:5]
    tbl.truncated = len(rows) >= max_rows
    return [tbl]


# --------------------------------------------------------------------------- #
# xlsx (zip + XML, no third-party parser)
# --------------------------------------------------------------------------- #

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _col_letters_to_index(ref):
    letters = "".join(ch for ch in ref if ch.isalpha())
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch.upper()) - 64)
    return idx - 1


def _xlsx_sheet_paths(zf):
    """Return [(sheet_name, archive_path)] in workbook order without guessing."""
    names = zf.namelist()
    wb_path = "xl/workbook.xml"
    if wb_path not in names:
        # find any workbook.xml
        cands = [n for n in names if n.endswith("workbook.xml")]
        if not cands:
            raise ValueError("xlsx has no workbook.xml")
        wb_path = cands[0]
    wb = ET.fromstring(zf.read(wb_path))
    rid_map = {}
    rels_path = os.path.join(os.path.dirname(wb_path), "_rels", os.path.basename(wb_path) + ".rels").replace("\\", "/")
    if rels_path in names:
        rels = ET.fromstring(zf.read(rels_path))
        for rel in rels:
            rid = rel.get("Id")
            target = rel.get("Target") or ""
            if target.startswith("/"):
                target = target[1:]
            else:
                target = os.path.normpath(os.path.join(os.path.dirname(wb_path), target)).replace("\\", "/")
            rid_map[rid] = target
    out = []
    for sheet in wb.iter(NS_MAIN + "sheet"):
        name = sheet.get("name")
        rid = sheet.get(NS_REL + "id")
        path = rid_map.get(rid)
        if path and path in names:
            out.append((name, path))
    if not out:
        sheets = sorted([n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
                        key=lambda p: int(re.findall(r"(\d+)", p)[-1]))
        out = [("Sheet%d" % (i + 1), p) for i, p in enumerate(sheets)]
    return out


def _shared_strings(zf):
    path = "xl/sharedStrings.xml"
    if path not in zf.namelist():
        return []
    root = ET.fromstring(zf.read(path))
    out = []
    for si in root.iter(NS_MAIN + "si"):
        texts = [t.text or "" for t in si.iter(NS_MAIN + "t")]
        out.append("".join(texts))
    return out


def _cell_value(cell, shared):
    t = cell.get("t")
    v = cell.find(NS_MAIN + "v")
    if t == "inlineStr":
        is_el = cell.find(NS_MAIN + "is")
        if is_el is not None:
            return "".join(x.text or "" for x in is_el.iter(NS_MAIN + "t"))
        return ""
    if v is None or v.text is None:
        return ""
    raw = v.text
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return raw
    if t == "b":
        return "TRUE" if raw.strip() in {"1", "true"} else "FALSE"
    if t in {"str", "e"}:
        return raw
    return raw


def read_xlsx(path, max_rows=200000, name=None):
    tables = []
    with zipfile.ZipFile(path) as zf:
        shared = _shared_strings(zf)
        for sheet_name, sheet_path in _xlsx_sheet_paths(zf):
            root = ET.fromstring(zf.read(sheet_path))
            grid, sheet_rows = [], []
            for row in root.iter(NS_MAIN + "row"):
                # XLSX may omit any number of unused worksheet rows. Never
                # allocate the holes; retain the row number as a separate map.
                pos = int(row.get('r') or (sheet_rows[-1]+1 if sheet_rows else 1))
                if pos <= 0 or (sheet_rows and pos <= sheet_rows[-1]):
                    raise ValueError('worksheet rows are not in unique ascending order')
                sheet_rows.append(pos)
                cells = {}
                for cell in row.iter(NS_MAIN + "c"):
                    ref = cell.get("r") or ""
                    ci = _col_letters_to_index(ref) if ref else len(cells)
                    cells[ci] = _cell_value(cell, shared)
                if not cells:
                    grid.append([])
                    continue
                width = max(cells) + 1
                grid.append([cells.get(i, "") for i in range(width)])
            # trim trailing all-empty rows
            while grid and not any(str(c).strip() for c in grid[-1]):
                grid.pop()
            # find header: first non-comment row with >=2 non-empty cells
            header_idx, comments = None, []
            for i, row in enumerate(grid):
                if not any(str(c).strip() for c in row):
                    continue
                if is_comment_line(row):
                    comments.append(" ".join(str(c) for c in row if str(c).strip()).strip())
                    continue
                if len([c for c in row if str(c).strip()]) >= 2 or i == 0:
                    header_idx = i
                    break
            if header_idx is None:
                tables.append(Table(name="%s!%s" % (os.path.basename(path), sheet_name),
                                    file=path, sheet=sheet_name, header_row=1,
                                    columns=[], rows=[], notes=["sheet is empty"]))
                continue
            header = [str(c).strip() for c in grid[header_idx]]
            while len(header) > 1 and not header[-1]:
                header.pop()
            columns = header
            rows = []
            positions = []
            for index, row in enumerate(grid[header_idx + 1:], start=header_idx+1):
                if not any(str(c).strip() for c in row):
                    continue
                if is_comment_line(row):
                    comments.append(" ".join(str(c) for c in row if str(c).strip()).strip())
                    continue
                vals = [str(c).strip() for c in row[:len(columns)]]
                vals += [""] * (len(columns) - len(vals))
                positions.append(sheet_rows[index])
                rows.append(vals)
                if len(rows) >= max_rows:
                    break
            tbl = Table(name="%s!%s" % (os.path.basename(path), sheet_name),
                        file=path, sheet=sheet_name, header_row=sheet_rows[header_idx],
                        columns=columns, rows=rows, encoding="utf-8")
            tbl.source_rows = positions
            tbl.comment_lines = len(comments)
            tbl.comment_samples = comments[:5]
            tbl.truncated = len(rows) >= max_rows
            tables.append(tbl)
    if not tables:
        raise ValueError("workbook contains no readable sheet")
    return tables


# --------------------------------------------------------------------------- #
# MATLAB level-5 .mat (numeric arrays)
# --------------------------------------------------------------------------- #

MI_DTYPES = {
    1: ("b", 1), 2: ("B", 1), 3: ("h", 2), 4: ("H", 2), 5: ("i", 4), 6: ("I", 4),
    7: ("f", 4), 9: ("d", 8), 12: ("q", 8), 13: ("Q", 8),
}
MI_MATRIX = 14
MI_COMPRESSED = 15
MAT_CLASS_DOUBLE = 6


def _mat_elements(buf, endian, offset=0, depth=0):
    """Yield (type, payload, next_offset) for the level-5 element stream."""
    n = len(buf)
    while offset + 8 <= n:
        if endian == "<":
            first, second = struct.unpack_from("<II", buf, offset)
        else:
            first, second = struct.unpack_from(">II", buf, offset)
        offset += 8
        small = (first >> 16) & 0xFFFF
        dtype = first & 0xFFFF
        nbytes = second
        if small:
            # small data element: 4 payload bytes inside the tag
            nbytes = small
            payload = buf[offset - 4:offset - 4 + nbytes]
            offset += 4
        else:
            if offset + nbytes > n:
                return
            payload = buf[offset:offset + nbytes]
            offset += nbytes
            # 8-byte alignment
            pad = (-nbytes) % 8
            offset += pad
        yield (dtype, payload, offset)
        if depth > 4:
            return


def _mat_numeric_array(payload, endian):
    """Parse the payload of a miMATRIX of numeric class into (values, dims, name)."""
    sub = list(_mat_elements(payload, endian))
    if len(sub) < 3:
        return None
    flags_type, flags_payload, _ = sub[0]
    if len(flags_payload) < 8:
        return None
    if endian == "<":
        cls, _flags = struct.unpack_from("<II", flags_payload, 0)
    else:
        cls, _flags = struct.unpack_from(">II", flags_payload, 0)
    dims = []
    dt, dp, _ = sub[1]
    if dt in MI_DTYPES:
        fmt, size = MI_DTYPES[dt]
        count = len(dp) // size
        dims = list(struct.unpack_from(endian + fmt * count, dp, 0))
    name = ""
    idx = 2
    if sub[idx][0] in MI_DTYPES:
        fmt, size = MI_DTYPES[sub[idx][0]]
        raw_name = sub[idx][1]
        try:
            name = raw_name.decode("ascii", "ignore").strip("\x00")
        except Exception:
            name = ""
        idx += 1
    if not dims or any(d <= 0 for d in dims):
        return None
    total = 1
    for d in dims:
        total *= d
    if idx >= len(sub):
        return None
    data_type, data_payload, _ = sub[idx]
    if data_type not in MI_DTYPES:
        return None
    fmt, size = MI_DTYPES[data_type]
    count = min(total, len(data_payload) // size)
    values = list(struct.unpack_from(endian + fmt * count, data_payload, 0))
    if cls not in (MAT_CLASS_DOUBLE, 7, 8, 9, 10, 11, 12, 13):  # numeric classes only
        return None
    return (values, dims, name)


def read_mat(path, max_rows=200000, name=None):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(HDF5_MAGIC):
        raise ValueError("MATLAB v7.3 (HDF5) container: not readable with the "
                         "standard library; export the arrays as CSV instead")
    if not raw.startswith(MAT_MAGIC):
        raise ValueError("not a MATLAB level-5 file (bad magic header)")
    endian = "<" if raw[126:128] in (b"IM", b"") else ">"
    if raw[126:128] == b"IM":
        endian = "<"
    try:
        version = struct.unpack_from(endian + "H", raw, 124)[0]
    except struct.error:
        version = 0x0100
    arrays = []
    for dtype, payload, _nxt in _mat_elements(raw, endian, 128):
        buf = payload
        if dtype == MI_COMPRESSED:
            try:
                buf = zlib.decompress(payload)
            except zlib.error:
                continue
            inner = list(_mat_elements(buf, endian))
            if inner:
                dtype, buf, _ = inner[0]
            else:
                # some writers compress the bare miMATRIX payload without its tag
                dtype = MI_MATRIX
        if dtype != MI_MATRIX:
            continue
        parsed = _mat_numeric_array(buf, endian)
        if parsed:
            arrays.append(parsed)
    if not arrays:
        raise ValueError("no numeric miMATRIX array found in the .mat container")

    tables = []
    for values, dims, arr_name in arrays:
        safe = re.sub(r"[^A-Za-z0-9_.\-]+", "_", arr_name or "array")
        if len(dims) == 2 and dims[1] == 2 and dims[0] > 1:
            cols = ["column_1", "column_2"]
            rows = []
            for i in range(min(dims[0], max_rows)):
                rows.append([_fmt(values[i]), _fmt(values[dims[0] + i])])
            tables.append(Table(name="%s!%s" % (os.path.basename(path), safe), file=path,
                                sheet=safe, header_row=0, columns=cols, rows=rows,
                                notes=["MATLAB array %s, dims %s" % (arr_name, dims)]))
        elif len(dims) == 2 and dims[0] >= 2:
            cols = ["%s_%d" % (safe, j + 1) for j in range(min(dims[1], 400))]
            rows = []
            for i in range(min(dims[0], max_rows)):
                rows.append([_fmt(values[i + j * dims[0]]) for j in range(len(cols))])
            tables.append(Table(name="%s!%s" % (os.path.basename(path), safe), file=path,
                                sheet=safe, header_row=0, columns=cols, rows=rows,
                                notes=["MATLAB array %s, dims %s" % (arr_name, dims)]))
        else:
            cols = ["index", "value"]
            rows = [[str(i + 1), _fmt(v)] for i, v in enumerate(values[:max_rows])]
            tables.append(Table(name="%s!%s" % (os.path.basename(path), safe), file=path,
                                sheet=safe, header_row=0, columns=cols, rows=rows,
                                notes=["MATLAB array %s flattened, dims %s" % (arr_name, dims)]))
    return tables


def _fmt(v):
    """Round-trip a float without inventing precision."""
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return "%d" % int(v)
        return repr(v)
    return str(v)


# --------------------------------------------------------------------------- #
# JSON tables
# --------------------------------------------------------------------------- #

def read_json_tables(path, max_rows=200000, name=None):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        data = json.load(fh)
    tables = []

    def numeric_key_order(keys):
        def key(k):
            try:
                return (0, float(k))
            except Exception:
                return (1, str(k))
        return sorted(keys, key=key)

    if isinstance(data, list) and data and isinstance(data[0], dict):
        cols = []
        for rec in data:
            for k in rec:
                if k not in cols:
                    cols.append(k)
        rows = [[_fmt(rec.get(c, "")) if not isinstance(rec.get(c), (list, dict))
                 else json.dumps(rec.get(c), ensure_ascii=False, sort_keys=True) for c in cols]
                for rec in data[:max_rows]]
        tables.append(Table(name=name or os.path.basename(path), file=path, sheet=None,
                            header_row=0, columns=cols, rows=rows))
    elif isinstance(data, dict):
        dict_lists = {k: v for k, v in data.items()
                      if isinstance(v, list) and v and not isinstance(v[0], (dict, list))}
        dict_records = {k: v for k, v in data.items()
                        if isinstance(v, list) and v and isinstance(v[0], dict)}
        if len(dict_lists) >= 1 and dict_records:
            base = max(dict_records.items(), key=lambda kv: len(kv[1]))
            recs = base[1]
            cols = []
            for rec in recs:
                for k in rec:
                    if k not in cols:
                        cols.append(k)
            rows = [[_fmt(rec.get(c, "")) for c in cols] for rec in recs[:max_rows]]
            tables.append(Table(name="%s!%s" % (name or os.path.basename(path), base[0]),
                                file=path, sheet=base[0], header_row=0,
                                columns=cols, rows=rows))
        if dict_lists:
            lens = {k: len(v) for k, v in dict_lists.items()}
            n = max(lens.values())
            cols = ["index"] + list(dict_lists.keys())
            rows = []
            for i in range(min(n, max_rows)):
                rows.append([str(i + 1)] + [_fmt(dict_lists[k][i]) if i < lens[k] else ""
                                            for k in dict_lists])
            tables.append(Table(name="%s!columns" % (name or os.path.basename(path)),
                                file=path, sheet="columns", header_row=0,
                                columns=cols, rows=rows))
        for k, v in dict_records.items():
            cols = []
            for rec in v:
                for kk in rec:
                    if kk not in cols:
                        cols.append(kk)
            rows = [[_fmt(rec.get(c, "")) for c in cols] for rec in v[:max_rows]]
            tables.append(Table(name="%s!%s" % (name or os.path.basename(path), k),
                                file=path, sheet=k, header_row=0, columns=cols, rows=rows))
    if not tables:
        raise ValueError("JSON file holds no tabular structure")
    return tables


# --------------------------------------------------------------------------- #
# discovery
# --------------------------------------------------------------------------- #

def read_any(path, max_rows=200000):
    """Return (tables, error_string_or_None). Never raises for content reasons."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in DELIMITED_EXT:
            return read_delimited(path, max_rows), None
        if ext in {".xlsx", ".xlsm"}:
            return read_xlsx(path, max_rows), None
        if ext == ".mat":
            return read_mat(path, max_rows), None
        if ext == ".json":
            return read_json_tables(path, max_rows), None
        if ext in BINARY_EXT:
            return [], "unsupported_binary(%s)" % ext
        # unknown extension: try delimited text if it decodes
        try:
            with open(path, "rb") as fh:
                head = fh.read(4096)
            head.decode("utf-8")
            if b"\x00" in head:
                return [], "unsupported_binary(no_text)"
            return read_delimited(path, max_rows), None
        except Exception as exc:
            return [], "unreadable(%s)" % type(exc).__name__
    except Exception as exc:  # content-level failure, reported not raised
        return [], "%s: %s" % (type(exc).__name__, str(exc)[:180])


def discover(input_dir, skip_names=("case.json", "task.md", "resources.yaml",
                                    "environment.yaml", "README.md", "manifest.json")):
    """Walk the input tree; return (data_files, skipped) with reasons."""
    data_files, skipped = [], []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fn in sorted(files):
            if fn.startswith("."):
                continue
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, input_dir)
            ext = os.path.splitext(fn)[1].lower()
            if fn in skip_names:
                skipped.append({"file": rel, "reason": "case metadata, not data"})
                continue
            if ext in {".md", ".yaml", ".yml", ".tex", ".py", ".r", ".m"}:
                skipped.append({"file": rel, "reason": "annotation/script, not data"})
                continue
            if ext in SUPPORTED_EXT or ext in BINARY_EXT or ext == "":
                data_files.append({"file": path, "rel": rel, "ext": ext,
                                   "bytes": os.path.getsize(path),
                                   "sha256": sha256_file(path)})
            else:
                skipped.append({"file": rel, "reason": "unknown extension %s" % ext})
    return data_files, skipped


def load_tables(input_dir, max_rows=200000, max_files=400):
    """Load every readable table once; record per-file status honestly."""
    files, skipped = discover(input_dir)
    tables, file_reports = [], []
    for i, f in enumerate(files[:max_files]):
        loaded, err = read_any(f["file"], max_rows)
        file_reports.append({"file": f["rel"], "bytes": f["bytes"], "sha256": f["sha256"],
                             "tables": len(loaded), "read": err is None,
                             "reason": err})
        for t in loaded:
            t.file = f["rel"]
            tables.append(t)
    for f in files[max_files:]:
        skipped.append({"file": f["rel"], "reason": "file budget exhausted"})
    return tables, file_reports, skipped
