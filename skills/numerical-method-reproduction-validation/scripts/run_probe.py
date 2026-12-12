#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Probe: run one candidate numerical method in an isolated subprocess.

Invoked by ``scripts/numerics.py run``; not intended to be used directly.
The probe imports a Python module *by path* (outside any package requirement),
sets deterministic seeds, calls the declared entry point with the declared
parameters and loaded inputs, applies deterministic reducers to the returned
structure, and prints a single JSON object on stdout.

Design rules:
  * standard library only; numpy is used *only if already importable* and only
    to improve type handling, never required;
  * every failure is reported as data (status=error) -- the probe never
    tracebacks to the caller;
  * stdout/stderr produced by the candidate code are captured and returned, so
    the caller can keep a reproducible log;
  * the job is read from ``--job FILE`` or stdin.
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import math
import os
import random
import sys
import time
import traceback

_NUMPY = "unset"


def _np():
    """Return numpy if it is importable, else None (never required)."""
    global _NUMPY
    if _NUMPY == "unset":
        try:
            import numpy  # noqa: WPS433
            _NUMPY = numpy
        except Exception:  # noqa: BLE001
            _NUMPY = None
    return _NUMPY


def _array_like(value):
    """Return a flat python list for a numpy-like array, else None."""
    np = _np()
    if np is not None and isinstance(value, np.ndarray):
        return value.ravel().tolist()
    if hasattr(value, "tolist") and hasattr(value, "shape") \
            and not isinstance(value, (list, tuple, dict, str, bytes)):
        try:
            return list(value.tolist())
        except Exception:  # noqa: BLE001
            return None
    return None


# ---------------------------------------------------------------------------
# JSON safety
# ---------------------------------------------------------------------------

def json_safe(value, depth=0, max_items=200):
    """Convert a value into JSON-safe primitives, with bounded size."""
    if depth > 6:
        return "<max-depth>"
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        out = {}
        for i, (k, v) in enumerate(value.items()):
            if i >= max_items:
                out["_truncated"] = True
                break
            out[str(k)] = json_safe(v, depth + 1, max_items)
        return out
    if isinstance(value, (list, tuple)):
        out = [json_safe(v, depth + 1, max_items) for v in value[:max_items]]
        if len(value) > max_items:
            out.append("<truncated>")
        return out
    # numpy arrays / scalars and other objects
    np = _np()
    if np is not None:
        try:
            if isinstance(value, np.ndarray):
                return json_safe(value.tolist(), depth + 1, max_items)
            if isinstance(value, np.generic):
                return json_safe(value.item(), depth + 1, max_items)
        except Exception:  # noqa: BLE001
            pass
    return str(value)[:2000]


def to_float_list(value):
    """Best-effort flattening of a sequence of numbers (numpy optional)."""
    arr = _array_like(value)
    if arr is not None:
        value = arr
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    np = _np()
    for item in value:
        if isinstance(item, (list, tuple)):
            sub = to_float_list(item)
            if sub is None:
                return None
            out.extend(sub)
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            out.append(float(item))
        elif np is not None and isinstance(item, np.generic):
            out.append(float(item))
        else:
            return None
    return out


# ---------------------------------------------------------------------------
# Pointer walking and reducers
# ---------------------------------------------------------------------------

def pointer_get(document, pointer):
    if pointer in (None, "", "/"):
        return document
    tokens = [t for t in str(pointer).split("/")]
    if tokens and tokens[0] == "":
        tokens = tokens[1:]
    node = document
    for token in tokens:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, (list, tuple)):
            try:
                node = node[int(token)]
            except (ValueError, IndexError):
                return None
        elif isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        else:
            arr = _array_like(node)
            if arr is None:
                return None
            try:
                node = arr[int(token)]
            except (ValueError, IndexError):
                return None
    return node


def _as_list(value):
    arr = _array_like(value)
    if arr is not None:
        return arr
    if isinstance(value, (list, tuple)):
        return list(value)
    return None


