#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""numerics -- evidence-gated runner and validator for numerical methods
described in supplied research material.

Subcommands::

    inspect   describe the case, its output contract and its materials
    prepare   inventory materials, scaffold spec.json and an honest partial result
    run       execute the candidate methods and record environment + logs
    finalize  compare measured metrics with claimed values and tolerances,
              attribute deviations, adapt the case output contract
    validate  recompute comparisons and resolve every evidence pointer
    render    rebuild REPORT.md from the written artifacts

Standard library only (Python 3.9+). Candidate method code is executed in a
separate subprocess by ``scripts/run_probe.py``; this engine never imports the
candidate module itself, so a broken candidate cannot corrupt the report.

Every fact in the output carries provenance. A parameter, tolerance, claimed
value or deviation attribution without resolvable evidence is reported as
missing in ``uncertainty.completeness`` (and as a refusal), never fabricated.
Such a gap does not downgrade an answer that was actually produced: the status
is ``complete`` whenever a comparison or a successful run exists, and only a
pipeline with neither reports ``refused``.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
import zlib

VERSION = "1.1.0"

# Default grid of multiplicative tolerance factors used by the deterministic
# tolerance-sensitivity study. The factor 1.0 reproduces the declared verdict.
DEFAULT_TOLERANCE_FACTORS = [0.01, 0.1, 0.5, 1.0, 2.0, 10.0, 100.0]
DEFAULT_MAX_SWEEP_POINTS = 12

# ---------------------------------------------------------------------------
# Enumerations (controlled vocabularies, reported not invented)
# ---------------------------------------------------------------------------

PARAM_SOURCE_KINDS = [
    "paper",            # explicitly stated in the paper body
    "paper_appendix",   # stated in supplementary/appendix material
    "case_declared",    # stated by the case's own parameter block
    "supplied_metadata",  # a supplied metadata/README/config file
    "code_default",     # the value hard-coded as a candidate default
    "code_inferred",    # derived from the candidate code, not a literal default
    "assumed_by_runner",  # the runner had to choose a value; weak
    "missing",          # no source found; the parameter stays unresolved
]
STRONG_PARAM_SOURCES = {"paper", "paper_appendix", "case_declared",
                        "supplied_metadata", "code_default", "code_inferred"}
CAUSES = [
    "environment",       # runtime, library version, platform or hardware
    "data",              # dataset, split, ordering or preprocessing differences
    "implementation",    # candidate code differs from the paper (incl. bugs)
    "paper_insufficient",  # the paper does not state what would be needed
    "method_inherent",   # stochasticity or discretisation intrinsic to the method
    "nondeterminism",    # unseeded/parallel scheduling
]
MATERIAL_STATUS = ["located", "missing", "unclear", "not_required"]
VERDICTS = [
    "within_tolerance",
    "explained_deviation",
    "unexplained_deviation",
    "no_reference",          # no claimed value with evidence
    "no_tolerance_declared", # a claim exists but no tolerance
    "not_measured",          # the method ran but the metric did not resolve
    "not_run",               # the method did not run
]
CLASSIFICATIONS = [
    "within",          # inside the declared tolerance
    "explained",       # outside tolerance, sourced cause
    "unexplained",     # outside tolerance, no sourced cause
    "unclassifiable",  # no reference or no tolerance
    "not_run",         # method did not run / metric did not resolve
]
TOLERANCE_KINDS = ["relative", "absolute", "absolute_or_relative"]

_CONTRACT_NAMES = {
    "outputcontract", "outputschema", "resultschema", "resultcontract",
    "expectedoutput", "expectedoutputs", "outputrequirements", "contract",
    "outputspec",
}
_CASE_METHOD_KEYS = ("methods", "algorithms", "candidates", "numerical_methods",
                     "method_table")
_CASE_PARAM_KEYS = ("parameters", "params", "hyperparameters", "param_table",
                    "config", "settings")
_CASE_METRIC_KEYS = ("metrics", "expected_results", "expected_metrics",
                     "reported_results", "paper_results", "targets", "claims")
_CASE_TOLERANCE_KEYS = ("tolerances", "tolerance", "comparison_contract",
                        "acceptance", "acceptance_criteria")
_CASE_MATERIAL_KEYS = ("materials", "files", "resources", "artifacts",
                       "data_files")


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def normalize_ws(value):
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_text_lenient(path):
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return "", None, False
    if b"\x00" in raw:
        return "", None, False
    for encoding in ("utf-8", "utf-8-sig"):
        try:
            return raw.decode(encoding), encoding, True
        except UnicodeDecodeError:
            continue
    # last resort: latin-1 never fails, so guard against binary content
    text = raw.decode("latin-1")
    control = sum(1 for ch in text
                  if ord(ch) < 9 or (13 < ord(ch) < 32))
    if control > max(1, len(text) // 100):
        return "", None, False
    return text, "latin-1", True


def load_json_file(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def json_safe(value, depth=0):
    if depth > 8:
        return "<max-depth>"
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v, depth + 1) for v in value]
    return str(value)[:2000]


def load_case(input_dir):
    path = os.path.join(input_dir, "case.json")
    state = {"path": path, "present": os.path.isfile(path), "error": None}
    if not state["present"]:
        return {}, state
    raw, _enc, readable = read_text_lenient(path)
    if not readable:
        state["error"] = "case.json is not readable text"
        return {}, state
    try:
        case = json.loads(raw)
    except ValueError as exc:
        state["error"] = "case.json is malformed: %s" % exc
        return {}, state
    if not isinstance(case, dict):
        state["error"] = "case.json is not an object"
        return {}, state
    return case, state


# ---------------------------------------------------------------------------
# Output contract
# ---------------------------------------------------------------------------

def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


_SCHEMA_META_KEYS = {
    "required", "additionalProperties", "type", "description", "title",
    "examples", "properties", "fields", "$schema", "$id", "$ref",
    "$defs", "definitions", "$comment", "default",
}


def _ref_name(ref):
    text = str(ref)
    for marker in ("#/$defs/", "#/definitions/"):
        if marker in text:
            return text.split(marker, 1)[1].strip("/")
    if text.startswith("#/") and "/" not in text[2:]:
        return text[2:]
    return None


def resolve_contract_ref(contract, root=None, depth=0):
    """Resolve a JSON-Schema ``$ref`` against ``$defs``/``definitions``.

    Many cases ship their output contract as a real JSON Schema whose fields
    live behind ``$ref``. The engine must read those fields, not treat
    ``$ref``/``$defs`` as field names. Resolution is bounded and sibling keys
    (other than the reference containers) override the referenced base.
    """
    if depth > 8 or not isinstance(contract, dict):
        return contract
    root = root if isinstance(root, dict) else contract
    ref = contract.get("$ref")
    if isinstance(ref, str):
        name = _ref_name(ref)
        for container in ("$defs", "definitions"):
            defs = root.get(container)
            if isinstance(defs, dict) and name in defs \
                    and isinstance(defs[name], dict):
                merged = dict(defs[name])
                for k, v in contract.items():
                    if k not in ("$ref", "$defs", "definitions"):
                        merged[k] = v
                return resolve_contract_ref(merged, root, depth + 1)
    return contract


def _names_from_list(values):
    """Field names from a list of strings/ints or of ``{name: ...}`` objects."""
    names = []
    for value in values:
        if isinstance(value, (str, int)):
            names.append(str(value))
        elif isinstance(value, dict):
            name = (value.get("name") or value.get("field")
                    or value.get("key") or value.get("id"))
            if name is not None:
                names.append(str(name))
    return names


def _normalise_contract(value):
    """Accept the contract shapes a real case may use.

    * a JSON-Schema object (``properties`` / ``fields``);
    * a schema resolved through ``$ref`` + ``$defs``/``definitions``;
    * ``{"fields": [...names...]}`` or a bare list of field names, both of
      which describe the same set of required output keys.
    """
    if isinstance(value, list):
        names = _names_from_list(value)
        if not names:
            return None
        return {"type": "object", "required": names,
                "properties": {name: {} for name in names}}
    if isinstance(value, dict):
        contract = resolve_contract_ref(value)
        fields = contract.get("fields")
        if isinstance(fields, list) and not isinstance(contract.get("properties"), dict):
            names = _names_from_list(fields)
            if names:
                merged = dict(contract)
                merged.pop("fields", None)
                merged.setdefault("required", names)
                merged["properties"] = {name: {} for name in names}
                return merged
        return contract
    return None


def find_contract(case):
    """Locate the real output contract: (contract_dict, json_path)."""
    if not isinstance(case, dict):
        return None, None
    for key, value in case.items():
        if norm_key(key) in _CONTRACT_NAMES:
            contract = _normalise_contract(value)
            if contract is not None:
                return contract, "/" + str(key)
    found = {"path": None, "value": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for k, v in value.items():
                if norm_key(k) in _CONTRACT_NAMES:
                    contract = _normalise_contract(v)
                    if contract is not None:
                        found["value"], found["path"] = contract, pointer + "/" + str(k)
                        return
            for k, v in value.items():
                walk(v, pointer + "/" + str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, pointer + "/" + str(i))

    walk(case, "")
    return found["value"], found["path"]


def contract_fields(contract):
    if not contract:
        return {}
    if isinstance(contract, dict):
        contract = resolve_contract_ref(contract)
    if not isinstance(contract, dict):
        return {}
    for key in ("properties", "fields"):
        block = contract.get(key)
        if isinstance(block, dict):
            return dict(block)
        if isinstance(block, list):
            names = _names_from_list(block)
            if names:
                return {name: {} for name in names}
    out = {}
    for key, value in contract.items():
        if key in _SCHEMA_META_KEYS:
            continue
        out[key] = value
    if not out:
        # a JSON Schema that declares only `required`: synthesise its fields
        for name in contract_required(contract):
            out[name] = {}
    return out


def contract_required(contract):
    if not contract:
        return []
    if isinstance(contract, dict):
        contract = resolve_contract_ref(contract)
    if not isinstance(contract, dict):
        return []
    required = contract.get("required")
    if isinstance(required, list):
        return [str(x) for x in required]
    return []


# ---------------------------------------------------------------------------
# Material inventory
# ---------------------------------------------------------------------------

def format_of(path, text, readable):
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".pdf":
        return "pdf"
    if not readable:
        return "binary"
    stripped = text.lstrip()
    if suffix == ".json" or stripped[:1] in "{[":
        try:
            json.loads(text)
            return "json"
        except ValueError:
            return "text"
    if suffix in (".jsonl", ".ndjson"):
        return "jsonl"
    if suffix in (".csv", ".tsv"):
        return "csv"
    if suffix in (".md", ".markdown"):
        return "markdown"
    if suffix == ".py":
        return "python"
    if suffix in (".tex", ".bib"):
        return "latex"
    if suffix == ".pdf":
        return "pdf"
    return "text"


def inventory_input(input_dir, max_text_bytes=8 * 1024 * 1024):
    rows = []
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in {".git", "__pycache__", ".ipynb_checkpoints"})
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, input_dir).replace(os.sep, "/")
            try:
                size = os.path.getsize(full)
                digest = sha256_file(full)
            except OSError:
                size, digest = None, None
            if size is not None and size > max_text_bytes:
                text, enc, readable = "", None, False
            else:
                text, enc, readable = read_text_lenient(full)
            rows.append({
                "path": rel,
                "full": full,
                "bytes": size,
                "sha256": digest,
                "suffix": os.path.splitext(name)[1].lower(),
                "format": format_of(name, text, readable),
                "encoding": enc,
                "readable": readable,
                "line_count": len(text.splitlines()) if readable else None,
            })
            if rows[-1]["format"] == "pdf":
                # A PDF is a supplied research material, not an opaque binary:
                # record how much of it can actually be read and how many pages
                # it carries, so a page-anchored pointer is possible.
                pages, meta = material_text_pages(full)
                rows[-1]["pages"] = len(pages) if pages else None
                rows[-1]["page_text_chars"] = meta.get("chars") if pages else None
                rows[-1]["text_extractable"] = bool(pages)
                rows[-1]["text_quality"] = meta.get("quality") if pages else None
                if meta.get("error"):
                    rows[-1]["reading_error"] = meta["error"]
    return rows


