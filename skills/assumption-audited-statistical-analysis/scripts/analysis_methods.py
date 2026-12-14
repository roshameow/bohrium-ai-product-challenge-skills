#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analysis_methods -- descriptive statistics, assumption checks, test
selection, hypothesis tests, effect sizes with intervals, and multiplicity
control, all on the standard library.

The design is deliberately conservative:

* a hypothesis test is only *selected* after its assumptions are measured;
* every rejected candidate records the condition that rejected it;
* an estimate is always reported with an interval and a stated calibre;
* a family of tests is corrected before any "significant" claim is made.

Only ``distributions`` and the standard library are imported.
"""

from __future__ import annotations

import math
import random

from distributions import (betai, chi2_ppf, chi2_sf, f_sf, fisher_z_interval,
                           log_or_interval, noncentral_chi2_interval,
                           noncentral_f_interval, noncentral_t_cdf,
                           noncentral_t_interval, norm_cdf, norm_pdf, norm_ppf,
                           norm_sf, student_t_cdf, student_t_pdf, student_t_ppf,
                           student_t_sf, wilson_interval)

# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------


def _mean(values):
    return sum(values) / len(values) if values else None


def _variance(values, ddof=1):
    n = len(values)
    if n - ddof <= 0:
        return None
    mean = _mean(values)
    return sum((v - mean) ** 2 for v in values) / (n - ddof)


def _sd(values, ddof=1):
    var = _variance(values, ddof)
    return math.sqrt(var) if var is not None and var >= 0 else None


def _moments(values, center, k=2):
    return sum((v - center) ** k for v in values) / len(values)


def _rankdata(values):
    """Average ranks (1-based), ties share the mean rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j + 2) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _tie_counts(values):
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return [c for c in counts.values() if c > 1]


# ---------------------------------------------------------------------------
# Descriptive statistics
# ---------------------------------------------------------------------------


def quantile(sorted_values, q):
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return sorted_values[0]
    pos = (n - 1) * q
    low = int(math.floor(pos))
    high = int(math.ceil(pos))
    if low == high:
        return sorted_values[low]
    frac = pos - low
    return sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac


def describe(values, unit=None):
    """Descriptive statistics with an explicit calibre for each quantity."""
    values = [v for v in values if v is not None and math.isfinite(v)]
    n = len(values)
    if n == 0:
        return {"n": 0, "unit": unit, "status": "no_observations"}
    ordered = sorted(values)
    mean = _mean(values)
    var = _variance(values, 1)
    sd = math.sqrt(var) if var is not None else None
    q1 = quantile(ordered, 0.25)
    median = quantile(ordered, 0.5)
    q3 = quantile(ordered, 0.75)
    m2 = _moments(values, mean, 2)
    m3 = _moments(values, mean, 3)
    m4 = _moments(values, mean, 4)
    skew = None
    kurt = None
    if m2 > 0 and n >= 3:
        skew = (m3 / m2 ** 1.5) * math.sqrt(n * (n - 1)) / (n - 2)
    if m2 > 0 and n >= 4:
        g2 = m4 / m2 ** 2
        kurt = ((n + 1) * (g2 - 3) + 6) * (n - 1) / ((n - 2) * (n - 3))
    mad = quantile(sorted(abs(v - median) for v in values), 0.5)
    return {
        "n": n,
        "unit": unit,
        "mean": mean,
        "sd": sd,
        "sem": (sd / math.sqrt(n)) if sd is not None else None,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": (q3 - q1) if q1 is not None and q3 is not None else None,
        "min": ordered[0],
        "max": ordered[-1],
        "range": ordered[-1] - ordered[0],
        "cv": (sd / mean) if sd is not None and mean not in (0, None) else None,
        "skewness_g1": skew,
        "kurtosis_g2_excess": kurt,
        "mad": mad,
        "n_zero": sum(1 for v in values if v == 0),
        "n_negative": sum(1 for v in values if v < 0),
        "zero_variance": (var == 0.0),
        "calibre": {
            "center": "arithmetic mean (sensitive to skew; median also reported)",
            "spread": "sample standard deviation (n-1 denominator)",
            "quantiles": "type-7 linear interpolation",
            "skewness": "adjusted Fisher-Pearson G1 (population-corrected)",
            "kurtosis": "excess kurtosis G2 (0 for a normal distribution)",
        },
    }


def describe_by_group(values_by_label, unit=None):
    return {label: describe(vals, unit) for label, vals in values_by_label.items()}


# ---------------------------------------------------------------------------
# Normality
# ---------------------------------------------------------------------------


def _poly(cc, x):
    """Horner evaluation with AS 181.2 coefficient order (cc[0] is order 0)."""
    ret = cc[0]
    if len(cc) > 1:
        p = x * cc[-1]
        for j in range(len(cc) - 2, 0, -1):
            p = (p + cc[j]) * x
        ret += p
    return ret


_SW_C1 = [0.0, 0.221157, -0.147981, -2.071190, 4.434685, -2.706056]
_SW_C2 = [0.0, 0.042981, -0.293762, -1.752461, 5.682633, -3.582633]
_SW_C3 = [0.544, -0.39978, 0.025054, -6.714e-4]
_SW_C4 = [1.3822, -0.77857, 0.062767, -0.0020322]
_SW_C5 = [-1.5861, -0.31082, -0.083751, 0.0038915]
_SW_C6 = [-0.4803, -0.082676, 0.0030302]


def shapiro_wilk(values):
    """Royston (1995) algorithm AS R94 Shapiro-Wilk test (3 <= n <= 5000).

    The implementation follows AS R94 (as used by R's ``shapiro.test`` and
    SciPy) coefficient for coefficient, so the statistic and p value agree with
    both reference tools to numerical precision.
    """
    x = sorted(values)
    n = len(x)
    if n < 3:
        return {"test": "shapiro_wilk", "status": "n_too_small", "n": n}
    if n > 5000:
        return {"test": "shapiro_wilk", "status": "n_too_large", "n": n}
    range_ = x[n - 1] - x[0]
    if range_ < 1e-19:
        return {"test": "shapiro_wilk", "status": "zero_range", "n": n}
    half_n = n // 2
    full = [0.0] * n
    if n == 3:
        half = [0.70710678]
    else:
        an25 = n + 0.25
        m = [norm_ppf((k + 1 - 0.375) / an25) for k in range(half_n)]
        summ2 = 2.0 * sum(v * v for v in m)
        ssumm2 = math.sqrt(summ2)
        rsn = 1.0 / math.sqrt(n)
        a1 = _poly(_SW_C1, rsn) - m[0] / ssumm2
        half = [a1]
        if n > 5:
            a2 = -m[1] / ssumm2 + _poly(_SW_C2, rsn)
            fac = math.sqrt((summ2 - 2.0 * m[0] * m[0] - 2.0 * m[1] * m[1])
                            / (1.0 - 2.0 * a1 * a1 - 2.0 * a2 * a2))
            half.append(a2)
        else:
            fac = math.sqrt((summ2 - 2.0 * m[0] * m[0])
                            / (1.0 - 2.0 * a1 * a1))
        first = 3 if n > 5 else 2
        for k in range(first - 1, half_n):
            half.append(m[k] / (-fac))
    for k in range(half_n):
        full[k] = half[k]
        full[n - 1 - k] = -half[k]
    numerator = sum(a * xi for a, xi in zip(full, x))
    mean = _mean(x)
    ss = sum((v - mean) ** 2 for v in x)
    if ss <= 0:
        return {"test": "shapiro_wilk", "status": "zero_variance", "n": n}
    w = numerator * numerator / ss
    w = min(1.0, max(0.0, w))
    w1 = max(0.0, 1.0 - w)
    if n == 3:
        p = 6.0 / math.pi * (math.asin(math.sqrt(w)) - math.asin(math.sqrt(0.75)))
    else:
        y = math.log(w1) if w1 > 0 else -1e300
        if n <= 11:
            gamma = _poly([-2.273, 0.459], n)
            if y >= gamma:
                p = 1e-99
            else:
                y = -math.log(gamma - y)
                mu = _poly(_SW_C3, n)
                sigma = math.exp(_poly(_SW_C4, n))
                p = norm_sf((y - mu) / sigma) if sigma > 0 else None
        else:
            xx = math.log(n)
            mu = _poly(_SW_C5, xx)
            sigma = math.exp(_poly(_SW_C6, xx))
            p = norm_sf((y - mu) / sigma) if sigma > 0 else None
        if p is None:
            return {"test": "shapiro_wilk", "status": "numerically_unstable", "n": n}
    p = min(1.0, max(0.0, p))
    return {"test": "shapiro_wilk", "n": n, "statistic": w, "p_value": p,
            "calibre": "Royston (1995) algorithm AS R94"}


