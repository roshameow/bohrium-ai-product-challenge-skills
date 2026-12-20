#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load the single constant source (``resources/cleaning-policy.json``).

Every threshold, rule id, defect class, severity cell, unit symbol, field
synonym and context alias the shipped scripts use is read from this one file.
``MIRROR`` below repeats only *counts and key names* so ``precheck.py`` can
detect accidental drift; it deliberately carries no thresholds.
"""

from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
POLICY_REL = os.path.join("..", "resources", "cleaning-policy.json")

MIRROR = {
    "policy_version": "1.0.0",
    "rule_count": 27,
    "rule_ids": ["R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08",
                 "R09", "R10", "R11", "R12", "R13", "R14", "R15", "R16",
                 "R17", "R18", "R19", "R20", "R21", "R22", "R23", "R24",
                 "R25", "R26", "R27"],
    "defect_class_count": 10,
    "severity_weights": {"S1": 8, "S2": 4, "S3": 2, "S4": 1},
    "threshold_keys": [
        "scientific_conflict_rel_tol", "scientific_conflict_abs_tol",
        "interval_overlap_is_compatible", "max_decimal_places",
        "dimension_coverage_floor", "unmapped_field_ratio_warn",
        "manual_review_severity_floor", "resource_guard_multiplier",
        "budget_max_model_requests_per_case", "budget_max_case_seconds",
        "budget_max_response_tokens", "package_max_files",
        "package_max_file_bytes", "package_max_total_bytes",
    ],
    "decisions": ["ok", "normalized", "missing_marked", "censored_marked",
                  "range_preserved", "out_of_range_flagged", "unit_converted",
                  "unit_conversion_unsupported", "field_unmapped",
                  "field_mapping_ambiguous", "duplicate_record",
                  "duplicate_experiment", "scientific_conflict", "not_reported",
                  "unclear", "manual_review", "unchanged"],
    "statuses": ["complete", "partial", "unable_to_determine", "failed"],
    "field_synonym_count": 34,
    "unit_symbol_count": 63,
    "explicit_conversion_count": 8,
    "substance_synonym_count": 8,
    "statement_minimum_fields": [
        "cleaned_table", "field_report", "cleaning_log", "unit_conversions",
        "duplicates", "unmapped_fields", "issues", "manual_review", "evidence",
        "uncertainties", "status", "provenance", "field_map",
    ],
    "non_metric_field_count": 44,
    "doc_file_count": 48,
}

_cache = {}


def policy_path():
    return os.path.normpath(os.path.join(HERE, POLICY_REL))


def load_policy(path=None):
    """Load and cache the policy dict (a fresh copy per call)."""
    p = path or policy_path()
    if p not in _cache:
        with open(p, encoding="utf-8") as fh:
            _cache[p] = json.load(fh)
    return json.loads(json.dumps(_cache[p]))


def thresholds(policy=None):
    return (policy or load_policy()).get("thresholds", {})


def rules(policy=None):
    return (policy or load_policy()).get("rules", [])


def rule_by_id(rule_id, policy=None):
    for r in rules(policy):
        if r.get("id") == rule_id:
            return r
    return None


def defect_class(defect_id, policy=None):
    for d in (policy or load_policy()).get("defect_classes", []):
        if d.get("id") == defect_id:
            return d
    return None


def severity_for(defect_id, criticality, policy=None):
    """``severity = severity_matrix[defect_class][criticality]`` (rule R24)."""
    pol = policy or load_policy()
    matrix = pol.get("severity_matrix", {})
    row = matrix.get(defect_id)
    if not row:
        return "S4", True
    value = row.get(criticality) or row.get("standard")
    if not value:
        return "S4", True
    return value, False


def severity_weight(sev, policy=None):
    return (policy or load_policy()).get("severity_weights", {}).get(sev, 0)


def with_case_rules(policy, case_unit_rules):
    """Inject case-declared unit rules without mutating the published policy."""
    pol = json.loads(json.dumps(policy))
    pol["_case_unit_rules"] = list(case_unit_rules or [])
    return pol
