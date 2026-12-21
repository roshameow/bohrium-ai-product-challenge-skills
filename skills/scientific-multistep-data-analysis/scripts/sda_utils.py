#!/usr/bin/env python3
"""Small dependency-free helpers shared by the multi-step analysis skill.

All functions are deterministic and use only the Python standard library.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
from pathlib import Path

SKILL_VERSION = "1.0.0"
SKILL_NAME = "scientific-multistep-data-analysis"

# Tokens treated as missing after trimming. Matching is case-insensitive for
# Latin tokens; Chinese tokens are matched verbatim.
DEFAULT_MISSING_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", "-", "--", "?", ".",
    "missing", "unknown", "not available", "无", "缺失", "空", "未知",
}

_ID_NAME_RE = re.compile(
    r"(?:^|[\s_\-/])(id|index|idx|no|number|编号|序号|行号)(?:$|[\s_\-/])",
    re.IGNORECASE,
)
_GROUP_NAME_RE = re.compile(
    r"(class|category|group|label|species|type|kind|treatment|arm|cohort|"
    r"类别|分类|分组|组别|种类|品种|处理)",
    re.IGNORECASE,
)


def canonical_key(name: str) -> str:
    """Normalise a column name for tolerant matching (never used to rename)."""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(name).strip().lower())


def is_missing(value, extra_tokens=None) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str):
        token = value.strip().lower()
        if token in DEFAULT_MISSING_TOKENS:
            return True
        if extra_tokens and token in {str(x).strip().lower() for x in extra_tokens}:
            return True
    return False


def clean_string(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value if value != "" else None
    return value


def to_float(value):
    """Return float or None. Never raises on arbitrary input."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip()
        if s == "":
            return None
        s = s.replace(",", "")
        # Do not silently turn percentages into fractions; keep magnitude and
        # let the data dictionary decide the unit.
        if s.endswith("%"):
            s = s[:-1].strip()
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def is_int_like(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value) and value.is_integer()
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        try:
            int(s)
            return True
        except ValueError:
            return False
    return False


def guess_name_role(name: str, values=None) -> str:
    """Heuristic role: identifier / category / numeric / text / datetime.

    This only proposes a role; the pipeline records the evidence and lets a
    data dictionary or explicit config override it.
    """
    norm = str(name).strip()
    ck = canonical_key(norm)
    if _ID_NAME_RE.search(" " + norm + " ") or ck in {"id", "index", "idx", "编号", "序号"}:
        return "identifier"
    if _GROUP_NAME_RE.search(norm):
        return "categorical_hint"
    if values is not None:
        non_missing = [v for v in values if not is_missing(v)]
        if non_missing:
            nums = [to_float(v) for v in non_missing]
            n_num = sum(1 for v in nums if v is not None)
            if n_num / len(non_missing) >= 0.95:
                distinct = {round(v, 10) for v in nums if v is not None}
                if len(distinct) == 1:
                    return "constant"
                return "numeric"
            if _looks_datetime(non_missing):
                return "datetime"
            return "text"
    return "text"


def _looks_datetime(values) -> bool:
    sample = [str(v).strip() for v in values[:50] if not is_missing(v)]
    if not sample:
        return False
    hits = 0
    for s in sample:
        if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?$", s):
            hits += 1
    return hits / len(sample) >= 0.9


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sanitize_json(value):
    """Convert non-finite floats to None and normalise tuples/sets."""
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): sanitize_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize_json(v) for v in value]
    if isinstance(value, (Path,)):
        return str(value)
    return value


def rnd(value, digits=10):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, digits)
    return value


def rnd_tree(value, digits=10):
    if isinstance(value, float):
        return rnd(value, digits)
    if isinstance(value, dict):
        return {k: rnd_tree(v, digits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rnd_tree(v, digits) for v in value]
    return value


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    obj = sanitize_json(obj)
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def deterministic_timestamp(explicit=None):
    if explicit:
        return explicit
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch and epoch.strip().isdigit():
        return _dt.datetime.fromtimestamp(int(epoch), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # A fixed default keeps packages/tests reproducible unless the caller asks
    # for wall-clock time. The CLI passes --timestamp or --wall-clock.
    return "1970-01-01T00:00:00Z"


def wall_clock_timestamp():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_num(value, digits=4):
    if value is None:
        return "NA"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return "NA"
        if value != 0 and (abs(value) >= 1e6 or abs(value) < 1e-4):
            return f"{value:.{digits}e}"
        return f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return str(value)


def fmt_p(p):
    if p is None:
        return "NA"
    if p < 1e-4:
        return f"{p:.3e}"
    return f"{p:.4f}"


def safe_filename(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", str(name)).strip("_")
    return s[:60] or "figure"


def rank_average(values):
    """Average ranks (1-based) with ties handled."""
    indexed = sorted(enumerate(values), key=lambda t: t[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg
        i = j + 1
    return ranks