def dagostino_pearson(values):
    """D'Agostino-Pearson K^2 omnibus normality test (n >= 8)."""
    x = [v for v in values if v is not None]
    n = len(x)
    if n < 8:
        return {"test": "dagostino_pearson", "status": "n_too_small", "n": n}
    mean = _mean(x)
    m2 = _moments(x, mean, 2)
    if m2 == 0:
        return {"test": "dagostino_pearson", "status": "zero_variance", "n": n}
    g1 = sum((v - mean) ** 3 for v in x) / n / m2 ** 1.5
    g2 = sum((v - mean) ** 4 for v in x) / n / m2 ** 2

    y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2)))
    beta2 = 3.0 * (n * n + 27.0 * n - 70.0) * (n + 1) * (n + 3) / \
        ((n - 2) * (n + 5) * (n + 7) * (n + 9))
    w2 = -1.0 + math.sqrt(2.0 * (beta2 - 1.0))
    if w2 <= 0:
        return {"test": "dagostino_pearson", "status": "numerically_unstable", "n": n}
    delta = 1.0 / math.sqrt(0.5 * math.log(w2))
    alpha = math.sqrt(2.0 / (w2 - 1.0))
    z1 = delta * math.asinh(y / alpha)

    expected = 3.0 * (n - 1) / (n + 1)
    var_b2 = 24.0 * n * (n - 2) * (n - 3) / ((n + 1) ** 2 * (n + 3) * (n + 5))
    xb = (g2 - expected) / math.sqrt(var_b2)
    sqrt_b1 = (6.0 * (n * n - 5.0 * n + 2.0) / ((n + 7) * (n + 9))
               * math.sqrt(6.0 * (n + 3) * (n + 5) / (n * (n - 2) * (n - 3))))
    a = 6.0 + 8.0 / sqrt_b1 * (2.0 / sqrt_b1 + math.sqrt(1.0 + 4.0 / sqrt_b1 ** 2))
    z2 = ((1.0 - 2.0 / (9.0 * a))
          - ((1.0 - 2.0 / a) / (1.0 + xb * math.sqrt(2.0 / (a - 4.0)))) ** (1.0 / 3.0)) \
        / math.sqrt(2.0 / (9.0 * a))
    k2 = z1 * z1 + z2 * z2
    p = chi2_sf(k2, 2)
    return {"test": "dagostino_pearson", "n": n, "statistic": k2, "p_value": p,
            "skewness_z": z1, "kurtosis_z": z2,
            "calibre": "D'Agostino-Pearson K^2, chi-square(2) reference"}


def jarque_bera(values):
    x = [v for v in values if v is not None]
    n = len(x)
    if n < 4:
        return {"test": "jarque_bera", "status": "n_too_small", "n": n}
    mean = _mean(x)
    m2 = _moments(x, mean, 2)
    if m2 == 0:
        return {"test": "jarque_bera", "status": "zero_variance", "n": n}
    g1 = sum((v - mean) ** 3 for v in x) / n / m2 ** 1.5
    g2 = sum((v - mean) ** 4 for v in x) / n / m2 ** 2 - 3.0
    jb = n / 6.0 * (g1 * g1 + g2 * g2 / 4.0)
    return {"test": "jarque_bera", "n": n, "statistic": jb,
            "p_value": chi2_sf(jb, 2),
            "calibre": "Jarque-Bera, chi-square(2) reference"}


def normality_check(values, alpha=0.05, prefer="shapiro"):
    """Run the best available normality test and report a verdict.

    The verdict ``assumption_met`` means "no evidence against normality at
    alpha", not "the data are normal".
    """
    x = [v for v in values if v is not None and math.isfinite(v)]
    n = len(x)
    ordered = sorted(x)
    result = {"n": n, "alpha": alpha,
              "note": "failing to reject normality is not evidence of normality"}
    if n < 3:
        result.update({"verdict": "not_testable",
                       "reason": "fewer than 3 observations",
                       "assumption_met": None})
        return result
    var0 = _variance(x, 1)
    if var0 == 0:
        result.update({"verdict": "not_testable",
                       "reason": "all observations identical (zero variance)",
                       "assumption_met": None})
        return result
    tests = []
    if prefer == "shapiro" and 3 <= n <= 5000:
        sw = shapiro_wilk(ordered)
        tests.append(sw)
    if n >= 8:
        tests.append(dagostino_pearson(x))
    if n >= 20:
        tests.append(jarque_bera(x))
    if not tests:
        result.update({"verdict": "not_testable",
                       "reason": "no normality test is reliable at n=%d" % n,
                       "assumption_met": None})
        return result
    primary = tests[0]
    p = primary.get("p_value")
    if p is None:
        result.update({"verdict": "not_testable",
                       "reason": primary.get("status", "test unavailable"),
                       "tests": tests, "assumption_met": None})
        return result
    result["tests"] = tests
    result["primary_test"] = primary["test"]
    result["p_value"] = p
    result["assumption_met"] = p >= alpha
    result["verdict"] = "no_evidence_against_normality" if p >= alpha \
        else "normality_violated"
    # Small samples cannot detect anything but gross departures.
    if n < 15 and p >= alpha:
        result["caveat"] = ("n=%d: a normality test has low power; a "
                            "non-significant result does not license the "
                            "parametric test without care" % n)
    return result


# ---------------------------------------------------------------------------
# Variance homogeneity
# ---------------------------------------------------------------------------


