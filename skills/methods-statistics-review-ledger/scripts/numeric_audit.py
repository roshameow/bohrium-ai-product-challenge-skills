#!/usr/bin/env python3
"""Deterministic numeric re-computation for the methods/statistics review.

The ledger's `error`-typed findings must be *recomputable*. This module re-derives
the numbers a manuscript reports from the numbers it also reports, using only the
Python standard library:

    N01  k/n (pct%)               percentage vs numerator/denominator
    N02  ci_estimate_center       a difference-scale 95% CI is symmetric about est
    N03  estimate_ci_p            SE, z and two-sided p implied by est + 95% CI
    N04  chi_square_df_p          p from chi-square and df; df from the stated table
    N05  t_df_p                   two-sided p from t and df
    N06  f_df_p                   p from F(d1, d2)
    N07  or_rr_from_2x2           OR/RR and log-scale CI centre from a 2x2
    N08  sample_size_arithmetic   required n from alpha/power/effect vs reported n
    N09  multiplicity_inflation   family-wise error 1-(1-alpha)^k
    N10  n_flow_sum               group counts must sum to the reported total
    N11  percent_sum_to_100       an explicitly totalled set of percentages = 100
    N12  unit_pair_consistency    the same quantity reported in two units

Every result carries `observed`, `recomputed`, `limit_key`, `limit`, `locator`
and `status` ∈ {consistent, conflict, note, unverifiable}. Numbers that cannot be
parsed are `unverifiable` — they are never turned into `conflict` (rule A07).
This is an ADVISORY layer: `main()` always returns 0 and never refuses an input.

Usage:
  python3 scripts/numeric_audit.py --text path/to/paper.md --json
  python3 scripts/numeric_audit.py --spec /app/work/numeric-claims.json --json
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import sys

# ---------------------------------------------------------------- constants ---
# Mirrors of resources/review-policy.json `thresholds` + `numeric_audit`.
PCT_TOLERANCE_PP = 0.55
CI_LOG_CENTER_TOLERANCE = 0.02
ALPHA_DEFAULT = 0.05
Z_TWO_SIDED_95 = 1.959964
Z_POWER_80 = 0.841621
SAMPLE_SIZE_RATIO_FLOOR = 0.80
SAMPLE_SIZE_RATIO_CEIL = 1.25
MULTIPLICITY_INFLATION_FLAG = 0.10
MULTIPLICITY_MIN_FAMILY = 2
N_FLOW_ABS_TOLERANCE = 0.0
QUOTE_CONTEXT_CHARS = 120

STATUS_VALUES = ("consistent", "conflict", "note", "unverifiable")

UNIT_PAIRS = [
    {"quantity": "glucose", "a": "mg/dL", "b": "mmol/L", "factor": 18.0,
     "pattern": r"(?i)(glucose|血糖|葡萄糖)"},
    {"quantity": "cholesterol", "a": "mg/dL", "b": "mmol/L", "factor": 38.67,
     "pattern": r"(?i)(cholesterol|胆固醇|甘油三酯|triglyceride)"},
    {"quantity": "haemoglobin", "a": "g/dL", "b": "g/L", "factor": 10.0, "b_per_a": True,
     "pattern": r"(?i)(h[ae]moglobin|hemoglobin|血红蛋白)"},
    {"quantity": "creatinine", "a": "mg/dL", "b": "umol/L", "factor": 88.4, "b_per_a": True,
     "pattern": r"(?i)(creatinine|肌酐)"},
    {"quantity": "pressure", "a": "mmHg", "b": "kPa", "factor": 7.5006,
     "pattern": r"(?i)(blood pressure|systolic|diastolic|血压|收缩压|舒张压)"},
    {"quantity": "mass", "a": "kg", "b": "lb", "factor": 2.20462, "b_per_a": True,
     "pattern": r"(?i)(weight|body mass|体重)"},
]

MULTIPLICITY_CONTROL = re.compile(
    r"(?i)(Bonferroni|Holm|Hochberg|Benjamini|Tukey|Scheff|Dunnett|"
    r"false discovery|\bFDR\b|alpha.?spending|"
    r"(adjust(ed|ment)|correct(ed|ion))\s*(?:for|of|后|的|after)?\s*"
    r"(multiple|multiplicity|family|多重|族)|"
    r"family[- ]wise|多重(比较|检验)(校正|调整)|校正(后|的)?[Pp]?)")
MULTIPLICITY_DENIAL = re.compile(
    r"(?i)((no|without|未|没有|did not|didn't|not)\s*[^\n。;]{0,25}"
    r"(adjustment|correction|校正|调整|corrected)|"
    r"(adjustment|correction|校正|调整)[^\n。;]{0,20}(not (applied|performed)|未(进行|做|施加))|"
    r"uncorrected|未校正)")

# ------------------------------------------------------- distribution maths ---
def gammaln(x: float) -> float:
    return math.lgamma(x)


def _betacf(a: float, b: float, x: float, itmax: int = 300, eps: float = 3e-16) -> float:
    """Continued fraction for the incomplete beta function (Lentz's method)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-300:
        d = 1e-300
    d = 1.0 / d
    h = d
    for m in range(1, itmax + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300:
            d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300:
            d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betai(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b) — the exact CDF the t and F tests use."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = gammaln(a + b) - gammaln(a) - gammaln(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def norm_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def norm_p_two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def chi2_p_two_sided(x2: float, df: int) -> float:
    """Upper-tail probability of a chi-square statistic (1 - CDF)."""
    if df <= 0 or x2 <= 0:
        return 1.0
    if df == 2:
        return math.exp(-x2 / 2.0)
    a, x = df / 2.0, x2 / 2.0
    if x < a + 1.0:
        # series for P(a, x) then 1 - it
        ap, total, term = a, 1.0 / a, 1.0 / a
        for _ in range(10000):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 3e-16:
                break
        p_lower = total * math.exp(-x + a * math.log(x) - gammaln(a))
        return max(0.0, min(1.0, 1.0 - p_lower))
    # Lentz continued fraction for Q(a, x)
    b = x + 1.0 - a
    c = 1e300
    d = 1.0 / b if b != 0 else 1e300
    h = d
    for i in range(1, 10000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    q = math.exp(-x + a * math.log(x) - gammaln(a)) * h
    return max(0.0, min(1.0, q))


def t_p_two_sided(t: float, df: int) -> float:
    if df <= 0:
        return 1.0
    return betai(df / 2.0, 0.5, df / (df + t * t))


def f_p_two_sided(f: float, d1: int, d2: int) -> float:
    if d1 <= 0 or d2 <= 0 or f <= 0:
        return 1.0
    return betai(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def z_quantile(p: float) -> float:
    """Two-sided-compatible inverse normal (Acklam/Moro rational approximation,
    refined by one Halley step against erfc). Deterministic, no tables."""
    if p <= 0 or p >= 1:
        return float("nan")
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    else:
        q = math.sqrt(-2 * math.log(1 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    e = 0.5 * math.erfc(-x / math.sqrt(2)) - p
    u = e * math.sqrt(2 * math.pi) * math.exp(x * x / 2)
    return x - u / (1 + x * u / 2)


def p_rounding_tolerance(reported: float) -> float:
    """Tolerance implied by the *reported precision* of a P value: a P printed to
    3 decimals has already been rounded by up to 5e-4."""
    s = f"{reported!r}"
    if "." in s:
        decimals = len(s.split(".")[1].rstrip("0"))
    else:
        decimals = 0
    return max(0.5 * 10 ** (-min(decimals, 9)), 5e-4) + 1e-9


def impl_p_spread(est: float, lo: float, hi: float) -> float:
    """Range of the implied two-sided P over the +/- rounding box of the printed
    estimate and CI bounds — the bound a reported P must be compared against."""
    ue, ul, uh = unit_last_decimal(est), unit_last_decimal(lo), unit_last_decimal(hi)
    ps = []
    for e in (est - ue, est, est + ue):
        for lo2, hi2 in ((lo - ul, hi + uh), (lo + ul, hi - uh), (lo, hi)):
            span = hi2 - lo2
            if span <= 0:
                continue
            se = span / (2.0 * Z_TWO_SIDED_95)
            if se > 0:
                ps.append(norm_p_two_sided(e / se))
    return (max(ps) - min(ps)) if len(ps) >= 2 else 0.0


def stat_p_tolerance(stat: float, pfun, u: float | None = None) -> float:
    """How much a P value can move because the *test statistic itself* was
    printed rounded. Evaluating p at stat +/- half of its last printed digit is
    the honest bound; without it a 3-decimal P computes a false conflict."""
    u = unit_last_decimal(stat) if u is None else u
    try:
        hi = pfun(stat + u)
        lo = pfun(max(0.0, stat - u))
    except Exception:                                 # noqa: BLE001
        return 0.0
    return abs(hi - lo)


def unit_last_decimal(value: float) -> float:
    s = f"{value!r}"
    if "." in s:
        decimals = len(s.split(".")[1].rstrip("0"))
    else:
        decimals = 0
    return 0.5 * 10 ** (-min(decimals, 9)) + 1e-9


PAIRED_RE = re.compile(r"(?i)(\bpaired\b|配对|matched[- ]pairs?|self[- ]controlled|自身对照)")
N_PAIRS_RE = re.compile(r"(?i)(?:\b(?:n|N)\s*[=＝]\s*)?(\d{1,5})\s*(?:paired\s+|matched\s+)?(?:pairs?|对子?|对)\b")
CI_NEG_RE = re.compile(r"(?i)(no(?:t)?\s+(?:statistically\s+)?significant|non[- ]?significant|not\s+significantly|no\s+(?:significant\s+)?(?:difference|effect|association|evidence)|did\s+not\s+differ|failed\s+to\s+reach\s+significance|无(?:统计学)?显著|不显著|未见显著|无(?:明显)?(?:差异|关联|相关|效果))")
CI_POS_RE = re.compile(r"(?i)(statistically\s+significant|\bsignificant(?:ly)?\b|p\s*<\s*0?\.05|显著|有统计学意义)")


def _claim_paired(claim: dict) -> bool:
    return (claim.get("paired") is True or str(claim.get("design", "")).lower() in ("paired", "matched", "配对")
            or bool(PAIRED_RE.search(str(claim.get("quote", "") or ""))))


def _local_result(text, start, end):
    # Never borrow the next sentence's verdict. Keep decimal points inside estimates.
    left = re.split(r'[。;；!?！？]|\.(?=\s|$)', text[max(0,start-180):start])[-1]
    right = re.split(r'[。;；!?！？]|\.(?=\s|$)', text[end:end+180])[0]
    return left + text[start:end] + right


def _paired_df_check(text: str, start: int, end: int, df: int) -> dict | None:
    seg = _local_result(text, start, end) if text else ""
    if re.search(r'(?i)independent|unpaired|not paired|未配对|非配对|missing|excluded|排除|缺失', seg):
        return None
    m = N_PAIRS_RE.search(seg) if PAIRED_RE.search(seg) else None
    if not m:
        return None
    n, expected = int(m.group(1)), int(m.group(1)) - 1
    return {"n_pairs": n, "expected_df": expected, "reported_df": df} if expected > 0 and df != expected else None


def _ci_conclusion_mismatch(text: str, start: int, end: int, lo: float, hi: float, null: float) -> dict | None:
    seg = _local_result(text, start, end)
    if (hi <= lo or lo == null or hi == null or
        re.search(r'(?i)adjusted p|multiplicity|one[- ]sided|bonferroni|holm|校正后|单侧|多重比较',seg)
        or len(re.findall(r'(?i)95\s*%\s*(?:CI|置信区间)',seg)) > 1):
        return None
    neg, pos = CI_NEG_RE.search(seg), None
    if not neg:
        pos = CI_POS_RE.search(seg)
    if not neg and not pos:
        return None
    excludes = lo > null or hi < null
    if excludes and neg:
        return {"conclusion": neg.group(0), "claims_significant": False, "ci_excludes_null": True}
    if not excludes and pos:
        return {"conclusion": pos.group(0), "claims_significant": True, "ci_excludes_null": False}
    return None


def _mark_ci_mismatch(row: dict, text: str, start: int, end: int, lo: float, hi: float, null: float) -> None:
    mis = _ci_conclusion_mismatch(text, start, end, lo, hi, null)
    if mis:
        row["status"] = "conflict"
        row["note"] = "95% CI and the stated conclusion disagree: " + json.dumps(mis, ensure_ascii=False, sort_keys=True)
        row["recomputed"]["conclusion_mismatch"] = mis


# ------------------------------------------------------------------ results ---
def result(check_id, kind, status, *, observed, recomputed, limit_key, limit,
           locator="", text="", note="", extra=None):
    if status not in STATUS_VALUES:
        status = "unverifiable"
    out = {"check_id": check_id, "kind": kind, "status": status,
           "observed": observed, "recomputed": recomputed,
           "limit_key": limit_key, "limit": limit,
           "locator": locator, "context": (text or "")[:QUOTE_CONTEXT_CHARS]}
    if note:
        out["note"] = note
    if extra:
        out.update(extra)
    return out


def _unverifiable(check_id, kind, reason, locator="", text=""):
    return result(check_id, kind, "unverifiable", observed=None, recomputed=None,
                  limit_key="-", limit=None, locator=locator, text=text, note=reason)


# ------------------------------------------------------------- text scanning ---
NUM = r"-?\d+(?:\.\d+)?"
INT = r"\d{1,6}"
PCT = r"(?:[0-9]{1,3}(?:\.\d{1,3})?|[0-9]{1,3}\.[0-9]{1,3})"
PCV = rf"(?:p|P)\s*[=＝]\s*({PCT}(?:\s*e-?\d+)?|<+\s*0?\.\d+|<+\s*{INT}|0?\.\d+)"
LABEL_STOP = r"[^\n。；]{0,120}"


def _p_from_group(raw: str) -> tuple[float | None, str]:
    raw = (raw or "").strip()
    m = re.match(rf"(?:<|≤)\s*({PCT})", raw)
    if m:
        return float(m.group(1)), "upper_bound"
    m = re.match(rf"({PCT}(?:\s*e-?\d+)?)", raw)
    if m:
        return float(m.group(1).replace(" e", "e")), "exact"
    return None, "none"


def _ctx(text: str, start: int, end: int) -> str:
    return text[max(0, start - QUOTE_CONTEXT_CHARS):min(len(text), end + QUOTE_CONTEXT_CHARS)] \
        .replace("\n", " ").strip()


def _reported_p_after(text: str, start: int, window: int = 220) -> tuple[float | None, str]:
    """A reported P is only attributed to the estimate when it sits in the same
    sentence — otherwise it belongs to a different test."""
    raw = text[start:start + window]
    end = len(raw)
    for i, ch in enumerate(raw):
        if ch in "。;；\n":
            end = i
            break
    seg = raw[:end]
    m = re.search(rf"(?i)(?:p|P)\s*[=＝]\s*({PCT}(?:\s*e-?\d+)?)", seg)
    if m:
        return float(m.group(1)), "exact"
    m = re.search(rf"(?i)(?:p|P)\s*[<<＝=]\s*({PCT}|0?\.0*\d+)", seg)
    if m:
        return float(m.group(1)), "upper_bound"
    return None, "none"


# --- N01 percent_of_count ----------------------------------------------------
PCT_OF_COUNT = [
    re.compile(rf"(\d{{1,6}})\s*/\s*(\d{{1,6}})\s*[（(]?\s*({PCT})\s*%\s*[)）]?"),
    re.compile(rf"({PCT})\s*%\s*[（(]?\s*(\d{{1,6}})\s*/\s*(\d{{1,6}})\s*[)）]?"),
]


def check_percent_of_count(text: str, locator: str = "") -> list[dict]:
    out = []
    for pattern in PCT_OF_COUNT:
        for m in pattern.finditer(text):
            groups = m.groups()
            if m.re is PCT_OF_COUNT[0]:
                k, n, pct = float(groups[0]), float(groups[1]), float(groups[2])
            else:
                pct, k, n = float(groups[0]), float(groups[1]), float(groups[2])
            if n <= 0 or k < 0 or k > n:
                out.append(result("N01", "percent_of_count", "unverifiable",
                                  observed={"k": k, "n": n, "pct": pct}, recomputed=None,
                                  limit_key="pct_tolerance_pp", limit=PCT_TOLERANCE_PP,
                                  locator=locator, text=_ctx(text, m.start(), m.end()),
                                  note="numerator/denominator not a valid ratio"))
                continue
            exact = k / n * 100.0
            delta = abs(exact - pct)
            status = "consistent" if delta <= PCT_TOLERANCE_PP else "conflict"
            out.append(result("N01", "percent_of_count", status,
                              observed={"k": k, "n": n, "pct_reported": pct},
                              recomputed={"pct_exact": round(exact, 4), "abs_delta_pp": round(delta, 4)},
                              limit_key="pct_tolerance_pp", limit=PCT_TOLERANCE_PP,
                              locator=locator, text=_ctx(text, m.start(), m.end())))
    return out


# --- N02/N03 estimate + CI (+ implied p) -------------------------------------
CI_LABELS = (r"difference|mean difference|\bMD\b|\bWMD\b|\bbeta\b|β|regression coefficient|"
             r"estimate|coefficient|差值|差异|均值差|回归系数|估计值")
CI_LABEL_RE = re.compile(rf"(?i)({CI_LABELS})")
CI_GENERIC = re.compile(
    rf"(?i)({CI_LABELS})\s*(?:[=＝:]|of|是|为)?\s*({NUM})\s*[,，]?\s*"
    rf"(?:95\s*%\s*(?:CI|confidence interval|置信区间)|[（(]\s*95\s*%\s*CI)"
    rf"[^\n\d-]{{0,25}}[（(]?\s*({NUM})\s*(?:to|[-–—~]|至|到|,)\s*({NUM})\s*[)）]?"
)


def check_ci(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in CI_GENERIC.finditer(text):
        label, est, lo, hi = m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4))
        if lo > hi:
            lo, hi = hi, lo
        center = (lo + hi) / 2.0
        tol = unit_last_decimal(lo) + unit_last_decimal(hi) + unit_last_decimal(est)
        delta = abs(center - est)
        status = "consistent" if delta <= tol else "conflict"
        out.append(result("N02", "ci_estimate_center", status,
                          observed={"label": label, "estimate": est, "ci": [lo, hi]},
                          recomputed={"ci_center": round(center, 6), "abs_delta": round(delta, 6)},
                          limit_key="ci_log_center_tolerance", limit=tol,
                          locator=locator, text=_ctx(text, m.start(), m.end())))
        span = hi - lo
        if span > 0:
            se = span / (2.0 * Z_TWO_SIDED_95)
            if est != 0 and se > 0:
                z = est / se
                p = norm_p_two_sided(z)
                rep_p, kind = _reported_p_after(text, m.end(), 300)
                row = result("N03", "estimate_ci_p",
                             "consistent" if rep_p is None else "note",
                             observed={"estimate": est, "ci": [lo, hi],
                                       "reported_p": rep_p, "p_kind": kind},
                             recomputed={"se_from_ci": round(se, 6), "z": round(z, 4),
                                         "p_two_sided": round(p, 6)},
                             limit_key="p_tolerance", limit=0.0005,
                             locator=locator, text=_ctx(text, m.start(), m.end()))
                if rep_p is not None and kind == "exact":
                    spread = impl_p_spread(est, lo, hi)
                    t = p_rounding_tolerance(rep_p) + spread
                    if abs(p - rep_p) > t:
                        row["status"] = "conflict"
                        row["limit"] = round(t, 6)
                    row["recomputed"]["p_spread_from_rounding"] = round(spread, 6)
                _mark_ci_mismatch(row, text, m.start(), m.end(), lo, hi, 0.0)
                out.append(row)
    return out


# --- N04 chi-square / df / p -------------------------------------------------
CHI2_STAT_P = re.compile(
    rf"(?i)(?:χ2|χ²|chi[- ]?squared?|卡方)\s*[（(]?\s*(\d{{1,3}})\s*[)）]?\s*"
    rf"[=＝]\s*({NUM})\s*[,，;；]?\s*{PCV}"
)
CHI2_DF_P = re.compile(
    rf"(?i)(?:χ2|χ²|chi[- ]?squared?|卡方)\s*[=＝]\s*({NUM})\s*[,，;；]?\s*"
    rf"(?:df|degrees? of freedom|自由度)\s*[=＝]\s*(\d{{1,3}})\s*[,，;；]?\s*{PCV}"
)


def check_chi_square(text: str, locator: str = "") -> list[dict]:
    out = []
    for m, df, x2, praw in ((m, int(m.group(1)), float(m.group(2)), m.group(3))
                            for m in CHI2_STAT_P.finditer(text)):
        p, pk = _p_from_group(praw)
        rec = chi2_p_two_sided(x2, df)
        stat_tol = stat_p_tolerance(x2, lambda v: chi2_p_two_sided(v, df))
        status = "consistent" if pk == "upper_bound" else "unverifiable"
        limit = None
        if pk == "exact" and p is not None:
            limit = p_rounding_tolerance(p) + stat_tol
            status = "consistent" if abs(rec - p) <= limit else "conflict"
        elif pk == "upper_bound" and p is not None:
            status = "consistent" if rec <= p + stat_tol + 1e-12 else "conflict"
            limit = p + stat_tol
        out.append(result("N04", "chi_square_df_p", status,
                          observed={"chi2": x2, "df": df, "p_reported": p, "p_kind": pk},
                          recomputed={"p_recomputed": round(rec, 6),
                                      "statistic_rounding_tolerance": round(stat_tol, 6)},
                          limit_key="p_tolerance", limit=round(limit, 6) if limit else None,
                          locator=locator, text=_ctx(text, m.start(), m.end())))
    for m in CHI2_DF_P.finditer(text):
        x2, df, praw = float(m.group(1)), int(m.group(2)), m.group(3)
        p, pk = _p_from_group(praw)
        rec = chi2_p_two_sided(x2, df)
        stat_tol = stat_p_tolerance(x2, lambda v: chi2_p_two_sided(v, df))
        limit = (p_rounding_tolerance(p) + stat_tol) if (pk == "exact" and p is not None) else None
        status = "unverifiable"
        if pk == "exact" and p is not None:
            status = "consistent" if abs(rec - p) <= limit else "conflict"
        out.append(result("N04", "chi_square_df_p", status,
                          observed={"chi2": x2, "df": df, "p_reported": p, "p_kind": pk},
                          recomputed={"p_recomputed": round(rec, 6),
                                      "statistic_rounding_tolerance": round(stat_tol, 6)},
                          limit_key="p_tolerance", limit=round(limit, 6) if limit else None,
                          locator=locator, text=_ctx(text, m.start(), m.end())))
    return out


# --- N05 t / df / p ----------------------------------------------------------
T_DF_P = re.compile(
    rf"(?i)(?:^|[^A-Za-z(])(t)\s*[（(]\s*(\d{{1,4}})\s*[)）]\s*[=＝]\s*({NUM})\s*"
    rf"[,，;；]?\s*{PCV}"
)
T_DF_P_ALT = re.compile(
    rf"(?i)(?:t[- ]?(?:value|statistic|检验)|t 值)\s*[=＝]\s*({NUM})\s*[,，;；]?\s*"
    rf"(?:df|自由度)\s*[=＝]\s*(\d{{1,4}})\s*[,，;；]?\s*{PCV}"
)


def check_t(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in T_DF_P.finditer(text):
        df, t, praw = int(m.group(2)), float(m.group(3)), m.group(4)
        out.append(_stat_result("N05", "t_df_p", t, df, praw, text, m, locator))
    for m in T_DF_P_ALT.finditer(text):
        t, df, praw = float(m.group(1)), int(m.group(2)), m.group(3)
        out.append(_stat_result("N05", "t_df_p", t, df, praw, text, m, locator))
    return out


# --- N06 F / df / p ----------------------------------------------------------
F_DF_P = re.compile(
    rf"(?i)(?:^|[^A-Za-z(])(F)\s*[（(]\s*(\d{{1,3}})\s*[,，]\s*(\d{{1,3}})\s*[)）]\s*"
    rf"[=＝]\s*({NUM})\s*[,，;；]?\s*{PCV}"
)


def check_f(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in F_DF_P.finditer(text):
        d1, d2, f, praw = int(m.group(2)), int(m.group(3)), float(m.group(4)), m.group(5)
        p, pk = _p_from_group(praw)
        rec = f_p_two_sided(f, d1, d2)
        stat_tol = stat_p_tolerance(f, lambda v: f_p_two_sided(v, d1, d2))
        limit = (p_rounding_tolerance(p) + stat_tol) if (pk == "exact" and p is not None) else None
        status = "unverifiable"
        if pk == "exact" and p is not None:
            status = "consistent" if abs(rec - p) <= limit else "conflict"
        out.append(result("N06", "f_df_p", status,
                          observed={"F": f, "df1": d1, "df2": d2, "p_reported": p, "p_kind": pk},
                          recomputed={"p_recomputed": round(rec, 6),
                                      "statistic_rounding_tolerance": round(stat_tol, 6)},
                          limit_key="p_tolerance", limit=round(limit, 6) if limit else None,
                          locator=locator, text=_ctx(text, m.start(), m.end())))
    return out


def _stat_result(check_id, kind, stat, df, praw, text, m, locator):
    p, pk = _p_from_group(praw)
    if kind == "t_df_p":
        rec = t_p_two_sided(abs(stat), df)
        pfun = lambda v: t_p_two_sided(abs(v), df)
    else:
        rec = chi2_p_two_sided(abs(stat), df)
        pfun = lambda v: chi2_p_two_sided(abs(v), df)
    stat_tol = stat_p_tolerance(stat, pfun)
    limit = (p_rounding_tolerance(p) + stat_tol) if (pk == "exact" and p is not None) else None
    status = "unverifiable"
    if pk == "exact" and p is not None:
        status = "consistent" if abs(rec - p) <= limit else "conflict"
    note = ""
    pdf = _paired_df_check(text, m.start(), m.end(), df) if kind == "t_df_p" else None
    obs = {"statistic": stat, "df": df, "p_reported": p, "p_kind": pk}
    rec_out = {"p_recomputed": round(rec, 6), "statistic_rounding_tolerance": round(stat_tol, 6)}
    if pdf:
        status = "conflict"
        note = f"paired t df must be n_pairs-1={pdf['expected_df']}, reported df={df}"
        obs["paired_n_pairs"], rec_out["expected_df"] = pdf["n_pairs"], pdf["expected_df"]
    return result(check_id, kind, status, observed=obs, recomputed=rec_out,
                  limit_key="p_tolerance", limit=round(limit, 6) if limit else None,
                  locator=locator, text=_ctx(text, m.start(), m.end()), note=note)


# --- N07 OR/RR with CI -------------------------------------------------------
OR_CI = re.compile(
    rf"(?i)(?:odds ratio|risk ratio|hazard ratio|relative risk|比值比|风险比|\bOR\b|\bRR\b|\bHR\b)"
    rf"\s*[=＝]\s*({NUM})\s*[,，]?\s*[（(]?\s*"
    rf"(?:95\s*%\s*(?:CI|confidence interval|置信区间)?\s*)?"
    rf"({NUM})\s*(?:to|[-–—~]|至|到|,)\s*({NUM})\s*[)）]?"
)


def check_or_rr(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in OR_CI.finditer(text):
        est, lo, hi = float(m.group(1)), float(m.group(2)), float(m.group(3))
        if lo > hi:
            lo, hi = hi, lo
        if est <= 0 or lo <= 0 or hi <= 0:
            out.append(_unverifiable("N07", "or_rr_from_2x2",
                                     "ratio estimate/CI outside the positive domain",
                                     locator, _ctx(text, m.start(), m.end())))
            continue
        center = (math.log(lo) + math.log(hi)) / 2.0
        delta = abs(center - math.log(est))
        status = "consistent" if delta <= CI_LOG_CENTER_TOLERANCE else "conflict"
        row = result("N07", "or_rr_from_2x2", status,
                     observed={"estimate": est, "ci": [lo, hi]},
                     recomputed={"log_center": round(center, 6),
                                 "log_estimate": round(math.log(est), 6),
                                 "abs_delta_log": round(delta, 6)},
                     limit_key="ci_log_center_tolerance", limit=CI_LOG_CENTER_TOLERANCE,
                     locator=locator, text=_ctx(text, m.start(), m.end()))
        _mark_ci_mismatch(row, text, m.start(), m.end(), lo, hi, 1.0)
        out.append(row)
    return out


def or_rr_from_2x2(a: int, b: int, c: int, d: int) -> dict:
    """Exact OR/RR and the log-scale CI from a 2x2 table (spec layer)."""
    out: dict = {"counts": {"a": a, "b": b, "c": c, "d": d}}
    for cell in (a, b, c, d):
        if cell < 0:
            return out
    out["risk_a"] = a / (a + b) if (a + b) else None
    out["risk_b"] = c / (c + d) if (c + d) else None
    if a > 0 and b > 0 and c > 0 and d > 0:
        out["odds_ratio"] = (a * d) / (b * c)
        out["se_log_or"] = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        out["or_ci95"] = [math.exp(math.log(out["odds_ratio"]) - Z_TWO_SIDED_95 * out["se_log_or"]),
                          math.exp(math.log(out["odds_ratio"]) + Z_TWO_SIDED_95 * out["se_log_or"])]
        out["chi2_uncorrected"] = (a + b + c + d) * (a * d - b * c) ** 2 / \
            ((a + b) * (c + d) * (a + c) * (b + d)) if (a + b) and (c + d) else None
    if out["risk_a"] and out["risk_b"]:
        out["risk_ratio"] = out["risk_a"] / out["risk_b"] if out["risk_b"] else None
    return out


# --- N08 sample size ---------------------------------------------------------
def sample_size_per_group(alpha: float, power: float, *, effect_size: float | None = None,
                          delta: float | None = None, sd: float | None = None,
                          p1: float | None = None, p2: float | None = None,
                          paired: bool = False) -> dict:
    """Required n per group (or pairs), rounded up. Deterministic closed forms only."""
    z_a = z_quantile(1 - alpha / 2.0)
    z_b = z_quantile(power)
    mul, tag = (1, {"paired": True}) if paired else (2, {})
    if effect_size is not None and effect_size > 0:
        form = "(z_a+z_b)^2/d^2" if paired else "2*(z_a+z_b)^2/d^2"
        return {"formula": form, "z_alpha": z_a, "z_beta": z_b,
                "n_per_group": math.ceil(mul * (z_a + z_b) ** 2 / effect_size ** 2), **tag}
    if delta is not None and sd is not None and delta != 0 and sd > 0:
        form = "(z_a+z_b)^2*sigma^2/delta^2" if paired else "2*(z_a+z_b)^2*sigma^2/delta^2"
        return {"formula": form, "z_alpha": z_a, "z_beta": z_b,
                "n_per_group": math.ceil(mul * (z_a + z_b) ** 2 * sd ** 2 / delta ** 2), **tag}
    if paired:
        return {"formula": None, "n_per_group": None, "paired": True,
                "note": "paired proportions need discordant-pair inputs"}
    if p1 is not None and p2 is not None and 0 < p1 < 1 and 0 < p2 < 1 and p1 != p2:
        pbar = (p1 + p2) / 2.0
        n = (z_a * math.sqrt(2 * pbar * (1 - pbar)) + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 \
            / (p1 - p2) ** 2
        return {"formula": "freqentist two-proportion (Fleiss)", "z_alpha": z_a, "z_beta": z_b,
                "n_per_group": math.ceil(n)}
    return {"formula": None, "n_per_group": None,
            "note": "insufficient inputs: need effect_size, or delta+sd, or p1+p2"}


ALPHA_DECL = re.compile(rf"(?i)(?:α|alpha|显著性水平)\s*[=＝]?\s*({PCT}|0?\.\d+)")
POWER_DECL = re.compile(rf"(?i)(?:power|把握度|检验效能)\s*(?:[=＝]|为|of)?\s*(\d{{2}}|0?\.\d+)\s*%?")
D_DECL_PATTERNS = [
    re.compile(rf"(?i)(?:effect size|效应量|standardised mean difference|标准化均数差|"
               rf"standardized mean difference)\s*(?:of|为|is|was|were|[=＝:])?\s*"
               rf"(?:d|δ|Cohen'?s d)?\s*[=＝:]?\s*({NUM})"),
    re.compile(rf"(?i)(?:Cohen'?s )?d\s*[=＝]\s*({NUM})"),
    re.compile(rf"(?i)(?:效应量|差值|difference)\s*(?:为|of|[=＝])?\s*({NUM})"),
]


def check_sample_size_text(text: str, locator: str = "") -> list[dict]:
    n_pg_m = re.search(r"(?i)(?:n|N)\s*[=＝]\s*(\d{1,5})\s*(?:per\s+(?:group|arm)|每组|各组|组)", text)
    if not n_pg_m:
        n_pg_m = re.search(r"(?i)(?:n|N)\s*[=＝]\s*(\d{1,5})\s*(?:paired\s+|matched\s+)?(?:pairs?|对子?|对)\b", text)
    if not n_pg_m:
        return []
    reported = float(n_pg_m.group(1))
    paired = bool(PAIRED_RE.search(_enclosing_sentence(text, n_pg_m.start(), n_pg_m.end(), 180)))
    a_m = ALPHA_DECL.search(text)
    p_m = POWER_DECL.search(text)
    alpha = float(a_m.group(1)) if a_m else ALPHA_DEFAULT
    if alpha > 1:  # a percentage was written, e.g. "5%"
        alpha /= 100.0
    power = float(p_m.group(1)) if p_m else 0.80
    if power >= 50:
        power /= 100.0
    d = None
    for rx in D_DECL_PATTERNS:
        d_m = rx.search(text)
        if d_m:
            d = float(d_m.group(1))
            break
    if d is None or d <= 0:
        return [_unverifiable("N08", "sample_size_arithmetic",
                              "no standardised effect size found near the sample-size claim",
                              locator, _ctx(text, n_pg_m.start(), n_pg_m.end()))]
    calc = sample_size_per_group(alpha, power, effect_size=d, paired=paired)
    inputs = {"d": d, **({"design": "paired"} if paired else {})}
    return [make_sample_size_result(reported, calc, alpha, power, inputs, locator,
                                    _ctx(text, n_pg_m.start(), n_pg_m.end()))]


def make_sample_size_result(reported, calc, alpha, power, inputs, locator, context=""):
    need = calc.get("n_per_group")
    if not need:
        return _unverifiable("N08", "sample_size_arithmetic", calc.get("note", "no inputs"),
                             locator, context)
    ratio = reported / need
    if ratio < SAMPLE_SIZE_RATIO_FLOOR:
        status = "conflict"
    elif ratio > SAMPLE_SIZE_RATIO_CEIL:
        status = "note"
    else:
        status = "consistent"
    return result("N08", "sample_size_arithmetic", status,
                  observed={"n_per_group_reported": reported},
                  recomputed={"n_per_group_required": need, "ratio": round(ratio, 4),
                              "formula": calc.get("formula")},
                  limit_key="sample_size_ratio_floor",
                  limit={"floor": SAMPLE_SIZE_RATIO_FLOOR, "ceil": SAMPLE_SIZE_RATIO_CEIL},
                  locator=locator, text=context,
                  extra={"inputs": {"alpha": alpha, "power": power,
                                    **dict(inputs or {})},
                         "z_alpha": calc.get("z_alpha"), "z_beta": calc.get("z_beta")})


# --- N09 multiplicity --------------------------------------------------------
FAMILY_COUNT = re.compile(
    rf"(?i)(?<![\d.,])(\d{{1,3}})\s*(?:个|项|种)?\s*(?:[A-Za-z\u4e00-\u9fff]+\s+){{0,3}}"
    rf"(?:comparisons?|tests?|outcomes?|endpoints?|hypotheses|subgroups?|"
    rf"比较|检验|终点|结局|假设|亚组|指标|contrasts?)")


def check_multiplicity_text(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in FAMILY_COUNT.finditer(text):
        k = int(m.group(1))
        if k < MULTIPLICITY_MIN_FAMILY or k > 60:
            continue
        window = text[max(0, m.start() - 200):m.end() + 260]
        denial = bool(MULTIPLICITY_DENIAL.search(window))
        if MULTIPLICITY_CONTROL.search(window) and not denial:
            continue
        a_m = re.search(rf"(?i)(?:α|alpha|显著性水平|significance level|two[- ]sided|双侧)"
                        rf"\s*[=＝]?\s*({PCT}|0?\.\d+)", window)
        if not a_m:
            continue
        alpha = float(a_m.group(1))
        if alpha > 1:
            alpha /= 100.0
        if alpha <= 0 or alpha >= 1:
            continue
        fwe = 1.0 - (1.0 - alpha) ** k
        if fwe >= MULTIPLICITY_INFLATION_FLAG:
            out.append(result("N09", "multiplicity_inflation", "conflict",
                              observed={"family_size": k, "alpha": alpha},
                              recomputed={"family_wise_error": round(fwe, 6),
                                          "bonferroni_threshold": round(alpha / k, 8)},
                              limit_key="multiplicity_inflation_flag",
                              limit=MULTIPLICITY_INFLATION_FLAG,
                              locator=locator, text=_ctx(text, m.start(), m.end()),
                              note=("the window states the comparisons were NOT adjusted"
                                    if denial else
                                    "no multiplicity-control keyword appears in the family's window")))
    return out


# --- N10 n-flow --------------------------------------------------------------
FLOW_DECL = re.compile(
    rf"(?i)(?<![A-Za-z])(?:N|total|Total|总计|合计|共)(?![A-Za-z])"
    rf"\s*[=＝:：]\s*(\d{{1,5}})\s*[^。\n]{{0,50}}?"
    rf"(?:(\d{{1,5}})\s*(?:and|和|、|,|与|及)\s*(\d{{1,5}})|"
    rf"(?:(\d{{1,5}})[^。\n]{{0,12}}(?:in|in each|每组|组)[^。\n]{{0,12}}(\d{{1,5}})))"
)


FLOW_CONT = re.compile(
    rf"(?i)^\s*(?:,|，|、|\band\b|和|与|及|/)\s*"
    rf"(?!with\b|among\b|of\b|including\b|其中|随后|respectively\b)"
    rf"(?:[A-Za-z\u4e00-\u9fff\-]+\s+){{0,1}}?(\d{{1,5}})\b")


def check_n_flow_text(text: str, locator: str = "") -> list[dict]:
    out = []
    for m in FLOW_DECL.finditer(text):
        total = float(m.group(1))
        a = m.group(2) or m.group(4)
        b = m.group(3) or m.group(5)
        if a is None or b is None:
            continue
        parts, rest = [float(a), float(b)], text[m.end():]
        while (more := FLOW_CONT.match(rest)):
            parts.append(float(more.group(1)))
            rest = rest[more.end():]
        s = sum(parts)
        status = "consistent" if abs(s - total) <= N_FLOW_ABS_TOLERANCE else "conflict"
        out.append(result("N10", "n_flow_sum", status,
                          observed={"total": total, "parts": parts},
                          recomputed={"parts_sum": s, "abs_delta": abs(s - total)},
                          limit_key="n_flow_abs_tolerance", limit=N_FLOW_ABS_TOLERANCE,
                          locator=locator, text=_ctx(text, m.start(), m.end())))
    return out


# --- N11 percent sum --------------------------------------------------------
TOTAL_MARKER = re.compile(r"(?i)(合计|总计|共计|总和|total|altogether|sum)")


STATED_TOTAL = re.compile(
    rf"(?i)(合计|总计|共计|总和|total|altogether|sum)\s*(?:为|is|=|＝|:)?\s*({PCT})\s*%")


NESTED_CLAUSE = re.compile(
    r"(?i)(?:;?\s*(?:among|of whom|of these|within|thereof)\b|其中|亚组|分层)")
TOTAL_PCT_ANNOT = re.compile(
    rf"(?i)(?:total|合计|总计|共计)\s*(?:N\s*)?(?:[=＝:：]\s*)?\d*\s*[（(]\s*{PCT}\s*%\s*[)）]")


def check_percent_sum_text(text: str, locator: str = "") -> list[dict]:
    """A line that states a total next to a set of percentages is checked against
    that total; top-level categories only (nested subgroup percentages excluded)."""
    out = []
    for line in text.splitlines():
        if not TOTAL_MARKER.search(line):
            continue
        nested = NESTED_CLAUSE.search(line)
        work = line[:nested.start()] if nested else line
        marker = STATED_TOTAL.search(work)
        if marker:
            stated = float(marker.group(2))
            rest = work[:marker.start()] + work[marker.end():]
            pcts = [float(x) for x in re.findall(rf"({PCT})\s*%", rest)]
            if len(pcts) < 2:
                continue
            ssum = sum(pcts)
            delta = abs(ssum - stated)
            out.append(result("N11", "percent_sum_to_100",
                              "consistent" if delta <= 1.0 else "conflict",
                              observed={"percentages": pcts, "stated_total": stated},
                              recomputed={"parts_sum": round(ssum, 4),
                                          "abs_delta_vs_stated_total": round(delta, 4)},
                              limit_key="pct_tolerance_pp", limit=1.0,
                              locator=locator, text=line.strip()[:200]))
            continue
        work = TOTAL_PCT_ANNOT.sub("", work)
        pcts = [float(x) for x in re.findall(rf"({PCT})\s*%", work)]
        if len(pcts) < 3:
            continue
        ssum = sum(pcts)
        out.append(result("N11", "percent_sum_to_100",
                          "consistent" if abs(ssum - 100.0) <= 1.0 else "conflict",
                          observed={"percentages": pcts, "assumed_total": 100},
                          recomputed={"sum": round(ssum, 4)},
                          limit_key="pct_tolerance_pp", limit=1.0,
                          locator=locator, text=line.strip()[:200]))
    return out


# --- N12 unit pairs ---------------------------------------------------------
UNIT_PAIR_REL_TOLERANCE = 0.10


def dual_unit_patterns() -> list[tuple[dict, re.Pattern]]:
    """A value printed in two units must satisfy the published conversion factor:
    `5.6 mmol/L (100 mg/dL)`. Only an explicit dual-unit number is checked, and
    only when the enclosing sentence names that quantity — the mere co-occurrence
    of two units (e.g. a cholesterol and a creatinine value) is not a defect."""
    made = []
    for pair in UNIT_PAIRS:
        a, b = re.escape(pair["a"]), re.escape(pair["b"])
        keyword = re.compile(pair["pattern"],re.IGNORECASE)
        for first, second, forward in ((a, b, True), (b, a, False)):
            rx = re.compile(rf"({NUM})\s*{first}\s*(?:[(（]\s*({NUM})\s*{second}\s*[)）]|"
                            rf"[,，]\s*({NUM})\s*{second}(?![A-Za-z]))")
            made.append(({**pair, "_forward": forward, "_keyword": keyword}, rx))
    return made


def _enclosing_sentence(text: str, start: int, end: int, span: int = 260) -> str:
    """A single-line wrap is NOT a sentence boundary, so only terminal punctuation
    and a blank line cut the window; that keeps a wrapped quantity name attached
    to its value while still refusing to borrow another quantity's name."""
    left = text[max(0, start - span):start]
    right = text[end:end + span]
    # Never borrow the matching quantity from a different English sentence.
    left = re.split(r'[!?]|\.(?=\s|$)',left)[-1]
    right = re.split(r'[!?]|\.(?=\s|$)',right,1)[0]
    cut_at = max((left.rfind(c) for c in "。;；！？"), default=-1)
    par = left.rfind("\n\n")
    cut_at = max(cut_at, par)
    if cut_at >= 0:
        left = left[cut_at + 1:]
    ends = [right.find(c) for c in "。;；！？" if c in right]
    par_r = right.find("\n\n")
    if par_r >= 0:
        ends.append(par_r)
    if ends:
        right = right[:min(ends)]
    return left + text[start:end] + right


DUAL_UNIT_PATTERNS = dual_unit_patterns()


def a_to_b_factor(pair: dict) -> float:
    """Multiplier converting a value in unit `a` to unit `b`.

    Most entries publish a = factor * b (e.g. glucose: mg/dL = 18 * mmol/L);
    the entries marked b_per_a publish b = factor * a (e.g. 1 kg = 2.20462 lb)."""
    return pair["factor"] if pair.get("b_per_a") else 1.0 / pair["factor"]


def check_unit_pairs(text: str, locator: str = "") -> list[dict]:
    out = []
    for pair, rx in DUAL_UNIT_PATTERNS:
        for m in rx.finditer(text):
            sentence = _enclosing_sentence(text, m.start(), m.end())
            if not pair["_keyword"].search(sentence):
                continue            # a different quantity that happens to share the units
            v1 = float(m.group(1))
            v2 = float(m.group(2) if m.group(2) is not None else m.group(3))
            a_to_b = a_to_b_factor(pair)
            factor = a_to_b if pair["_forward"] else 1.0 / a_to_b
            unit1 = pair["a"] if pair["_forward"] else pair["b"]
            unit2 = pair["b"] if pair["_forward"] else pair["a"]
            expected = v1 * factor
            scale = max(abs(expected), abs(v2), 1e-12)
            rel = abs(expected - v2) / scale
            out.append(result("N12", "dual_unit_value",
                              "consistent" if rel <= UNIT_PAIR_REL_TOLERANCE else "conflict",
                              observed={"quantity": pair["quantity"],
                                        "printed": {unit1: v1, unit2: v2}},
                              recomputed={"expected_second_unit": round(expected, 4),
                                          "conversion_factor": round(factor, 6),
                                          "relative_deviation": round(rel, 6)},
                              limit_key="unit_pair_rel_tolerance",
                              limit=UNIT_PAIR_REL_TOLERANCE,
                              locator=locator, text=_ctx(text, m.start(), m.end()),
                              note="a value printed in two units must satisfy the conversion factor"))
    return out


# ------------------------------------------------------------- spec layer ----
# The Agent may declare the numbers it read out of the material. Each claim
# carries its own locator + verbatim quote, so the recomputation stays auditable
# and the engine never has to guess what a loosely written sentence meant.
KINDS = ("percent_of_count", "ci_estimate", "estimate_ci_p", "chi_square_df_p",
         "t_df_p", "f_df_p", "or_rr_from_2x2", "sample_size", "multiplicity",
         "n_flow", "percent_sum", "dual_unit_value")


def audit_claim(claim: dict, index: int = 0) -> dict:
    kind = claim.get("kind")
    locator = claim.get("locator", "") or ""
    context = (claim.get("quote", "") or "")[:200]
    cid = claim.get("claim_id") or f"C{index + 1:03d}"

    def fin(check_id, k, st, obs, rec, lk, lim, note="", extra=None):
        row = result(check_id, k, st, observed=obs, recomputed=rec, limit_key=lk, limit=lim,
                     locator=locator, text=context, note=note, extra=extra)
        row["claim_id"] = cid
        return row

    if kind == "percent_of_count":
        k, n, pct = claim.get("k"), claim.get("n"), claim.get("percent")
        if None in (k, n, pct) or not n:
            return fin("N01", kind, "unverifiable", claim, None, "pct_tolerance_pp",
                       PCT_TOLERANCE_PP, "k/n/percent not all supplied")
        exact = float(k) / float(n) * 100.0
        delta = abs(exact - float(pct))
        return fin("N01", kind, "consistent" if delta <= PCT_TOLERANCE_PP else "conflict",
                   {"k": k, "n": n, "percent": pct},
                   {"percent_exact": round(exact, 6), "abs_delta_pp": round(delta, 6)},
                   "pct_tolerance_pp", PCT_TOLERANCE_PP)
    if kind in ("ci_estimate", "estimate_ci_p"):
        est, lo, hi = claim.get("estimate"), claim.get("low"), claim.get("high")
        if None in (est, lo, hi):
            return fin("N02", kind, "unverifiable", claim, None, "ci_log_center_tolerance",
                       CI_LOG_CENTER_TOLERANCE, "estimate/low/high not all supplied")
        est, lo, hi = float(est), float(lo), float(hi)
        if lo > hi:
            lo, hi = hi, lo
        ratio_scale = bool(claim.get("ratio_scale"))
        if ratio_scale:
            if est <= 0 or lo <= 0 or hi <= 0:
                return fin("N07", kind, "unverifiable", claim, None,
                           "ci_log_center_tolerance", CI_LOG_CENTER_TOLERANCE,
                           "ratio estimate outside the positive domain")
            center = (math.log(lo) + math.log(hi)) / 2.0
            delta = abs(center - math.log(est))
            ok = delta <= CI_LOG_CENTER_TOLERANCE
            return fin("N07", "or_rr_from_2x2", "consistent" if ok else "conflict",
                       {"estimate": est, "ci": [lo, hi]},
                       {"log_center": round(center, 6), "abs_delta_log": round(delta, 6)},
                       "ci_log_center_tolerance", CI_LOG_CENTER_TOLERANCE)
        center = (lo + hi) / 2.0
        tol = unit_last_decimal(lo) + unit_last_decimal(hi)
        delta = abs(center - est)
        rows = [fin("N02", "ci_estimate_center", "consistent" if delta <= tol else "conflict",
                    {"estimate": est, "ci": [lo, hi]},
                    {"ci_center": round(center, 6), "abs_delta": round(delta, 6)},
                    "ci_symmetry_tolerance", round(tol, 6))]
        se = (hi - lo) / (2.0 * Z_TWO_SIDED_95)
        if se > 0:
            z = est / se
            p = norm_p_two_sided(z)
            rep = claim.get("reported_p")
            row = fin("N03", "estimate_ci_p",
                      "unverifiable" if rep is None else "consistent",
                      {"estimate": est, "ci": [lo, hi], "reported_p": rep},
                      {"se_from_ci": round(se, 6), "z": round(z, 4), "p_two_sided": round(p, 6)},
                      "p_tolerance", p_rounding_tolerance(float(rep)) if rep is not None else None)
            if rep is not None:
                spread = impl_p_spread(est, lo, hi)
                t = p_rounding_tolerance(float(rep)) + spread
                if abs(p - float(rep)) > t:
                    row["status"] = "conflict"
                    row["limit"] = round(t, 6)
                row["recomputed"]["p_spread_from_rounding"] = round(spread, 6)
            rows.append(row)
        if kind == "ci_estimate":
            return rows[0]
        return rows[0] if len(rows) == 1 else {"check_id": "N02/N03", "kind": kind,
                                               "status": "conflict" if any(r["status"] == "conflict"
                                                                           for r in rows) else "consistent",
                                               "claim_id": cid, "rows": rows}
    if kind == "chi_square_df_p":
        x2, df = claim.get("statistic"), claim.get("df")
        rep = claim.get("reported_p")
        if x2 is None or df is None:
            return fin("N04", kind, "unverifiable", claim, None, "p_tolerance", None,
                       "statistic/df not supplied")
        rec = chi2_p_two_sided(float(x2), int(df))
        stol = stat_p_tolerance(float(x2), lambda v: chi2_p_two_sided(v, int(df)))
        t = (p_rounding_tolerance(float(rep)) + stol) if rep is not None else None
        st = "unverifiable"
        if rep is not None:
            st = "consistent" if abs(rec - float(rep)) <= t else "conflict"
        return fin("N04", kind, st, {"chi2": x2, "df": df, "reported_p": rep},
                   {"p_recomputed": round(rec, 6),
                    "statistic_rounding_tolerance": round(stol, 6)},
                   "p_tolerance", round(t, 6) if t else None)
    if kind == "t_df_p":
        t_stat, df, rep = claim.get("statistic"), claim.get("df"), claim.get("reported_p")
        if t_stat is None or df is None:
            return fin("N05", kind, "unverifiable", claim, None, "p_tolerance", None,
                       "statistic/df not supplied")
        rec = t_p_two_sided(abs(float(t_stat)), int(df))
        stol = stat_p_tolerance(float(t_stat), lambda v: t_p_two_sided(abs(v), int(df)))
        lim = (p_rounding_tolerance(float(rep)) + stol) if rep is not None else None
        st = "unverifiable"
        if rep is not None:
            st = "consistent" if abs(rec - float(rep)) <= lim else "conflict"
        row = fin("N05", kind, st, {"t": t_stat, "df": df, "reported_p": rep},
                  {"p_recomputed": round(rec, 6),
                   "statistic_rounding_tolerance": round(stol, 6)},
                  "p_tolerance", round(lim, 6) if lim else None)
        n_pairs = claim.get("n_pairs") if _claim_paired(claim) else None
        if n_pairs is not None and int(n_pairs) > 1 and int(df) != int(n_pairs) - 1:
            row["status"] = "conflict"
            row["recomputed"]["expected_df"] = int(n_pairs) - 1
            row["note"] = f"paired t df must be n_pairs-1={int(n_pairs)-1}, reported df={df}"
        return row
    if kind == "f_df_p":
        f_stat = claim.get("statistic")
        d1, d2, rep = claim.get("df1"), claim.get("df2"), claim.get("reported_p")
        if f_stat is None or d1 is None or d2 is None:
            return fin("N06", kind, "unverifiable", claim, None, "p_tolerance", None,
                       "statistic/df1/df2 not supplied")
        rec = f_p_two_sided(float(f_stat), int(d1), int(d2))
        stol = stat_p_tolerance(float(f_stat), lambda v: f_p_two_sided(v, int(d1), int(d2)))
        lim = (p_rounding_tolerance(float(rep)) + stol) if rep is not None else None
        st = "unverifiable"
        if rep is not None:
            st = "consistent" if abs(rec - float(rep)) <= lim else "conflict"
        return fin("N06", kind, st, {"F": f_stat, "df1": d1, "df2": d2, "reported_p": rep},
                   {"p_recomputed": round(rec, 6)}, "p_tolerance", lim)
    if kind == "or_rr_from_2x2":
        cells = [claim.get(x) for x in ("a", "b", "c", "d")]
        rec = or_rr_from_2x2(*(int(x) if x is not None else -1 for x in cells))
        rep_or, rep_rr = claim.get("reported_or"), claim.get("reported_rr")
        st = "unverifiable"
        notes = []
        if rep_or is not None and rec.get("odds_ratio"):
            delta = abs(math.log(float(rep_or)) - math.log(rec["odds_ratio"]))
            notes.append(f"|log_or_delta|={delta:.6f}")
            st = "consistent" if delta <= CI_LOG_CENTER_TOLERANCE else "conflict"
        if rep_rr is not None and rec.get("risk_ratio"):
            delta = abs(float(rep_rr) - rec["risk_ratio"])
            notes.append(f"|rr_delta|={delta:.6f}")
            if st != "conflict":
                st = "consistent" if delta <= 0.02 else "conflict"
        return fin("N07", kind, st, {"a": claim.get("a"), "b": claim.get("b"),
                                     "c": claim.get("c"), "d": claim.get("d"),
                                     "reported_or": rep_or, "reported_rr": rep_rr,
                                     "reported_ci": claim.get("reported_ci")},
                   {k: (round(v, 6) if isinstance(v, float) else v)
                    for k, v in rec.items() if k not in {"counts"}},
                   "ci_log_center_tolerance", CI_LOG_CENTER_TOLERANCE, "; ".join(notes))
    if kind == "sample_size":
        paired = _claim_paired(claim)
        reported = claim.get("reported_n_per_group")
        if reported is None and paired:
            reported = claim.get("reported_n_pairs", claim.get("n_pairs"))
        alpha = float(claim.get("alpha", ALPHA_DEFAULT))
        if alpha > 1:
            alpha /= 100.0
        power = float(claim.get("power", 0.80))
        if power >= 50:
            power /= 100.0
        calc = sample_size_per_group(alpha, power,
                                     effect_size=claim.get("effect_size"),
                                     delta=claim.get("delta"), sd=claim.get("sd"),
                                     p1=claim.get("p1"), p2=claim.get("p2"),
                                     paired=paired)
        if reported is None:
            return fin("N08", kind, "unverifiable",
                       {"inputs": {k: claim.get(k) for k in
                                   ("alpha", "power", "effect_size", "delta", "sd", "p1", "p2")}},
                       {"n_per_group_required": calc.get("n_per_group"),
                        "formula": calc.get("formula")},
                       "sample_size_ratio_floor", None, "reported n per group not supplied")
        return make_sample_size_result(float(reported), calc, alpha, power,
                                    {k: claim.get(k) for k in
                                     ("effect_size", "delta", "sd", "p1", "p2")}, locator, context)
    if kind == "multiplicity":
        k = int(claim.get("k", 0))
        alpha = float(claim.get("alpha", ALPHA_DEFAULT))
        if alpha > 1:
            alpha /= 100.0
        if k < 1:
            return fin("N09", kind, "unverifiable", claim, None,
                       "multiplicity_inflation_flag", MULTIPLICITY_INFLATION_FLAG,
                       "family size not supplied")
        fwe = 1.0 - (1.0 - alpha) ** k
        method = claim.get("reported_method") or "none"
        controlled = bool(method) and method not in ("none", "null", "", None)
        if controlled:
            st = "consistent"
        elif fwe >= MULTIPLICITY_INFLATION_FLAG and k >= MULTIPLICITY_MIN_FAMILY:
            st = "conflict"
        else:
            st = "note"
        return fin("N09", kind, st, {"family_size": k, "alpha": alpha,
                                     "reported_method": method},
                   {"family_wise_error": round(fwe, 6),
                    "bonferroni_threshold": round(alpha / k, 8)},
                   "multiplicity_inflation_flag", MULTIPLICITY_INFLATION_FLAG)
    if kind == "n_flow":
        total, parts = claim.get("total"), claim.get("parts")
        if total is None or not parts:
            return fin("N10", kind, "unverifiable", claim, None, "n_flow_abs_tolerance",
                       N_FLOW_ABS_TOLERANCE, "total/parts not supplied")
        s = float(sum(parts))
        return fin("N10", "n_flow_sum",
                   "consistent" if abs(s - float(total)) <= N_FLOW_ABS_TOLERANCE else "conflict",
                   {"total": total, "parts": parts},
                   {"parts_sum": s, "abs_delta": abs(s - float(total))},
                   "n_flow_abs_tolerance", N_FLOW_ABS_TOLERANCE)
    if kind == "percent_sum":
        pcts = claim.get("percentages")
        if not pcts:
            return fin("N11", kind, "unverifiable", claim, None, "pct_tolerance_pp", 1.0,
                       "percentages not supplied")
        s = float(sum(float(x) for x in pcts))
        expect = float(claim.get("expect_total", 100.0))
        return fin("N11", "percent_sum_to_100",
                   "consistent" if abs(s - expect) <= 1.0 else "conflict",
                   {"percentages": pcts, "expect_total": expect},
                   {"sum": round(s, 6)}, "pct_tolerance_pp", 1.0)
    if kind == "dual_unit_value":
        v1, u1 = claim.get("value1"), claim.get("unit1")
        v2, u2 = claim.get("value2"), claim.get("unit2")
        pair = next((q for q in UNIT_PAIRS
                     if {str(q["a"]).lower(), str(q["b"]).lower()} ==
                     {str(u1).lower(), str(u2).lower()}), None)
        if pair is None or None in (v1, v2):
            return fin("N12", kind, "unverifiable", claim, None,
                       "unit_pair_rel_tolerance", UNIT_PAIR_REL_TOLERANCE,
                       f"no published conversion pair for {u1!r}/{u2!r}")
        a_to_b = a_to_b_factor(pair)
        factor = a_to_b if str(u1).lower() == str(pair["a"]).lower() else 1.0 / a_to_b
        expected = float(v1) * factor
        rel = abs(expected - float(v2)) / max(abs(expected), abs(float(v2)), 1e-12)
        return fin("N12", kind,
                   "consistent" if rel <= UNIT_PAIR_REL_TOLERANCE else "conflict",
                   {"quantity": pair["quantity"], str(u1): float(v1), str(u2): float(v2)},
                   {"expected": round(expected, 4), "conversion_factor": round(factor, 6),
                    "relative_deviation": round(rel, 6)},
                   "unit_pair_rel_tolerance", UNIT_PAIR_REL_TOLERANCE)
    return {"check_id": "N00", "kind": str(kind), "status": "unverifiable",
            "claim_id": cid, "locator": locator, "context": context,
            "observed": claim, "recomputed": None, "limit_key": "-", "limit": None,
            "note": f"unknown claim kind {kind!r} (known: {', '.join(KINDS)})"}


# -------------------------------------------------------------- aggregation ---
TEXT_CHECKS = (check_percent_of_count, check_ci, check_chi_square, check_t, check_f,
               check_or_rr, check_sample_size_text, check_multiplicity_text,
               check_n_flow_text, check_percent_sum_text, check_unit_pairs)


def audit_text(text: str, locator: str = "") -> list[dict]:
    rows: list[dict] = []
    for fn in TEXT_CHECKS:
        try:
            rows.extend(fn(text, locator))
        except Exception as exc:                      # advisory: never raise on an input
            rows.append(_unverifiable("N00", getattr(fn, "__name__", "check"), 
                                      f"checker error {type(exc).__name__}: {exc}", locator))
    return rows


def audit_spec(spec: dict) -> list[dict]:
    rows = []
    for i, claim in enumerate(spec.get("claims", []) if isinstance(spec, dict) else []):
        if not isinstance(claim, dict):
            continue
        row = audit_claim(claim, i)
        if "rows" in row:
            rows.extend(row.pop("rows"))
        rows.append(row)
    return rows


def summarise(rows: list[dict]) -> dict:
    counts = {s: sum(1 for r in rows if r.get("status") == s) for s in STATUS_VALUES}
    return {"checks": len(rows), "status_counts": counts,
            "conflicts": sorted({r.get("check_id", "?") for r in rows if r.get("status") == "conflict"}),
            "by_check": {c: sum(1 for r in rows if r.get("check_id") == c)
                         for c in sorted({r.get("check_id", "?") for r in rows})},
            "note_zh": ("consistent=复算通过；conflict=复算不一致（可判 error）；"
                        "note=供需比较但不构成错误；unverifiable=数字无法解析或输入不足，按 A07 弃权。")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Recompute the numbers a material reports (advisory).")
    ap.add_argument("--text", default="", help="a readable material file to scan")
    ap.add_argument("--locator", default="")
    ap.add_argument("--spec", default="", help="JSON: {claims:[{kind, ..., locator, quote}]}")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rows: list[dict] = []
    if args.text:
        path = pathlib.Path(args.text)
        if path.is_file():
            rows.extend(audit_text(path.read_text(encoding="utf-8", errors="replace"),
                                   args.locator or path.name))
        else:
            rows.append(_unverifiable("N00", "text", f"file missing: {args.text}", args.locator))
    if args.spec:
        path = pathlib.Path(args.spec)
        if path.is_file():
            try:
                spec = json.loads(path.read_text(encoding="utf-8"))
                rows.extend(audit_spec(spec))
            except Exception as exc:                   # noqa: BLE001
                rows.append(_unverifiable("N00", "spec", f"{type(exc).__name__}: {exc}"))
        else:
            rows.append(_unverifiable("N00", "spec", f"file missing: {args.spec}"))
    if not args.text and not args.spec:
        rows.append(_unverifiable("N00", "input", "no --text or --spec given"))
    payload = {"schema": "numeric-audit/v1", "rows": rows, "summary": summarise(rows),
               "kind_list": list(KINDS)}
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else
          json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
