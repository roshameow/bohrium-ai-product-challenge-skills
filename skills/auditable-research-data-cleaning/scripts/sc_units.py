#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit canonicalisation and lossless conversion with provenance.

Conversion is driven by the case's own ``unit_rules`` / per-metric rules first;
only when those are silent does the built-in SI table apply. When the source
unit is unknown, or the pair is dimensionally inconsistent, conversion is
refused: the original value/unit is kept and a ``unit_conversion_unsupported``
record is emitted. Values are never rounded silently — the original value,
canonical value, factor and exactness are all preserved.
"""

from __future__ import annotations

# Unit spellings -> (dimension, factor_to_base)
# factor converts the unit to the dimension's base unit.
_UNITS = {
    # mass concentration (base: mg/L)
    "mg/l": ("mass_conc", 1.0),
    "mg·l-1": ("mass_conc", 1.0),
    "mg l-1": ("mass_conc", 1.0),
    "ug/l": ("mass_conc", 1e-3),
    "µg/l": ("mass_conc", 1e-3),
    "μg/l": ("mass_conc", 1e-3),
    "ug/ml": ("mass_conc", 1.0),      # 1 µg/mL == 1 mg/L
    "µg/ml": ("mass_conc", 1.0),
    "μg/ml": ("mass_conc", 1.0),
    "ug/ml ": ("mass_conc", 1.0),
    "mg/ml": ("mass_conc", 1000.0),
    "g/l": ("mass_conc", 1000.0),
    "ng/l": ("mass_conc", 1e-6),
    "ng/ml": ("mass_conc", 1e-3),
    "ppm": ("mass_conc", 1.0),        # ~ mg/L for dilute water
    "ppb": ("mass_conc", 1e-3),
    "ppt": ("mass_conc", 1e-6),
    # substance amount (base: µmol/L)
    "umol/l": ("amount_conc", 1.0),
    "µmol/l": ("amount_conc", 1.0),
    "μmol/l": ("amount_conc", 1.0),
    "mmol/l": ("amount_conc", 1000.0),
    "nmol/l": ("amount_conc", 1e-3),
    "mol/l": ("amount_conc", 1e6),
    # mass (base: g)
    "kg": ("mass", 1000.0),
    "g": ("mass", 1.0),
    "mg": ("mass", 1e-3),
    "µg": ("mass", 1e-6),
    "μg": ("mass", 1e-6),
    "ug": ("mass", 1e-6),
    "ng": ("mass", 1e-9),
    # volume (base: L)
    "l": ("volume", 1.0),
    "ml": ("volume", 1e-3),
    "µl": ("volume", 1e-6),
    "μl": ("volume", 1e-6),
    "ul": ("volume", 1e-6),
    # length (base: m)
    "km": ("length", 1000.0),
    "m": ("length", 1.0),
    "cm": ("length", 1e-2),
    "mm": ("length", 1e-3),
    "µm": ("length", 1e-6),
    "μm": ("length", 1e-6),
    "um": ("length", 1e-6),
    "nm": ("length", 1e-9),
    # pressure (base: Pa)
    "pa": ("pressure", 1.0),
    "kpa": ("pressure", 1000.0),
    "mpa": ("pressure", 1e6),
    "bar": ("pressure", 1e5),
    "mbar": ("pressure", 100.0),
    "hpa": ("pressure", 100.0),
    "atm": ("pressure", 101325.0),
    "mmhg": ("pressure", 133.32236842105263),
    "psi": ("pressure", 6894.757293168361),
    # temperature (special-case affine; base °C)
    "c": ("temperature", 1.0),
    "°c": ("temperature", 1.0),
    "k": ("temperature", 1.0),
    "f": ("temperature", 1.0),
    "°f": ("temperature", 1.0),
    # time (base: s)
    "s": ("time", 1.0),
    "min": ("time", 60.0),
    "h": ("time", 3600.0),
    "hr": ("time", 3600.0),
    "d": ("time", 86400.0),
    # fraction / concentration-percent
    "%": ("percent", 1.0),
    "percent": ("percent", 1.0),
    # dimensionless counts
    "ntu": ("turbidity", 1.0),
    "ftu": ("turbidity", 1.0),
}

_PREFIX_FIX = {"μ": "µ", "u": "µ"}


def normalize_unit(unit):
    if unit is None:
        return None
    u = str(unit).strip().lower()
    u = u.replace("\u00b5", "µ").replace("\u03bc", "µ")
    u = u.replace(" ", "")
    u = u.replace("**", "^")
    u = u.replace("^1", "")
    u = u.replace("1-1", "")
    u = u.replace("/", "/")
    # common 'per' forms:  mg l-1 -> mg/l
    u = u.replace("·l-1", "/l").replace("l-1", "/l")
    u = u.replace("·", "")
    return u


def unit_info(unit):
    return _UNITS.get(normalize_unit(unit))


def convert(value, from_unit, to_unit, rules=None, metric=None):
    """Convert ``value`` from ``from_unit`` to ``to_unit``.

    Returns a dict::

        {"ok": bool, "value": float|None, "factor": float|None,
         "affine": bool, "exact": bool, "reason": str|None,
         "rule_source": str|None}

    ``rules`` is the case's ``unit_rules`` list; each entry may carry
    ``metric``/``field``, ``from``, ``to``, ``factor``, ``offset``, ``exact``.
    """
    src = normalize_unit(from_unit)
    dst = normalize_unit(to_unit)
    out = {"ok": False, "value": None, "factor": None, "affine": False,
           "exact": True, "reason": None, "rule_source": None,
           "from_unit": from_unit, "to_unit": to_unit}
    if src is None or dst is None:
        out["reason"] = "unit_missing"
        return out
    if src == dst:
        out.update(ok=True, value=value, factor=1.0, rule_source="identical")
        return out

    # 1. Case-declared rule wins.
    if rules:
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            rmetric = rule.get("metric") or rule.get("field") or rule.get("name")
            if metric and rmetric and str(rmetric).lower() != str(metric).lower():
                continue
            rfrom = normalize_unit(rule.get("from") or rule.get("source_unit"))
            rto = normalize_unit(rule.get("to") or rule.get("target_unit")
                                 or rule.get("canonical_unit"))
            if rfrom == src and rto == dst:
                try:
                    factor = float(rule.get("factor", 1.0))
                    offset = float(rule.get("offset", 0.0))
                except (TypeError, ValueError):
                    out["reason"] = "declared_rule_malformed"
                    return out
                out.update(ok=True, value=value * factor + offset,
                           factor=factor, affine=offset != 0.0,
                           exact=bool(rule.get("exact", True)),
                           rule_source="case_unit_rule")
                return out

    # 2. Temperature affine conversions.
    temp = _convert_temperature(value, src, dst)
    if temp is not None:
        out.update(ok=True, value=temp["value"], factor=temp["factor"],
                   affine=True, rule_source="builtin_temperature")
        return out

    # 3. Built-in ratio table.
    info_s = unit_info(src)
    info_d = unit_info(dst)
    if not info_s or not info_d:
        out["reason"] = "unknown_unit"
        return out
    if info_s[0] != info_d[0]:
        out["reason"] = "dimension_mismatch:%s->%s" % (info_s[0], info_d[0])
        return out
    factor = info_s[1] / info_d[1]
    out.update(ok=True, value=value * factor, factor=factor,
               rule_source="builtin_si_table")
    return out


def _convert_temperature(value, src, dst):
    # base Celsius
    if src in ("°c", "c"):
        c = value
    elif src == "k":
        c = value - 273.15
    elif src in ("°f", "f"):
        c = (value - 32.0) * 5.0 / 9.0
    else:
        return None
    if dst in ("°c", "c"):
        return {"value": c, "factor": None}
    if dst == "k":
        return {"value": c + 273.15, "factor": None}
    if dst in ("°f", "f"):
        return {"value": c * 9.0 / 5.0 + 32.0, "factor": None}
    return None


def resolve_target_unit(field, rules=None, metric=None):
    """Return the declared canonical unit for a field, if any."""
    for key in ("canonical_unit", "target_unit", "unit"):
        if field.get(key):
            return field[key]
    if rules:
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            rmetric = rule.get("metric") or rule.get("field") or rule.get("name")
            if metric and rmetric and str(rmetric).lower() == str(metric).lower():
                u = rule.get("to") or rule.get("target_unit") or rule.get("canonical_unit")
                if u:
                    return u
    return None