def levene(groups, center="median"):
    """Levene's test; ``center='median'`` is the Brown-Forsythe variant."""
    groups = [g for g in groups if len(g) >= 1]
    k = len(groups)
    if k < 2:
        return {"test": "levene", "status": "need_two_groups"}
    transformed = []
    for g in groups:
        if center == "median":
            c = quantile(sorted(g), 0.5)
        elif center == "mean":
            c = _mean(g)
        else:
            c = quantile(sorted(g), 0.5)
        transformed.append([abs(v - c) for v in g])
    n_total = sum(len(g) for g in transformed)
    grand = _mean([v for g in transformed for v in g])
    ss_between = sum(len(g) * (_mean(g) - grand) ** 2 for g in transformed)
    ss_within = sum(sum((v - _mean(g)) ** 2 for v in g) for g in transformed)
    if ss_within == 0:
        return {"test": "levene", "status": "zero_within_variance",
                "center": center}
    w = ((n_total - k) / (k - 1.0)) * ss_between / ss_within
    p = f_sf(w, k - 1, n_total - k)
    return {"test": "levene", "n": n_total, "statistic": w, "df1": k - 1,
            "df2": n_total - k, "p_value": p, "center": center,
            "calibre": "Levene/Brown-Forsythe on absolute deviations"}


def bartlett(groups):
    groups = [g for g in groups if len(g) >= 2]
    k = len(groups)
    if k < 2:
        return {"test": "bartlett", "status": "need_two_groups"}
    variances = [_variance(g, 1) for g in groups]
    if any(v is None or v <= 0 for v in variances):
        return {"test": "bartlett", "status": "zero_group_variance"}
    ns = [len(g) for g in groups]
    n_total = sum(ns)
    pooled = sum((n - 1) * v for n, v in zip(ns, variances)) / (n_total - k)
    numerator = (n_total - k) * math.log(pooled) \
        - sum((n - 1) * math.log(v) for n, v in zip(ns, variances))
    correction = 1.0 + (sum(1.0 / (n - 1) for n in ns) - 1.0 / (n_total - k)) \
        / (3.0 * (k - 1))
    t = numerator / correction
    return {"test": "bartlett", "statistic": t, "df": k - 1,
            "p_value": chi2_sf(t, k - 1),
            "calibre": "Bartlett's test (sensitive to non-normality)"}


def variance_ratio(groups):
    if len(groups) < 2:
        return None
    variances = [_variance(g, 1) for g in groups]
    variances = [v for v in variances if v is not None]
    if len(variances) < 2:
        return None
    positive = [v for v in variances if v > 0]
    if len(positive) < 2:
        return None
    return max(positive) / min(positive)


# ---------------------------------------------------------------------------
# Two-sample and paired tests
# ---------------------------------------------------------------------------


def t_test_independent(x, y, welch=False, alternative="two-sided"):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"test": "welch_t" if welch else "student_t",
                "status": "need_two_observations_per_group"}
    m1, m2 = _mean(x), _mean(y)
    v1, v2 = _variance(x, 1), _variance(y, 1)
    diff = m1 - m2
    if welch:
        se = math.sqrt(v1 / n1 + v2 / n2)
        if se == 0:
            return {"test": "welch_t", "status": "zero_standard_error"}
        t = diff / se
        df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1)
                                         + (v2 / n2) ** 2 / (n2 - 1))
        name = "welch_t"
    else:
        if v1 is None or v2 is None:
            return {"test": "student_t", "status": "undefined_variance"}
        pooled = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2.0)
        se = math.sqrt(pooled * (1.0 / n1 + 1.0 / n2))
        if se == 0:
            return {"test": "student_t", "status": "zero_standard_error"}
        t = diff / se
        df = n1 + n2 - 2
        name = "student_t"
    p = _t_pvalue(t, df, alternative)
    crit = student_t_ppf(1.0 - 0.05 / 2.0, df)
    return {"test": name, "statistic": t, "df": df, "p_value": p,
            "mean_difference": diff, "standard_error": se,
            "mean_1": m1, "mean_2": m2, "n_1": n1, "n_2": n2,
            "assumptions_used": ["independent observations",
                                 "approximately normal means"],
            "ci_95_mean_difference": [diff - crit * se, diff + crit * se],
            "alternative": alternative}


def _t_pvalue(t, df, alternative):
    if alternative == "greater":
        return student_t_sf(t, df)
    if alternative == "less":
        return student_t_cdf(t, df)
    return 2.0 * student_t_sf(abs(t), df)