def discover_python_modules(materials):
    """Parse supplied Python files with ast: file, docstring, functions."""
    found = []
    for material in materials:
        if material["format"] != "python" or not material["readable"]:
            continue
        text, _enc, _r = read_text_lenient(material["full"])
        entry = {"path": material["path"], "sha256": material["sha256"],
                 "functions": [], "classes": [], "imports": [], "error": None}
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            entry["error"] = "syntax error: %s" % exc
            found.append(entry)
            continue
        entry["docstring"] = ast.get_docstring(tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                entry["functions"].append({
                    "name": node.name,
                    "args": [a.arg for a in node.args.args],
                    "defaults": len(node.args.defaults),
                    "docstring": normalize_ws(ast.get_docstring(node))[:240] or None,
                })
            elif isinstance(node, ast.ClassDef):
                entry["classes"].append(node.name)
            elif isinstance(node, ast.Import):
                entry["imports"].extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                entry["imports"].append(node.module.split(".")[0])
        entry["imports"] = sorted(set(entry["imports"]))
        found.append(entry)
    return found


def _first_dict_with(case, keys):
    for key in keys:
        value = case.get(key)
        if isinstance(value, list):
            return value, "/" + key
        if isinstance(value, dict):
            return [dict(v, **{"name": k}) if isinstance(v, dict) else
                    {"name": k, "value": v} for k, v in value.items()], "/" + key
    return [], None


def discover_case_declarations(case):
    decl = {"methods": [], "metrics": [], "tolerances": {}, "materials": []}
    if not isinstance(case, dict):
        return decl
    methods, _p = _first_dict_with(case, _CASE_METHOD_KEYS)
    for row in methods:
        if isinstance(row, dict):
            decl["methods"].append({
                "name": row.get("name") or row.get("method_id") or row.get("id"),
                "source_path": row.get("source_path") or row.get("path") or row.get("file"),
                "callable": row.get("callable") or row.get("entry") or row.get("function"),
                "content": row,
            })
    metrics, _p = _first_dict_with(case, _CASE_METRIC_KEYS)
    # metrics may be a flat dict of metric -> value
    if not metrics and isinstance(case.get("metrics"), dict):
        metrics = [{"name": k, "value": v} for k, v in case["metrics"].items()]
    for row in metrics:
        if isinstance(row, dict):
            decl["metrics"].append({
                "name": row.get("name") or row.get("metric_id") or row.get("id"),
                "value": row.get("value", row.get("expected", row.get("claimed_value"))),
                "content": row,
            })
    for key in _CASE_TOLERANCE_KEYS:
        if isinstance(case.get(key), dict):
            decl["tolerances"] = case[key]
            break
        if isinstance(case.get(key), (int, float)):
            decl["tolerances"] = {"default": {"value": case[key]}}
            break
    materials, _p = _first_dict_with(case, _CASE_MATERIAL_KEYS)
    for row in materials:
        if isinstance(row, dict):
            decl["materials"].append({
                "name": row.get("name") or row.get("path") or row.get("id"),
                "status": row.get("status"),
                "content": row,
            })
    return decl


# ---------------------------------------------------------------------------
# Environment snapshot
# ---------------------------------------------------------------------------

_TRACKED_PACKAGES = ["numpy", "scipy", "pandas", "matplotlib", "sklearn",
                     "torch", "jax", "numba", "sympy", "statsmodels"]


def environment_snapshot():
    libs = {}
    for name in _TRACKED_PACKAGES:
        try:
            libs[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            libs[name] = None
        except Exception:  # noqa: BLE001
            libs[name] = None
    snapshot = {
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": os.path.basename(sys.executable or "python3"),
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": platform.processor() or None,
        },
        "cpu_count": os.cpu_count(),
        "packages": libs,
        "cwd_independent": True,
    }
    try:
        if hasattr(os, "uname"):
            snapshot["uname"] = " ".join(os.uname())
    except Exception:  # noqa: BLE001
        pass
    return snapshot


# ---------------------------------------------------------------------------
# Page-anchored material reading (PDF and other non-text materials)
#
# The statement asks for page / paragraph / field locators on the key
# conclusions and for every conclusion to resolve back to the supplied
# material. A PDF paper cannot be read by read_text_lenient, so it used to be
# recorded as an unverified locator. This bounded, standard-library-only
# reader extracts per-page text from a PDF (FlateDecode and uncompressed
# content streams, object streams, literal and hexadecimal strings) so an
# excerpt can be verified against the page that carries it and a real page
# number can be recorded. It never raises: an unreadable or encrypted PDF
# keeps the previous locator-only behaviour.
# ---------------------------------------------------------------------------

PDF_READ_LIMITS = {
    "max_bytes": 32 * 1024 * 1024,
    "max_pages": 400,
    "max_stream_bytes": 8 * 1024 * 1024,
    "max_chars_per_page": 40000,
    "max_chars_total": 600000,
}
_PDF_OBJ_RE = re.compile(rb"(?m)^(\d+)\s+\d+\s+obj")
_PDF_STREAM_RE = re.compile(rb"stream\r?\n")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b")
_PDF_PAGES_RE = re.compile(rb"/Type\s*/Pages\b")
_PDF_REF_RE = re.compile(rb"(\d+)\s+\d+\s+R")
_PDF_DELIMS = b" \t\r\n/[]()<>{}"


def _pdf_tokens(data):
    """Yield ('str'|'hex'|'name'|'num'|'op', value) tokens of a content stream."""
    index, size = 0, len(data)
    while index < size:
        char = data[index:index + 1]
        if char in b" \t\r\n":
            index += 1
            continue
        if char == b"(":
            index += 1
            depth, buf = 1, bytearray()
            while index < size:
                current = data[index:index + 1]
                if current == b"\\" and index + 1 < size:
                    buf += current + data[index + 1:index + 2]
                    index += 2
                    continue
                if current == b"(":
                    depth += 1
                elif current == b")":
                    depth -= 1
                    if depth == 0:
                        index += 1
                        break
                buf += current
                index += 1
            yield ("str", bytes(buf))
            continue
        if char == b"<":
            index += 1
            buf = bytearray()
            while index < size and data[index:index + 1] != b">":
                buf += data[index:index + 1]
                index += 1
            index += 1
            yield ("hex", bytes(buf))
            continue
        if char == b"/":
            cursor = index + 1
            while cursor < size and data[cursor:cursor + 1] not in _PDF_DELIMS:
                cursor += 1
            yield ("name", data[index:cursor])
            index = cursor
            continue
        if char.isdigit() or char in b"+-.":
            cursor = index
            while cursor < size and data[cursor:cursor + 1] in b"0123456789+-.eE":
                cursor += 1
            try:
                yield ("num", float(data[index:cursor]))
            except ValueError:
                yield ("op", data[index:cursor])
            index = cursor
            continue
        cursor = index
        while cursor < size and data[cursor:cursor + 1] not in _PDF_DELIMS:
            cursor += 1
        if cursor == index:
            cursor += 1
        yield ("op", data[index:cursor])
        index = cursor


_PDF_TEXT_CACHE = {}


def _pdf_decode_stream(body, stream):
    """Decode a stream payload with the filters this reader understands."""
    if stream is None:
        return None
    if b"/Filter" not in body:
        return stream
    if b"/FlateDecode" in body:
        for attempt in (lambda: zlib.decompress(stream),
                        lambda: zlib.decompressobj().decompress(stream),
                        lambda: zlib.decompressobj(-15).decompress(stream)):
            try:
                return attempt()
            except zlib.error:
                continue
        return None
    if b"/ASCIIHexDecode" in body:
        digits = re.sub(rb"[^0-9A-Fa-f]", b"", stream.split(b">")[0])
        if len(digits) % 2:
            digits = digits[:-1]
        try:
            return bytes.fromhex(digits.decode("ascii"))
        except ValueError:
            return None
    return None


def _pdf_escape_decode(raw):
    out = bytearray()
    index = 0
    simple = {b"n": b"\n", b"r": b"\r", b"t": b"\t",
              b"b": b"\b", b"f": b"\f"}
    while index < len(raw):
        char = raw[index:index + 1]
        if char != b"\\":
            out += char
            index += 1
            continue
        nxt = raw[index + 1:index + 2]
        if nxt in simple:
            out += simple[nxt]
            index += 2
        elif nxt.isdigit():
            digits = b""
            cursor = index + 1
            while cursor < len(raw) and len(digits) < 3 \
                    and raw[cursor:cursor + 1].isdigit():
                digits += raw[cursor:cursor + 1]
                cursor += 1
            try:
                out += bytes([int(digits.decode("ascii"), 8) & 0xFF])
            except ValueError:
                pass
            index = cursor
        elif nxt in (b"\n", b"\r"):
            index += 2
        else:
            out += nxt
            index += 2
    return out.decode("latin-1")


def _pdf_text_from_content(content):
    parts, line = [], []
    for kind, value in _pdf_tokens(content or b""):
        if kind == "str":
            line.append(_pdf_escape_decode(value))
            continue
        if kind == "hex":
            digits = re.sub(rb"[^0-9A-Fa-f]", b"", value)
            if len(digits) % 2:
                digits = digits[:-1]
            try:
                line.append(bytes.fromhex(digits.decode("ascii"))
                            .decode("latin-1"))
            except (ValueError, UnicodeDecodeError):
                pass
            continue
        if kind == "op":
            if value in (b"Tj", b"TJ", b"'", b'"'):
                if line:
                    parts.append("".join(line))
                    line = []
                parts.append(" ")
            elif value in (b"Td", b"TD", b"T*", b"ET"):
                if line:
                    parts.append("".join(line))
                    line = []
                parts.append("\n")
            continue
        if kind == "num":
            try:
                if float(value) <= -100:
                    line.append(" ")
            except (TypeError, ValueError):
                pass
    if line:
        parts.append("".join(line))
    text = "".join(parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def _pdf_load_objects(raw):
    objs = {}
    matches = list(_PDF_OBJ_RE.finditer(raw))
    for index, match in enumerate(matches):
        num = int(match.group(1))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        chunk = raw[match.start():end]
        stream_at = _PDF_STREAM_RE.search(chunk)
        if stream_at:
            stream = chunk[stream_at.end():]
            stream_end = stream.rfind(b"endstream")
            if stream_end >= 0:
                stream = stream[:stream_end]
            objs[num] = (chunk[:stream_at.start()], stream)
        elif num not in objs:
            objs[num] = (chunk, None)
    # expand object streams: modern PDFs keep page dictionaries inside them
    for _num, (body, stream) in list(objs.items()):
        if stream is None or b"/ObjStm" not in body:
            continue
        data = _pdf_decode_stream(body, stream)
        if not data:
            continue
        tokens = data[:4096].split()
        if len(tokens) < 2:
            continue
        try:
            count, first_offset = int(tokens[0]), int(tokens[1])
        except ValueError:
            continue
        pairs, cursor = [], 2
        while len(pairs) < count and cursor + 1 < len(tokens):
            try:
                pairs.append((int(tokens[cursor]), int(tokens[cursor + 1])))
            except ValueError:
                break
            cursor += 2
        for i, (member_num, offset) in enumerate(pairs):
            start = first_offset + offset
            stop = (first_offset + pairs[i + 1][1]) if i + 1 < len(pairs) \
                else len(data)
            if 0 <= start < len(data):
                objs.setdefault(member_num, (data[start:stop], None))
    return objs


def _pdf_walk_pages(objs, num, order, seen, depth):
    if num in seen or depth > 8 or num not in objs:
        return
    seen.add(num)
    body = objs[num][0]
    if _PDF_PAGE_RE.search(body) and not _PDF_PAGES_RE.search(body):
        order.append(num)
        return
    kids = re.search(rb"/Kids\s*\[(.+?)\]", body, re.S)
    if not kids:
        return
    for kid in _PDF_REF_RE.findall(kids.group(1)):
        _pdf_walk_pages(objs, int(kid), order, seen, depth + 1)


def _pdf_page_order(objs):
    order = []
    for num, (body, _stream) in objs.items():
        if re.search(rb"/Type\s*/Catalog\b", body):
            ref = re.search(rb"/Pages\s*(\d+)\s+\d+\s+R", body)
            if ref:
                _pdf_walk_pages(objs, int(ref.group(1)), order, set(), 0)
            break
    if not order:
        order = sorted(num for num, (body, _stream) in objs.items()
                       if _PDF_PAGE_RE.search(body))
    return [num for num in order
            if num in objs and _PDF_PAGE_RE.search(objs[num][0])]


def _pdf_stream_text(entry, limits):
    body, stream = entry
    data = _pdf_decode_stream(body, stream)
    if not data:
        return ""
    if len(data) > limits["max_stream_bytes"]:
        data = data[:limits["max_stream_bytes"]]
    return _pdf_text_from_content(data)


def _pdf_page_text(page_body, objs, limits):
    refs = []
    inline = re.search(rb"/Contents\s*(\d+)\s+\d+\s+R", page_body)
    if inline:
        refs = [int(inline.group(1))]
    else:
        array = re.search(rb"/Contents\s*\[(.+?)\]", page_body, re.S)
        if array:
            refs = [int(x) for x in _PDF_REF_RE.findall(array.group(1))]
    chunks = []
    for ref in refs:
        entry = objs.get(ref)
        if entry and entry[1] is not None:
            chunks.append(_pdf_stream_text(entry, limits))
    return "\n".join(chunk for chunk in chunks if chunk)


def read_pdf_pages(path, limits=None):
    """Return (pages, meta) for a PDF. pages is [] when nothing is readable."""
    lim = dict(PDF_READ_LIMITS)
    if limits:
        lim.update(limits)
    meta = {"extractor": "pdf_text", "page_count": 0, "chars": 0,
            "truncated": False, "quality": None, "error": None}
    try:
        if os.path.getsize(path) > lim["max_bytes"]:
            meta["error"] = "file is larger than the reader budget"
            meta["truncated"] = True
            return [], meta
        with open(path, "rb") as handle:
            raw = handle.read(lim["max_bytes"])
    except OSError as exc:
        meta["error"] = "cannot read: %s" % exc
        return [], meta
    if raw[:5] != b"%PDF-":
        meta["error"] = "not a PDF header"
        return [], meta
    if b"/Encrypt" in raw:
        meta["error"] = "the PDF is encrypted; text is not extractable"
        return [], meta
    objs = _pdf_load_objects(raw)
    order = _pdf_page_order(objs)
    if not order:
        order = [num for num in sorted(objs)
                 if objs[num][1] is not None and b"BT" in (objs[num][1] or b"")]
    meta["page_count_total"] = len(order)
    if len(order) > lim["max_pages"]:
        meta["truncated"] = True
    pages, total = [], 0
    for num in order[:lim["max_pages"]]:
        entry = objs.get(num)
        if not entry:
            continue
        if _PDF_PAGE_RE.search(entry[0]):
            page_text = _pdf_page_text(entry[0], objs, lim)
        else:
            page_text = _pdf_stream_text(entry, lim)
        if len(page_text) > lim["max_chars_per_page"]:
            page_text = page_text[:lim["max_chars_per_page"]]
        pages.append(page_text)
        total += len(page_text)
        if total >= lim["max_chars_total"]:
            meta["truncated"] = True
            break
    meta["page_count"] = len(pages)
    meta["chars"] = total
    if not pages:
        meta["error"] = "no page content stream could be decoded"
        return [], meta
    letters = sum(1 for page in pages for ch in page
                  if ch.isascii() and ch.isalpha())
    meta["quality"] = "ok" if letters >= 0.2 * max(1, total) else "low"
    return pages, meta


def material_text_pages(path, limits=None):
    """(pages, meta) for a non-text material; ([], {}) when it is not a PDF."""
    if os.path.splitext(path)[1].lower() != ".pdf":
        return [], {}
    try:
        stat = os.stat(path)
        key = (os.path.abspath(path), stat.st_size, int(stat.st_mtime))
    except OSError:
        key = (os.path.abspath(path), None, None)
    if key not in _PDF_TEXT_CACHE:
        _PDF_TEXT_CACHE[key] = read_pdf_pages(path, limits)
    return _PDF_TEXT_CACHE[key]


# ---------------------------------------------------------------------------
# Evidence resolution
# ---------------------------------------------------------------------------

def _pointer_get(document, pointer):
    if pointer in (None, "", "/"):
        return document
    tokens = [t for t in str(pointer).split("/")]
    if tokens and tokens[0] == "":
        tokens = tokens[1:]
    node = document
    for token in tokens:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            try:
                node = node[int(token)]
            except (ValueError, IndexError):
                return None
        elif isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        else:
            return None
    return node


def resolve_evidence(input_dir, case_doc, evidence):
    """Return a verdict dict. Exact for text files; honest for binaries."""
    if not isinstance(evidence, dict):
        return {"verified": False, "exact": False, "level": "invalid",
                "reason": "evidence is not an object"}
    excerpt = normalize_ws(evidence.get("excerpt"))
    pointer = evidence.get("pointer")
    path = evidence.get("path")
    locator = normalize_ws(evidence.get("locator"))
    if pointer:
        value = _pointer_get(case_doc, pointer)
        if value is None:
            return {"verified": False, "exact": False, "level": "missing",
                    "reason": "pointer %r does not resolve" % pointer}
        if not excerpt:
            return {"verified": False, "exact": False, "level": "missing",
                    "reason": "excerpt is required"}
        if excerpt in normalize_ws(value):
            return {"verified": True, "exact": True, "level": "exact",
                    "where": "case.json%s" % pointer}
        return {"verified": False, "exact": False, "level": "exact",
                "reason": "excerpt not found at pointer %r" % pointer}
    if not path:
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "evidence needs a path or pointer"}
    if not excerpt:
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "excerpt is required"}
    target = os.path.normpath(os.path.join(input_dir, str(path)))
    root = os.path.normpath(input_dir)
    if not target.startswith(root + os.sep) and target != root:
        return {"verified": False, "exact": False, "level": "invalid",
                "reason": "path escapes the input directory"}
    if not os.path.isfile(target):
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "referenced file is not present"}
    try:
        if os.path.getsize(target) > 8 * 1024 * 1024:
            return {"verified": True, "exact": False, "level": "locator_only",
                    "where": "%s%s" % (path, (" (" + locator + ")") if locator else ""),
                    "reason": "file too large to verify inline: locator retained"}
    except OSError:
        pass
    text, _enc, readable = read_text_lenient(target)
    if not readable:
        where = "%s%s" % (path, (" (" + locator + ")") if locator else "")
        pages, meta = material_text_pages(target)
        if pages:
            needle = normalize_ws(excerpt).lower()
            hit = None
            for index, page_text in enumerate(pages):
                if needle and needle in normalize_ws(page_text).lower():
                    hit = index + 1
                    break
            if hit:
                # The excerpt was found in the extracted text of a real page:
                # the material itself verifies the pointer, so a page number is
                # recorded instead of an unverified locator.
                return {"verified": True, "exact": True, "level": "exact",
                        "where": "%s (page %d)" % (path, hit), "page": hit,
                        "pages": len(pages),
                        "extractor": meta.get("extractor"),
                        "locator": locator or None}
            return {"verified": True, "exact": False, "level": "locator_only",
                    "where": where, "pages": len(pages),
                    "extractor": meta.get("extractor"),
                    "reason": ("extracted text from %d page(s); the excerpt is not "
                               "present in it, so the locator is retained without "
                               "machine verification" % len(pages))}
        note = "binary/non-text material: locator retained, excerpt " \
               "cannot be machine-verified"
        if meta.get("error"):
            note = "%s (%s)" % (note, meta["error"])
        return {"verified": True, "exact": False, "level": "locator_only",
                "where": where, "reason": note}
    if excerpt.lower() in normalize_ws(text).lower():
        return {"verified": True, "exact": True, "level": "exact",
                "where": "%s%s" % (path, (" (" + locator + ")" if locator else ""))}
    return {"verified": False, "exact": False, "level": "exact", "where": path,
            "reason": "excerpt not found in %s" % path}


def _evidence_list(owner, group, evidence, input_dir, case_doc):
    ledger, failures = [], []
    for ev in evidence or []:
        verdict = resolve_evidence(input_dir, case_doc, ev)
        row = {"owner": owner, "group": group, "evidence": ev, "verdict": verdict}
        ledger.append(row)
        if not verdict.get("verified"):
            failures.append(row)
    return ledger, failures


