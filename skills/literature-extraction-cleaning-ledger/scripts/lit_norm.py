#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Field mapping and conservative synonym normalisation (rules R04/R05/R15/R16).

``规得齐``: the same metric must end up under one field name, one data type and
one allowed-value set — not under whatever each paper happened to write.

Three decisions are deliberately *not* taken here:

* two canonical fields can match one raw column  -> ``mapping_ambiguous`` (unclear)
* two raw names denote different analyte bases (``nitrate`` vs ``nitrate-N``)
  -> they stay separate and are reported, never merged;
* a raw column matches nothing -> it keeps a faithful snake name and is listed
  as unmapped, with no guess.
"""

from __future__ import annotations

import re
import unicodedata

import lit_units

_SEP = re.compile(r"[\s\-\.\/\|:,;()\[\]]+")


def slug(text):
    """A faithful, readable snake key for a raw column name."""
    if text is None:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).strip()
    s = s.lower()
    s = _SEP.sub("_", s)
    s = re.sub(r"[_\u00a0]+", "_", s).strip("_")
    return s


def match_key(text):
    """Aggressive key used only for synonym *matching* (not for display)."""
    if text is None:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).strip().lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", s)


def _unit_token(unit):
    """``mg/L`` -> ``mgL`` (the token used inside a field name)."""
    if not unit:
        return ""
    s = lit_units.normalize_unit_text(unit)
    s = s.replace("/", "").replace(".", "").replace("^", "")
    s = s.replace("u", "u")
    return s


def _canonical_unit_of(entry, policy):
    return entry.get("canonical_unit") or ""


def canonical_name_for(entry):
    """Assemble ``base_unitToken`` (e.g. nitrate + mg/L -> ``nitrate_mgL``)."""
    base = slug(entry["canonical"])
    tok = _unit_token(_canonical_unit_of(entry, None))
    return f"{base}_{tok}" if tok else base


def split_field_unit(raw_name, policy):
    """Split a raw column name into ``(base_text, unit_text_or_None)``."""
    s = str(raw_name).strip()
    if not s:
        return "", None
    m = re.match(r"^(.*?)\s*[\(\[]\s*([^()\[\]]+?)\s*[\)\]]$", s)
    if m and not lit_units.has_stop_word(m.group(2), policy):
        u = lit_units.unit_from_compact_token(m.group(2).strip(), policy)
        if u:
            return m.group(1).strip(), u
    parts = re.split(r"\s+", s)
    for k in range(len(parts) - 1, 0, -1):
        head = " ".join(parts[:k])
        tail = " ".join(parts[k:])
        u = lit_units.unit_from_compact_token(tail, policy)
        if u and re.search(r"[A-Za-z%µμ]", tail) and \
                lit_units.unit_tail_charset_ok(tail) and \
                not lit_units.has_stop_word(tail, policy):
            return head, u
    # trailing underscore/dash segment: nitrate_mgL / nitrate-mgL
    for sep in ("_", "-"):
        if sep in s:
            head, _, tail = s.rpartition(sep)
            u = lit_units.unit_from_compact_token(tail, policy)
            if u and re.search(r"[A-Za-z%µμ]", tail) and head:
                return head, u
    # no separator ('nitratemgL'): only when the candidate unit run is at least
    # two characters, otherwise ordinary English names lose their last letter
    # (record_id -> 'd', unit -> 't', replicates -> 's').
    m = re.match(r"^([A-Za-z\u4e00-\u9fff]+)([A-Za-z%µμ][A-Za-z0-9^.]*)", s)
    if m and len(m.group(2)) >= 2:
        u = lit_units.unit_from_compact_token(m.group(2), policy)
        if u:
            return m.group(1), u
    return s, None


def _case_dict_entry(case_dict, raw_name):
    if not isinstance(case_dict, dict):
        return None
    if raw_name in case_dict:
        return case_dict[raw_name]
    mk = match_key(raw_name)
    for k, v in case_dict.items():
        if match_key(k) == mk:
            return v
    return None


def canonical_field(raw_name, policy, case_dict=None, column_values=None):
    """Map one raw column name to a canonical field descriptor.

    Returns a dict with ``canonical``, ``base``, ``unit``, ``type``,
    ``allowed_values``, ``basis`` (attributable why), ``source`` and
    ``decision`` (``ok``/``mapping_ambiguous``/``field_unmapped``).
    """
    base, unit = split_field_unit(raw_name, policy)
    ftype = None
    allowed = None
    canonical_unit = None
    basis = None
    source = "verbatim_identity"
    decision = "ok"
    candidates = []

    entry = _case_dict_entry(case_dict, raw_name)
    if entry:
        spec = entry if isinstance(entry, dict) else {}
        canonical_unit = spec.get("canonical_unit") or spec.get("unit")
        ftype = spec.get("type")
        allowed = spec.get("allowed_values")
        basis = {"field": "case_dictionary", "key": raw_name,
                 "declared_type": ftype, "declared_unit": canonical_unit}
        source = "case_dictionary"
        # a dictionary-declared unit wins over the one parsed out of the name
        unit = canonical_unit or unit
        base = spec.get("canonical") or base
    else:
        mk = match_key(base)
        hits = []
        for sy in policy.get("field_synonyms", []):
            keys = {match_key(sy["canonical"])} | {match_key(a) for a in sy["synonyms"]}
            if mk and mk in keys:
                hits.append(sy)
        if len(hits) == 1:
            sy = hits[0]
            ftype = sy.get("type")
            set_id = sy.get("allowed_values_set")
            allowed = policy.get("allowed_value_sets", {}).get(set_id) if set_id else None
            canonical_unit = sy.get("canonical_unit")
            basis = {"field": "policy_field_synonym", "canonical": sy["canonical"],
                     "matched_synonym_key": mk, "metric": sy.get("metric")}
            source = "policy_synonym"
            unit = canonical_unit or unit
            base = sy["canonical"]
        elif len(hits) > 1:
            decision = "mapping_ambiguous"
            candidates = [h["canonical"] for h in hits]
            basis = {"field": "policy_field_synonym", "matched_synonym_key": mk,
                     "candidates": candidates}
            source = "policy_synonym"
        else:
            decision = "field_unmapped"
            basis = {"field": "policy_field_synonym", "matched_synonym_key": mk,
                     "note": "no canonical entry matched; the raw name is kept verbatim"}
            source = "verbatim_identity"

    tok = _unit_token(unit)
    canonical = f"{slug(base)}_{tok}" if (tok and base) else (slug(base) or slug(raw_name))
    return {
        "raw": raw_name, "canonical": canonical, "base": base, "unit": unit,
        "type": ftype, "allowed_values": allowed, "basis": basis,
        "source": source, "decision": decision, "candidates": candidates,
    }


# ---------------------------------------------------------------------------
# allowed value sets (R15)
# ---------------------------------------------------------------------------

def canonical_category(value, set_id, policy):
    """Normalise a categorical value against a published allowed set."""
    sets = policy.get("allowed_value_sets", {})
    members = sets.get(set_id)
    if not members:
        return {"value": value, "decision": "not_in_any_set", "basis": None}
    mk = match_key(value)
    for member in members:
        if match_key(member) == mk:
            return {"value": member, "decision": "ok",
                    "basis": {"field": "allowed_value_set", "set": set_id,
                              "member": member}}
    # a boolean set also accepts the true/false token family
    return {"value": value, "decision": "unknown_category",
            "basis": {"field": "allowed_value_set", "set": set_id,
                      "declared_members": members, "value_key": mk}}


# ---------------------------------------------------------------------------
# substance normalisation (R16, conservative)
# ---------------------------------------------------------------------------

def canonical_substance(raw, policy):
    """Normalise an analyte name; only published assertions merge names."""
    if raw is None or str(raw).strip() == "":
        return {"canonical": None, "decision": "not_reported",
                "basis": {"field": "substance", "note": "no analyte value"}}
    text = str(raw).strip()
    mk = match_key(text)
    hits = []
    for sy in policy.get("substance_synonyms", []):
        keys = {match_key(sy["canonical"])} | {match_key(a) for a in sy["aliases"]}
        if mk and mk in keys:
            hits.append(sy)
    canonical = hits[0]["canonical"] if len(hits) == 1 else None
    non_equiv = []
    for pair in policy.get("non_equivalent_substances", []):
        a, b = pair["a"], pair["b"]
        ka, kb = match_key(a), match_key(b)
        if mk in (ka, kb) or (canonical and match_key(canonical) in (ka, kb)):
            here = a if match_key(canonical or mk) == ka else b
            other = b if here == a else a
            non_equiv.append({"this": here, "other": other,
                              "reason": pair["reason"],
                              "other_key": match_key(other)})
    if len(hits) == 1:
        return {
            "canonical": hits[0]["canonical"], "decision": "ok",
            "basis": {"field": "substance_synonym", "assertion": hits[0]["basis_id"],
                      "matched_key": mk, "canonical": hits[0]["canonical"]},
            "not_merged_with": [n["other"] for n in non_equiv],
            "not_merged_reason": [n["reason"] for n in non_equiv],
        }
    if len(hits) > 1:
        return {"canonical": slug(text), "decision": "field_mapping_ambiguous",
                "basis": {"field": "substance_synonym", "matched_key": mk,
                          "candidates": [h["canonical"] for h in hits]},
                "not_merged_with": [n["other"] for n in non_equiv],
                "not_merged_reason": [n["reason"] for n in non_equiv]}
    return {"canonical": slug(text), "decision": "ok",
            "basis": {"field": "substance_synonym", "matched_key": mk,
                      "note": "no published assertion; the normalised literal name is used"},
            "not_merged_with": [n["other"] for n in non_equiv],
            "not_merged_reason": [n["reason"] for n in non_equiv]}


# ---------------------------------------------------------------------------
# context / identity roles
# ---------------------------------------------------------------------------

_NUMERIC_TYPES = ("number", "integer", "int", "float", "numeric")
_METRIC_ROLES = ("value", "metric", "measure", "measurement", "result",
                 "reading", "value_raw")


def _is_numeric_measurement(raw_name, policy, entry):
    """True when the column is a declared/published numeric measurement."""
    if isinstance(entry, dict):
        role = str(entry.get("role", "")).strip().lower()
        if role in ("context", "condition", "group"):
            return False
        if role in _METRIC_ROLES:
            return True
        if str(entry.get("type", "")).lower() in _NUMERIC_TYPES:
            return True
        if entry.get("unit") or entry.get("canonical_unit"):
            return True
    base = split_field_unit(raw_name, policy)[0]
    mk = match_key(base)
    if not mk:
        return False
    for sy in policy.get("field_synonyms", []):
        if str(sy.get("type", "")).lower() not in _NUMERIC_TYPES:
            continue
        keys = {match_key(sy.get("canonical"))}
        keys.update(match_key(a) for a in sy.get("synonyms", []))
        if mk in keys:
            return True
    return False


def role_of(raw_name, policy, case_dict=None):
    """Classify a raw column as ``row_identity``, ``context``, ``substance`` or None."""
    entry = _case_dict_entry(case_dict, raw_name)
    if isinstance(entry, dict):
        r = str(entry.get("role", "")).strip().lower()
        if r in ("primary_key", "key", "row_identity", "id"):
            return "row_identity"
        if r in ("context", "condition", "group", "covariate", "setpoint", "controlled_variable"):
            return "context"
        if r in ("substance", "analyte"):
            return "substance"
        if r:
            return None
    mk = match_key(split_field_unit(raw_name, policy)[0])
    for n in policy.get("row_identity_names", []):
        if match_key(n) == mk:
            return "row_identity"
    for n in policy.get("context_field_names", []):
        if match_key(n) == mk:
            # A numeric measurement (temperature/pressure/pH/...) whose name
            # also appears in the context-name list is a metric, not an
            # implicit context; explicit context_fields/role=context still win.
            if _is_numeric_measurement(raw_name, policy, entry):
                return None
            return "context"
    for n in policy.get("substance_field_names", []):
        if match_key(n) == mk:
            return "substance"
    return None


def row_id_candidates(columns, policy, case_dict=None):
    """Ordered list of columns usable as the row identity (declared first)."""
    out = []
    declared = None
    if isinstance(case_dict, dict):
        for k, v in case_dict.items():
            if isinstance(v, dict) and str(v.get("role", "")).lower() in (
                    "primary_key", "key", "row_identity", "id"):
                declared = k
                break
    explicit = policy.get("_declared_row_identity")
    if explicit:
        declared = explicit
    if declared:
        out.append(declared)
    for name in policy.get("row_identity_names", []):
        mk = match_key(name)
        for col in columns:
            if match_key(col) == mk and col not in out:
                out.append(col)
    return out


def context_columns(columns, policy, case_dict=None):
    """Columns that form the condition/source context key (R17)."""
    out = []
    declared = policy.get("_declared_context_fields") or []
    if isinstance(declared,str):declared=[declared]
    for name in declared:
        if name in columns:
            matches=[name]
        else:
            matches=[col for col in columns if match_key(col)==match_key(name)]
            if not matches:
                matches=[col for col in columns if match_key(split_field_unit(col,policy)[0])==match_key(name)]
        if len(matches)==1 and matches[0] not in out:out.append(matches[0])
    for col in columns:
        if role_of(col, policy, case_dict) == "context" and col not in out:
            out.append(col)
    return out


def substance_columns(columns, policy, case_dict=None):
    """Columns carrying the analyte name."""
    out = []
    for col in columns:
        if role_of(col, policy, case_dict) == "substance" and col not in out:
            out.append(col)
        else:
            m = match_key(split_field_unit(col, policy)[0])
            for n in policy.get("substance_field_names", []):
                if match_key(n) == m and col not in out:
                    out.append(col)
    return out