def mann_whitney(x, y, alternative="two-sided", exact_limit=200):
    n1, n2 = len(x), len(y)
    if n1 < 1 or n2 < 1:
        return {"test": "mann_whitney_u", "status": "empty_group"}
    combined = list(x) + list(y)
    ranks = _rankdata(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    ties = _tie_counts(combined)
    n_total = n1 + n2
    mean_u = n1 * n2 / 2.0
    tie_correction = 0.0
    if ties and n_total > 1:
        tie_correction = sum(t ** 3 - t for t in ties) / (n_total ** 3 - n_total)
    sigma2 = n1 * n2 / 12.0 * ((n_total + 1) - tie_correction * (n_total + 1))
    exact = None
    if not ties and n1 * n2 <= exact_limit:
        exact = _mann_whitney_exact(int(round(u1)), n1, n2, alternative)
    if sigma2 <= 0:
        statistic = None
        p = exact["p_value"] if exact else 1.0
        method = "exact_permutation" if exact else "degenerate"
    else:
        if alternative == "two-sided":
            z = (u1 - mean_u - math.copysign(0.5, u1 - mean_u)) / math.sqrt(sigma2)
            if u1 == mean_u:
                z = 0.0
            p = 2.0 * norm_cdf(-abs(z))
        elif alternative == "greater":
            z = (u1 - mean_u - 0.5) / math.sqrt(sigma2)
            p = norm_cdf(-z)
        else:
            z = (u1 - mean_u + 0.5) / math.sqrt(sigma2)
            p = norm_cdf(z)
        statistic = z
        method = "normal_approximation_with_tie_correction"
    p = min(1.0, max(0.0, p))
    result = {"test": "mann_whitney_u", "u1": u1, "u2": u2, "n_1": n1, "n_2": n2,
              "z": statistic, "p_value": p, "method": method,
              "tie_correction": tie_correction,
              "mean_rank_1": r1 / n1, "mean_rank_2": (sum(ranks) - r1) / n2,
              "alternative": alternative}
    if exact:
        result["exact_p_value"] = exact["p_value"]
    return result


def _mann_whitney_exact(u_observed, n1, n2, alternative):
    """Exact null distribution of U by dynamic programming (no ties)."""
    max_u = n1 * n2
    comb = [[[0] * (max_u + 1) for _ in range(n2 + 1)] for _ in range(n1 + 1)]
    comb[0][0][0] = 1
    for i in range(n1 + 1):
        for j in range(n2 + 1):
            if i == 0 and j == 0:
                continue
            for u in range(max_u + 1):
                value = 0
                if i > 0 and u >= j:
                    value += comb[i - 1][j][u - j]
                if j > 0:
                    value += comb[i][j - 1][u]
                comb[i][j][u] = value
    total = comb[n1][n2]
    grand = sum(total)
    if grand == 0:
        return {"p_value": 1.0}
    if alternative == "two-sided":
        p = 2.0 * min(sum(total[:u_observed + 1]), sum(total[u_observed:])) / grand
    elif alternative == "greater":
        p = sum(total[u_observed:]) / grand
    else:
        p = sum(total[:u_observed + 1]) / grand
    return {"p_value": min(1.0, max(0.0, p)), "n1": n1, "n2": n2}


def t_test_paired(x, y, alternative="two-sided"):
    if len(x) != len(y):
        return {"test": "paired_t", "status": "length_mismatch"}
    differences = [a - b for a, b in zip(x, y)]
    n = len(differences)
    if n < 2:
        return {"test": "paired_t", "status": "need_two_pairs"}
    mean_d = _mean(differences)
    sd_d = _sd(differences, 1)
    if sd_d == 0:
        return {"test": "paired_t", "status": "zero_difference_variance",
                "n_pairs": n, "mean_difference": mean_d,
                "note": "all paired differences are identical"}
    se = sd_d / math.sqrt(n)
    t = mean_d / se
    df = n - 1
    p = _t_pvalue(t, df, alternative)
    crit = student_t_ppf(1.0 - 0.05 / 2.0, df)
    return {"test": "paired_t", "statistic": t, "df": df, "p_value": p,
            "mean_difference": mean_d, "sd_difference": sd_d,
            "standard_error": se, "n_pairs": n,
            "ci_95_mean_difference": [mean_d - crit * se, mean_d + crit * se],
            "alternative": alternative,
            "assumptions_used": ["paired observations", "normal differences"]}


def wilcoxon_signed_rank(differences, alternative="two-sided", exact_limit=40):
    diffs = [d for d in differences if d is not None]
    nonzero = [d for d in diffs if d != 0]
    n = len(nonzero)
    if n == 0:
        return {"test": "wilcoxon_signed_rank", "status": "all_differences_zero"}
    ranks = _rankdata([abs(d) for d in nonzero])
    w_plus = sum(r for r, d in zip(ranks, nonzero) if d > 0)
    ties = _tie_counts([abs(d) for d in nonzero])
    mean_w = n * (n + 1) / 4.0
    tie_correction = sum(t ** 3 - t for t in ties)
    sigma2 = n * (n + 1) * (2 * n + 1) / 24.0 - tie_correction / 48.0
    exact = None
    if not ties and n <= exact_limit:
        exact = _signed_rank_exact(nonzero, w_plus, alternative)
    if sigma2 <= 0:
        p = exact["p_value"] if exact else 1.0
        z = None
        method = "exact_permutation" if exact else "degenerate"
    else:
        z = (w_plus - mean_w - math.copysign(0.5, w_plus - mean_w)) / math.sqrt(sigma2)
        if w_plus == mean_w:
            z = 0.0
        p = _two_sided_or_one(z, alternative)
        method = "normal_approximation"
    p = min(1.0, max(0.0, p))
    return {"test": "wilcoxon_signed_rank", "statistic": w_plus, "z": z,
            "p_value": p, "n_nonzero": n, "n_zero_differences": len(diffs) - n,
            "method": method, "alternative": alternative,
            "exact_p_value": exact["p_value"] if exact else None}


def _two_sided_or_one(z, alternative):
    if alternative == "greater":
        return norm_cdf(-z)
    if alternative == "less":
        return norm_cdf(z)
    return 2.0 * norm_cdf(-abs(z))


def _signed_rank_exact(nonzero, w_observed, alternative, exact_limit=40):
    """Exact null distribution of the signed-rank sum by DP (no ties)."""
    n = len(nonzero)
    if n > exact_limit:
        return None
    max_sum = n * (n + 1) // 2
    counts = [0] * (max_sum + 1)
    counts[0] = 1
    for rank in range(1, n + 1):
        for s in range(max_sum, rank - 1, -1):
            counts[s] += counts[s - rank]
    total = 1 << n
    mean = n * (n + 1) / 4.0
    if alternative == "two-sided":
        p = sum(c for s, c in enumerate(counts)
                if abs(s - mean) >= abs(w_observed - mean)) / total
    elif alternative == "greater":
        p = sum(counts[w_observed:]) / total
    else:
        p = sum(counts[:w_observed + 1]) / total
    return {"p_value": min(1.0, max(0.0, p))}


def t_test_one_sample(values, mu=0.0, alternative="two-sided"):
    n = len(values)
    if n < 2:
        return {"test": "one_sample_t", "status": "need_two_observations"}
    mean = _mean(values)
    sd = _sd(values, 1)
    if sd == 0:
        return {"test": "one_sample_t", "status": "zero_variance"}
    se = sd / math.sqrt(n)
    t = (mean - mu) / se
    df = n - 1
    p = _t_pvalue(t, df, alternative)
    crit = student_t_ppf(1.0 - 0.05 / 2.0, df)
    return {"test": "one_sample_t", "statistic": t, "df": df, "p_value": p,
            "mean": mean, "sd": sd, "n": n, "null_value": mu,
            "ci_95_mean": [mean - crit * se, mean + crit * se],
            "alternative": alternative}


def wilcoxon_one_sample(values, mu=0.0, alternative="two-sided"):
    return wilcoxon_signed_rank([v - mu for v in values], alternative)


# ---------------------------------------------------------------------------
# Multi-group tests
# ---------------------------------------------------------------------------


def one_way_anova(groups):
    groups = [g for g in groups if len(g) >= 1]
    k = len(groups)
    if k < 2:
        return {"test": "one_way_anova", "status": "need_two_groups"}
    n_total = sum(len(g) for g in groups)
    if n_total - k <= 0:
        return {"test": "one_way_anova", "status": "insufficient_residual_df"}
    grand = _mean([v for g in groups for v in g])
    ss_between = sum(len(g) * (_mean(g) - grand) ** 2 for g in groups)
    ss_within = sum(sum((v - _mean(g)) ** 2 for v in g) for g in groups)
    ss_total = ss_between + ss_within
    if ss_total == 0:
        return {"test": "one_way_anova", "status": "zero_total_variance"}
    df1, df2 = k - 1, n_total - k
    if ss_within == 0:
        return {"test": "one_way_anova", "status": "zero_within_variance",
                "ss_between": ss_between, "df1": df1, "df2": df2}
    ms_between = ss_between / df1
    ms_within = ss_within / df2
    f = ms_between / ms_within
    p = f_sf(f, df1, df2)
    eta2 = ss_between / ss_total
    omega2 = (ss_between - df1 * ms_within) / (ss_total + ms_within) \
        if (ss_total + ms_within) != 0 else None
    return {"test": "one_way_anova", "statistic": f, "df1": df1, "df2": df2,
            "p_value": p, "ss_between": ss_between, "ss_within": ss_within,
            "ss_total": ss_total, "ms_between": ms_between, "ms_within": ms_within,
            "n_total": n_total, "k": k,
            "group_means": [_mean(g) for g in groups],
            "group_sizes": [len(g) for g in groups],
            "eta_squared": eta2, "omega_squared": omega2}


def kruskal_wallis(groups):
    groups = [g for g in groups if len(g) >= 1]
    k = len(groups)
    if k < 2:
        return {"test": "kruskal_wallis", "status": "need_two_groups"}
    n_total = sum(len(g) for g in groups)
    if n_total < 3:
        return {"test": "kruskal_wallis", "status": "too_few_observations"}
    combined = [v for g in groups for v in g]
    ranks = _rankdata(combined)
    offset = 0
    rank_sums = []
    for g in groups:
        rank_sums.append(sum(ranks[offset:offset + len(g)]))
        offset += len(g)
    h = 12.0 / (n_total * (n_total + 1.0)) * \
        sum(rs * rs / len(g) for rs, g in zip(rank_sums, groups)) - 3.0 * (n_total + 1.0)
    ties = _tie_counts(combined)
    correction = 1.0 - sum(t ** 3 - t for t in ties) / (n_total ** 3 - n_total) \
        if n_total > 1 else 1.0
    if correction > 0:
        h /= correction
    p = chi2_sf(h, k - 1)
    return {"test": "kruskal_wallis", "statistic": h, "df": k - 1, "p_value": p,
            "n_total": n_total, "k": k, "tie_correction": correction,
            "group_mean_ranks": [rs / len(g) for rs, g in zip(rank_sums, groups)]}


# ---------------------------------------------------------------------------
# Correlation
# ---------------------------------------------------------------------------


def pearson_correlation(x, y):
    n = len(x)
    if n < 3:
        return {"test": "pearson_r", "status": "need_three_pairs"}
    mx, my = _mean(x), _mean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return {"test": "pearson_r", "status": "zero_variance"}
    r = sxy / math.sqrt(sxx * syy)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return {"test": "pearson_r", "r": r, "n": n, "p_value": 0.0,
                "df": n - 2, "statistic": math.copysign(math.inf, r),
                "note": "perfect linear relationship"}
    t = r * math.sqrt((n - 2) / (1.0 - r * r))
    return {"test": "pearson_r", "r": r, "n": n, "statistic": t, "df": n - 2,
            "p_value": 2.0 * student_t_sf(abs(t), n - 2),
            "r_squared": r * r,
            "ci_95_r": list(fisher_z_interval(r, n)),
            "calibre": "Pearson product-moment; interval via Fisher z"}


def spearman_correlation(x, y):
    n = len(x)
    if n < 3:
        return {"test": "spearman_rho", "status": "need_three_pairs"}
    rx, ry = _rankdata(x), _rankdata(y)
    result = pearson_correlation(rx, ry)
    result["test"] = "spearman_rho"
    result["rho"] = result.pop("r", None)
    result["calibre"] = "Spearman rank correlation (Pearson on average ranks)"
    result.pop("r_squared", None)
    return result


def kendall_tau_b(x, y):
    n = len(x)
    if n < 3:
        return {"test": "kendall_tau_b", "status": "need_three_pairs"}
    concordant = discordant = ties_x = ties_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]
            dy = y[i] - y[j]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                ties_x += 1
            elif dy == 0:
                ties_y += 1
            elif dx * dy > 0:
                concordant += 1
            else:
                discordant += 1
    denom = math.sqrt((concordant + discordant + ties_x)
                      * (concordant + discordant + ties_y))
    if denom == 0:
        return {"test": "kendall_tau_b", "status": "no_variation"}
    tau = (concordant - discordant) / denom
    # Normal approximation for n >= 10.
    var = 2.0 * (2 * n + 5) / (9.0 * n * (n - 1))
    z = tau / math.sqrt(var)
    return {"test": "kendall_tau_b", "tau": tau, "n": n,
            "p_value": 2.0 * norm_cdf(-abs(z)),
            "calibre": "Kendall tau-b with normal approximation"}