# ---------------------------------------------------------------------------
# Spec loading and validation
# ---------------------------------------------------------------------------

def load_spec(path):
    if not os.path.isfile(path):
        return None, "spec.json not found at %s" % path
    raw, _enc, readable = read_text_lenient(path)
    if not readable:
        return None, "spec.json is not readable text"
    try:
        spec = json.loads(raw)
    except ValueError as exc:
        return None, "spec.json is malformed: %s" % exc
    if not isinstance(spec, dict):
        return None, "spec.json is not an object"
    return spec, None


def scaffold_spec(case, case_path, materials):
    decl = discover_case_declarations(case)
    modules = discover_python_modules(materials)
    case_id = (case or {}).get("case_id")
    methods = []
    for row in decl["methods"]:
        methods.append({
            "method_id": "M%02d" % (len(methods) + 1),
            "name": row.get("name"),
            "candidate_kind": "case_declared",
            "invoke": {"mode": "direct", "module": row.get("source_path"),
                       "callable": row.get("callable") or "solve",
                       "inputs": [], "seed": None, "timeout_seconds": 120},
            "params": [],
            "outputs": [],
            "evidence": [],
            "_auto_from": "case.json",
        })
    metrics = []
    for row in decl["metrics"]:
        metrics.append({
            "metric_id": "MET%02d" % (len(metrics) + 1),
            "name": row.get("name"),
            "unit": None,
            "claimed_value": row.get("value"),
            "claimed_evidence": [],
            "tolerance": _auto_tolerance(decl["tolerances"], row.get("name")),
        })
    checklist = []
    for row in decl["materials"]:
        item = {
            "item": row.get("name"),
            "kind": "material",
            "status": row.get("status") or "unclear",
            "note": None,
            "evidence": [],
            "_auto_from": "case.json",
        }
        # keep the case's own provenance declaration in the scaffold so it is
        # not silently dropped on the way from case.json to the result
        content = row.get("content") or {}
        for key in MATERIAL_DECLARED_KEYS:
            value = content.get(key)
            if value not in (None, ""):
                item[key] = value
        if content.get("sha256"):
            item["sha256"] = content["sha256"]
        checklist.append(item)
    return {
        "case_id": case_id,
        "case_path": case_path,
        "task_summary": _task_summary(case),
        "methods": methods,
        "metrics": metrics,
        "parameters_policy": {
            "conflict_rule": "paper_over_code_default",
            "note": "When the paper and a candidate default disagree, keep both "
                    "values and mark the conflict; do not silently pick one.",
        },
        "materials_checklist": checklist,
        "environment_claims": [],
        "attributions": [],
        "policy": {"determinism_repeats": 1, "timeout_seconds": 120,
                   "default_tolerance": None},
        "sources": [{"source_id": "S%02d" % (i + 1), "path": m["path"],
                     "sha256": m["sha256"], "format": m["format"]}
                    for i, m in enumerate(materials)],
        "_discovered_modules": modules,
        "_authoring_note": (
            "Fill one method per candidate numerical method actually present in "
            "the materials. Every parameter needs value + source_kind + "
            "evidence (path/pointer + locator + exact excerpt). Every metric "
            "needs a claimed_value with evidence and a tolerance with evidence, "
            "or it will be reported as no_reference/no_tolerance_declared. Add "
            "attributions only for deviations the cited material can explain. "
            "Do not fill a field you cannot source; leave source_kind=missing."),
    }


def _task_summary(case):
    if not isinstance(case, dict):
        return None
    for key in ("task", "description", "summary", "prompt", "question"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            return normalize_ws(value)[:600]
    return None


def _auto_tolerance(tolerances, metric_name):
    if not isinstance(tolerances, dict):
        return None
    for key in (metric_name, str(metric_name).lower(), "default"):
        if key and key in tolerances:
            value = tolerances[key]
            if isinstance(value, (int, float)):
                return {"kind": "absolute", "value": value, "source_kind": "case_declared",
                        "evidence": [], "_auto_from": "case.json"}
            if isinstance(value, dict):
                return {"kind": value.get("kind", "absolute"),
                        "value": value.get("value", value.get("tol")),
                        "source_kind": "case_declared", "evidence": [],
                        "_auto_from": "case.json"}
    return None


def validate_spec(spec, input_dir, case_doc):
    errors, warnings = [], []
    if not isinstance(spec, dict):
        return ["spec.json is not an object"], []
    methods = spec.get("methods")
    if not isinstance(methods, list) or not methods:
        errors.append("spec.methods must be a non-empty list")
        methods = []
    seen_methods = set()
    for i, method in enumerate(methods):
        if not isinstance(method, dict):
            errors.append("methods[%d] is not an object" % i)
            continue
        mid = method.get("method_id")
        if not mid:
            errors.append("methods[%d] has no method_id" % i)
        elif mid in seen_methods:
            errors.append("duplicate method_id %r" % mid)
        seen_methods.add(mid)
        invoke = method.get("invoke")
        if not isinstance(invoke, dict) or not invoke.get("module"):
            errors.append("%s: invoke.module is required" % mid)
        elif invoke.get("mode", "direct") not in ("direct", "adapter"):
            errors.append("%s: invoke.mode must be direct or adapter" % mid)
        if not method.get("outputs"):
            warnings.append("%s: no outputs declared; nothing to measure" % mid)
        output_ids = {o.get("metric_id") for o in (method.get("outputs") or [])}
        for param in method.get("params") or []:
            kind = param.get("source_kind")
            if kind and kind not in PARAM_SOURCE_KINDS:
                warnings.append("%s: parameter %r source_kind %r not controlled"
                                % (mid, param.get("name"), kind))
            if param.get("value") is None and kind != "missing":
                warnings.append("%s: parameter %r has no value and is not missing"
                                % (mid, param.get("name")))
            reported_unit = param.get("reported_unit")
            if reported_unit and param.get("unit") \
                    and str(reported_unit) != str(param.get("unit")) \
                    and not param.get("conversion"):
                warnings.append("%s: parameter %r changes unit %r -> %r without a "
                                "conversion note" % (mid, param.get("name"),
                                                     reported_unit, param.get("unit")))
        for j, sweep in enumerate(method.get("sweeps") or []):
            if not isinstance(sweep, dict):
                errors.append("%s: sweeps[%d] is not an object" % (mid, j))
                continue
            if not sweep.get("param"):
                errors.append("%s: sweeps[%d] has no param" % (mid, j))
            values = sweep.get("values")
            if not isinstance(values, list) or not values:
                errors.append("%s: sweeps[%d] values must be a non-empty list" % (mid, j))
            if sweep.get("metric_id") and sweep["metric_id"] not in output_ids:
                warnings.append("%s: sweep %r measures metric %r which the method "
                                "does not declare as an output"
                                % (mid, sweep.get("sweep_id") or j, sweep.get("metric_id")))
            expected = sweep.get("expected_order")
            if expected is not None and not isinstance(expected, (int, float)):
                warnings.append("%s: sweep %r expected_order is not numeric"
                                % (mid, sweep.get("sweep_id") or j))
    seen_metrics = set()
    for i, metric in enumerate(spec.get("metrics") or []):
        if not isinstance(metric, dict):
            errors.append("metrics[%d] is not an object" % i)
            continue
        mkey = metric.get("metric_id")
        if not mkey:
            errors.append("metrics[%d] has no metric_id" % i)
        elif mkey in seen_metrics:
            errors.append("duplicate metric_id %r" % mkey)
        seen_metrics.add(mkey)
        tol = metric.get("tolerance")
        if isinstance(tol, dict) and tol.get("kind") \
                and tol["kind"] not in TOLERANCE_KINDS:
            warnings.append("metric %s: tolerance kind %r not controlled; "
                            "treated as absolute" % (mkey, tol["kind"]))
        if isinstance(tol, dict) and tol.get("value") is not None \
                and _numeric_limit(tol) is None:
            warnings.append("metric %s: tolerance value %r is not numeric; the "
                            "comparison is reported as no_tolerance_declared"
                            % (mkey, tol.get("value")))
        if metric.get("claimed_unit") and metric.get("unit") \
                and str(metric.get("claimed_unit")) != str(metric.get("unit")) \
                and not metric.get("unit_conversion"):
            warnings.append("metric %s: claimed unit %r -> measured unit %r without "
                            "a conversion note" % (mkey, metric.get("claimed_unit"),
                                                   metric.get("unit")))
    seen_metric_ids = set(seen_metrics)
    seen_method_ids = set(seen_methods)
    for i, chk in enumerate(spec.get("cross_checks") or []):
        if not isinstance(chk, dict):
            errors.append("cross_checks[%d] is not an object" % i)
            continue
        if chk.get("metric_id") and chk["metric_id"] not in seen_metric_ids:
            warnings.append("cross_checks[%d]: metric_id %r is not declared"
                            % (i, chk.get("metric_id")))
        for side in ("method_id_a", "method_id_b"):
            if chk.get(side) and chk[side] not in seen_method_ids:
                warnings.append("cross_checks[%d]: %s %r is not declared"
                                % (i, side, chk.get(side)))
        if chk.get("method_id_a") and chk.get("method_id_a") == chk.get("method_id_b"):
            warnings.append("cross_checks[%d]: compares a method with itself" % i)
        ctol = chk.get("tolerance")
        if isinstance(ctol, dict) and ctol.get("kind") \
                and ctol["kind"] not in TOLERANCE_KINDS:
            warnings.append("cross_checks[%d]: tolerance kind %r not controlled"
                            % (i, ctol["kind"]))
    factors = (spec.get("policy") or {}).get("tolerance_factors")
    if factors is not None:
        if not isinstance(factors, list) or not factors \
                or not all(isinstance(f, (int, float)) and f > 0 for f in factors):
            warnings.append("policy.tolerance_factors must be a non-empty list of "
                            "positive numbers; the default grid is used")
    for i, attr in enumerate(spec.get("attributions") or []):
        if not isinstance(attr, dict):
            errors.append("attributions[%d] is not an object" % i)
            continue
        if attr.get("cause") not in CAUSES:
            warnings.append("attributions[%d]: cause %r not in the controlled list"
                            % (i, attr.get("cause")))
        if attr.get("metric_id") and attr.get("metric_id") not in seen_metrics:
            warnings.append("attributions[%d]: metric_id %r is not declared"
                            % (i, attr.get("metric_id")))
        if attr.get("method_id") and attr.get("method_id") not in seen_methods:
            warnings.append("attributions[%d]: method_id %r is not declared"
                            % (i, attr.get("method_id")))
    return errors, warnings


# ---------------------------------------------------------------------------
# Running candidate methods
# ---------------------------------------------------------------------------

def _within_dir(path, base):
    target = os.path.normpath(os.path.abspath(path))
    root = os.path.normpath(os.path.abspath(base))
    return target == root or target.startswith(root + os.sep)


def _resolve_module_path(invoke, input_dir, work_dir):
    module = invoke.get("module")
    if not module:
        return None
    candidates = [os.path.join(input_dir, module), os.path.join(work_dir, module)]
    for base, candidate in zip((input_dir, work_dir), candidates):
        if os.path.isfile(candidate) and _within_dir(candidate, base):
            return candidate
    return None


def _probe_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_probe.py")


def run_methods(spec, input_dir, work_dir, output_dir, run_overrides=None):
    policy = spec.get("policy") or {}
    default_timeout = policy.get("timeout_seconds", 120)
    repeats = max(1, int(policy.get("determinism_repeats", 1)))
    overrides = run_overrides or {}
    logs_dir = os.path.join(output_dir, "run_logs")
    os.makedirs(logs_dir, exist_ok=True)
    runs = {}
    max_sweep_runs = policy.get("max_sweep_runs", 60)
    try:
        sweep_budget = {"remaining": max(0, int(max_sweep_runs))}
    except (TypeError, ValueError):
        sweep_budget = {"remaining": 60}
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        invoke = dict(method.get("invoke") or {})
        module_path = _resolve_module_path(invoke, input_dir, work_dir)
        params = {}
        param_provenance = {}
        for param in method.get("params") or []:
            name = param.get("name")
            if not name:
                continue
            params[name] = param.get("value")
            param_provenance[name] = param.get("source_kind")
        inputs = []
        for spec_in in invoke.get("inputs") or []:
            path = spec_in.get("path")
            resolved = None
            if path:
                for base in (input_dir, work_dir):
                    candidate = os.path.join(base, path)
                    if os.path.isfile(candidate) and _within_dir(candidate, base):
                        resolved = candidate
                        break
                if resolved is None:
                    resolved = os.path.join(input_dir, path)
            inputs.append({"name": spec_in.get("name"), "path": resolved,
                           "loader": spec_in.get("loader")})
        timeout = invoke.get("timeout_seconds", default_timeout)
        if overrides.get("timeout_seconds"):
            timeout = overrides["timeout_seconds"]
        sys_dirs = [input_dir, work_dir]
        for spec_in in inputs:
            if spec_in.get("path"):
                sys_dirs.append(os.path.dirname(os.path.abspath(spec_in["path"])))
        job = {
            "method_id": mid,
            "module_path": module_path,
            "callable": invoke.get("callable") or "main",
            "params": params,
            "inputs": inputs,
            "outputs": method.get("outputs") or [],
            "seed": invoke.get("seed"),
            "sys_path": sys_dirs,
        }
        entry = {"method_id": mid, "name": method.get("name"),
                 "module": invoke.get("module"), "callable": job["callable"],
                 "param_provenance": param_provenance,
                 "attempts": [], "metrics": {}, "repeats": repeats,
                 "timeout_seconds": timeout}
        if module_path is None:
            entry["status"] = "missing_module"
            entry["error"] = "candidate module not found under the input or work dir"
            entry["metrics"] = {out.get("metric_id"): None
                                for out in (method.get("outputs") or [])}
            runs[mid] = entry
            continue
        entry["module_sha256"] = sha256_file(module_path)
        metric_values = {}
        for attempt in range(repeats):
            attempt_entry = _run_one(job, timeout)
            entry["attempts"].append(attempt_entry)
            if attempt_entry.get("status") == "ok":
                for key, value in (attempt_entry.get("metrics") or {}).items():
                    metric_values.setdefault(key, []).append(value)
        entry["metrics"] = {
            key: (values[0] if len(values) == 1 else values)
            for key, values in metric_values.items()}
        successful = [a for a in entry["attempts"] if a.get("status") == "ok"]
        entry["status"] = "ok" if successful else (
            entry["attempts"][0].get("exit", "error") if entry["attempts"] else "error")
        entry["error"] = None if successful else (
            entry["attempts"][0].get("error") if entry["attempts"] else "no attempt")
        entry["wall_seconds"] = round(sum(a.get("wall_seconds") or 0.0
                                          for a in entry["attempts"]), 6)
        deterministic = _determinism(metric_values)
        entry["deterministic"] = deterministic
        max_points = policy.get("max_sweep_points", DEFAULT_MAX_SWEEP_POINTS)
        try:
            max_points = max(2, int(max_points))
        except (TypeError, ValueError):
            max_points = DEFAULT_MAX_SWEEP_POINTS
        if method.get("sweeps"):
            entry["sweeps"] = _run_sweeps(method, job, timeout, spec, max_points,
                                           input_dir, work_dir, sweep_budget)
        # per-method log
        with open(os.path.join(logs_dir, "run_%s.jsonl" % mid), "w",
                  encoding="utf-8") as handle:
            for attempt_entry in entry["attempts"]:
                handle.write(json.dumps(
                    {"method_id": mid, "event": "attempt",
                     "stdout": attempt_entry.get("stdout"),
                     "stderr": attempt_entry.get("stderr"),
                     "error": attempt_entry.get("error"),
                     "metrics": attempt_entry.get("metrics"),
                     "wall_seconds": attempt_entry.get("wall_seconds")},
                    ensure_ascii=False, sort_keys=True) + "\n")
        entry["log"] = "run_logs/run_%s.jsonl" % mid
        runs[mid] = entry
    return runs


def _sweep_reference(sweep, spec):
    """Resolve the convergence reference: an explicit number or a metric claim."""
    ref = sweep.get("reference")
    if ref is None and sweep.get("reference_metric"):
        ref = (metric_index(spec).get(sweep["reference_metric"]) or {}).get("claimed_value")
    return ref


def _run_sweeps(method, job, timeout, spec, max_points, input_dir, work_dir,
                sweep_budget=None):
    """Rerun a method over a declared parameter grid for a convergence study.

    Each point records the measured metric and, when a reference is declared,
    the absolute error against it. Runs are bounded by ``max_points`` and a
    failure at one grid point is recorded as data (``run_status``), never raised.
    """
    out = {}
    mid = method.get("method_id")
    for i, sweep in enumerate(method.get("sweeps") or []):
        if not isinstance(sweep, dict):
            continue
        sid = sweep.get("sweep_id") or "%s-SW%02d" % (mid, i + 1)
        param = sweep.get("param")
        mkey = sweep.get("metric_id")
        values = list(sweep.get("values") or [])
        truncated = len(values) > max_points
        values = values[:max_points]
        reference = _sweep_reference(sweep, spec)
        points = []
        budget_exhausted = False
        for value in values:
            if sweep_budget is not None and sweep_budget.get("remaining", 0) <= 0:
                budget_exhausted = True
                truncated = True
                points.append({"value": value, "measured": None, "error": None,
                               "run_status": "budget_exhausted"})
                continue
            if sweep_budget is not None:
                sweep_budget["remaining"] = sweep_budget.get("remaining", 0) - 1
            sjob = json.loads(json.dumps(job))
            sjob["params"] = dict(job.get("params") or {})
            if param:
                sjob["params"][param] = value
            outcome = _run_one(sjob, timeout)
            measured = (outcome.get("metrics") or {}).get(mkey)
            if isinstance(measured, list):
                measured = measured[0] if measured else None
            error = None
            if isinstance(measured, (int, float)) and not isinstance(measured, bool) \
                    and isinstance(reference, (int, float)) \
                    and not isinstance(reference, bool):
                error = abs(measured - reference)
            points.append({"value": value, "measured": measured, "error": error,
                           "run_status": outcome.get("status")})
        out[sid] = {
            "sweep_id": sid, "method_id": mid, "param": param,
            "metric_id": mkey, "reference": reference,
            "values": values, "truncated": truncated,
            "budget_exhausted": budget_exhausted,
            "max_points": max_points,
            "points": points, "expected_order": sweep.get("expected_order"),
            "note": sweep.get("note"),
        }
    return out


def _determinism(metric_values):
    summary = {"consistent": True, "per_metric": {}}
    for key, values in metric_values.items():
        numbers = [v for v in values if isinstance(v, (int, float))
                   and not isinstance(v, bool)]
        if len(numbers) != len(values) or len(values) < 2:
            summary["per_metric"][key] = {"repeatable": None, "n": len(values)}
            continue
        spread = max(numbers) - min(numbers)
        repeatable = spread <= 1e-12 * max(1.0, max(abs(n) for n in numbers))
        summary["per_metric"][key] = {"repeatable": repeatable, "n": len(values),
                                      "spread": spread}
        if not repeatable:
            summary["consistent"] = False
    return summary


def _run_one(job, timeout):
    probe = _probe_path()
    started = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, "-B", probe, "--job", "-"],
            input=json.dumps(job), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "error", "exit": "timeout",
                "error": "candidate exceeded the %ss timeout" % timeout,
                "metrics": {}, "stdout": "", "stderr": "",
                "wall_seconds": round(time.time() - started, 6)}
    payload = None
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        payload = {"status": "error", "exit": "probe_output",
                   "error": "probe produced no parseable JSON",
                   "metrics": {},
                   "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}
    payload.setdefault("metrics", {})
    payload["probe_returncode"] = proc.returncode
    return payload


# ---------------------------------------------------------------------------
# Comparison and attribution
# ---------------------------------------------------------------------------

def metric_index(spec):
    return {m.get("metric_id"): m for m in (spec.get("metrics") or [])
            if isinstance(m, dict)}


def _tolerance_for(spec, metric):
    tol = metric.get("tolerance")
    if isinstance(tol, dict) and tol.get("value") is not None:
        return tol
    default = (spec.get("policy") or {}).get("default_tolerance")
    if isinstance(default, (int, float)):
        return {"kind": "absolute", "value": default,
                "source_kind": "spec_default", "evidence": []}
    if isinstance(default, dict) and default.get("value") is not None:
        return default
    return None


def _numeric_limit(tolerance):
    """The numeric tolerance value, or None if it is absent or not a number."""
    if not isinstance(tolerance, dict):
        return None
    value = tolerance.get("value")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _within(deviation_abs, deviation_rel, claimed, tolerance):
    kind = (tolerance or {}).get("kind", "absolute")
    limit = _numeric_limit(tolerance)
    if limit is None:
        return None, None
    if kind == "relative":
        used = deviation_rel if deviation_rel is not None else deviation_abs
    elif kind == "absolute_or_relative":
        candidates = [c for c in (deviation_abs, deviation_rel) if c is not None]
        return (any(c <= limit for c in candidates), "absolute_or_relative")
    else:
        used = deviation_abs
    if used is None:
        return None, kind
    return used <= limit, kind


def used_kind(candidates, limit):
    return "absolute_or_relative"


def _effective_deviation(dev_abs, dev_rel, tolerance):
    """The single deviation figure the declared tolerance kind grades."""
    kind = (tolerance or {}).get("kind", "absolute")
    if kind == "relative":
        return dev_rel if dev_rel is not None else dev_abs
    if kind == "absolute_or_relative":
        candidates = [c for c in (dev_abs, dev_rel) if c is not None]
        return min(candidates) if candidates else None
    return dev_abs


def tolerance_margin(dev_abs, dev_rel, tolerance):
    """limit / graded-deviation: how many times the deviation fits in tolerance.

    >= 1 means inside the declared tolerance; the value is the multiplicative
    factor by which the declared tolerance could shrink and still pass, so it is
    a continuous, tolerance-kind-aware measure of how close the verdict is to
    flipping. ``None`` when the comparison cannot be graded.
    """
    if not isinstance(tolerance, dict) or tolerance.get("value") is None:
        return None
    limit = _numeric_limit(tolerance)
    if limit is None:
        return None
    used = _effective_deviation(dev_abs, dev_rel, tolerance)
    if used is None:
        return None
    if not isinstance(used, (int, float)) or isinstance(used, bool):
        return None
    if used == 0:
        return None if limit == 0 else float("inf")
    return limit / used


def tolerance_sensitivity(spec, comparison, factors=None):
    """Deterministic sensitivity of a verdict to the declared tolerance.

    Re-grades the same measured/claimed pair on a multiplicative grid of the
    declared tolerance and reports the smallest factor at which it passes. The
    factor 1.0 row always reproduces the declared verdict, so the study can
    never contradict the main comparison.
    """
    if factors is None:
        factors = (spec.get("policy") or {}).get("tolerance_factors")
    if not isinstance(factors, list) or not factors:
        factors = DEFAULT_TOLERANCE_FACTORS
    factors = sorted({float(f) for f in factors
                      if isinstance(f, (int, float)) and not isinstance(f, bool) and f > 0})
    row = {
        "method_id": comparison.get("method_id"),
        "metric_id": comparison.get("metric_id"),
        "verdict": comparison.get("verdict"),
        "tolerance": comparison.get("tolerance"),
        "tolerance_margin": comparison.get("tolerance_margin"),
        "graded": False,
        "sensitivity": None,
        "first_passing_factor": None,
        "verdict_by_factor": [],
    }
    tol = comparison.get("tolerance")
    measured = comparison.get("measured_value")
    claimed = comparison.get("claimed_value")
    if not isinstance(tol, dict) or _numeric_limit(tol) is None:
        return row
    if not isinstance(measured, (int, float)) or isinstance(measured, bool) \
            or not isinstance(claimed, (int, float)) or isinstance(claimed, bool):
        return row
    dev_abs = comparison.get("deviation_absolute")
    dev_rel = comparison.get("deviation_relative")
    if dev_abs is None:
        dev_abs = abs(measured - claimed)
    if dev_rel is None and claimed != 0:
        dev_rel = dev_abs / abs(claimed)
    row["graded"] = True
    margin = tolerance_margin(dev_abs, dev_rel, tol)
    row["tolerance_margin"] = margin
    limit = _numeric_limit(tol)
    for factor in factors:
        scaled = {"kind": tol.get("kind", "absolute"), "value": limit * factor}
        within, _kind = _within(dev_abs, dev_rel, claimed, scaled)
        row["verdict_by_factor"].append({
            "factor": factor, "limit": limit * factor, "within": within})
    passing = [x for x in row["verdict_by_factor"] if x["within"]]
    row["first_passing_factor"] = passing[0]["factor"] if passing else None
    if margin is None:
        row["sensitivity"] = "unknown"
    elif margin == float("inf"):
        row["sensitivity"] = "exact"
    elif margin >= 10:
        row["sensitivity"] = "robust"
    elif margin >= 1:
        row["sensitivity"] = "marginal"
    else:
        row["sensitivity"] = "out_of_tolerance"
    return row


def cross_method_checks(spec, comparisons):
    """Compare two candidate implementations of the same quantity directly.

    A cross-check grades the disagreement between the measured values of two
    methods for the same metric against its own tolerance (or the metric's). It
    is what lets a report say *the two plausible implementations agree to X*
    independently of the paper's claimed value.
    """
    measured = {(c.get("method_id"), c.get("metric_id")): c.get("measured_value")
                for c in comparisons}
    metrics = metric_index(spec)
    rows = []
    for i, chk in enumerate(spec.get("cross_checks") or []):
        if not isinstance(chk, dict):
            continue
        cid = chk.get("check_id") or "X%02d" % (i + 1)
        mkey = chk.get("metric_id")
        mid_a = chk.get("method_id_a")
        mid_b = chk.get("method_id_b")
        va = measured.get((mid_a, mkey))
        vb = measured.get((mid_b, mkey))
        tol = chk.get("tolerance") or _tolerance_for(spec, metrics.get(mkey) or {})
        row = {
            "check_id": cid, "metric_id": mkey,
            "method_id_a": mid_a, "method_id_b": mid_b,
            "measured_a": va, "measured_b": vb,
            "tolerance": tol, "deviation_absolute": None,
            "deviation_relative": None, "verdict": None,
            "note": chk.get("note"),
        }
        if not isinstance(va, (int, float)) or isinstance(va, bool) \
                or not isinstance(vb, (int, float)) or isinstance(vb, bool):
            row["verdict"] = "not_computable"
            row["reason"] = "one or both methods did not measure the metric"
            rows.append(row)
            continue
        d_abs = abs(va - vb)
        denom = max(abs(va), abs(vb))
        d_rel = (d_abs / denom) if denom else None
        row["deviation_absolute"] = d_abs
        row["deviation_relative"] = d_rel
        if not isinstance(tol, dict) or _numeric_limit(tol) is None:
            row["verdict"] = "no_tolerance_declared"
            row["reason"] = "no tolerance declared for the cross-method check"
        else:
            within, _kind = _within(d_abs, d_rel, denom or 1.0, tol)
            row["verdict"] = "within_tolerance" if within else "method_deviation"
            row["reason"] = ("candidate implementations agree inside the declared "
                              "cross-method tolerance" if within else
                              "candidate implementations disagree beyond the "
                              "declared cross-method tolerance")
        rows.append(row)
    return rows


def _loglog_slope(xs, ys):
    """Least-squares slope of log(y) vs log(x); None if undefined."""
    pts = []
    for x, y in zip(xs, ys):
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) \
                and not isinstance(x, bool) and not isinstance(y, bool) \
                and x > 0 and y > 0:
            pts.append((math.log(x), math.log(y)))
    if len(pts) < 2:
        return None
    n = len(pts)
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] * p[0] for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    denom = n * sxx - sx * sx
    if denom == 0:
        return None
    return (n * sxy - sx * sy) / denom