def reduce_value(value, reduce_name, reference=None):
    """Apply a deterministic reducer to a (possibly nested) value."""
    if reduce_name in (None, "identity"):
        return value
    if reduce_name == "count":
        seq = _as_list(value)
        return len(seq) if seq is not None else (0 if value is None else 1)
    if reduce_name in ("first", "last"):
        seq = _as_list(value)
        if seq is None:
            return value
        if not seq:
            return None
        return seq[0] if reduce_name == "first" else seq[-1]
    if reduce_name in ("min", "max", "sum", "mean", "abs_max", "l2", "rms",
                       "rmse", "std"):
        nums = to_float_list(value)
        if nums is None:
            try:
                nums = [float(value)]
            except (TypeError, ValueError):
                return None
        if not nums:
            return None
        if reduce_name == "min":
            return min(nums)
        if reduce_name == "max":
            return max(nums)
        if reduce_name == "sum":
            return math.fsum(nums)
        if reduce_name == "mean":
            return math.fsum(nums) / len(nums)
        if reduce_name == "abs_max":
            return max(abs(x) for x in nums)
        if reduce_name == "l2":
            return math.sqrt(math.fsum(x * x for x in nums))
        if reduce_name == "rms":
            return math.sqrt(math.fsum(x * x for x in nums) / len(nums))
        if reduce_name == "rmse":
            return math.sqrt(math.fsum(x * x for x in nums) / len(nums))
        if reduce_name == "std":
            mean = math.fsum(nums) / len(nums)
            return math.sqrt(math.fsum((x - mean) ** 2 for x in nums) / len(nums))
    if reduce_name in ("argmin", "argmax"):
        nums = to_float_list(value)
        if not nums:
            return None
        if reduce_name == "argmin":
            return min(range(len(nums)), key=lambda i: nums[i])
        return max(range(len(nums)), key=lambda i: nums[i])
    if reduce_name in ("diff_max_abs", "diff_l2", "rel_diff_max_abs"):
        nums = to_float_list(value)
        refs = to_float_list(reference)
        if nums is None or refs is None or len(nums) != len(refs):
            return None
        diffs = [a - b for a, b in zip(nums, refs)]
        if reduce_name == "diff_max_abs":
            return max((abs(d) for d in diffs), default=None)
        if reduce_name == "diff_l2":
            return math.sqrt(math.fsum(d * d for d in diffs))
        denom = max((abs(b) for b in refs), default=0.0)
        return (max((abs(d) for d in diffs), default=None) / denom) if denom else None
    if reduce_name == "loglog_slope":
        nums = to_float_list(value)
        if nums is None or len(nums) < 2:
            return None
        xs = [float(i + 1) for i in range(len(nums))]
        positive = True
        for x, y in zip(xs, nums):
            if x <= 0 or y <= 0:
                positive = False
                break
        if not positive:
            return None
        lx = [math.log(x) for x in xs]
        ly = [math.log(y) for y in nums]
        mx = math.fsum(lx) / len(lx)
        my = math.fsum(ly) / len(ly)
        num = math.fsum((a - mx) * (b - my) for a, b in zip(lx, ly))
        den = math.fsum((a - mx) ** 2 for a in lx)
        return (num / den) if den else None
    return None


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_input(path, loader):
    if loader in (None, "auto"):
        suffix = os.path.splitext(path)[1].lower()
        loader = {".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl",
                  ".csv": "csv", ".tsv": "tsv"}.get(suffix, "text")
    if loader == "text":
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    if loader in ("lines", "jsonl"):
        with open(path, encoding="utf-8", errors="replace") as handle:
            rows = [line.rstrip("\n") for line in handle if line.strip()]
        if loader == "jsonl":
            return [json.loads(r) for r in rows]
        return rows
    if loader == "json":
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    if loader in ("csv", "tsv"):
        delim = "\t" if loader == "tsv" else ","
        with open(path, encoding="utf-8", newline="") as handle:
            return [row for row in csv.reader(handle, delimiter=delim)]
    raise ValueError("unknown loader %r" % loader)