# ---------------------------------------------------------------------------
# Categorical association
# ---------------------------------------------------------------------------


def chi_square_independence(table):
    rows = len(table)
    cols = len(table[0]) if rows else 0
    if rows < 2 or cols < 2:
        return {"test": "chi_square_independence", "status": "need_2x2_minimum"}
    row_totals = [sum(row) for row in table]
    col_totals = [sum(table[i][j] for i in range(rows)) for j in range(cols)]
    total = sum(row_totals)
    if total == 0:
        return {"test": "chi_square_independence", "status": "empty_table"}
    expected = [[row_totals[i] * col_totals[j] / total for j in range(cols)]
                for i in range(rows)]
    chi2 = 0.0
    for i in range(rows):
        for j in range(cols):
            e = expected[i][j]
            if e > 0:
                chi2 += (table[i][j] - e) ** 2 / e
    df = (rows - 1) * (cols - 1)
    p = chi2_sf(chi2, df)
    min_expected = min(e for row in expected for e in row)
    n_small = sum(1 for row in expected for e in row if e < 5)
    cramers_v = math.sqrt(chi2 / (total * min(rows - 1, cols - 1))) if total else None
    # Bias-corrected Cramer's V (Bergsma 2013)
    phi2 = chi2 / total
    phi2_corr = max(0.0, phi2 - (cols - 1) * (rows - 1) / (total - 1))
    rc = rows - (rows - 1) ** 2 / (total - 1) if total > 1 else rows
    cc = cols - (cols - 1) ** 2 / (total - 1) if total > 1 else cols
    v_corr = math.sqrt(phi2_corr / max(1e-300, min(rc - 1, cc - 1))) if total > 1 else None
    return {"test": "chi_square_independence", "statistic": chi2, "df": df,
            "p_value": p, "n": total, "expected": expected,
            "min_expected": min_expected, "n_expected_below_5": n_small,
            "cramers_v": cramers_v, "cramers_v_corrected": v_corr,
            "calibre": "Pearson chi-square; Cramer's V and Bergsma bias-corrected V"}


def fishers_exact_2x2(table):
    if len(table) != 2 or any(len(row) != 2 for row in table):
        return {"test": "fishers_exact", "status": "not_2x2"}
    a, b = table[0]
    c, d = table[1]
    n = a + b + c + d
    r1, r2 = a + b, c + d
    c1 = a + c
    if n == 0:
        return {"test": "fishers_exact", "status": "empty_table"}

    def log_choose(x, y):
        return math.lgamma(x + 1) - math.lgamma(y + 1) - math.lgamma(x - y + 1)

    def prob(aa):
        return math.exp(log_choose(r1, aa) + log_choose(r2, c1 - aa) - log_choose(n, c1))

    lo = max(0, c1 - r2)
    hi = min(r1, c1)
    observed = prob(a)
    two_sided = sum(prob(aa) for aa in range(lo, hi + 1) if prob(aa) <= observed + 1e-12)
    greater = sum(prob(aa) for aa in range(a, hi + 1))
    less = sum(prob(aa) for aa in range(lo, a + 1))
    or_value = None
    if min(a, b, c, d) > 0:
        or_value = (a * d) / (b * c)
    return {"test": "fishers_exact", "p_value_two_sided": min(1.0, two_sided),
            "p_value_greater": min(1.0, greater), "p_value_less": min(1.0, less),
            "odds_ratio": or_value, "table": table,
            "calibre": "Fisher's exact test (hypergeometric)"}


def binomial_test(successes, trials, p0=0.5):
    if trials <= 0:
        return {"test": "binomial", "status": "no_trials"}
    p_hat = successes / trials
    if p0 <= 0.0:
        p = 1.0 if successes == 0 else 0.0
    elif p0 >= 1.0:
        p = 1.0 if successes == trials else 0.0
    else:
        def logpmf(k):
            return (math.lgamma(trials + 1) - math.lgamma(k + 1)
                    - math.lgamma(trials - k + 1) + k * math.log(p0)
                    + (trials - k) * math.log(1 - p0))
        pmf = [math.exp(logpmf(k)) for k in range(trials + 1)]
        observed = pmf[successes]
        p = sum(v for v in pmf if v <= observed + 1e-12)
        p = min(1.0, p)
    return {"test": "binomial_exact", "successes": successes, "trials": trials,
            "p_hat": p_hat, "null_p": p0, "p_value": p,
            "ci_95_proportion": list(wilson_interval(successes, trials)),
            "calibre": "exact binomial test; interval via Wilson score"}