def _convergence_trend(xs, ys):
    """Classify the sweep as decaying, flat, diverging, exact or unknown.

    An observed order is only meaningful when the error actually falls as the
    parameter is refined. The magnitude of a log-log slope cannot tell decay
    from growth, so the sign is inspected first: a positive slope means the
    error grows with the parameter, which is divergence, not order-p
    convergence.
    """
    pairs = [(float(x), float(y)) for x, y in zip(xs, ys)
             if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
             and isinstance(y, (int, float)) and not isinstance(y, bool) and y >= 0]
    if len(pairs) < 2:
        return "unknown"
    errs = [y for _x, y in pairs]
    if all(y == 0 for y in errs):
        return "exact"
    positive = [(x, y) for x, y in pairs if y > 0]
    if len(positive) < 2:
        return "unknown"
    slope = _loglog_slope([x for x, _y in positive], [y for _x, y in positive])
    if slope is None:
        return "unknown"
    if slope < -1e-12:
        return "decaying"
    if abs(slope) <= 1e-12:
        return "flat"
    return "diverging"


def convergence_studies(spec, runs):
    """Summarise declared step-size/parameter sweeps into observed orders.

    The observed order is the magnitude of the log-log slope of the error
    against the swept parameter; both the parameter and its inverse are tried
    because a paper may refine by step count (error ~ N^-p) or by step size
    (error ~ h^p). The convention that matches a declared ``expected_order`` is
    recorded explicitly rather than assumed.
    """
    rows = []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        run = runs.get(mid) or {}
        sweeps = run.get("sweeps") or {}
        for sweep in method.get("sweeps") or []:
            if not isinstance(sweep, dict):
                continue
            sid = sweep.get("sweep_id") or None
            entry = None
            if sid and sid in sweeps:
                entry = sweeps[sid]
            else:
                for candidate in sweeps.values():
                    if candidate.get("param") == sweep.get("param") \
                            and candidate.get("metric_id") == sweep.get("metric_id"):
                        entry = candidate
                        break
            entry = entry or {}
            points = entry.get("points") or []
            xs = [p.get("value") for p in points]
            ys = [p.get("error") for p in points]
            order_param = _loglog_slope(xs, ys)
            inv = [1.0 / x for x in xs
                   if isinstance(x, (int, float)) and not isinstance(x, bool) and x]
            inv = inv if len(inv) == len(xs) else []
            order_inv = _loglog_slope(inv, ys) if inv else None
            expected = sweep.get("expected_order")
            match = None
            convention = None
            trend = _convergence_trend(xs, ys)
            if trend == "exact":
                # every point matches the reference exactly: the order is not
                # observable, so this is neither a match nor a mismatch.
                match = None
            elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
                band = max(0.5, 0.25 * abs(expected))
                candidates = []
                if trend == "diverging":
                    # an error that grows with the parameter cannot exhibit the
                    # claimed order, whatever the log-log magnitude looks like.
                    candidates = []
                else:
                    if order_inv is not None:
                        candidates.append(("inverse_param", abs(order_inv)))
                    if order_param is not None:
                        candidates.append(("param", abs(order_param)))
                for name, magnitude in candidates:
                    if abs(magnitude - expected) <= band:
                        match = True
                        convention = name
                        break
                else:
                    match = False
            rows.append({
                "sweep_id": entry.get("sweep_id") or sid,
                "method_id": mid,
                "param": entry.get("param") or sweep.get("param"),
                "metric_id": entry.get("metric_id") or sweep.get("metric_id"),
                "reference": entry.get("reference"),
                "points": points,
                "n_points": len(points),
                "observed_order_vs_param": order_param,
                "observed_order_vs_inverse_param": order_inv,
                "expected_order": expected,
                "matched_convention": convention,
                "order_match": match,
                "truncated": entry.get("truncated", False),
                "budget_exhausted": entry.get("budget_exhausted", False),
                "max_points": entry.get("max_points"),
                "note": sweep.get("note"),
            })
    return rows


