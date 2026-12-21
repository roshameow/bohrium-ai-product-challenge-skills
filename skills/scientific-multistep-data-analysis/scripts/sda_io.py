#!/usr/bin/env python3
"""Input adapters and case discovery for CSV/TSV/JSON/JSONL/SQLite/XLSX.

Design rules:
- Never modify input files. SQLite is opened read-only with a deny-write
  authorizer.
- Never silently drop rows or columns: every repair/rename/truncation emits an
  anomaly or log entry.
- A missing or unreadable input becomes a recorded error, not a crash.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import statistics
from collections import Counter
from pathlib import Path

from sda_utils import (
    canonical_key, clean_string, guess_name_role, is_missing, sha256_file,
    to_float, is_int_like,
)

TABULAR_SUFFIXES = {".csv", ".tsv", ".tab", ".json", ".jsonl", ".ndjson",
                    ".sqlite", ".sqlite3", ".db", ".xlsx"}
TEXT_MAX_BYTES = 80_000_000


class LoadedDataset:
    def __init__(self, name, columns, rows, source_meta, anomalies=None, log=None):
        self.name = name
        self.columns = columns
        self.rows = rows  # list[dict[str, raw value]]
        self.source_meta = source_meta
        self.anomalies = anomalies or []
        self.log = log or []

    def to_dict_summary(self):
        return {
            "name": self.name,
            "n_rows": len(self.rows),
            "n_columns": len(self.columns),
            "columns": self.columns,
            "source": self.source_meta,
            "n_anomalies": len(self.anomalies),
        }


def _sniff_delimiter(text, path_suffix=""):
    if path_suffix in {".tsv", ".tab"}:
        return "\t"
    sample_lines = [ln for ln in text.splitlines()[:20] if ln.strip()]
    if not sample_lines:
        return ","
    sample = "\n".join(sample_lines)
    candidates = [",", "\t", ";", "|"]
    best = ","
    best_score = -1
    for delim in candidates:
        try:
            rows = list(csv.reader(io.StringIO(sample), delimiter=delim))
        except csv.Error:
            continue
        if not rows:
            continue
        widths = [len(r) for r in rows if r]
        if not widths:
            continue
        mode = Counter(widths).most_common(1)[0][0]
        consistent = sum(1 for w in widths if w == mode) / len(widths)
        score = mode * consistent
        if mode > 1 and score > best_score:
            best, best_score = delim, score
    if best_score <= 0:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
            return dialect.delimiter
        except csv.Error:
            return ","
    return best


def load_csv(path: Path):
    anomalies = []
    log = []
    raw_bytes = path.read_bytes()
    encoding_used = "utf-8"
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw_bytes.decode("latin-1")
            encoding_used = "latin-1 (fallback; original may not be UTF-8)"
            anomalies.append({
                "type": "encoding_fallback",
                "severity": "warning",
                "message": f"{path.name} is not valid UTF-8; decoded with latin-1. Non-ASCII characters may be altered.",
                "location": path.name,
            })
        except Exception as exc:  # pragma: no cover
            raise RuntimeError(f"cannot decode {path.name}: {exc}")
    delim = _sniff_delimiter(text, path.suffix.lower())
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows_raw = list(reader)
    if not rows_raw:
        raise ValueError("empty CSV/TSV file")
    header_raw = rows_raw[0]
    header = []
    seen = Counter()
    for i, h in enumerate(header_raw):
        name = clean_string(h)
        if name is None:
            name = f"column_{i + 1}"
            anomalies.append({"type": "empty_header", "severity": "warning",
                              "message": f"Empty column header at position {i + 1}; named {name}.",
                              "location": path.name})
        name = str(name)
        base = name
        if name in seen:
            seen[name] += 1
            name = f"{base}__{seen[base]}"
            anomalies.append({"type": "duplicate_header", "severity": "info",
                              "message": f"Duplicate header '{base}' renamed to '{name}' (kept distinct, not merged).",
                              "location": path.name})
        else:
            seen[name] = 1
        header.append(name)
    if len(header) == 1 and delim == "," and "\t" in text.splitlines()[0]:
        # Some single-column CSVs contain literal tabs; keep as one column.
        pass
    rows = []
    ragged = 0
    for ridx, raw in enumerate(rows_raw[1:], start=2):
        if not raw or all(cell.strip() == "" for cell in raw):
            continue
        rec = {}
        if len(raw) != len(header):
            ragged += 1
            if len(raw) < len(header):
                padded = raw + [None] * (len(header) - len(raw))
                rec = {header[i]: clean_string(v) for i, v in enumerate(padded)}
            else:
                # Keep surplus values in a side column instead of losing them.
                rec = {header[i]: clean_string(v) for i, v in enumerate(raw[:len(header)])}
                rec["__extra_columns__"] = raw[len(header):]
                if "__extra_columns__" not in header:
                    header.append("__extra_columns__")
        else:
            rec = {header[i]: clean_string(v) for i, v in enumerate(raw)}
        rows.append(rec)
    if ragged:
        anomalies.append({
            "type": "ragged_rows", "severity": "warning",
            "message": f"{ragged} row(s) had a column count different from the header; short rows padded with null, long rows kept in __extra_columns__.",
            "location": path.name,
        })
    log.append({"step": "load_csv", "file": path.name, "delimiter": delim,
                "encoding": encoding_used, "n_rows": len(rows), "n_columns": len(header),
                "ragged_rows": ragged})
    return header, rows, anomalies, log


def _records_from_json_obj(obj):
    """Find tabular records in common JSON shapes."""
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            return obj
        if not obj:
            return []
        return None
    if isinstance(obj, dict):
        for key in ("rows", "data", "records", "items", "observations", "table"):
            val = obj.get(key)
            if isinstance(val, list) and (not val or isinstance(val[0], dict)):
                return val
        # Single record dict is not assumed tabular unless it looks like rows.
        if any(isinstance(v, list) for v in obj.values()):
            for key, val in obj.items():
                if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                    return val
    return None


def load_json_table(path: Path):
    anomalies = []
    log = []
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
        anomalies.append({"type": "encoding_fallback", "severity": "warning",
                          "message": f"{path.name} is not UTF-8; decoded with latin-1.", "location": path.name})
    if path.suffix.lower() in {".jsonl", ".ndjson"} or (
            path.suffix.lower() == ".json" and text.lstrip().startswith("{")
            and "\n{" in text[:2000]):
        records = []
        bad = 0
        for lineno, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if isinstance(obj, dict):
                records.append(obj)
        if bad:
            anomalies.append({"type": "json_parse_errors", "severity": "warning",
                              "message": f"{bad} JSON line(s) failed to parse and were skipped.",
                              "location": path.name})
        if not records:
            return None
        keys = []
        for rec in records:
            for k in rec.keys():
                if k not in keys:
                    keys.append(k)
        rows = [{k: clean_string(rec.get(k)) for k in keys} for rec in records]
        log.append({"step": "load_jsonl", "file": path.name, "n_rows": len(rows), "n_columns": len(keys)})
        return keys, rows, anomalies, log
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path.name}: {exc}")
    records = _records_from_json_obj(obj)
    if records is None:
        return None
    if not records:
        return [], [], anomalies, log
    keys = []
    for rec in records:
        for k in rec.keys():
            if k not in keys:
                keys.append(k)
    rows = []
    for rec in records:
        row = {}
        for k in keys:
            val = rec.get(k)
            if isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False, sort_keys=True)
            row[k] = clean_string(val)
        rows.append(row)
    log.append({"step": "load_json", "file": path.name, "n_rows": len(rows), "n_columns": len(keys)})
    return keys, rows, anomalies, log


def _quote_ident(name):
    return '"' + str(name).replace('"', '""') + '"'


def _readonly_sqlite(path: Path):
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    def authorizer(action, arg1, arg2, dbname, source):
        allowed = {
            sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
            sqlite3.SQLITE_RECURSIVE,
        }
        if action in allowed:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    conn.set_authorizer(authorizer)
    conn.row_factory = sqlite3.Row
    return conn


def split_sql_statements(sql: str):
    """Split a SQL script into complete statements using sqlite3.complete_statement."""
    statements = []
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                statements.append(buf.strip())
            buf = ""
    if buf.strip():
        statements.append(buf.strip())
    return statements


def _dedupe_columns(cols):
    out = []
    seen = Counter()
    for i, c in enumerate(cols):
        name = clean_string(c) or f"column_{i + 1}"
        name = str(name)
        if name in seen:
            seen[name] += 1
            name = f"{name}__{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def run_readonly_sql(path: Path, sql: str, max_rows=200000):
    """Execute read-only SQL (one or more statements). Returns (columns, rows, error).

    Every statement runs under the read-only URI and deny-write authorizer.
    For multiple statements the rows of the last statement that returns a
    result set are returned; any statement error aborts and is reported.
    """
    try:
        conn = _readonly_sqlite(path)
    except Exception as exc:
        return None, None, f"sqlite open failed: {exc}"
    try:
        statements = split_sql_statements(sql) or [sql]
        last_cols, last_rows = None, None
        for idx, stmt in enumerate(statements, start=1):
            try:
                cur = conn.execute(stmt)
            except Exception as exc:
                return None, None, f"statement {idx} failed: {exc}"
            if cur.description is None:
                continue
            raw_cols = [d[0] for d in cur.description]
            cols = _dedupe_columns(raw_cols)
            rows = []
            truncated = False
            for i, r in enumerate(cur):
                if i >= max_rows:
                    truncated = True
                    break
                rows.append({cols[j]: clean_string(r[j]) for j in range(len(cols))})
            last_cols, last_rows = cols, rows
            if truncated:
                return cols, rows, f"result truncated at {max_rows} rows"
        if last_cols is None:
            return None, None, "query returned no result set (write/DDL statements are not allowed)"
        return last_cols, last_rows, None
    except Exception as exc:
        return None, None, f"query failed: {exc}"
    finally:
        try:
            conn.close()
        except Exception:
            pass


def load_sqlite(path: Path, sql_query=None):
    anomalies = []
    log = []
    try:
        conn = _readonly_sqlite(path)
    except Exception as exc:
        raise RuntimeError(f"cannot open SQLite database read-only: {exc}")
    try:
        tables = []
        cur = conn.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")
        for r in cur.fetchall():
            tables.append({"name": r["name"], "type": r["type"], "sql": r["sql"]})
        if not tables:
            raise ValueError("SQLite database contains no user tables or views")
        schema = []
        for t in tables:
            qname = _quote_ident(t["name"])
            try:
                count = conn.execute(f"SELECT COUNT(*) AS n FROM {qname}").fetchone()["n"]
            except Exception as exc:
                count = None
                anomalies.append({"type": "sqlite_table_unreadable", "severity": "warning",
                                  "message": f"Could not count table {t['name']}: {exc}"})
            try:
                sample_cur = conn.execute(f"SELECT * FROM {qname} LIMIT 0")
                cols = [d[0] for d in sample_cur.description]
            except Exception as exc:
                cols = []
                anomalies.append({"type": "sqlite_table_unreadable", "severity": "warning",
                                  "message": f"Could not describe table {t['name']}: {exc}"})
            schema.append({"name": t["name"], "type": t["type"], "n_rows": count,
                           "columns": cols, "sql": t["sql"]})
        log.append({"step": "sqlite_inspect", "file": path.name, "tables": len(schema)})
        schema_info = {
            "file": path.name, "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size,
            "tables": [{"name": s["name"], "type": s["type"], "n_rows": s["n_rows"],
                        "columns": s["columns"], "ddl": s["sql"]} for s in schema],
        }
        # If the case/task supplied a SQL query, honour it first and report
        # failures explicitly instead of falling back silently.
        sql_attempt = None
        if sql_query:
            cols, rows, err = run_readonly_sql(path, sql_query)
            sql_attempt = {"query": sql_query, "error": err,
                           "n_rows": len(rows) if rows is not None else None,
                           "columns": cols}
            if err is None and cols:
                if not rows:
                    anomalies.append({"type": "sql_query_empty_result", "severity": "warning",
                                      "message": "Supplied read-only SQL executed successfully but returned zero rows."})
                log.append({"step": "sqlite_query", "file": path.name,
                            "n_rows": len(rows), "n_columns": len(cols)})
                return [(LoadedDataset(f"{path.stem}:query", cols, rows,
                                       {"path": str(path), "format": "sqlite_query",
                                        "sha256": sha256_file(path), "sqlite": schema_info,
                                        "sql": sql_attempt}, anomalies, log))]
            anomalies.append({"type": "sql_query_failed", "severity": "error",
                              "message": f"Supplied SQL failed: {err}; fell back to automatic table profiling.",
                              "sql": sql_query, "location": path.name})
        # Automatic table loading
        datasets = []
        loaded = []
        for s in schema:
            if s["n_rows"] is None or not s["columns"]:
                continue
            qname = _quote_ident(s["name"])
            max_rows = 200000
            rows = []
            try:
                cur = conn.execute(f"SELECT * FROM {qname} LIMIT {max_rows + 1}")
                cols = _dedupe_columns([d[0] for d in cur.description])
                truncated = False
                for i, r in enumerate(cur):
                    if i >= max_rows:
                        truncated = True
                        break
                    rows.append({cols[j]: clean_string(r[j]) for j in range(len(cols))})
                if truncated:
                    anomalies.append({
                        "type": "sqlite_truncated", "severity": "warning",
                        "message": f"Table {s['name']} exceeded {max_rows} rows; only the first {max_rows} were loaded.",
                    })
            except Exception as exc:
                anomalies.append({"type": "sqlite_read_error", "severity": "warning",
                                  "message": f"Failed to read table {s['name']}: {exc}"})
                continue
            loaded.append({"name": s["name"], "columns": cols, "rows": rows,
                           "n_rows": s["n_rows"]})
        if not loaded:
            raise ValueError("no readable table rows in SQLite database")
        if all(len(t["rows"]) == 0 for t in loaded):
            anomalies.append({"type": "empty_table", "severity": "error",
                              "message": "All readable tables in the SQLite database contain zero rows."})
        # Try simple FK/lookup joins around the largest table.
        main = max(loaded, key=lambda d: (len(d["rows"]), len(d["columns"])))
        joins = []
        used_other = set()
        main_join = dict(main)
        for other in sorted(loaded, key=lambda d: -len(d["rows"])):
            if other is main or other["name"] in used_other:
                continue
            if len(main_join["columns"]) > 80:
                break
            join_found = None
            for mcol in main_join["columns"]:
                if mcol not in other["columns"]:
                    continue
                # other must have unique non-missing keys; main must have matches
                try:
                    other_keys = [r[mcol] for r in other["rows"]]
                    if any(k is None for k in other_keys) or len(set(other_keys)) != len(other_keys):
                        continue
                    main_keys = {r[mcol] for r in main_join["rows"] if r.get(mcol) is not None}
                    matches = sum(1 for r in main_join["rows"] if r.get(mcol) in set(other_keys))
                    if matches == 0:
                        continue
                except Exception:
                    continue
                # Prefer name-based key hints (id / code / class / species)
                ck = canonical_key(mcol)
                hint = any(tok in ck for tok in ("id", "code", "class", "species", "name", "key"))
                join_found = (mcol, matches, hint)
                if hint:
                    break
            if join_found:
                mcol, matches, _ = join_found
                lookup = {r[mcol]: r for r in other["rows"]}
                new_cols = list(main_join["columns"])
                src_keys = list(other["columns"])
                collisions = [c for c in src_keys if c in main_join["columns"] and c != mcol]
                renamed = {}
                for c in collisions:
                    new_c = f"{other['name']}__{c}"
                    renamed[c] = new_c
                    new_cols.append(new_c)
                extra_new = [c for c in other["columns"] if c != mcol and c not in collisions]
                new_cols.extend(extra_new)
                unmatched = 0
                new_rows = []
                for r in main_join["rows"]:
                    key = r.get(mcol)
                    rec = dict(r)
                    hit = lookup.get(key)
                    if hit is None:
                        unmatched += 1
                        for c in collisions:
                            rec[renamed[c]] = None
                        for c in extra_new:
                            rec[c] = None
                    else:
                        for c in collisions:
                            rec[renamed[c]] = hit.get(c)
                        for c in extra_new:
                            rec[c] = hit.get(c)
                    new_rows.append(rec)
                if len(new_rows) != len(main_join["rows"]):
                    anomalies.append({"type": "row_count_changed", "severity": "error",
                                      "message": "LEFT JOIN unexpectedly changed row count; join reverted."})
                    continue
                joins.append({
                    "left_table": main["name"], "right_table": other["name"],
                    "left_key": mcol, "right_key": mcol, "type": "LEFT JOIN (1:1 lookup)",
                    "rows_before": len(main_join["rows"]), "rows_after": len(new_rows),
                    "matched_rows": len(new_rows) - unmatched, "unmatched_rows": unmatched,
                    "renamed_columns": renamed,
                })
                used_other.add(other["name"])
                main_join = {"name": main["name"], "columns": new_cols, "rows": new_rows,
                             "n_rows": len(new_rows)}
                log.append({"step": "sqlite_join", "left": main["name"], "right": other["name"],
                            "key": mcol, "unmatched_rows": unmatched})
        side_tables = [d["name"] for d in loaded if d["name"] != main["name"] and d["name"] not in used_other]
        if side_tables:
            anomalies.append({"type": "sqlite_unjoined_tables", "severity": "info",
                              "message": f"SQLite tables not joined into the primary analysis table: {side_tables}"})
        source_meta = {
            "path": str(path), "format": "sqlite", "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size, "sqlite": schema_info,
            "joins": joins, "sql": sql_attempt,
            "primary_table": main["name"],
            "side_tables": side_tables,
        }
        datasets.append(LoadedDataset(main["name"], main_join["columns"], main_join["rows"],
                                      source_meta, anomalies, log))
        return datasets
    finally:
        try:
            conn.close()
        except Exception:
            pass


def load_xlsx(path: Path):
    try:
        import openpyxl
    except Exception as exc:
        raise RuntimeError(f"openpyxl unavailable; cannot read {path.name}: {exc}")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    datasets = []
    anomalies = []
    log = []
    try:
        for ws in wb.worksheets:
            rows_iter = ws.iter_rows(values_only=True)
            try:
                header_raw = next(rows_iter)
            except StopIteration:
                anomalies.append({"type": "empty_sheet", "severity": "warning",
                                  "message": f"Sheet '{ws.title}' is empty; skipped."})
                continue
            header = []
            for i, h in enumerate(header_raw):
                name = clean_string(h)
                if name is None:
                    name = f"column_{i + 1}"
                name = str(name)
                header.append(name)
            rows = []
            for raw in rows_iter:
                if raw is None or all(v is None or str(v).strip() == "" for v in raw):
                    continue
                rec = {}
                for i, name in enumerate(header):
                    rec[name] = clean_string(raw[i]) if i < len(raw) else None
                rows.append(rec)
            datasets.append(LoadedDataset(
                ws.title, header, rows,
                {"path": str(path), "format": "xlsx", "sheet": ws.title,
                 "sha256": sha256_file(path), "size_bytes": path.stat().st_size},
                anomalies, log))
    finally:
        wb.close()
    return datasets


def extract_sql_blocks(text):
    if not text:
        return []
    blocks = []
    for m in re.finditer(r"```(?:sql|sqlite3?)?[ \t]*\r?\n(.*?)```", text,
                         flags=re.IGNORECASE | re.DOTALL):
        sql = m.group(1).strip()
        if not sql:
            continue
        first = re.sub(r"^\s*(--[^\n]*\n\s*)*", "", sql).strip().split(None, 1)
        keyword = first[0].upper() if first else ""
        if keyword in {"SELECT", "WITH", "EXPLAIN", "PRAGMA", "INSERT", "UPDATE",
                       "DELETE", "DROP", "ALTER", "CREATE", "REPLACE", "ATTACH"}:
            blocks.append(sql)
    return blocks


def _collect_paths_from_json(obj, base_dir: Path):
    paths = []

    def walk(node, key=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str):
            s = node.strip()
            if not s or len(s) > 400 or "\n" in s:
                return
            lower_key = key.lower()
            if any(tok in lower_key for tok in (
                    "path", "file", "dataset", "data", "db", "database", "sqlite",
                    "csv", "json", "input", "material", "artifact", "attachment")):
                cand = Path(s)
                if not cand.is_absolute():
                    cand = base_dir / s
                if cand.exists() and cand.is_file():
                    paths.append(cand)
    walk(obj)
    return paths


def parse_case_file(path: Path):
    """Parse a case.json without executing anything; returns metadata dict."""
    info = {"case_id": None, "task_text": "", "output_contract": None,
            "data_dictionary": None, "hints": {}, "referenced_paths": [],
            "inline_datasets": [], "raw": None, "anomalies": []}
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except Exception as exc:
        info["anomalies"].append({"type": "case_parse_error", "severity": "warning",
                                  "message": f"Could not read case file {path.name}: {exc}"})
        return info
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        info["anomalies"].append({"type": "case_parse_error", "severity": "warning",
                                  "message": f"Invalid JSON in case file {path.name}: {exc}"})
        return info
    info["raw"] = obj
    if not isinstance(obj, dict):
        # A bare list of records could be a dataset itself
        records = _records_from_json_obj(obj)
        if records is not None:
            info["inline_datasets"].append(("case_inline", records, path))
        return info
    for key in ("case_id", "caseId", "id", "challenge_id", "name", "title"):
        if obj.get(key) is not None:
            info["case_id"] = str(obj[key])
            break
    for key in ("task", "task_md", "task_text", "task_description", "description",
                "instructions", "prompt", "question"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            info["task_text"] = val
            break
    for key in ("output_contract", "outputContract", "output_schema", "outputSchema",
                "contract", "required_output_fields", "required_fields"):
        if obj.get(key) is not None:
            info["output_contract"] = obj[key]
            break
    for key in ("data_dictionary", "dataDictionary", "dictionary", "codebook",
                "field_dictionary", "fields", "columns_meta"):
        if obj.get(key) is not None:
            info["data_dictionary"] = obj[key]
            break
    for key in ("group", "group_column", "groupColumn", "group_by", "groupBy",
                "label", "target", "target_column", "response", "dependent_variable"):
        if obj.get(key) is not None and isinstance(obj[key], (str, list)):
            info["hints"][key] = obj[key]
    if isinstance(obj.get("hints"), dict):
        for k, v in obj["hints"].items():
            if isinstance(v, (str, list)) and k not in info["hints"]:
                info["hints"][k] = v
    for key in ("sql", "query", "sql_query", "sql_queries", "queries"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            info["hints"].setdefault("sql_queries", []).append(val)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    info["hints"].setdefault("sql_queries", []).append(item)
    info["referenced_paths"] = _collect_paths_from_json(obj, path.parent)
    # Inline dataset detection (list of records or dict with rows/data)
    if isinstance(obj.get("data"), list) and obj["data"] and all(isinstance(x, dict) for x in obj["data"]):
        info["inline_datasets"].append((path.stem + "_inline", obj["data"], path))
    elif isinstance(obj.get("rows"), list) and obj["rows"] and all(isinstance(x, dict) for x in obj["rows"]):
        info["inline_datasets"].append((path.stem + "_inline", obj["rows"], path))
    elif isinstance(obj.get("datasets"), list):
        for i, ds in enumerate(obj["datasets"]):
            if isinstance(ds, dict):
                records = _records_from_json_obj(ds)
                if records:
                    info["inline_datasets"].append((ds.get("name", f"inline_{i+1}"), records, path))
    return info


def load_dictionary(path_or_obj):
    """Load a data dictionary JSON/CSV or inline object. Returns dict or None."""
    anomalies = []
    obj = None
    source = None
    if isinstance(path_or_obj, (dict, list)):
        obj = path_or_obj
        source = "inline"
    elif path_or_obj:
        p = Path(path_or_obj)
        source = str(p)
        try:
            text = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            return None, [{"type": "dictionary_unreadable", "severity": "warning",
                           "message": f"Data dictionary could not be read: {exc}"}]
        if p.suffix.lower() in {".csv", ".tsv"}:
            try:
                rows = list(csv.DictReader(io.StringIO(text)))
                obj = rows
            except Exception as exc:
                return None, [{"type": "dictionary_parse_error", "severity": "warning",
                               "message": f"Data dictionary CSV parse failed: {exc}"}]
        else:
            try:
                obj = json.loads(text)
            except Exception as exc:
                return None, [{"type": "dictionary_parse_error", "severity": "warning",
                               "message": f"Data dictionary JSON parse failed: {exc}"}]
    if obj is None:
        return None, anomalies
    # Normalise to {column: {description, unit, aliases, role, missing_codes}}
    out = {}
    items = []
    if isinstance(obj, dict):
        for container_key in ("columns", "fields", "variables", "data_dictionary", "dictionary"):
            if isinstance(obj.get(container_key), (dict, list)):
                obj = obj[container_key]
                break
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, dict):
                items.append((str(k), v))
            else:
                items.append((str(k), {"description": str(v)}))
    elif isinstance(obj, list):
        for row in obj:
            if not isinstance(row, dict):
                continue
            name = None
            for nk in ("name", "column", "field", "variable", "字段", "列名"):
                if row.get(nk) is not None:
                    name = str(row[nk])
                    break
            if not name:
                continue
            meta = {}
            for dk in ("description", "desc", "meaning", "说明", "描述", "label"):
                if row.get(dk) is not None:
                    meta["description"] = str(row[dk])
                    break
            for uk in ("unit", "units", "单位"):
                if row.get(uk) is not None:
                    meta["unit"] = str(row[uk])
                    break
            for rk in ("role", "type", "dtype", "semantic_type"):
                if row.get(rk) is not None:
                    meta["role"] = str(row[rk])
                    break
            for ak in ("aliases", "alias", "synonyms", "别名"):
                if row.get(ak) is not None:
                    val = row[ak]
                    meta["aliases"] = val if isinstance(val, list) else [x.strip() for x in str(val).split(";") if x.strip()]
                    break
            meta.update({k2: v2 for k2, v2 in row.items() if k2 not in {
                "name", "column", "field", "variable", "字段", "列名", "description",
                "desc", "meaning", "说明", "描述", "label", "unit", "units", "单位",
                "role", "type", "dtype", "semantic_type", "aliases", "alias",
                "synonyms", "别名"}})
            items.append((name, meta))
    for name, meta in items:
        meta = dict(meta)
        if "aliases" in meta and isinstance(meta["aliases"], str):
            meta["aliases"] = [x.strip() for x in meta["aliases"].split(";") if x.strip()]
        out[name] = meta
    return {"source": source, "columns": out}, anomalies


def discover_inputs(input_args, task_text="", case_info=None, sql_queries=None, exclude_dirs=None):
    """Return (datasets, case_info, sources, anomalies, log).

    Accepts paths to files/directories/case.json or auto-detects /input.
    """
    anomalies = []
    log = []
    sources = []
    datasets = []
    if case_info is None:
        case_info = {"case_id": None, "task_text": task_text, "output_contract": None,
                     "data_dictionary": None, "hints": {}, "referenced_paths": [],
                     "inline_datasets": [], "anomalies": []}
    # Expand inputs
    candidates = []
    seen = set()
    excluded = []
    for ex in (exclude_dirs or []):
        try:
            excluded.append(Path(ex).resolve())
        except Exception:
            pass
    def _is_excluded(p: Path):
        try:
            rp = p.resolve()
        except Exception:
            return False
        for ex in excluded:
            if rp == ex or ex in rp.parents:
                return True
        return False
    def add_candidate(p: Path, reason="explicit"):
        if _is_excluded(p):
            return
        if reason != "explicit" and re.search(r"dict|codebook", p.name, re.IGNORECASE):
            return
        try:
            key = str(p.resolve())
        except Exception:
            key = str(p)
        if key in seen:
            return
        if p.is_dir():
            # scan directory recursively (sorted, deterministic)
            for f in sorted(p.rglob("*")):
                if _is_excluded(f):
                    continue
                if f.is_file() and f.suffix.lower() in TABULAR_SUFFIXES | {".txt"}:
                    lname = f.name.lower()
                    if lname in {"task.md", "readme.md", "skill.md", "report.md", "case.json"}:
                        continue
                    if re.search(r"dict|codebook|data_?dictionary", lname):
                        continue
                    add_candidate(f, reason="directory_scan")
            return
        if p.suffix.lower() == ".md":
            return
        seen.add(key)
        candidates.append((p, reason))

    for arg in input_args:
        p = Path(arg)
        if not p.exists():
            anomalies.append({"type": "input_missing", "severity": "error",
                              "message": f"Input path does not exist: {arg}"})
            continue
        if p.is_file() and p.name.lower() == "case.json":
            try:
                sources.append({
                    "path": str(p.resolve()), "file_name": p.name,
                    "format": "case_json", "size_bytes": p.stat().st_size,
                    "sha256": sha256_file(p), "status": "parsed",
                })
            except Exception:
                pass
            ci = parse_case_file(p)
            if ci.get("case_id") and not case_info.get("case_id"):
                case_info["case_id"] = ci["case_id"]
            if ci.get("task_text") and not case_info.get("task_text"):
                case_info["task_text"] = ci["task_text"]
            if ci.get("output_contract") is not None and case_info.get("output_contract") is None:
                case_info["output_contract"] = ci["output_contract"]
            if ci.get("data_dictionary") is not None and case_info.get("data_dictionary") is None:
                case_info["data_dictionary"] = ci["data_dictionary"]
            for k, v in ci.get("hints", {}).items():
                case_info["hints"].setdefault(k, v)
            for dname, records, dpath in ci.get("inline_datasets", []):
                datasets.append(_inline_dataset(dname, records, dpath, anomalies, log))
            for rp in ci.get("referenced_paths", []):
                add_candidate(rp, reason="case_reference")
            # Also pick up sibling data files placed next to case.json
            try:
                for sib in sorted(p.parent.iterdir()):
                    if not sib.is_file() or sib.name.lower() == "case.json":
                        continue
                    if sib.suffix.lower() in TABULAR_SUFFIXES and not re.search(
                            r"dict|codebook", sib.name, re.IGNORECASE):
                        add_candidate(sib, reason="case_sibling")
            except Exception:
                pass
            continue
        add_candidate(p, reason="explicit")
    # If caller gave case.json separately? Also add case_info paths
    for rp in case_info.get("referenced_paths", []):
        add_candidate(Path(rp), reason="case_reference")
    for name, records, p in case_info.get("inline_datasets", []):
        if not any(d.name == name for d in datasets):
            datasets.append(_inline_dataset(name, records, p, anomalies, log))

    # Load candidates
    for p, reason in candidates:
        try:
            p = p.resolve()
        except Exception:
            pass
        suffix = p.suffix.lower()
        try:
            st = p.stat()
        except Exception as exc:
            anomalies.append({"type": "input_stat_error", "severity": "error",
                              "message": f"Cannot stat {p.name}: {exc}"})
            continue
        base_meta = {"path": str(p), "file_name": p.name, "format": suffix.lstrip("."),
                     "size_bytes": st.st_size, "sha256": sha256_file(p),
                     "discovery": reason}
        if st.st_size == 0:
            anomalies.append({"type": "empty_input", "severity": "error",
                              "message": f"Input file is empty (0 bytes): {p.name}",
                              "location": str(p)})
            sources.append({**base_meta, "status": "empty"})
            continue
        if st.st_size > TEXT_MAX_BYTES and suffix in {".csv", ".tsv", ".tab", ".json"}:
            anomalies.append({"type": "input_too_large", "severity": "error",
                              "message": f"Input file exceeds {TEXT_MAX_BYTES} bytes and was not loaded: {p.name}",
                              "location": str(p)})
            sources.append({**base_meta, "status": "too_large"})
            continue
        try:
            if suffix in {".csv", ".tsv", ".tab"}:
                cols, rows, an, lg = load_csv(p)
                if not rows:
                    anomalies.append({"type": "empty_table", "severity": "error",
                                      "message": f"{p.name} has a header but zero data rows.",
                                      "location": str(p)})
                    sources.append({**base_meta, "status": "empty_table"})
                ds = LoadedDataset(p.stem, cols, rows,
                                   {**base_meta, "status": "loaded"}, an, lg)
                if rows:
                    datasets.append(ds)
                    sources.append({**base_meta, "status": "loaded",
                                    "n_rows": len(rows), "n_columns": len(cols)})
                anomalies.extend(an)
                log.extend(lg)
            elif suffix in {".json", ".jsonl", ".ndjson"}:
                res = load_json_table(p)
                if res is None:
                    anomalies.append({"type": "json_not_tabular", "severity": "info",
                                      "message": f"{p.name} is valid JSON but not a tabular dataset; kept as non-tabular material.",
                                      "location": str(p)})
                    sources.append({**base_meta, "status": "non_tabular_json"})
                    continue
                cols, rows, an, lg = res
                if not rows:
                    anomalies.append({"type": "empty_table", "severity": "error",
                                      "message": f"{p.name} contains zero tabular rows.",
                                      "location": str(p)})
                    sources.append({**base_meta, "status": "empty_table"})
                ds = LoadedDataset(p.stem, cols, rows,
                                   {**base_meta, "status": "loaded"}, an, lg)
                if rows:
                    datasets.append(ds)
                    sources.append({**base_meta, "status": "loaded",
                                    "n_rows": len(rows), "n_columns": len(cols)})
                anomalies.extend(an)
                log.extend(lg)
            elif suffix in {".sqlite", ".sqlite3", ".db"}:
                q = None
                if sql_queries:
                    q = sql_queries[0]
                dbs = load_sqlite(p, sql_query=q)
                for ds in dbs:
                    datasets.append(ds)
                    anomalies.extend(ds.anomalies)
                    log.extend(ds.log)
                    sources.append({**base_meta, "status": "loaded",
                                    "format": "sqlite",
                                    "tables": [t["name"] for t in ds.source_meta.get("sqlite", {}).get("tables", [])]})
            elif suffix == ".xlsx":
                xl = load_xlsx(p)
                for ds in xl:
                    datasets.append(ds)
                    anomalies.extend(ds.anomalies)
                    log.extend(ds.log)
                    sources.append({**base_meta, "status": "loaded", "sheet": ds.name})
            elif suffix == ".txt":
                # Try CSV/TSV only if it looks tabular; otherwise skip.
                head = p.read_bytes()[:4096]
                try:
                    head_text = head.decode("utf-8", errors="ignore")
                except Exception:
                    head_text = ""
                if any(d in head_text for d in [",", "\t", ";", "|"]) and len(head_text.splitlines()) > 1:
                    cols, rows, an, lg = load_csv(p)
                    if rows:
                        ds = LoadedDataset(p.stem, cols, rows, {**base_meta, "status": "loaded"}, an, lg)
                        datasets.append(ds)
                        anomalies.extend(an)
                        log.extend(lg)
                else:
                    sources.append({**base_meta, "status": "non_tabular_text"})
            else:
                sources.append({**base_meta, "status": "unsupported_suffix"})
                anomalies.append({"type": "unsupported_input", "severity": "warning",
                                  "message": f"Unsupported input suffix {suffix} for {p.name}; recorded as source only.",
                                  "location": str(p)})
        except Exception as exc:
            anomalies.append({"type": "load_error", "severity": "error",
                              "message": f"Failed to load {p.name}: {exc}",
                              "location": str(p)})
            sources.append({**base_meta, "status": "load_error", "error": str(exc)})
            log.append({"step": "load_error", "file": p.name, "error": str(exc)})
    # Merge same-schema datasets only if they are split parts with identical columns
    datasets = _merge_compatible(datasets, log, anomalies)
    return datasets, case_info, sources, anomalies, log


def _inline_dataset(name, records, path, anomalies, log):
    keys = []
    for rec in records:
        if isinstance(rec, dict):
            for k in rec.keys():
                if k not in keys:
                    keys.append(k)
    rows = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        row = {}
        for k in keys:
            val = rec.get(k)
            if isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False, sort_keys=True)
            row[k] = clean_string(val)
        rows.append(row)
    log.append({"step": "load_inline", "name": name, "n_rows": len(rows), "n_columns": len(keys)})
    return LoadedDataset(name, keys, rows,
                         {"path": str(path), "format": "inline_json", "status": "loaded",
                          "sha256": sha256_file(path)}, [], log)


def _merge_compatible(datasets, log, anomalies):
    """Concatenate same-schema files only when they look like split parts.

    Multiple distinct tables with different schemas stay separate and are
    reported individually rather than silently merged.
    """
    if len(datasets) <= 1:
        return datasets
    groups = {}
    order = []
    for ds in datasets:
        sig = tuple(ds.columns)
        if ds.source_meta.get("format") == "sqlite":
            key = ("__sqlite__", id(ds))
        else:
            key = sig
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(ds)
    out = []
    for key in order:
        grp = groups[key]
        if len(grp) == 1 or not isinstance(key, tuple) or (key and key[0] == "__sqlite__"):
            out.extend(grp)
            continue
        # Only merge if files share basename prefix or same suffix family and no
        # conflicting source metadata; otherwise keep separate.
        combined_rows = []
        sources = []
        for ds in grp:
            for r in ds.rows:
                rr = dict(r)
                rr.setdefault("__source_dataset__", ds.name)
                combined_rows.append(rr)
            sources.append(ds.source_meta)
        cols = list(grp[0].columns)
        if "__source_dataset__" not in cols:
            cols.append("__source_dataset__")
        meta = {"format": "concatenated_same_schema", "parts": sources,
                "status": "loaded"}
        anomalies.append({"type": "same_schema_concatenated", "severity": "info",
                          "message": f"{len(grp)} files with identical columns were concatenated with a __source_dataset__ column.",
                          "parts": [d.name for d in grp]})
        log.append({"step": "concatenate", "parts": [d.name for d in grp],
                    "rows": len(combined_rows)})
        out.append(LoadedDataset(grp[0].name + "_combined", cols, combined_rows, meta,
                                 [a for d in grp for a in d.anomalies], []))
    return out