# ---------------------------------------------------------------------------
# Effect sizes with uncertainty
# ---------------------------------------------------------------------------


def cohens_d_independent(x, y, welch=False, hedges=False, conf=0.95):
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"status": "need_two_observations_per_group"}
    v1, v2 = _variance(x, 1), _variance(y, 1)
    if welch:
        pooled_sd = math.sqrt((v1 + v2) / 2.0)
    else:
        pooled_sd = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2.0))
    if pooled_sd == 0:
        return {"status": "zero_pooled_variance",
                "mean_difference": _mean(x) - _mean(y)}
    diff = _mean(x) - _mean(y)
    d = diff / pooled_sd
    df = (n1 + n2 - 2) if not welch else \
        (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    t_obs = diff / (pooled_sd * math.sqrt(1.0 / n1 + 1.0 / n2))
    lo, hi = noncentral_t_interval(t_obs, df, conf)
    factor = math.sqrt(n1 * n2 / float(n1 + n2))
    d_lo, d_hi = lo / factor, hi / factor
    j = 1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0) if hedges else 1.0
    label = "hedges_g" if hedges else "cohens_d"
    return {
        "name": label,
        "value": d * j,
        "ci_95": [d_lo * j, d_hi * j],
        "pooled_sd": pooled_sd,
        "mean_difference": diff,
        "df": df,
        "calibre": ("standardised mean difference; interval from the exact "
                    "non-central t" if not welch else
                    "standardised mean difference; Welch df, interval from a "
                    "non-central t approximation"),
        "correction": ("Hedges' small-sample factor J=%.6f" % j) if hedges else None,
        "direction": "positive means the first group is larger",
    }


def glass_delta(x, y):
    if len(y) < 2:
        return {"status": "control_group_too_small"}
    sd_y = _sd(y, 1)
    if not sd_y:
        return {"status": "zero_control_variance"}
    return {"name": "glass_delta", "value": (_mean(x) - _mean(y)) / sd_y,
            "calibre": "difference standardised by the second (control) group SD",
            "direction": "positive means the first group is larger"}


def hedges_g_independent(x, y, welch=False, conf=0.95):
    return cohens_d_independent(x, y, welch=welch, hedges=True, conf=conf)


BOOTSTRAP_MAX_PAIRS = 10000      # O(n1*n2) bootstrap is skipped above this
HL_MAX_PAIRS = 200000            # O(n1*n2) Hodges-Lehmann is skipped above this