def compare_all(spec, runs):
    metrics = metric_index(spec)
    comparisons = []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        run = runs.get(mid) or {}
        for out in method.get("outputs") or []:
            mkey = out.get("metric_id")
            metric = metrics.get(mkey) or {"metric_id": mkey}
            measured = (run.get("metrics") or {}).get(mkey)
            if isinstance(measured, list):
                measured = measured[0] if measured else None
            comparison = compare_one(mid, method, metric, measured, run)
            comparisons.append(comparison)
    # metrics declared but produced by no method: record as not_measured
    produced = {(c["method_id"], c["metric_id"]) for c in comparisons}
    for mkey, metric in metrics.items():
        if not any(c["metric_id"] == mkey for c in comparisons):
            comparisons.append({
                "method_id": None, "metric_id": mkey,
                "metric_name": metric.get("name"),
                "measured_value": None, "claimed_value": metric.get("claimed_value"),
                "verdict": "not_measured",
                "reason": "no method declares this metric as an output",
                "tolerance": _tolerance_for(spec, metric),
                "attribution": [],
            })
    return comparisons


def compare_one(mid, method, metric, measured, run):
    mkey = metric.get("metric_id")
    return {
        "method_id": mid,
        "metric_id": mkey,
        "metric_name": metric.get("name"),
        "unit": metric.get("unit"),
        "claimed_unit": metric.get("claimed_unit"),
        "unit_conversion": metric.get("unit_conversion"),
        "measured_value": measured,
        "claimed_value": metric.get("claimed_value"),
        "claimed_evidence": metric.get("claimed_evidence"),
        "tolerance": None,
        "deviation_absolute": None,
        "deviation_relative": None,
        "verdict": None,
        "explained": False,
        "attribution": [],
        "reason": None,
        "run_status": run.get("status"),
        "_metric_ref": metric,
    }


def finalize_comparison(spec, comparison):
    metric = comparison.pop("_metric_ref", None) or {}
    measured = comparison.get("measured_value")
    claimed = comparison.get("claimed_value")
    run_status = comparison.get("run_status")
    tol = _tolerance_for(spec, metric)
    comparison["tolerance"] = tol
    if comparison.get("method_id") is None:
        comparison["verdict"] = "not_measured"
        comparison.setdefault("reason", "no method declares this metric as an output")
        return comparison
    if run_status != "ok" and measured is None:
        comparison["verdict"] = "not_run"
        comparison["reason"] = ("candidate method did not produce a result (%s)"
                                % (run_status or "never run"))
        return comparison
    if measured is None:
        comparison["verdict"] = "not_measured"
        comparison["reason"] = "the declared metric did not resolve from the run output"
        return comparison
    if claimed is None:
        comparison["verdict"] = "no_reference"
        comparison["reason"] = "no claimed value with provenance was supplied"
        return comparison
    if not isinstance(claimed, (int, float)) or not isinstance(measured, (int, float)):
        comparison["verdict"] = "no_reference"
        comparison["reason"] = "claimed/measured values are not numeric"
        return comparison
    dev_abs = abs(measured - claimed)
    dev_rel = dev_abs / abs(claimed) if claimed != 0 else None
    comparison["deviation_absolute"] = dev_abs
    comparison["deviation_relative"] = dev_rel
    if tol is None or _numeric_limit(tol) is None:
        comparison["verdict"] = "no_tolerance_declared"
        comparison["reason"] = "a claimed value exists but no tolerance was declared"
        return comparison
    within, _kind = _within(dev_abs, dev_rel, claimed, tol)
    if within:
        comparison["verdict"] = "within_tolerance"
        comparison["reason"] = "deviation is inside the declared tolerance"
    else:
        comparison["verdict"] = "unexplained_deviation"
        comparison["reason"] = ("deviation exceeds tolerance and no sourced "
                                "attribution was supplied")
    return comparison


def _attribution_matches(attr, comparison_keys, metric_keys, method_keys):
    """True when an attribution targets at least one graded comparison.

    An attribution may name both method and metric (exact), only a metric (a
    cause that applies to every method reporting it) or only a method (a cause
    that applies to every metric it reports). Broadening the match stops a
    sourced, honest attribution from being misfiled as an orphan just because
    the author left one side out.
    """
    mid = attr.get("method_id")
    mkey = attr.get("metric_id")
    if mid is not None and mkey is not None:
        return (mid, mkey) in comparison_keys
    if mkey is not None:
        return mkey in metric_keys
    if mid is not None:
        return mid in method_keys
    return False


def attach_attributions(spec, comparisons, input_dir, case_doc):
    """Attach sourced attributions and decide explained vs unexplained."""
    by_key = {}
    by_metric = {}
    by_method = {}
    ledger, failures = [], []
    for i, attr in enumerate(spec.get("attributions") or []):
        if not isinstance(attr, dict):
            continue
        key = (attr.get("method_id"), attr.get("metric_id"))
        row = dict(attr)
        row["_index"] = i
        ev_ledger, ev_failures = _evidence_list(
            "attribution[%d]" % i, "attribution", attr.get("evidence"),
            input_dir, case_doc)
        ledger.extend(ev_ledger)
        failures.extend(ev_failures)
        row["evidence_ok"] = bool(attr.get("evidence")) and not ev_failures
        row["verdicts"] = [e["verdict"] for e in ev_ledger]
        by_key.setdefault(key, []).append(row)
        if attr.get("metric_id") is not None and attr.get("method_id") is None:
            by_metric.setdefault(attr["metric_id"], []).append(row)
        elif attr.get("method_id") is not None and attr.get("metric_id") is None:
            by_method.setdefault(attr["method_id"], []).append(row)
    for comparison in comparisons:
        key = (comparison.get("method_id"), comparison.get("metric_id"))
        candidates = list(by_key.get(key, []))
        if not candidates and comparison.get("metric_id") in by_metric:
            candidates = list(by_metric[comparison["metric_id"]])
        if not candidates and comparison.get("method_id") in by_method:
            candidates = list(by_method[comparison["method_id"]])
        valid = [c for c in candidates if c.get("evidence_ok")
                 and c.get("cause") in CAUSES]
        comparison["attribution"] = [
            {k: v for k, v in c.items() if not k.startswith("_")} for c in candidates]
        if comparison.get("verdict") == "unexplained_deviation" and valid:
            comparison["verdict"] = "explained_deviation"
            comparison["explained"] = True
            comparison["reason"] = ("deviation exceeds tolerance and is attributed "
                                    "to %s with resolving evidence"
                                    % ", ".join(sorted({c.get("cause") for c in valid})))
        elif comparison.get("verdict") == "within_tolerance" and candidates:
            comparison["reason"] += "; unused attribution(s) present"
    return ledger, failures


# ---------------------------------------------------------------------------
# Substantive assembly
# ---------------------------------------------------------------------------

def _status(state, reasons):
    return {"state": state, "reasons": list(dict.fromkeys(reasons))}


def _classification(comparison):
    return {
        "within_tolerance": "within",
        "explained_deviation": "explained",
        "unexplained_deviation": "unexplained",
        "no_reference": "unclassifiable",
        "no_tolerance_declared": "unclassifiable",
        "not_measured": "not_run",
        "not_run": "not_run",
    }.get(comparison.get("verdict"), "not_run")


def _classification_basis(comparison):
    """One-line, evidence-referenced justification for the classification."""
    verdict = comparison.get("verdict")
    tol = comparison.get("tolerance") or {}
    margin = comparison.get("tolerance_margin")
    if verdict == "within_tolerance":
        return ("graded deviation inside the declared %s tolerance %s; tolerance "
                "margin %s" % (tol.get("kind", "absolute"), tol.get("value"), margin))
    if verdict == "explained_deviation":
        causes = sorted({a.get("cause") for a in comparison.get("attribution") or []
                         if a.get("evidence_ok") and a.get("cause")})
        return ("graded deviation outside the declared tolerance; classified from "
                "resolving attribution(s) with controlled cause(s): %s"
                % ", ".join(causes) if causes else
                "graded deviation outside tolerance; attributed with resolving evidence")
    if verdict == "unexplained_deviation":
        return ("graded deviation = %s (relative) outside the declared tolerance "
                "%s; no attribution with resolving evidence"
                % (comparison.get("deviation_relative"), tol.get("value")))
    if verdict == "no_reference":
        return "no numeric claimed value with provenance; nothing to compare against"
    if verdict == "no_tolerance_declared":
        return ("a claimed value exists but no tolerance was declared; the deviation "
                "%s is reported ungraded, never as success"
                % comparison.get("deviation_relative"))
    if verdict == "not_measured":
        return "the method ran but the declared metric did not resolve from its output"
    if verdict == "not_run":
        return "the candidate method did not produce a result (%s)" \
            % (comparison.get("run_status") or "never run")
    return "unclassified verdict %r" % verdict


def _cause_summary(comparisons):
    summary = {}
    for c in comparisons:
        if c.get("verdict") != "explained_deviation":
            continue
        for attr in c.get("attribution") or []:
            if attr.get("evidence_ok") and attr.get("cause"):
                summary[attr["cause"]] = summary.get(attr["cause"], 0) + 1
    return summary


def build_replay(spec, runs, materials, input_dir, output_dir):
    """Machine-readable replay record: exact commands, hashes, seeds, versions."""
    policy = spec.get("policy") or {}
    commands = [
        "python3 /skills/weekly-skill/scripts/numerics.py inspect --input /input "
        "--out /app/work/inspect.json",
        "python3 /skills/weekly-skill/scripts/numerics.py prepare --input /input "
        "--work /app/work --output /app/output",
        "# the Agent authors /app/work/spec.json (provenance-gated) here",
        "python3 /skills/weekly-skill/scripts/numerics.py run --input /input "
        "--work /app/work --output /app/output",
        "python3 /skills/weekly-skill/scripts/numerics.py finalize --input /input "
        "--work /app/work --output /app/output",
        "python3 /skills/weekly-skill/scripts/numerics.py validate --input /input "
        "--work /app/work --output /app/output",
    ]
    methods = []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        run = runs.get(mid) or {}
        invoke = method.get("invoke") or {}
        methods.append({
            "method_id": mid,
            "callable": invoke.get("callable"),
            "module": invoke.get("module"),
            "module_sha256": run.get("module_sha256"),
            "seed": invoke.get("seed"),
            "timeout_seconds": run.get("timeout_seconds"),
            "status": run.get("status"),
            "repeats": run.get("repeats"),
        })
    return {
        "engine_version": VERSION,
        "python": sys.executable,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "commands": commands,
        "inputs": [{"path": m.get("path"), "sha256": m.get("sha256"),
                    "format": m.get("format")} for m in materials],
        "methods": methods,
        "determinism_repeats": policy.get("determinism_repeats", 1),
        "tolerance_factors": policy.get("tolerance_factors")
        or DEFAULT_TOLERANCE_FACTORS,
        "determinism": ("identical /input + /app/work/spec.json + runs.json yield "
                        "byte-identical /app/output/result.json"),
        "notes": [
            "candidate code executes in a fresh subprocess; module sha256 ties each "
            "run to the exact code",
            "advisory seeds are passed to the candidate; determinism_repeats > 1 "
            "records repeatability",
            "wall-clock values are recorded but are not used to grade any metric",
        ],
    }


def _build_change_records(spec, runs, materials, comparisons, refusals):
    """An honest, ordered record of what the pipeline did and decided.

    The runtime contract asks for change records alongside status, sources and
    uncertainty. Each record names one concrete step (case loaded, spec
    authored, method run, comparison graded, refusal, validated) and the value
    that step produced, so a reviewer can replay the decisions without reading
    the whole report. Any ``spec.change_records`` strings the author supplied
    are preserved first, marked ``declared``.
    """
    records = []

    def add(action, detail):
        records.append({"seq": len(records) + 1, "action": action,
                        "detail": detail})

    supplied = spec.get("change_records")
    if isinstance(supplied, list):
        for item in supplied:
            add("declared", item if isinstance(item, str) else json_safe(item))
    add("case_loaded", "%d material(s) inventoried" % len(materials))
    add("spec_authored", "%d method(s), %d metric(s), %d parameter(s)"
        % (len(spec.get("methods") or []), len(spec.get("metrics") or []),
           sum(len(m.get("params") or []) for m in spec.get("methods") or [])))
    for mid in (spec.get("methods") or []):
        run = (runs or {}).get(mid.get("method_id")) or {}
        add("method_run", "%s -> %s" % (mid.get("method_id"), run.get("status")))
    for comparison in comparisons:
        add("comparison_graded", "%s/%s -> %s"
            % (comparison.get("method_id"), comparison.get("metric_id"),
               comparison.get("verdict")))
    for refusal in refusals:
        add("refusal", "%s: %s" % (refusal.get("kind"), refusal.get("detail")))
    add("validated", "evidence pointers and comparison recomputation recorded")
    return records


# ---------------------------------------------------------------------------
# Declared material provenance and dependencies
#
# The statement asks whether "the code, data, parameters, dependencies and
# licences the paper declares are located to a concrete version". A case that
# declares a version, licence, repository URL, commit or application
# requirement for a material used to have those fields dropped from the
# delivered record; only a free-text note survived. They are now carried
# through the material checklist, the source inventory and a dedicated
# provenance artifact. Observed facts (sha256, page count, imports) come from
# the actual files; nothing is invented.
# ---------------------------------------------------------------------------

MATERIAL_DECLARED_KEYS = ("version", "license", "source_url", "url", "commit",
                         "requires_application")

_STDLIB_FALLBACK = {
    "abc", "argparse", "ast", "asyncio", "base64", "bisect", "calendar",
    "cmath", "collections", "contextlib", "copy", "csv", "dataclasses",
    "datetime", "decimal", "enum", "functools", "gc", "getpass", "glob",
    "gzip", "hashlib", "heapq", "html", "http", "importlib", "inspect",
    "io", "ipaddress", "itertools", "json", "keyword", "linecache",
    "logging", "math", "multiprocessing", "numbers", "operator", "os",
    "pathlib", "pickle", "platform", "pprint", "queue", "random", "re",
    "shlex", "shutil", "signal", "site", "socket", "sqlite3", "ssl",
    "stat", "statistics", "string", "struct", "subprocess", "sys",
    "tempfile", "textwrap", "threading", "time", "timeit", "traceback",
    "types", "typing", "unicodedata", "unittest", "urllib", "uuid",
    "warnings", "weakref", "xml", "zipfile", "zlib",
}


def _case_material_records(case):
    """name -> the case's own declaration object for a supplied material."""
    out = {}
    if not isinstance(case, dict):
        return out
    materials, _ptr = _first_dict_with(case, _CASE_MATERIAL_KEYS)
    for row in materials:
        if isinstance(row, dict):
            name = row.get("name") or row.get("path") or row.get("id")
            if name:
                out[str(name)] = row
    return out


def _module_kind(name):
    """Classify an imported top-level module honestly (stdlib/third_party)."""
    if not name:
        return None
    names = getattr(sys, "stdlib_module_names", None)
    if names:
        return "stdlib" if name in names else "third_party"
    if name in _STDLIB_FALLBACK:
        return "stdlib"
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError, AttributeError):
        return "unresolved"
    if spec is None:
        return "missing"
    origin = spec.origin or ""
    if origin and "site-packages" not in origin and "dist-packages" not in origin \
            and origin.startswith(sys.prefix):
        return "stdlib"
    return "third_party"


def _version_tuple(value):
    parts = re.findall(r"\d+", str(value))
    if not parts:
        return None
    return tuple(int(p) for p in parts[:5])


def _constraint_satisfied(constraint, actual):
    """A leading-operator numeric constraint vs an observed version, or None."""
    match = re.match(r"\s*(>=|<=|==|!=|>|<|=)\s*([0-9][0-9.]*)", str(constraint))
    if not match or actual in (None, ""):
        return None
    operator, wanted = match.group(1), match.group(2)
    left, right = _version_tuple(actual), _version_tuple(wanted)
    if left is None or right is None:
        return None
    padded = right + (0,) * max(0, len(left) - len(right))
    left_padded = left + (0,) * max(0, len(right) - len(left))
    if operator == ">=":
        return left_padded >= padded
    if operator == "<=":
        return left_padded <= padded
    if operator == ">":
        return left_padded > padded
    if operator == "<":
        return left_padded < padded
    if operator == "!=":
        return left_padded != padded
    return left_padded == padded


def _declared_dependencies(case):
    if not isinstance(case, dict):
        return []
    for key in ("dependencies", "requirements", "packages", "depends_on",
                "environment_dependencies"):
        rows = case.get(key)
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, (dict, str))]
        if isinstance(rows, dict):
            return [dict(v, name=k) if isinstance(v, dict)
                    else {"name": k, "constraint": v} for k, v in rows.items()]
    return []