def import_module_by_path(path):
    name = "candidate_%s" % abs(hash(os.path.abspath(path)))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot build an import spec for %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def resolve_callable(module, dotted):
    node = module
    for part in str(dotted or "").split("."):
        if not part:
            continue
        node = getattr(node, part)
    return node


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run_job(job):
    started = time.time()
    out = {
        "method_id": job.get("method_id"),
        "status": "ok",
        "exit": "ok",
        "metrics": {},
        "metric_errors": [],
        "stdout": "",
        "stderr": "",
        "error": None,
        "traceback_tail": None,
        "result_preview": None,
        "wall_seconds": None,
        "python": {"executable": sys.executable,
                   "version": sys.version.split()[0]},
    }
    module_path = job["module_path"]
    callable_name = job.get("callable") or "main"
    params = dict(job.get("params") or {})
    inputs = list(job.get("inputs") or [])
    outputs = list(job.get("outputs") or [])
    for spec in outputs:
        out["metrics"][spec.get("metric_id") or spec.get("name")] = None
    seed = job.get("seed")

    # make the candidate's own directory and the supplied input/work dirs
    # importable, so an adapter can `import` a supplied module
    extra = [os.path.dirname(os.path.abspath(module_path))]
    extra.extend(p for p in (job.get("sys_path") or []) if p)
    for entry in reversed(extra):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    if not os.path.isfile(module_path):
        out["status"] = "error"
        out["exit"] = "missing_module"
        out["error"] = "module not found: %s" % module_path
        out["wall_seconds"] = round(time.time() - started, 6)
        return out

    # deterministic seeds
    if seed is not None:
        random.seed(seed)
        np = _np()
        if np is not None:
            try:
                np.random.seed(int(seed) % (2 ** 32))
            except Exception:  # noqa: BLE001
                pass

    buffer_out, buffer_err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer_out), contextlib.redirect_stderr(buffer_err):
            module = import_module_by_path(module_path)
            func = resolve_callable(module, callable_name)
            if not callable(func):
                raise TypeError("%r is not callable" % callable_name)
            kwargs = dict(params)
            for spec in inputs:
                kwargs[str(spec["name"])] = load_input(spec["path"], spec.get("loader"))
            result = func(**kwargs)
    except Exception as exc:  # noqa: BLE001
        out["stdout"] = buffer_out.getvalue()[-20000:]
        out["stderr"] = buffer_err.getvalue()[-20000:]
        out["status"] = "error"
        out["exit"] = "exception"
        out["error"] = "%s: %s" % (exc.__class__.__name__, exc)
        out["traceback_tail"] = traceback.format_exc()[-4000:]
        out["wall_seconds"] = round(time.time() - started, 6)
        return out

    out["stdout"] = buffer_out.getvalue()[-20000:]
    out["stderr"] = buffer_err.getvalue()[-20000:]
    out["result_preview"] = json_safe(result)

    for spec in outputs:
        metric_id = spec.get("metric_id") or spec.get("name")
        try:
            raw = pointer_get(result, spec.get("path"))
            reference = None
            if spec.get("reference_path"):
                reference = pointer_get(result, spec["reference_path"])
            value = reduce_value(raw, spec.get("reduce"), reference)
            numeric = json_safe(value)
            if isinstance(numeric, bool) or numeric is None:
                metric_value = numeric
            elif isinstance(numeric, (int, float)):
                metric_value = numeric
            else:
                metric_value = numeric
            out["metrics"][metric_id] = metric_value
        except Exception as exc:  # noqa: BLE001
            out["metric_errors"].append({"metric_id": metric_id,
                                         "error": "%s: %s" % (exc.__class__.__name__, exc)})
            out["metrics"][metric_id] = None
    out["wall_seconds"] = round(time.time() - started, 6)
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    job_path = None
    if "--job" in argv:
        job_path = argv[argv.index("--job") + 1]
    try:
        if job_path and job_path != "-":
            with open(job_path, encoding="utf-8") as handle:
                job = json.load(handle)
        else:
            job = json.loads(sys.stdin.read())
        result = run_job(job)
    except Exception as exc:  # noqa: BLE001
        result = {"status": "error", "exit": "probe_error",
                  "error": "%s: %s" % (exc.__class__.__name__, exc),
                  "traceback_tail": traceback.format_exc()[-4000:]}
    sys.stdout.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