def mann_whitney_effect(x, y, conf=0.95, n_boot=2000, seed=20261213):
    """Rank-biserial correlation and Cliff's delta.

    The point estimate comes from the rank statistic in O(n log n); the
    percentile bootstrap interval is only computed when the pairwise work
    ``n1 * n2`` is small enough to stay bounded.
    """
    n1, n2 = len(x), len(y)
    if n1 < 1 or n2 < 1:
        return {"status": "empty_group"}
    total = n1 * n2
    combined = list(x) + list(y)
    ranks = _rankdata(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    a12 = u1 / total
    rank_biserial = 2.0 * a12 - 1.0
    result = {"name": "rank_biserial_cliff_delta", "value": rank_biserial,
              "probability_superiority": a12,
              "calibre": "rank-biserial / Cliff's delta from the U statistic",
              "direction": "positive means the first group tends to be larger"}
    if total > BOOTSTRAP_MAX_PAIRS:
        result["ci_95"] = [None, None]
        result["note"] = ("bootstrap interval skipped: n1*n2 = %d is too large "
                          "for a bounded pairwise resample" % total)
        return result
    rng = random.Random(seed)
    samples = []
    for _ in range(n_boot):
        bx = [x[rng.randrange(n1)] for _ in range(n1)]
        by = [y[rng.randrange(n2)] for _ in range(n2)]
        ranks_b = _rankdata(bx + by)
        sample_a12 = (sum(ranks_b[:n1]) - n1 * (n1 + 1) / 2.0) / total
        samples.append(2.0 * sample_a12 - 1.0)
    samples.sort()
    lo = samples[int((1.0 - conf) / 2.0 * (n_boot - 1))]
    hi = samples[int((1.0 - (1.0 - conf) / 2.0) * (n_boot - 1))]
    result["ci_95"] = [lo, hi]
    result["n_boot"] = n_boot
    result["seed"] = seed
    result["calibre"] += "; percentile bootstrap interval (deterministic seeded resampling)"
    return result


def hodges_lehmann(x, y, conf=0.95, n_boot=2000, seed=20261213):
    n1, n2 = len(x), len(y)
    if n1 < 1 or n2 < 1:
        return {"status": "empty_group"}
    if n1 * n2 > HL_MAX_PAIRS:
        return {"name": "hodges_lehmann_shift", "status": "skipped_quadratic",
                "note": "the pairwise shift needs n1*n2 = %d differences; skipped"
                        % (n1 * n2),
                "median_difference": quantile(sorted(x), 0.5) - quantile(sorted(y), 0.5),
                "calibre": "median difference reported instead of the "
                           "Hodges-Lehmann pairwise shift"}
    differences = sorted(a - b for a in x for b in y)
    hl = quantile(differences, 0.5)
    rng = random.Random(seed)
    samples = []
    for _ in range(n_boot):
        bx = [x[rng.randrange(n1)] for _ in range(n1)]
        by = [y[rng.randrange(n2)] for _ in range(n2)]
        samples.append(quantile(sorted(a - b for a in bx for b in by), 0.5))
    samples.sort()
    lo = samples[int((1.0 - conf) / 2.0 * (n_boot - 1))]
    hi = samples[int((1.0 - (1.0 - conf) / 2.0) * (n_boot - 1))]
    return {"name": "hodges_lehmann_shift", "value": hl,
            "ci_95": [lo, hi], "n_differences": len(differences),
            "n_boot": n_boot, "seed": seed,
            "calibre": "Hodges-Lehmann median pairwise shift; percentile "
                       "bootstrap interval (deterministic seeded resampling)"}


def paired_effect(x, y, conf=0.95):
    differences = [a - b for a, b in zip(x, y)]
    n = len(differences)
    if n < 2:
        return {"status": "need_two_pairs"}
    mean_d = _mean(differences)
    sd_d = _sd(differences, 1)
    if sd_d == 0:
        return {"status": "zero_difference_variance",
                "mean_difference": mean_d,
                "name": "paired_cohens_dz"}
    dz = mean_d / sd_d
    t_obs = mean_d / (sd_d / math.sqrt(n))
    lo, hi = noncentral_t_interval(t_obs, n - 1, conf)
    scale = math.sqrt(n)
    return {"name": "paired_cohens_dz", "value": dz,
            "ci_95": [lo / scale, hi / scale], "mean_difference": mean_d,
            "sd_difference": sd_d, "n_pairs": n,
            "calibre": "Cohen's dz for paired data; interval from the exact "
                       "non-central t",
            "direction": "positive means the first condition is larger"}


def cohens_d_one_sample(values, mu=0.0, conf=0.95, hedges=False):
    """Standardised one-sample mean difference with a non-central-t interval.

    ``d = (mean - mu) / sd``; the interval inverts the same non-central t that
    the paired/independent effect intervals use, so the calibre is analytic and
    not a resample.
    """
    n = len(values)
    if n < 2:
        return {"name": "cohens_d_one_sample", "status": "need_two_observations"}
    sd = _sd(values, 1)
    diff = _mean(values) - mu
    if not sd or sd <= 0:
        return {"name": "cohens_d_one_sample", "status": "zero_variance",
                "mean_difference": diff,
                "note": "a zero standard deviation leaves the standardised "
                        "difference undefined; the raw difference is reported"}
    d = diff / sd
    t_obs = diff / (sd / math.sqrt(n))
    lo, hi = noncentral_t_interval(t_obs, n - 1, conf)
    scale = math.sqrt(n)
    j = 1.0 - 3.0 / (4.0 * n - 1.0) if hedges else 1.0
    out = {"name": "hedges_g_one_sample" if hedges else "cohens_d_one_sample",
           "value": d * j,
           "ci_95": [lo / scale * j, hi / scale * j],
           "mean_difference": diff, "sd": sd, "n": n, "df": n - 1,
           "calibre": "one-sample standardised mean; interval from the exact "
                      "non-central t",
           "direction": "positive means the sample mean is above the null value"}
    if hedges:
        out["correction"] = "Hedges' small-sample factor J=%.6f" % j
    return out


def rank_epsilon_squared_ci(groups, conf=0.95, n_boot=2000, seed=20261213):
    """epsilon-squared for Kruskal-Wallis with a deterministic seeded interval.

    The point value is ``H / (N - 1)`` from the measured H.  The interval is a
    percentile bootstrap that resamples **within** each group (the null-free
    design of the observed groups is preserved) and recomputes H, so it carries
    the same calibre statement as the other bootstrap intervals in this engine.
    """
    usable = [[v for v in g if v is not None] for g in groups]
    usable = [g for g in usable if g]
    if len(usable) < 2:
        return {"name": "rank_epsilon_squared", "status": "fewer_than_two_groups"}
    raw = kruskal_wallis(usable)
    if "statistic" not in raw:
        return {"name": "rank_epsilon_squared", "status": "not_computable"}
    n_total = raw.get("n_total") or sum(len(g) for g in usable)
    if n_total < 2:
        return {"name": "rank_epsilon_squared", "status": "too_few_observations"}
    point = raw["statistic"] / (n_total - 1)
    out = {"name": "rank_epsilon_squared", "value": point,
           "calibre": "epsilon-squared for Kruskal-Wallis (H/(N-1))"}
    if n_total > 50000 or n_boot < 10:
        out["ci_95"] = [None, None]
        out["note"] = ("bootstrap interval skipped: N = %d is too large for a "
                       "bounded within-group resample" % n_total)
        return out
    rng = random.Random(seed)
    sizes = [len(g) for g in usable]
    samples = []
    for _ in range(n_boot):
        resampled = [[g[rng.randrange(len(g))] for _ in range(size)]
                     for g, size in zip(usable, sizes)]
        boot = kruskal_wallis(resampled)
        if "statistic" in boot:
            samples.append(boot["statistic"] / (n_total - 1))
    if len(samples) < 10:
        out["ci_95"] = [None, None]
        out["note"] = "bootstrap interval skipped: too few resamples returned H"
        return out
    samples.sort()
    lo = samples[int((1.0 - conf) / 2.0 * (len(samples) - 1))]
    hi = samples[int((1.0 - (1.0 - conf) / 2.0) * (len(samples) - 1))]
    out["ci_95"] = [lo, hi]
    out["n_boot"] = n_boot
    out["seed"] = seed
    out["n_total"] = n_total
    out["calibre"] += ("; percentile bootstrap interval from a within-group "
                       "resample (deterministic seeded)")
    return out


def eta_squared_ci(anova, conf=0.95):
    if "statistic" not in anova or "eta_squared" not in anova:
        return None
    lo, hi = noncentral_f_interval(anova["statistic"], anova["df1"],
                                   anova["df2"], conf)
    n_total = anova["n_total"]
    if lo is None or hi is None:
        return {"value": anova["eta_squared"], "ci_95": [None, None],
                "calibre": "eta-squared; the non-central F interval did not "
                           "bracket on the declared grid"}
    bound_lo = lo / (lo + n_total)
    bound_hi = hi / (hi + n_total)
    return {"value": anova["eta_squared"], "ci_95": [bound_lo, bound_hi],
            "calibre": "eta-squared; interval from the non-central F "
                       "(lambda / (lambda + N))"}


def cramers_v_ci(chi2_result, conf=0.95):
    if "statistic" not in chi2_result:
        return None
    df = chi2_result["df"]
    n = chi2_result["n"]
    rows = len(chi2_result["expected"])
    cols = len(chi2_result["expected"][0])
    scale = min(rows - 1, cols - 1)
    lo, hi = noncentral_chi2_interval(chi2_result["statistic"], df, conf)
    if lo is None or hi is None:
        return {"value": chi2_result["cramers_v"], "ci_95": [None, None],
                "calibre": "Cramer's V; the non-central chi-square interval did "
                           "not bracket on the declared grid"}
    return {"value": chi2_result["cramers_v"],
            "ci_95": [math.sqrt(max(0.0, lo) / (n * scale)) if n * scale else 0.0,
                      math.sqrt(max(0.0, hi) / (n * scale)) if n * scale else 0.0],
            "calibre": "Cramer's V; interval from the non-central chi-square"}


def odds_ratio_effect(table, conf=0.95):
    if len(table) != 2 or any(len(r) != 2 for r in table):
        return None
    a, b = table[0]
    c, d = table[1]
    if min(a, b, c, d) == 0:
        note = "at least one cell is zero; Haldane-Anscombe +0.5 correction applied"
    else:
        note = None
    lo, hi = log_or_interval(a, b, c, d, conf)
    value = None
    if b * c != 0:
        value = (a * d) / (b * c)
    return {"name": "odds_ratio", "value": value, "ci_95": [lo, hi],
            "note": note, "calibre": "conditional-free odds ratio; log-scale "
                                     "Wald interval"}


def wilson_effect(successes, trials, conf=0.95):
    lo, hi = wilson_interval(successes, trials, conf)
    return {"name": "proportion", "value": (successes / trials) if trials else None,
            "ci_95": [lo, hi],
            "calibre": "binomial proportion; Wilson score interval (never "
                       "produces impossible bounds)"}


# ---------------------------------------------------------------------------
# Multiplicity
# ---------------------------------------------------------------------------


def adjust_pvalues(pvalues, method="holm", alpha=0.05):
    """Return adjusted p values and rejections for a declared family."""
    m = len(pvalues)
    if m == 0:
        return {"method": method, "alpha": alpha, "adjusted": [], "reject": []}
    indexed = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [1.0] * m
    if method == "none":
        adjusted = [min(1.0, p) for p in pvalues]
    elif method == "bonferroni":
        adjusted = [min(1.0, p * m) for p in pvalues]
    elif method == "holm":
        running = 0.0
        for rank, i in enumerate(indexed):
            value = min(1.0, (m - rank) * pvalues[i])
            running = max(running, value)
            adjusted[i] = running
    elif method == "hochberg":
        running = 0.0
        for rank, i in enumerate(reversed(indexed)):
            value = min(1.0, (rank + 1) * pvalues[i])
            running = max(running, value)
            adjusted[i] = running
    elif method in ("bh", "fdr_bh"):
        running = 1.0
        for rank, i in enumerate(reversed(indexed), start=1):
            k = m - rank + 1
            value = min(1.0, pvalues[i] * m / k)
            running = min(running, value)
            adjusted[i] = running
    elif method in ("by", "fdr_by"):
        harmonic = sum(1.0 / j for j in range(1, m + 1))
        running = 1.0
        for rank, i in enumerate(reversed(indexed), start=1):
            k = m - rank + 1
            value = min(1.0, pvalues[i] * m * harmonic / k)
            running = min(running, value)
            adjusted[i] = running
    else:
        raise ValueError("unknown multiplicity method: %s" % method)
    reject = [a < alpha for a in adjusted]
    return {"method": method, "alpha": alpha, "n_tests": m,
            "adjusted": adjusted, "reject": reject,
            "rejected_count": sum(1 for r in reject if r)}


# ---------------------------------------------------------------------------
# Interpretation
# ---------------------------------------------------------------------------


def _effect_family(name):
    if not name:
        return None
    key = str(name).lower()
    if key in ("cohens_d", "hedges_g", "glass_delta", "cohens_dz",
               "cohens_d_one_sample", "smd", "standardized_mean_difference"):
        return "smd"
    if key in ("rank_biserial_cliff_delta", "rank_biserial", "cliffs_delta"):
        return "rank"
    if key in ("eta_squared", "omega_squared", "rank_epsilon_squared"):
        return "anova"
    if key in ("pearson_r", "spearman_rho", "kendall_tau_b"):
        return "assoc"
    if key in ("cramers_v",):
        return "cramers"
    if key in ("odds_ratio", "risk_ratio", "risk_difference"):
        return "odds"
    if key in ("proportion", "risk"):
        return "prop"
    return None


def _triplet_ci(ci):
    """Return (low, high, direction_known) for a possibly 2- or 3-element CI."""
    if not ci or len(ci) < 2 or ci[0] is None or ci[1] is None:
        return None
    return min(ci[0], ci[1]), max(ci[0], ci[1])


def _statement_verb(design):
    if design == "association":
        return "association"
    if design in ("categorical",):
        return "association"
    if design == "proportion":
        return "rate"
    return "difference"


def interpret_comparison(comparison, effect, practical_threshold=None,
                         effects=None):
    """Turn numbers into a bounded statement, honouring practical significance.

    ``practical_threshold`` is ``{"effect_size": name, "min_meaningful": value,
    "rationale": ...}``.  The threshold is only applied when the declared effect
    size is in the same calibre family as a measured effect size; a calibre
    mismatch is reported, never silently compared.
    """
    statement = []
    design = comparison.get("design")
    verb = _statement_verb(design)
    p_value = comparison.get("p_value")
    alpha = comparison.get("alpha", 0.05)
    adjusted = comparison.get("adjusted_p_value")
    p_effective = adjusted if adjusted is not None else p_value

    if comparison.get("status") not in (None, "ok"):
        return {"verdict": "no_inference_possible",
                "statement": "No inference is possible: %s."
                % comparison.get("status"),
                "statistically_significant": None,
                "practically_significant": None}

    significant = None
    if p_effective is not None:
        significant = p_effective < alpha
        if adjusted is not None and adjusted != p_value:
            statement.append(
                "The p value is %.4g (family-adjusted %.4g) against alpha=%.3g%s."
                % (p_value, adjusted, alpha,
                   " after %s correction" % comparison.get("multiplicity_method")
                   if comparison.get("multiplicity_method") else ""))
        else:
            statement.append("The p value is %.4g against alpha=%.3g."
                             % (p_value, alpha))
        if significant:
            statement.append("This is a statistically detectable %s." % verb)
        else:
            statement.append("There is insufficient evidence of a %s; "
                             "this is not evidence that there is no %s."
                             % (verb, verb))

    practically = None
    threshold = (practical_threshold or {}).get("min_meaningful")
    if threshold is not None:
        declared = practical_threshold.get("effect_size")
        candidates = list(effects or [])
        if effect:
            candidates.insert(0, effect)
        chosen = None
        for cand in candidates:
            if cand and _effect_family(cand.get("name")) == _effect_family(declared):
                chosen = cand
                break
        if chosen is None:
            families = sorted(set(_effect_family(c.get("name")) for c in candidates
                                  if c) - {None})
            statement.append(
                "The declared practical threshold is stated for %r, but the "
                "measured effect sizes have calibre %s; the threshold was not "
                "applied because the calibres do not match."
                % (declared, families or ["none"]))
        else:
            ci = _triplet_ci(chosen.get("ci_95"))
            if ci is not None:
                lo, hi = ci
                name = chosen.get("name")
                if lo >= threshold or hi <= -threshold:
                    practically = True
                    statement.append(
                        "The 95%% interval for %s (%s) lies entirely beyond the "
                        "declared practical threshold of %.3g, so the %s is both "
                        "detectable and practically meaningful."
                        % (name, _fmt_ci(chosen.get("ci_95")), abs(threshold), verb))
                elif -threshold < lo and hi < threshold:
                    practically = False
                    statement.append(
                        "The 95%% interval for %s (%s) lies entirely within the "
                        "declared practical threshold of %.3g: any %s is smaller "
                        "than the threshold that would matter here. This is not a "
                        "formal equivalence test."
                        % (name, _fmt_ci(chosen.get("ci_95")), abs(threshold), verb))
                else:
                    practically = None
                    statement.append(
                        "The 95%% interval for %s (%s) spans the declared practical "
                        "threshold of %.3g; its practical importance is "
                        "undetermined at this sample size."
                        % (name, _fmt_ci(chosen.get("ci_95")), abs(threshold)))
            else:
                statement.append(
                    "No interval was available for %r, so the practical threshold "
                    "of %.3g could not be checked."
                    % (declared, abs(threshold)))
    if design in ("independent", "multi_group") and not comparison.get("randomised"):
        statement.append("This is an observational comparison unless the case "
                         "states randomisation; no causal claim is made.")
    return {"verdict": _verdict_for(significant, practically),
            "statement": " ".join(statement).strip(),
            "statistically_significant": significant,
            "practically_significant": practically,
            "p_value_used": p_effective,
            "alpha": alpha}


def _verdict_for(significant, practically):
    if significant and practically is False:
        return "statistically_detectable_but_not_practically_meaningful"
    if significant and practically is True:
        return "detectable_and_practically_meaningful"
    if significant:
        return "statistically_detectable"
    if practically is True:
        return "practically_meaningful_but_not_detectable"
    if practically is False:
        return "no_evidence_of_difference"
    return "inconclusive"


def _fmt_ci(ci):
    if not ci or ci[0] is None:
        return "unavailable"
    return "%.3g to %.3g" % (ci[0], ci[1])