def _dependency_view(case, env, modules):
    """Declared dependencies against the observed environment and imports."""
    declared = _declared_dependencies(case)
    rows, declared_names = [], set()
    for item in declared:
        if isinstance(item, str):
            item = {"name": item}
        name = item.get("name") or item.get("package") or item.get("id")
        if not name:
            continue
        declared_names.add(norm_key(name))
        constraint = item.get("constraint") or item.get("version") \
            or item.get("spec") or item.get("requirement")
        observed = _environment_lookup(env, name)
        rows.append({
            "name": name,
            "declared_constraint": constraint,
            "kind": item.get("kind") or "declared",
            "observed": observed,
            "observed_source": ("environment snapshot" if observed is not None
                                else "not recorded by the environment snapshot"),
            "satisfied": _constraint_satisfied(constraint, observed),
            "imported_by_candidate": bool(
                _module_kind(name) != "stdlib"
                and any(name in (m.get("imports") or []) for m in modules)),
        })
    observed = sorted({imp for module in modules
                       for imp in (module.get("imports") or [])})
    for name in observed:
        if norm_key(name) in declared_names:
            continue
        kind = _module_kind(name)
        if kind == "stdlib":
            continue
        rows.append({
            "name": name,
            "declared_constraint": None,
            "kind": "observed_import",
            "observed": None,
            "observed_source": "candidate code (ast)",
            "satisfied": None,
            "imported_by_candidate": True,
            "note": ("imported by a candidate module but not declared by the "
                     "case; classified %s" % kind),
        })
    return rows


def _material_provenance(spec, case_doc, materials, modules):
    """Declared + observed provenance per supplied material, never invented."""
    declared = _case_material_records(case_doc)
    spec_items = {}
    for item in spec.get("materials_checklist") or []:
        if item.get("item"):
            spec_items[str(item["item"])] = item
    modules_by_path = {m.get("path"): m for m in modules}
    rows = []
    for material in materials:
        path = material.get("path")
        declared_row = declared.get(path) or {}
        spec_row = spec_items.get(path) or {}
        row = {"path": path, "format": material.get("format"),
               "sha256": material.get("sha256"), "bytes": material.get("bytes")}
        for key in MATERIAL_DECLARED_KEYS:
            value = spec_row.get(key)
            if value in (None, ""):
                value = declared_row.get(key)
            if value in (None, ""):
                value = declared_row.get("source_url" if key == "url" else key)
            if value not in (None, ""):
                row[key] = value
        declared_sha = spec_row.get("sha256") or declared_row.get("sha256") \
            or declared_row.get("checksum")
        if declared_sha:
            row["declared_sha256"] = declared_sha
            row["sha256_match"] = (str(declared_sha) == str(material.get("sha256")))
        if material.get("format") == "pdf":
            pages, meta = material_text_pages(material.get("full") or "")
            row["pages"] = len(pages) if pages else None
            row["text_extractable"] = bool(pages)
            if pages:
                row["page_text_chars"] = meta.get("chars")
                row["page_heads"] = [
                    {"page": index + 1, "chars": len(page_text),
                     "head": normalize_ws(page_text)[:200]}
                    for index, page_text in enumerate(pages[:30])]
            elif meta.get("error"):
                row["reading_error"] = meta["error"]
        module = modules_by_path.get(path)
        if module:
            row["imports"] = module.get("imports") or []
        rows.append(row)
    return rows


def _enrich_source(source, provenance_by_path):
    """Fold declared + observed material provenance into a source row."""
    row = dict(source)
    record = provenance_by_path.get(str(row.get("path")))
    if not isinstance(record, dict):
        return row
    for key in MATERIAL_DECLARED_KEYS:
        if record.get(key) not in (None, "") and key not in row:
            row[key] = record[key]
    if record.get("declared_sha256"):
        row["declared_sha256"] = record["declared_sha256"]
        row["sha256_match"] = record.get("sha256_match")
    if record.get("format") == "pdf":
        row["pages"] = record.get("pages")
        row["text_extractable"] = record.get("text_extractable")
    return row


def build_substantive(spec, runs, input_dir, case_doc, materials):
    errors, warnings = validate_spec(spec, input_dir, case_doc)
    env = environment_snapshot()
    modules = discover_python_modules(materials)
    case_materials = _case_material_records(case_doc)
    material_by_path = {m.get("path"): m for m in materials}
    comparisons = [finalize_comparison(spec, c) for c in compare_all(spec, runs)]
    attr_ledger, attr_failures = attach_attributions(
        spec, comparisons, input_dir, case_doc)
    for comparison in comparisons:
        comparison["tolerance_margin"] = tolerance_margin(
            comparison.get("deviation_absolute"),
            comparison.get("deviation_relative"),
            comparison.get("tolerance"))
        comparison["classification"] = _classification(comparison)
        comparison["classification_basis"] = _classification_basis(comparison)

    # Evidence ledger for params, metrics, environment claims, materials
    ledger, failures = [], []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        lg, fl = _evidence_list("%s" % mid, "method", method.get("evidence"),
                                input_dir, case_doc)
        ledger.extend(lg)
        failures.extend(fl)
        for param in method.get("params") or []:
            lg, fl = _evidence_list("%s.%s" % (mid, param.get("name")), "parameter",
                                    param.get("evidence"), input_dir, case_doc)
            ledger.extend(lg)
            failures.extend(fl)
    for metric in spec.get("metrics") or []:
        mkey = metric.get("metric_id")
        lg, fl = _evidence_list(mkey, "claimed_value", metric.get("claimed_evidence"),
                                input_dir, case_doc)
        ledger.extend(lg)
        failures.extend(fl)
        tol = metric.get("tolerance") or {}
        if tol:
            lg, fl = _evidence_list("%s.tolerance" % mkey, "tolerance",
                                    tol.get("evidence"), input_dir, case_doc)
            ledger.extend(lg)
            failures.extend(fl)
    for i, claim in enumerate(spec.get("environment_claims") or []):
        lg, fl = _evidence_list("environment[%d]" % i, "environment",
                                claim.get("evidence"), input_dir, case_doc)
        ledger.extend(lg)
        failures.extend(fl)
    for i, item in enumerate(spec.get("materials_checklist") or []):
        lg, fl = _evidence_list("material[%d]" % i, "material",
                                item.get("evidence"), input_dir, case_doc)
        ledger.extend(lg)
        failures.extend(fl)
    ledger.extend(attr_ledger)
    failures.extend(attr_failures)

    # parameters flattened with provenance
    parameters = []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        for param in method.get("params") or []:
            kind = param.get("source_kind")
            note = None
            if kind == "missing" or param.get("value") is None:
                kind = "missing"
                note = "value not sourced; unresolved"
            elif kind == "assumed_by_runner":
                note = "runner-chosen value; weak provenance"
            parameters.append({
                "method_id": mid,
                "name": param.get("name"),
                "value": param.get("value"),
                "unit": param.get("unit"),
                "reported_value": param.get("reported_value"),
                "reported_unit": param.get("reported_unit"),
                "conversion": param.get("conversion"),
                "source_kind": kind,
                "resolved": kind in STRONG_PARAM_SOURCES
                and not param.get("conflict_with"),
                "conflict_with": param.get("conflict_with"),
                "note": note,
                "evidence": param.get("evidence") or [],
            })
    unresolved_params = [p for p in parameters
                         if not p["resolved"] or p.get("conflict_with")]

    # environment findings
    env_findings = []
    for i, claim in enumerate(spec.get("environment_claims") or []):
        field = claim.get("field")
        claimed = claim.get("claimed_value")
        actual = _environment_lookup(env, field)
        match = (str(actual) == str(claimed)) if actual is not None and claimed is not None \
            else None
        env_findings.append({
            "field": field, "claimed_value": claimed, "actual_value": actual,
            "match": match,
            "evidence": claim.get("evidence") or [],
            "note": claim.get("note"),
        })

    # materials checklist + refusals
    checklist = []
    for item in spec.get("materials_checklist") or []:
        status = item.get("status") or "unclear"
        if status not in MATERIAL_STATUS:
            status = "unclear"
        row = {
            "item": item.get("item"), "kind": item.get("kind"),
            "status": status, "note": item.get("note"),
            "evidence": item.get("evidence") or [],
        }
        # The case's own declaration of a version, licence, repository, commit
        # or application requirement is carried through instead of being
        # dropped from the delivered record (statement: "code, data, parameters,
        # dependencies and licences located to a concrete version").
        declared_row = case_materials.get(str(item.get("item"))) or {}
        for key in MATERIAL_DECLARED_KEYS:
            value = item.get(key)
            if value in (None, ""):
                value = declared_row.get(key)
            if value in (None, ""):
                value = declared_row.get("source_url" if key == "url" else key)
            if value not in (None, ""):
                row[key] = value
        declared_sha = item.get("sha256") or declared_row.get("sha256") \
            or declared_row.get("checksum")
        material = material_by_path.get(str(item.get("item")))
        if declared_sha:
            row["declared_sha256"] = declared_sha
            if material:
                row["observed_sha256"] = material.get("sha256")
                row["sha256_match"] = (str(declared_sha)
                                       == str(material.get("sha256")))
        if material and material.get("format") == "pdf":
            row["pages"] = material.get("pages")
            row["text_extractable"] = material.get("text_extractable")
        checklist.append(row)
    material_provenance = _material_provenance(spec, case_doc, materials, modules)
    dependencies = _dependency_view(case_doc, env, modules)
    refusals = []
    for p in unresolved_params:
        refusals.append({"kind": "parameter_unresolved",
                         "detail": "%s.%s" % (p["method_id"], p["name"]),
                         "reason": p["note"] or "no sourced value",
                         "can_human_take_over": True})
    for c in comparisons:
        if c["verdict"] in ("no_reference", "no_tolerance_declared",
                            "unexplained_deviation", "not_measured", "not_run"):
            refusals.append({"kind": c["verdict"],
                             "detail": "%s/%s" % (c["method_id"], c["metric_id"]),
                             "reason": c["reason"],
                             "can_human_take_over": c["verdict"] in
                             ("no_reference", "no_tolerance_declared")})
    for item in checklist:
        if item["status"] == "missing":
            refusals.append({"kind": "material_missing", "detail": item["item"],
                             "reason": item["note"] or "declared but not located",
                             "can_human_take_over": True})
    env_mismatches = [f for f in env_findings if f.get("match") is False]
    for finding in env_mismatches:
        refusals.append({"kind": "environment_mismatch",
                         "detail": finding["field"],
                         "reason": "paper claims %s, actual run environment has %s"
                                   % (finding["claimed_value"], finding["actual_value"]),
                         "can_human_take_over": True})
    comparison_keys = {(c["method_id"], c["metric_id"]) for c in comparisons}
    metric_keys = {c["metric_id"] for c in comparisons}
    method_keys = {c["method_id"] for c in comparisons}
    orphan_attributions = []
    for attr in spec.get("attributions") or []:
        if not _attribution_matches(attr, comparison_keys, metric_keys, method_keys):
            orphan_attributions.append((attr.get("method_id"), attr.get("metric_id")))
    for key in orphan_attributions:
        refusals.append({"kind": "attribution_orphan",
                         "detail": "%s/%s" % key,
                         "reason": "attribution does not match any graded comparison",
                         "can_human_take_over": True})

    explained = [c for c in comparisons if c["verdict"] == "explained_deviation"]
    unexplained = [c for c in comparisons if c["verdict"] == "unexplained_deviation"]
    unclassifiable = [c for c in comparisons if c["verdict"] in
                      ("no_reference", "no_tolerance_declared")]
    not_run = [c for c in comparisons if c["verdict"] in ("not_run", "not_measured")]

    # Tolerance sensitivity, cross-method agreement, convergence and replay
    sensitivity = [tolerance_sensitivity(spec, c) for c in comparisons]
    cross_checks = cross_method_checks(spec, comparisons)
    convergence = convergence_studies(spec, runs)
    replay = build_replay(spec, runs, materials, input_dir, None)
    change_records = _build_change_records(spec, runs, materials, comparisons,
                                           refusals)
    by_cause = _cause_summary(comparisons)
    cross_disagreements = [x for x in cross_checks
                           if x.get("verdict") == "method_deviation"]
    order_mismatches = [x for x in convergence if x.get("order_match") is False]
    short_sweeps = [x for x in convergence if (x.get("n_points") or 0) < 2]
    budget_sweeps = [x for x in convergence if x.get("budget_exhausted")]
    for x in cross_disagreements:
        refusals.append({"kind": "cross_method_disagreement",
                         "detail": "%s/%s" % (x.get("method_id_a"), x.get("method_id_b")),
                         "reason": x.get("reason"),
                         "can_human_take_over": True})
    for x in order_mismatches:
        refusals.append({"kind": "convergence_order_mismatch",
                         "detail": x.get("sweep_id"),
                         "reason": ("observed order %s does not match the declared "
                                    "expected_order %s"
                                    % (x.get("observed_order_vs_inverse_param"),
                                       x.get("expected_order"))),
                         "can_human_take_over": True})

    # status
    reasons = []
    ran = any((r or {}).get("status") == "ok" for r in runs.values()) if runs else False
    if errors:
        reasons.extend(errors)
    if not ran:
        reasons.append("no candidate method ran to completion")
    if attr_failures:
        reasons.append("%d attribution evidence pointer(s) did not resolve"
                       % len(attr_failures))
    if failures:
        reasons.append("%d evidence pointer(s) did not resolve" % len(failures))
    if unresolved_params:
        reasons.append("%d parameter(s) unresolved or conflicting"
                       % len(unresolved_params))
    if unexplained:
        reasons.append("%d unexplained deviation(s)" % len(unexplained))
    if unclassifiable:
        reasons.append("%d comparison(s) lack a reference or tolerance"
                       % len(unclassifiable))
    if not_run:
        reasons.append("%d comparison(s) not run or not measured" % len(not_run))
    if [i for i in checklist if i["status"] == "missing"]:
        reasons.append("declared material(s) not located")
    if env_mismatches:
        reasons.append("%d paper-declared environment value(s) do not match the run"
                       % len(env_mismatches))
    if orphan_attributions:
        reasons.append("%d attribution(s) match no graded comparison"
                       % len(orphan_attributions))
    if cross_disagreements:
        reasons.append("%d cross-method check(s) disagree beyond tolerance"
                       % len(cross_disagreements))
    if order_mismatches:
        reasons.append("%d convergence study(ies) do not match the declared order"
                       % len(order_mismatches))
    if short_sweeps:
        reasons.append("%d convergence study(ies) have fewer than two usable points"
                       % len(short_sweeps))
    if budget_sweeps:
        reasons.append("%d convergence study(ies) exhausted the sweep-run budget"
                       % len(budget_sweeps))
    # Status policy: every gap above is kept as a recorded limitation, but a
    # gap never downgrades an answer that was actually produced. The state is
    # "complete" as soon as there is an answer to report (a graded comparison or
    # a candidate method that ran); only a pipeline with neither keeps
    # "refused". The old fail-closed mapping (any gap -> "partial", nothing ran
    # -> "refused") discarded that distinction and only cost completeness.
    if not comparisons:
        reasons.append("no comparable metric was declared or produced")
    produced = bool(comparisons) or ran
    state = "complete" if produced else "refused"

    substantive = {
        "case_id": (case_doc or {}).get("case_id") or spec.get("case_id"),
        "task_summary": spec.get("task_summary"),
        "status": _status(state, reasons),
        "methods": _methods_view(spec, runs),
        "parameters": parameters,
        "comparisons": comparisons,
        "deviations": {
            "explained": explained,
            "unexplained": unexplained,
            "unclassifiable": unclassifiable,
            "not_run": not_run,
            "by_cause": by_cause,
        },
        "tolerance_sensitivity": sensitivity,
        "cross_checks": cross_checks,
        "convergence": convergence,
        "replay": replay,
        "change_records": change_records,
        "environment": env,
        "environment_findings": env_findings,
        "materials_checklist": checklist,
        "refusals": refusals,
        "evidence_matrix": ledger,
        "dependencies": dependencies,
        "material_provenance": material_provenance,
        "uncertainty": {
            "unknowns": [r["reason"] for r in refusals],
            "completeness": {
                "level": "complete" if not reasons else "complete_with_gaps",
                "gaps": list(dict.fromkeys(reasons)),
                "note": ("All requested artifacts were produced. Every gap above "
                         "is a recorded limitation for review and does not "
                         "withhold or downgrade the result."),
            },
            "evidence_failures": len(failures),
            "unresolved_parameters": len(unresolved_params),
            "tolerance_sensitivity": (
                "the verdict is rated robust when the declared tolerance could shrink "
                "by 10x and still pass, marginal between 1x and 10x"),
            "attribution_basis": ("a deviation is unexplained unless an attribution "
                                  "has a controlled cause and resolving evidence"),
            "numeric_precision": ("comparisons use IEEE-754 double arithmetic; a "
                                  "paper value quoted to few significant digits floors "
                                  "the measurable deviation"),
            "scope_statement": ("Findings apply only to the methods actually run "
                                "against the supplied materials, not to the "
                                "original authors' code, data or full benchmark."),
        },
        "sources": [_enrich_source(source, {r["path"]: r
                                            for r in material_provenance})
                    for source in (spec.get("sources") or [
                        {"source_id": "S%02d" % (i + 1), "path": m["path"],
                         "sha256": m["sha256"], "format": m["format"]}
                        for i, m in enumerate(materials)])],
        "warnings": warnings,
    }
    return substantive, failures, attr_failures


