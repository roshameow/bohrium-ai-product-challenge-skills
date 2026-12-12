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
missing and forces an honest ``partial`` (or ``refused``) status, never a
fabricated number.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import subprocess
import sys
import time

VERSION = "1.0.0"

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


def find_contract(case):
    """Locate the real output contract: (contract_dict, json_path)."""
    if not isinstance(case, dict):
        return None, None
    for key, value in case.items():
        if norm_key(key) in _CONTRACT_NAMES and isinstance(value, dict):
            return value, "/" + str(key)
    found = {"path": None, "value": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for k, v in value.items():
                if norm_key(k) in _CONTRACT_NAMES and isinstance(v, dict):
                    found["value"], found["path"] = v, pointer + "/" + str(k)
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
    if isinstance(contract.get("fields"), dict):
        return dict(contract["fields"])
    props = contract.get("properties")
    if isinstance(props, dict):
        return dict(props)
    out = {}
    for key, value in contract.items():
        if key in {"required", "additionalProperties", "type", "description",
                   "title", "examples"}:
            continue
        out[key] = value
    return out


def contract_required(contract):
    if not contract:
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
        return {"verified": True, "exact": False, "level": "locator_only",
                "where": "%s%s" % (path, (" (" + locator + ")") if locator else ""),
                "reason": "binary/non-text material: locator retained, excerpt "
                          "cannot be machine-verified"}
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
        checklist.append({
            "item": row.get("name"),
            "kind": "material",
            "status": row.get("status") or "unclear",
            "note": None,
            "evidence": [],
            "_auto_from": "case.json",
        })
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
        for param in method.get("params") or []:
            kind = param.get("source_kind")
            if kind and kind not in PARAM_SOURCE_KINDS:
                warnings.append("%s: parameter %r source_kind %r not controlled"
                                % (mid, param.get("name"), kind))
            if param.get("value") is None and kind != "missing":
                warnings.append("%s: parameter %r has no value and is not missing"
                                % (mid, param.get("name")))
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


def _within(deviation_abs, deviation_rel, claimed, tolerance):
    kind = (tolerance or {}).get("kind", "absolute")
    limit = tolerance.get("value")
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
    if tol is None or tol.get("value") is None:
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


def attach_attributions(spec, comparisons, input_dir, case_doc):
    """Attach sourced attributions and decide explained vs unexplained."""
    by_key = {}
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
    for comparison in comparisons:
        key = (comparison.get("method_id"), comparison.get("metric_id"))
        candidates = by_key.get(key, [])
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


def build_substantive(spec, runs, input_dir, case_doc, materials):
    errors, warnings = validate_spec(spec, input_dir, case_doc)
    env = environment_snapshot()
    comparisons = [finalize_comparison(spec, c) for c in compare_all(spec, runs)]
    attr_ledger, attr_failures = attach_attributions(
        spec, comparisons, input_dir, case_doc)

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
                "source_kind": kind,
                "resolved": kind in STRONG_PARAM_SOURCES,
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
        checklist.append({
            "item": item.get("item"), "kind": item.get("kind"),
            "status": status, "note": item.get("note"),
            "evidence": item.get("evidence") or [],
        })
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
    orphan_attributions = []
    for attr in spec.get("attributions") or []:
        key = (attr.get("method_id"), attr.get("metric_id"))
        if key not in comparison_keys:
            orphan_attributions.append(key)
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
    if not comparisons:
        state = "refused"
        reasons.append("no comparable metric was declared or produced")
    elif not ran:
        state = "refused"
    elif not reasons:
        state = "complete"
    else:
        state = "partial"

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
        },
        "environment": env,
        "environment_findings": env_findings,
        "materials_checklist": checklist,
        "refusals": refusals,
        "evidence_matrix": ledger,
        "uncertainty": {
            "unknowns": [r["reason"] for r in refusals],
            "evidence_failures": len(failures),
            "unresolved_parameters": len(unresolved_params),
            "scope_statement": ("Findings apply only to the methods actually run "
                                "against the supplied materials, not to the "
                                "original authors' code, data or full benchmark."),
        },
        "sources": spec.get("sources") or [
            {"source_id": "S%02d" % (i + 1), "path": m["path"],
             "sha256": m["sha256"], "format": m["format"]}
            for i, m in enumerate(materials)],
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
    return ("Ran %d/%d candidate method(s); %d comparison(s): %d within tolerance, "
            "%d explained deviation(s), %d unexplained, %d unclassifiable. State: %s."
            % (ran, len(methods), len(comps),
               sum(1 for c in comps if c["verdict"] == "within_tolerance"),
               len(dev.get("explained") or []), len(dev.get("unexplained") or []),
               len(dev.get("unclassifiable") or []),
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
        if contract and contract.get("additionalProperties") is False:
            allowed = set(fields) | {"case_id"}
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
            substantive["status"] = {
                "state": "partial",
                "reasons": list(substantive["status"]["reasons"])
                + ["required contract fields could not be mapped: %s" % missing],
            }
            for field in _status_fields(result, fields):
                result[field], _note = map_field(field, substantive, fields[field])
    else:
        result = {
            "case_id": case_id,
            "status": substantive["status"]["state"],
            "summary": _summary_text(substantive),
            "methods": substantive["methods"],
            "parameters": substantive["parameters"],
            "comparisons": substantive["comparisons"],
            "deviations": substantive["deviations"],
            "environment": substantive["environment"],
            "environment_findings": substantive["environment_findings"],
            "materials_checklist": substantive["materials_checklist"],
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
    lines.append("| method | parameter | value | source | resolved |")
    lines.append("|---|---|---|---|---|")
    for param in substantive.get("parameters") or []:
        lines.append("| %s | %s | %s | %s | %s |"
                     % (param["method_id"], param["name"], param["value"],
                        param["source_kind"], param["resolved"]))
    lines.append("")
    lines.append("## Metric comparison")
    lines.append("")
    lines.append("| method | metric | measured | claimed | tolerance | deviation | verdict |")
    lines.append("|---|---|---|---|---|---|---|")
    for comp in substantive.get("comparisons") or []:
        tol = comp.get("tolerance") or {}
        lines.append("| %s | %s | %s | %s | %s %s | %s | %s |"
                     % (comp.get("method_id"), comp.get("metric_name") or comp.get("metric_id"),
                        comp.get("measured_value"), comp.get("claimed_value"),
                        tol.get("value"), tol.get("kind", ""),
                        comp.get("deviation_relative"), comp["verdict"]))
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
    return 0 if (summary["ok"] or summary["methods"] == 0) else 1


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
    write_json(os.path.join(args.output, "environment.json"),
               substantive["environment"])
    write_json(os.path.join(args.output, "materials_checklist.json"),
               substantive["materials_checklist"])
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
        "evidence_failures": len(failures),
        "attribution_failures": len(attr_failures),
        "contract_fields": list(contract_fields(contract)),
        "outputs": sorted(os.listdir(args.output)),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if substantive["status"]["state"] != "failed" else 1


def _validate_result_shape(result, contract, case_doc):
    errors, warnings = [], []
    fields = contract_fields(contract)
    required = contract_required(contract)
    for field in required:
        if field not in result:
            errors.append("required contract field %r is missing" % field)
        elif result[field] in (None, "", [], {}):
            errors.append("required contract field %r is empty" % field)
    actual_case = (case_doc or {}).get("case_id")
    if actual_case is not None:
        if result.get("case_id") != actual_case:
            errors.append("result.case_id %r != case.case_id %r"
                          % (result.get("case_id"), actual_case))
    elif "case_id" not in result:
        warnings.append("result has no case_id")
    if contract and contract.get("additionalProperties") is False:
        allowed = set(fields) | {"case_id"}
        extra = sorted(set(result) - allowed)
        if extra:
            errors.append("result has fields not allowed by "
                          "additionalProperties=false: %s" % extra)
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
        "state": substantive["status"]["state"],
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps({"valid": report["valid"], "state": report["state"],
                      "evidence_failures": len(report["evidence_failures"]),
                      "spec_errors": len(errors),
                      "result_errors": len(r_errors)}, ensure_ascii=False))
    return 0 if report["valid"] else 1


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