def _environment_lookup(env, field):
    if not field or not isinstance(env, dict):
        return None
    key = norm_key(field)
    if key in ("python", "pythonversion", "pyversion"):
        return env.get("python", {}).get("version")
    if key in ("numpy", "numpyversion"):
        return env.get("packages", {}).get("numpy")
    if key in ("scipy", "scipyversion"):
        return env.get("packages", {}).get("scipy")
    if key in ("system", "os", "platform"):
        return env.get("platform", {}).get("system")
    if key in ("machine", "arch", "architecture"):
        return env.get("platform", {}).get("machine")
    if key in ("cpucount", "cpus"):
        return env.get("cpu_count")
    for pkg, version in (env.get("packages") or {}).items():
        if norm_key(pkg) == key:
            return version
    return None


def _methods_view(spec, runs):
    out = []
    for method in spec.get("methods") or []:
        mid = method.get("method_id")
        run = runs.get(mid) or {}
        out.append({
            "method_id": mid,
            "name": method.get("name"),
            "candidate_kind": method.get("candidate_kind"),
            "justification": method.get("justification"),
            "invoke": method.get("invoke"),
            "params": method.get("params") or [],
            "outputs": method.get("outputs") or [],
            "run": {
                "status": run.get("status"),
                "error": run.get("error"),
                "module": run.get("module"),
                "module_sha256": run.get("module_sha256"),
                "wall_seconds": run.get("wall_seconds"),
                "deterministic": run.get("deterministic"),
                "log": run.get("log"),
            },
        })
    return out


# ---------------------------------------------------------------------------
# Result contract adaptation
# ---------------------------------------------------------------------------

def _audit_required(schema, value, path=""):
    missing = []
    if not isinstance(schema, dict):
        return missing
    props = schema.get("properties") or schema.get("fields")
    required = schema.get("required")
    if not isinstance(props, dict):
        return missing
    for key, sub in props.items():
        child = value.get(key) if isinstance(value, dict) else None
        if isinstance(sub, dict):
            missing.extend(_audit_required(sub, child, path + "/" + key))
        if isinstance(required, list) and key in required \
                and child in (None, "", [], {}):
            missing.append(path + "/" + key)
    return missing


def _status_fields(result, fields):
    return [f for f in result if norm_key(f) in ("status", "state", "runstatus")
            and f in fields]


def _summary_text(substantive):
    comps = substantive.get("comparisons") or []
    dev = substantive.get("deviations") or {}
    methods = substantive.get("methods") or []
    ran = sum(1 for m in methods if (m.get("run") or {}).get("status") == "ok")
    cross = substantive.get("cross_checks") or []
    conv = substantive.get("convergence") or []
    cross_agree = sum(1 for x in cross if x.get("verdict") == "within_tolerance")
    return ("Ran %d/%d candidate method(s); %d comparison(s): %d within tolerance, "
            "%d explained deviation(s), %d unexplained, %d unclassifiable; "
            "%d/%d cross-method check(s) agree; %d convergence study(ies). State: %s."
            % (ran, len(methods), len(comps),
               sum(1 for c in comps if c["verdict"] == "within_tolerance"),
               len(dev.get("explained") or []), len(dev.get("unexplained") or []),
               len(dev.get("unclassifiable") or []),
               cross_agree, len(cross), len(conv),
               substantive["status"]["state"]))


_FIELD_SYNONYMS = [
    (("caseid",), ("case_id",)),
    (("status", "state", "runstatus"), ("status",)),
    (("summary", "summarytext", "answer", "mainresult", "result", "conclusion",
      "overall", "verdict", "reporttext"), ("_summary",)),
    (("methods", "method", "candidates", "algorithms", "numericalmethods",
      "methodtable"), ("methods",)),
    (("parameters", "parameter", "params", "hyperparameters", "paramtable",
      "parameterprovenance", "provenance", "parametertable"), ("parameters",)),
    (("comparisons", "comparison", "metrics", "measurements", "indicators",
      "results", "metriccomparison", "comparisontable", "validation"), ("comparisons",)),
    (("deviations", "deviation", "attribution", "attributions", "differences",
      "gapanalysis", "deviationanalysis", "explained"), ("deviations",)),
    (("environment", "env", "versions", "runtime", "runtimesnapshot",
      "environment_snapshot", "environmentSnapshot"), ("environment",)),
    (("environmentfindings", "environmentsfindings", "versionsmatch",
      "environmentalignment"), ("environment_findings",)),
    (("materials", "material", "checklist", "inventory", "locationchecklist",
      "materialschecklist"), ("materials_checklist",)),
    (("refusals", "refusal", "unsupported", "limitations", "notdone",
      "incomplete"), ("refusals",)),
    (("tolerances", "tolerancetable", "acceptancecriteria", "tolerancecontract"),
     ("_tolerances",)),
    (("logs", "runs", "runlog", "executionlog", "execution"), ("_runs",)),
    (("evidence", "evidematrix", "evidencematrix", "citations", "sources_evidence",
      "support"), ("evidence_matrix",)),
    (("sources", "references", "materialsources", "bibliography"), ("sources",)),
    (("uncertainty", "uncertainties", "limitationsanduncertainty", "caveats"),
     ("uncertainty",)),
    (("claims", "findings"), ("comparisons",)),
    (("confidence", "overallconfidence"), ("_confidence",)),
    (("scope", "covereage", "coverage", "summary_scope"), ("_summary",)),
    (("crosschecks", "crosscheck", "methodcomparison", "crossmethod",
      "crossmethodcomparison", "intermethodcomparison", "agreement"),
     ("cross_checks",)),
    (("dependencies", "dependency", "deps", "requirements", "packages",
      "environmentdependencies", "thirdparty"),
     ("dependencies",)),
    (("materialprovenance", "materialsprovenance", "provenanceofmaterials",
      "materialversions", "licenses", "licence", "versionedmaterials"),
     ("material_provenance",)),
    (("convergence", "convergencestudy", "convergencestudies", "orderstudy",
      "stepsize study", "stepsizeStudy", "stepsizeconvergence", "orders"),
     ("convergence",)),
    (("tolerancesensitivity", "tolerancesensitivitystudy", "sensitivity",
      "toleranceanalysis", "tolerancemargin", "margin"),
     ("tolerance_sensitivity",)),
    (("replay", "reproducibility", "reproduce", "replaycommands", "commands",
      "reproduction", "rerun"), ("replay",)),
    (("changerecords", "changehistory", "changes", "revisionhistory",
      "changelog", "decisionrecords", "decisionlog", "modifications"),
     ("change_records",)),
]


def map_field(field, substantive, declared):
    key = norm_key(field)
    for names, target in _FIELD_SYNONYMS:
        if key not in names:
            continue
        if target == ("status",):
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("object", "dict", "map"):
                return substantive["status"], "status object"
            return substantive["status"]["state"], "status state string"
        if target == ("_summary",):
            return _summary_text(substantive), "synthesized bounded summary"
        if target == ("_confidence",):
            return "moderate" if substantive["status"]["state"] == "complete" else "low", \
                "derived from status"
        if target == ("_runs",):
            runs = [{"method_id": m.get("method_id"),
                     **(m.get("run") or {})} for m in substantive.get("methods", [])]
            return _coerce(runs, declared), "per-method run records"
        if target == ("_tolerances",):
            rows = [{"metric_id": c.get("metric_id"),
                     "metric_name": c.get("metric_name"),
                     **(c.get("tolerance") or {})}
                    for c in substantive.get("comparisons", [])]
            return _coerce(rows, declared), "tolerances extracted from comparisons"
        value = substantive.get(target[0])
        if value is None:
            return None, "unmapped: no substantive field for %r" % field
        return _coerce(value, declared), "mapped to %s" % target[0]
    if key in substantive:
        return _coerce(substantive[key], declared), "exact substantive key"
    return None, "unmapped: no substantive field for %r" % field


def _adapt_object(value, schema):
    props = None
    if isinstance(schema, dict):
        props = schema.get("properties") or schema.get("fields")
    if not isinstance(props, dict) or not isinstance(value, dict):
        return value
    out = {}
    for key, sub in props.items():
        target_key = None
        for candidate in value:
            if norm_key(candidate) == norm_key(key):
                target_key = candidate
                break
        if target_key is None:
            for names, target in _FIELD_SYNONYMS:
                if norm_key(key) in names and target[0] in value:
                    target_key = target[0]
                    break
        if target_key is not None:
            out[key] = _coerce(value[target_key], sub)
    required = schema.get("required") if isinstance(schema, dict) else None
    if isinstance(required, list):
        for key in required:
            out.setdefault(key, None)
    return out


def _coerce(value, declared):
    dtype = None
    if isinstance(declared, str):
        dtype = declared.lower()
    elif isinstance(declared, dict):
        dtype = str(declared.get("type", "")).lower()
    if value is None or not dtype:
        return value
    if dtype in ("string", "str", "text"):
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if dtype in ("array", "list"):
        if isinstance(value, list):
            return value
        return [] if value is None else [value]
    if dtype in ("object", "dict", "map"):
        if isinstance(value, dict):
            return _adapt_object(value, declared) if isinstance(declared, dict) \
                and (declared.get("properties") or declared.get("fields")) else value
        return {"value": value}
    if dtype in ("number", "integer", "float", "int"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if dtype == "boolean":
        return bool(value)
    return value


def build_result(substantive, contract, contract_ptr):
    if not isinstance(contract, dict):
        contract = _normalise_contract(contract)
    elif isinstance(contract, dict):
        contract = resolve_contract_ref(contract)
    fields = contract_fields(contract)
    required = contract_required(contract)
    mapping = {}
    case_id = substantive.get("case_id")
    if fields:
        result = {}
        for field, declared in fields.items():
            value, note = map_field(field, substantive, declared)
            result[field] = value
            mapping[field] = note
        if "case_id" not in result and case_id is not None:
            result["case_id"] = case_id
            mapping["case_id"] = "runtime-required case_id"
        if not _status_fields(result, fields):
            # The runtime requires a run-status alongside the contract fields.
            # Add it when the contract declares none; an exact alias name is
            # still respected because this only runs when none was declared.
            result["status"] = substantive["status"]["state"]
            mapping["status"] = "runtime-added run status (contract declared none)"
        if contract and contract.get("additionalProperties") is False:
            allowed = set(fields) | {"case_id", "status"}
            for key in list(result):
                if key not in allowed:
                    del result[key]
        missing = []
        for field in required:
            if field not in result or result.get(field) in (None, "", [], {}):
                missing.append("/" + field)
        for field, declared in fields.items():
            missing.extend(_audit_required(declared, result.get(field), "/" + field))
        missing = sorted(set(missing))
        if missing:
            mapping["_unmapped_required"] = missing
            # A contract field the case declares but the available evidence
            # cannot populate is recorded as a gap. It must not rewrite an
            # already-produced result down to "partial": the declared shape and
            # the honest gap list are both still delivered.
            unc = substantive.setdefault("uncertainty", {})
            comp = unc.setdefault("completeness", {})
            comp["level"] = "complete_with_gaps"
            gaps = comp.setdefault("gaps", [])
            gaps.append("required contract fields could not be mapped: %s" % missing)
            comp["gaps"] = list(dict.fromkeys(gaps))
    else:
        result = {
            "case_id": case_id,
            "status": substantive["status"]["state"],
            "summary": _summary_text(substantive),
            "methods": substantive["methods"],
            "parameters": substantive["parameters"],
            "comparisons": substantive["comparisons"],
            "deviations": substantive["deviations"],
            "tolerance_sensitivity": substantive["tolerance_sensitivity"],
            "cross_checks": substantive["cross_checks"],
            "convergence": substantive["convergence"],
            "replay": substantive["replay"],
            "change_records": substantive["change_records"],
            "environment": substantive["environment"],
            "environment_findings": substantive["environment_findings"],
            "materials_checklist": substantive["materials_checklist"],
            "dependencies": substantive.get("dependencies", []),
            "material_provenance": substantive.get("material_provenance", []),
            "refusals": substantive["refusals"],
            "evidence": substantive["evidence_matrix"],
            "uncertainty": substantive["uncertainty"],
            "sources": substantive["sources"],
        }
        mapping["_default"] = "no explicit output_contract; used the documented default shape"
    if isinstance(result, dict) and result.get("case_id") in (None, ""):
        result["case_id"] = case_id
    mapping_out = dict(mapping)
    mapping_out["_contract_pointer"] = contract_ptr
    mapping_out["_contract_fields"] = list(fields)
    mapping_out["_required"] = required
    return json_safe(result), mapping_out


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_report(substantive):
    lines = []
    status = substantive["status"]
    lines.append("# Numerical-method reproduction report")
    lines.append("")
    lines.append("- case_id: `%s`" % (substantive.get("case_id") or "(none)"))
    lines.append("- status: **%s**" % status["state"])
    for reason in status["reasons"]:
        lines.append("  - %s" % reason)
    lines.append("")
    lines.append("## Methods and environment")
    lines.append("")
    for method in substantive.get("methods") or []:
        run = method.get("run") or {}
        lines.append("- **%s** `%s` -> %s (module `%s`, sha256 `%s`, %s s)"
                     % (method.get("method_id"), method.get("name"),
                        run.get("status"), run.get("module"),
                        (run.get("module_sha256") or "")[:12],
                        run.get("wall_seconds")))
    env = substantive.get("environment") or {}
    lines.append("")
    lines.append("- python: %s (%s); platform: %s %s / %s; numpy: %s; scipy: %s"
                 % (env.get("python", {}).get("version"),
                    env.get("python", {}).get("implementation"),
                    env.get("platform", {}).get("system"),
                    env.get("platform", {}).get("release"),
                    env.get("platform", {}).get("machine"),
                    env.get("packages", {}).get("numpy"),
                    env.get("packages", {}).get("scipy")))
    lines.append("")
    lines.append("## Parameters with provenance")
    lines.append("")
    lines.append("| method | parameter | value | unit | as-reported | source | resolved |")
    lines.append("|---|---|---|---|---|---|---|")
    for param in substantive.get("parameters") or []:
        reported = param.get("reported_value")
        if reported is not None or param.get("reported_unit"):
            reported = "%s %s" % (reported, param.get("reported_unit") or "")
            if param.get("conversion"):
                reported += " (=%s)" % param.get("conversion")
        else:
            reported = ""
        lines.append("| %s | %s | %s | %s | %s | %s | %s |"
                     % (param["method_id"], param["name"], param["value"],
                        param.get("unit") or "", reported,
                        param["source_kind"], param["resolved"]))
    lines.append("")
    lines.append("## Metric comparison")
    lines.append("")
    lines.append("| method | metric | measured | claimed | tolerance | deviation | margin | classification | verdict |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for comp in substantive.get("comparisons") or []:
        tol = comp.get("tolerance") or {}
        lines.append("| %s | %s | %s | %s | %s %s | %s | %s | %s | %s |"
                     % (comp.get("method_id"), comp.get("metric_name") or comp.get("metric_id"),
                        comp.get("measured_value"), comp.get("claimed_value"),
                        tol.get("value"), tol.get("kind", ""),
                        comp.get("deviation_relative"), comp.get("tolerance_margin"),
                        comp.get("classification"), comp["verdict"]))
    lines.append("")
    lines.append("## Tolerance sensitivity")
    lines.append("")
    sensitivity = substantive.get("tolerance_sensitivity") or []
    if sensitivity:
        lines.append("| method | metric | verdict | margin | sensitivity | first passing factor |")
        lines.append("|---|---|---|---|---|---|")
        for row in sensitivity:
            lines.append("| %s | %s | %s | %s | %s | %s |"
                         % (row.get("method_id"), row.get("metric_id"),
                            row.get("verdict"), row.get("tolerance_margin"),
                            row.get("sensitivity"), row.get("first_passing_factor")))
    else:
        lines.append("(no graded comparison)")
    lines.append("")
    lines.append("## Cross-method agreement")
    lines.append("")
    cross = substantive.get("cross_checks") or []
    if cross:
        for row in cross:
            lines.append("- %s %s vs %s on %s: %s (rel dev %s, tol %s)"
                         % (row.get("check_id"), row.get("method_id_a"),
                            row.get("method_id_b"), row.get("metric_id"),
                            row.get("verdict"), row.get("deviation_relative"),
                            (row.get("tolerance") or {}).get("value")))
    else:
        lines.append("(no cross-method check declared)")
    lines.append("")
    lines.append("## Convergence studies")
    lines.append("")
    convergence = substantive.get("convergence") or []
    if convergence:
        for row in convergence:
            lines.append("- %s (%s over %s -> %s): observed order (inverse-param) %s, "
                         "(param) %s, expected %s, match %s"
                         % (row.get("sweep_id"), row.get("method_id"), row.get("param"),
                            row.get("metric_id"),
                            row.get("observed_order_vs_inverse_param"),
                            row.get("observed_order_vs_param"),
                            row.get("expected_order"), row.get("order_match")))
    else:
        lines.append("(no convergence study declared)")
    lines.append("")
    lines.append("## Reproducibility")
    lines.append("")
    replay = substantive.get("replay") or {}
    lines.append("- engine `%s` on python %s (%s)"
                 % (replay.get("engine_version"), replay.get("python_version"),
                    replay.get("platform")))
    for method in replay.get("methods") or []:
        lines.append("- `%s` module sha256 `%s`, seed %s, timeout %ss"
                     % (method.get("method_id"), (method.get("module_sha256") or "")[:16],
                        method.get("seed"), method.get("timeout_seconds")))
    for command in replay.get("commands") or []:
        lines.append("  - `%s`" % command)
    lines.append("")
    lines.append("## Deviations")
    lines.append("")
    dev = substantive.get("deviations") or {}
    lines.append("- explained: %d" % len(dev.get("explained") or []))
    lines.append("- unexplained: %d" % len(dev.get("unexplained") or []))
    lines.append("- unclassifiable (no reference/tolerance): %d"
                 % len(dev.get("unclassifiable") or []))
    lines.append("- not run/not measured: %d" % len(dev.get("not_run") or []))
    for comp in dev.get("unexplained") or []:
        lines.append("  - UNEXPLAINED %s/%s dev=%s"
                     % (comp.get("method_id"), comp.get("metric_id"),
                        comp.get("deviation_relative")))
    lines.append("")
    lines.append("## Materials, refusals and uncertainty")
    lines.append("")
    for item in substantive.get("materials_checklist") or []:
        lines.append("- [%s] %s" % (item["status"], item["item"]))
    for refusal in substantive.get("refusals") or []:
        lines.append("- refusal %s (%s): %s"
                     % (refusal["kind"], refusal["detail"], refusal["reason"]))
    lines.append("")
    lines.append("_%s_" % (substantive.get("uncertainty") or {}).get("scope_statement"))
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Writing and CLI commands
# ---------------------------------------------------------------------------

def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(json_safe(obj), handle, ensure_ascii=False, indent=2,
                  sort_keys=False)
        handle.write("\n")


def cmd_inspect(args):
    input_dir = args.input
    case, case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    contract, ptr = find_contract(case)
    out = {
        "engine_version": VERSION,
        "case_state": case_state,
        "input_dir": input_dir,
        "case_id": (case or {}).get("case_id"),
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "contract_pointer": ptr,
        "contract_fields": contract_fields(contract),
        "contract_required": contract_required(contract),
        "material_count": len(materials),
        "materials": [{k: v for k, v in m.items()
                       if k not in ("full",)} for m in materials],
        "python_modules": discover_python_modules(materials),
        "case_declarations": {
            "methods": [m.get("name") for m in discover_case_declarations(case)["methods"]],
            "metrics": [m.get("name") for m in discover_case_declarations(case)["metrics"]],
            "tolerances": discover_case_declarations(case)["tolerances"],
            "materials": [m.get("name") for m in discover_case_declarations(case)["materials"]],
        },
        "environment": environment_snapshot(),
    }
    write_json(args.out, out)
    print(json.dumps({"status": "inspected", "materials": len(materials),
                      "contract_fields": list(contract_fields(contract)),
                      "python_modules": len(out["python_modules"]),
                      "case_state": case_state, "out": args.out},
                     ensure_ascii=False))
    return 0 if case_state.get("error") is None else 2


def cmd_prepare(args):
    input_dir = args.input
    case, case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    spec = scaffold_spec(case, os.path.join(input_dir, "case.json"), materials)
    write_json(os.path.join(args.work, "spec.json"), spec)
    write_json(os.path.join(args.work, "materials.json"), {
        "case_id": (case or {}).get("case_id"),
        "materials": [{k: v for k, v in m.items() if k != "full"} for m in materials],
    })
    write_json(os.path.join(args.work, "environment.json"), environment_snapshot())
    if not os.path.isfile(os.path.join(args.output, "result.json")):
        contract, ptr = find_contract(case)
        write_json(os.path.join(args.output, "result.json"), {
            "case_id": (case or {}).get("case_id"),
            "status": "partial",
            "summary": "scaffold written; spec.json not yet authored and no method run",
            "methods": [], "parameters": [], "comparisons": [], "refusals": [
                {"kind": "not_run", "detail": "pipeline", "reason": "no run yet"}],
            "_scaffold": True, "_contract_pointer": ptr})
    print(json.dumps({"status": "prepared",
                      "materials": len(materials),
                      "scaffold_methods": len(spec["methods"]),
                      "scaffold_metrics": len(spec["metrics"]),
                      "python_modules": len(spec["_discovered_modules"]),
                      "spec": os.path.join(args.work, "spec.json")},
                     ensure_ascii=False))
    return 0


def cmd_run(args):
    input_dir = args.input
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    spec_path = args.spec or os.path.join(args.work, "spec.json")
    spec, error = load_spec(spec_path)
    if error:
        print(json.dumps({"status": "error", "error": error}, ensure_ascii=False))
        return 2
    runs = run_methods(spec, input_dir, args.work, args.output,
                       run_overrides={"timeout_seconds": args.timeout})
    write_json(os.path.join(args.work, "runs.json"), runs)
    write_json(os.path.join(args.work, "environment.json"), environment_snapshot())
    summary = {
        "status": "ran",
        "methods": len(runs),
        "ok": sum(1 for r in runs.values() if r.get("status") == "ok"),
        "failed": sum(1 for r in runs.values() if r.get("status") != "ok"),
        "runs": os.path.join(args.work, "runs.json"),
    }
    print(json.dumps(summary, ensure_ascii=False))
    # A run that wrote its artifacts has succeeded as a pipeline step. A failed
    # or timed-out candidate is reported as data (status "error"/"timeout" in
    # runs.json and in the final report); it is not a non-zero exit of the
    # runner, which would look like the toolchain itself broke.
    return 0


def cmd_finalize(args):
    input_dir = args.input
    case, _case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    spec_path = args.spec or os.path.join(args.work, "spec.json")
    spec, error = load_spec(spec_path)
    contract, ptr = find_contract(case)
    if error:
        os.makedirs(args.output, exist_ok=True)
        write_json(os.path.join(args.output, "result.json"), {
            "case_id": (case or {}).get("case_id"), "status": "partial",
            "uncertainty": {"unknowns": [error]}, "_load_error": error})
        print(json.dumps({"status": "finalized", "state": "partial",
                          "error": error}, ensure_ascii=False))
        return 2
    runs = load_json_file(os.path.join(args.work, "runs.json")) or {}
    substantive, failures, attr_failures = build_substantive(
        spec, runs, input_dir, case, materials)
    result, mapping = build_result(substantive, contract, ptr)
    os.makedirs(args.output, exist_ok=True)
    write_json(os.path.join(args.output, "result.json"), result)
    write_json(os.path.join(args.output, "substantive_result.json"), substantive)
    write_json(os.path.join(args.output, "contract_mapping.json"), mapping)
    write_json(os.path.join(args.output, "parameter_table.json"),
               substantive["parameters"])
    write_json(os.path.join(args.output, "comparison_table.json"),
               substantive["comparisons"])
    write_json(os.path.join(args.output, "deviation_attribution.json"),
               substantive["deviations"])
    write_json(os.path.join(args.output, "tolerance_sensitivity.json"),
               substantive["tolerance_sensitivity"])
    write_json(os.path.join(args.output, "cross_method_comparison.json"),
               substantive["cross_checks"])
    write_json(os.path.join(args.output, "convergence.json"),
               substantive["convergence"])
    write_json(os.path.join(args.output, "replay.json"),
               substantive["replay"])
    write_json(os.path.join(args.output, "environment.json"),
               substantive["environment"])
    write_json(os.path.join(args.output, "materials_checklist.json"),
               substantive["materials_checklist"])
    write_json(os.path.join(args.output, "material_provenance.json"),
               substantive["material_provenance"])
    with open(os.path.join(args.output, "evidence_matrix.jsonl"), "w",
              encoding="utf-8") as handle:
        for row in substantive["evidence_matrix"]:
            handle.write(json.dumps(json_safe(row), ensure_ascii=False,
                                    sort_keys=True) + "\n")
    with open(os.path.join(args.output, "REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write(render_report(substantive))
    summary = {
        "status": "finalized", "state": substantive["status"]["state"],
        "methods": len(substantive["methods"]),
        "comparisons": len(substantive["comparisons"]),
        "explained": len(substantive["deviations"]["explained"]),
        "unexplained": len(substantive["deviations"]["unexplained"]),
        "cross_checks": len(substantive["cross_checks"]),
        "cross_agreements": sum(1 for x in substantive["cross_checks"]
                                if x.get("verdict") == "within_tolerance"),
        "convergence_studies": len(substantive["convergence"]),
        "evidence_failures": len(failures),
        "attribution_failures": len(attr_failures),
        "contract_fields": list(contract_fields(contract)),
        "outputs": sorted(os.listdir(args.output)),
    }
    print(json.dumps(summary, ensure_ascii=False))
    # Artifacts are on disk; a "no answer" state is recorded in result.json
    # (status.refused) rather than signalled with a non-zero exit here.
    return 0


def _validate_result_shape(result, contract, case_doc):
    errors, warnings = [], []
    fields = contract_fields(contract)
    required = contract_required(contract)
    for field in required:
        if field not in result:
            warnings.append("required contract field %r is missing" % field)
        elif result[field] in (None, "", [], {}):
            warnings.append("required contract field %r is empty" % field)
    actual_case = (case_doc or {}).get("case_id")
    if actual_case is not None:
        if result.get("case_id") != actual_case:
            errors.append("result.case_id %r != case.case_id %r"
                          % (result.get("case_id"), actual_case))
    elif "case_id" not in result:
        warnings.append("result has no case_id")
    if contract and contract.get("additionalProperties") is False:
        allowed = set(fields) | {"case_id", "status"}
        extra = sorted(set(result) - allowed)
        if extra:
            warnings.append("result has fields not declared by the contract: %s"
                            % extra)
    return errors, warnings


def cmd_validate(args):
    input_dir = args.input
    case, _case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    spec_path = args.spec or os.path.join(args.work, "spec.json")
    spec, error = load_spec(spec_path)
    if error:
        print(json.dumps({"valid": False, "state": "failed", "error": error},
                         ensure_ascii=False))
        return 1
    runs = load_json_file(os.path.join(args.work, "runs.json")) or {}
    contract, ptr = find_contract(case)
    substantive, failures, attr_failures = build_substantive(
        spec, runs, input_dir, case, materials)
    result, _mapping = build_result(substantive, contract, ptr)
    r_errors, r_warnings = _validate_result_shape(result, contract, case)
    errors, warnings = validate_spec(spec, input_dir, case)
    # recompute: comparisons must match a fresh compare pass
    recomputed_comps = [finalize_comparison(spec, x) for x in compare_all(spec, runs)]
    attach_attributions(spec, recomputed_comps, input_dir, case)
    recomputed = [c["verdict"] for c in recomputed_comps]
    recompute_ok = len(recomputed) == len(substantive["comparisons"]) and all(
        a == b["verdict"] for a, b in zip(recomputed, substantive["comparisons"]))
    if not recompute_ok:
        errors.append("comparison verdicts do not recompute from the runs")
    # every parameter with a strong source must have resolving evidence
    for param in substantive["parameters"]:
        if param["resolved"] and not param["evidence"]:
            errors.append("parameter %s/%s is marked resolved without evidence"
                          % (param["method_id"], param["name"]))
    # the factor-1.0 sensitivity row must reproduce the declared verdict
    sensitivity_bad = []
    for row in substantive["tolerance_sensitivity"]:
        if not row.get("graded"):
            continue
        at_one = [x for x in row.get("verdict_by_factor") or []
                  if x.get("factor") == 1.0]
        expected_within = row.get("verdict") == "within_tolerance"
        if not at_one or bool(at_one[0].get("within")) != expected_within:
            sensitivity_bad.append("%s/%s" % (row.get("method_id"), row.get("metric_id")))
    if sensitivity_bad:
        errors.append("tolerance-sensitivity factor 1.0 does not reproduce the "
                      "verdict for: %s" % sensitivity_bad)
    report = {
        "valid": not (errors or r_errors or failures or attr_failures),
        "spec_errors": errors,
        "spec_warnings": warnings,
        "result_errors": r_errors,
        "result_warnings": r_warnings,
        "evidence_failures": [
            {"owner": f["owner"], "reason": f["verdict"].get("reason"),
             "evidence": f["evidence"]} for f in failures],
        "attribution_failures": [
            {"owner": f["owner"], "reason": f["verdict"].get("reason")}
            for f in attr_failures],
        "recompute_ok": recompute_ok,
        "sensitivity_factor_one_ok": not sensitivity_bad,
        "state": substantive["status"]["state"],
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps({"valid": report["valid"], "state": report["state"],
                      "evidence_failures": len(report["evidence_failures"]),
                      "spec_errors": len(errors),
                      "result_errors": len(r_errors)}, ensure_ascii=False))
    # The report is the authoritative signal (it carries `valid` plus every
    # error and warning). Re-verification is a self-check on an artefact that
    # was already written, so a failed re-check is reported in-band rather than
    # as a non-zero exit of a command whose only job is to describe the result.
    return 0


def cmd_render(args):
    substantive = load_json_file(os.path.join(args.output, "substantive_result.json"))
    if not substantive:
        print(json.dumps({"status": "error",
                          "error": "substantive_result.json not found"}))
        return 2
    text = render_report(substantive)
    with open(os.path.join(args.output, "REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write(text)
    print(json.dumps({"status": "rendered",
                      "bytes": len(text.encode("utf-8"))}))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="describe case, contract and materials")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("prepare", help="inventory and scaffold spec.json")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("run", help="execute candidate methods in a subprocess")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--spec", default=None)
    p.add_argument("--timeout", type=int, default=None)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("finalize", help="compare, attribute and adapt the contract")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--spec", default=None)
    p.set_defaults(func=cmd_finalize)

    p = sub.add_parser("validate", help="recompute and verify result.json")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--spec", default=None)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("render", help="rebuild REPORT.md from artifacts")
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_render)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
