#!/usr/bin/env python3
"""eq_symbols.py - attributed variable/symbol table.

Every symbol gets a basis from a declared taxonomy
(original_definition / context_inference / common_sense_supplement / unresolved).
A claimed 'original_definition' is only accepted when its locator quote is
found verbatim in the source text; otherwise it is downgraded and a finding
records {field, offending_value, limit}.  Missing values stay null.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E
import eq_dimension as D

BASES = ("original_definition", "context_inference", "common_sense_supplement", "unresolved")

_EN_VERBS = r"(?:is|denotes|represents|stands for|is defined as|equals|means)"
_ZH_VERBS = r"(?:表示|为|是|定义为|即)"


def _read_file_text(file_ref, corpus, input_dir, work_dir, policy):
    if not file_ref:
        return None, None
    ref = str(file_ref)
    for entry in corpus:
        if entry.get("file") == ref:
            return entry["text"], ref
    base = Path(ref).name
    matches = [e for e in corpus if Path(e.get("file", "")).name == base]
    if len(matches) == 1:
        return matches[0]["text"], matches[0]["file"]
    candidates = []
    if ref.startswith("work:"):
        rel = ref[len("work:"):]
        if work_dir:
            candidates.append(Path(work_dir) / rel)
            candidates.append(Path(work_dir) / base)
    else:
        if input_dir:
            candidates.append(Path(input_dir) / ref)
            candidates.append(Path(input_dir) / base)
        if work_dir:
            candidates.append(Path(work_dir) / ref)
            candidates.append(Path(work_dir) / base)
    for c in candidates:
        try:
            if c.is_file():
                from eq_parse import safe_read_text
                text, trunc, err = safe_read_text(c, policy)
                if text is not None:
                    return text, (("work:" if work_dir and str(c).startswith(str(work_dir)) else "") + c.name)
        except Exception:
            continue
    return None, None


def verify_quote(file_ref, quote, corpus, input_dir, work_dir, policy):
    """Return (verified, matched_file, note)."""
    if not quote or not str(quote).strip():
        return None, None, "quote_empty"
    text, matched = _read_file_text(file_ref, corpus, input_dir, work_dir, policy)
    if text is None:
        return None, matched, "source_file_not_readable"
    q = str(quote).strip()
    if q in text:
        return True, matched, "quote_found_verbatim"
    norm_q = re.sub(r"\s+", " ", q)
    norm_t = re.sub(r"\s+", " ", text)
    if norm_q and norm_q in norm_t:
        return True, matched, "quote_found_after_whitespace_normalisation"
    return False, matched, "quote_not_found"


def _build_text_index(corpus):
    return [(e["file"], e["text"]) for e in corpus]


_PAGE_MARK_RE = re.compile(r"^\s*(?:-{2,}\s*)?(?:page|p\.)\s*(\d+)\s*(?:-{2,})?\s*$", re.I | re.M)
_FIGURE_RE = re.compile(r"\b(?:Figure|Fig\.|图)\s*(\d+)", re.I)
_TABLE_RE = re.compile(r"\b(?:Table|表)\s*(\d+)", re.I)


def material_position(file_ref, quote, corpus, input_dir, work_dir, policy):
    """Return locator fields the material explicitly supports.

    Page/paragraph/figure/table are emitted only when the source text really
    carries page markers or figure/table captions (e.g. platform-extracted PDF
    text).  For a plain markdown case nothing is added: the line number is the
    locator and no position is invented.
    """
    if not quote:
        return {}
    text, _matched = _read_file_text(file_ref, corpus, input_dir, work_dir, policy)
    if text is None:
        return {}
    q = str(quote).strip()
    pos = text.find(q)
    if pos < 0:
        toks = q.split()
        if toks:
            pos = text.find(toks[0])
    if pos < 0:
        return {}
    before = text[:pos]
    out = {}
    markers = [int(m.group(1)) for m in _PAGE_MARK_RE.finditer(before)]
    formfeeds = before.count("\f")
    if markers:
        out["page"] = markers[-1]
    elif formfeeds:
        out["page"] = formfeeds + 1
    if "page" in out:
        # paragraph index within the located page (blank-line separated blocks)
        page_start = 0
        for m in _PAGE_MARK_RE.finditer(before):
            page_start = m.end()
        if formfeeds and not markers:
            page_start = before.rfind("\f") + 1
        page_text = before[page_start:]
        blocks = [b for b in re.split(r"\n\s*\n", page_text) if b.strip()]
        out["paragraph"] = len(blocks) + 1
    # figure/table only when the caption is the located block itself or the
    # immediately preceding block: a stale caption is never attributed.
    spans = []
    start = 0
    for m in re.finditer(r"\n\s*\n", text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    cur = None
    for i, (a, b) in enumerate(spans):
        if a <= pos <= b:
            cur = i
            break

    def _caption(block):
        fm = _FIGURE_RE.search(block)
        tm = _TABLE_RE.search(block)
        return (int(fm.group(1)) if fm else None, int(tm.group(1)) if tm else None)

    if cur is not None:
        fig, tab = _caption(text[spans[cur][0]:spans[cur][1]])
        if cur > 0:
            pfig, ptab = _caption(text[spans[cur - 1][0]:spans[cur - 1][1]])
            fig = fig if fig is not None else pfig
            tab = tab if tab is not None else ptab
        if fig is not None:
            out["figure"] = fig
        if tab is not None:
            out["table"] = tab
    return out


def declared_position(loc):
    """Pass through explicit position fields an Agent declared in a locator."""
    out = {}
    if not isinstance(loc, dict):
        return out
    for key in ("page", "paragraph", "figure", "table"):
        v = loc.get(key)
        if v is None:
            continue
        if key == "paragraph" and isinstance(v, str):
            out[key] = v.strip() or None
        else:
            try:
                out[key] = int(v)
            except Exception:
                out[key] = str(v)
    return {k: v for k, v in out.items() if v is not None}


def auto_extract(sym, text_index, policy):
    """Search material for a verbatim definition sentence for `sym`."""
    esc = re.escape(sym)
    pats = [
        re.compile(r"(?P<sentence>[^\n]{0,60}?\b" + esc + r"\s*" + _EN_VERBS + r"\s{1,3}(?P<def>[^\n;]{1,140}))", re.I),
        re.compile(r"(?P<sentence>[^\n。]{0,60}?" + esc + r"\s*" + _ZH_VERBS + r"\s{0,3}(?P<def>[^\n。;]{1,140}))"),
    ]
    best = None
    for f, text in text_index:
        lines = text.splitlines()
        for pat in pats:
            for m in pat.finditer(text):
                sentence = m.group("sentence").strip()
                definition = m.group("def").strip()
                # a verbatim line containing the match is the locator quote
                line_no = text.count("\n", 0, m.start()) + 1
                line_text = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else sentence
                if not definition:
                    continue
                cand = {
                    "file": f, "line": line_no, "quote": line_text[:240],
                    "sentence": sentence[:240], "definition": definition[:200],
                    "matched_text": m.group(0).strip()[:240],
                }
                if best is None:
                    best = cand
    return best


def guess_unit_from_quote(quote, sym, policy):
    if not quote:
        return None, None
    cands = []
    for m in re.finditer(r"\(([^()]{1,30})\)", quote):
        cands.append(("parenthetical", m.group(1).strip()))
    for m in re.finditer(r"(?:单位|unit)\s*[:：为=]?\s*([A-Za-z\u00b5\u03bc\u03a9\u00c5%0-9^*/\\cdot \\cdot \u00b7.\-]{1,24})", quote):
        cands.append(("unit_label", m.group(1).strip()))
    for m in re.finditer(r"\bin\s+([A-Za-z\u00b5\u03bc\u03a9\u00c5%0-9^*/.\u00b7\-]{1,24})", quote, re.I):
        cands.append(("in_unit", m.group(1).strip()))
    for kind, raw in cands:
        cleaned = raw.strip().strip(".,;")
        if not cleaned:
            continue
        if sym in cleaned:
            continue
        res = D.parse_unit_expr(cleaned, policy)
        if "error" not in res:
            return cleaned, kind
    return None, None


def guess_range_from_quote(quote, sym, policy):
    if not quote:
        return None
    esc = re.escape(sym)
    m = re.search(r"([-+]?\d*\.?\d+)\s*(<=|\u2264|<|>=|\u2265|>)\s*" + esc +
                  r"\s*(<=|\u2264|<|>=|\u2265|>)\s*([-+]?\d*\.?\d+)", quote)
    if m:
        return "%s %s %s %s %s" % (m.group(1), m.group(2), sym, m.group(3), m.group(4))
    m = re.search(r"(?:range|取值范围|范围)\s*[:：为=]?\s*([^\n;，。]{1,40})", quote, re.I)
    if m:
        return m.group(1).strip()
    return None


def load_explicit_notes(parse_result, work_dir, case, corpus, policy, input_dir):
    """Collect Agent-provided symbol notes + case-declared symbol definitions."""
    notes = {}
    provenance = []
    if work_dir:
        p = Path(work_dir) / "symbol-notes.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                entries = obj.get("symbols") if isinstance(obj, dict) else obj
                if isinstance(entries, list):
                    for e in entries:
                        if isinstance(e, dict) and e.get("name"):
                            notes.setdefault(str(e["name"]), []).append({**e, "_source": "work/symbol-notes.json"})
                            provenance.append({"name": str(e["name"]), "source": "work/symbol-notes.json"})
                elif isinstance(entries, dict):
                    for k, v in entries.items():
                        if isinstance(v, dict):
                            notes.setdefault(str(k), []).append({**v, "name": str(k), "_source": "work/symbol-notes.json"})
                        else:
                            notes.setdefault(str(k), []).append({"name": str(k), "definition": str(v), "_source": "work/symbol-notes.json"})
                        provenance.append({"name": str(k), "source": "work/symbol-notes.json"})
            except Exception:
                pass
    for key in ("symbol_definitions", "symbolDefinitions", "symbol_notes", "variables"):
        block = case.get(key) if isinstance(case, dict) else None
        if not isinstance(block, (dict, list)):
            continue
        items = block.items() if isinstance(block, dict) else [(e.get("name"), e) for e in block if isinstance(e, dict)]
        for k, v in items:
            if not k:
                continue
            entry = dict(v) if isinstance(v, dict) else {"definition": str(v)}
            entry.setdefault("name", str(k))
            entry["_source"] = "case.json#" + key
            entry.setdefault("basis", "original_definition")
            notes.setdefault(str(k), []).append(entry)
            provenance.append({"name": str(k), "source": "case.json#" + key})
    return notes, provenance


def _pick_locator(entry):
    loc = entry.get("locator")
    if isinstance(loc, dict):
        return loc
    if isinstance(loc, str):
        return {"file": loc}
    if entry.get("file") or entry.get("quote"):
        return {"file": entry.get("file"), "quote": entry.get("quote"), "line": entry.get("line")}
    return None


def resolve_variable(name, occurrences, explicit_entry, auto, corpus, input_dir, work_dir, policy, uncertainty_counter):
    """Return (variable_dict, findings, uncertainty_entries)."""
    findings = []
    uncertainty = []
    field = "variables." + name
    var = {
        "name": name,
        "occurrences": len(occurrences),
        "equations": sorted(set(o.get("equation_id") for o in occurrences if o.get("equation_id"))),
        "paths": [o.get("path") for o in occurrences[:8]],
        "greek": any(o.get("greek") for o in occurrences),
        "multi_char": any(o.get("multi_char") for o in occurrences),
        "definition": None,
        "unit": None,
        "dimension": None,
        "value_range": None,
        "basis": "unresolved",
        "claimed_basis": None,
        "verified": False,
        "auto_extracted": False,
        "locator": None,
        "uncertainty_ids": [],
        "findings": [],
    }
    if auto and not explicit_entry:
        var["definition"] = auto.get("definition")
        var["basis"] = "original_definition"
        var["auto_extracted"] = True
        loc = {"file": auto.get("file"), "line": auto.get("line"), "quote": auto.get("quote")}
        verified, matched, note = verify_quote(loc.get("file"), loc.get("quote"), corpus, input_dir, work_dir, policy)
        var["locator"] = {**loc, **material_position(loc.get("file"), loc.get("quote"), corpus, input_dir, work_dir, policy), "verified": verified, "verify_note": note, "matched_file": matched}
        var["verified"] = bool(verified)
        unit, unit_kind = guess_unit_from_quote(auto.get("quote"), name, policy)
        if unit:
            var["unit"] = unit
            var["unit_source"] = "auto:" + str(unit_kind)
        rng = guess_range_from_quote(auto.get("quote"), name, policy)
        if rng:
            var["value_range"] = rng
        if not verified:
            var["basis"] = "context_inference"
            var["verified"] = False
            f = E.make_finding(policy, "Y05", field + ".locator_quote", auto.get("quote"),
                               "auto-extracted definition quote could not be re-found verbatim in the source",
                               locator=loc)
            findings.append(f)
        return var, findings, uncertainty
    if explicit_entry and isinstance(explicit_entry, dict):
        claimed = str(explicit_entry.get("basis", "original_definition")).strip()
        var["claimed_basis"] = claimed
        if claimed not in BASES:
            findings.append(E.make_finding(policy, "Y01", field + ".basis", claimed,
                                           "unknown symbol basis '%s' is treated as unresolved" % claimed))
            claimed = "unresolved"
        definition = explicit_entry.get("definition") or explicit_entry.get("description")
        var["definition"] = str(definition).strip() if definition is not None else None
        loc = _pick_locator(explicit_entry)
        var["locator"] = dict(loc) if isinstance(loc, dict) else loc
        var["unit"] = explicit_entry.get("unit") or explicit_entry.get("units")
        var["dimension"] = explicit_entry.get("dimension")
        var["value_range"] = explicit_entry.get("value_range") or explicit_entry.get("range")
        if claimed == "original_definition":
            need_loc = isinstance(loc, dict) and loc.get("file") and loc.get("quote")
            if not var["definition"] or not need_loc:
                var["basis"] = "context_inference" if var["definition"] else "unresolved"
                findings.append(E.make_finding(
                    policy, "Y04", field + ".locator", (loc or {}).get("file"),
                    "original_definition claimed without definition+file+quote locator; downgraded to %s" % var["basis"],
                    limit="locator_required_for_original_definition"))
            else:
                verified, matched, note = verify_quote(loc.get("file"), loc.get("quote"), corpus, input_dir, work_dir, policy)
                var["locator"] = {**loc, **declared_position(loc), **material_position(loc.get("file"), loc.get("quote"), corpus, input_dir, work_dir, policy), "verified": verified, "verify_note": note, "matched_file": matched}
                if verified:
                    var["basis"] = "original_definition"
                    var["verified"] = True
                else:
                    var["basis"] = "context_inference"
                    var["verified"] = False
                    findings.append(E.make_finding(
                        policy, "Y05", field + ".locator_quote", loc.get("quote"),
                        "declared locator quote was not found verbatim (%s); basis downgraded to context_inference" % note,
                        limit="quote_must_appear_verbatim_in_source"))
        elif claimed == "context_inference":
            rule = explicit_entry.get("inference_rule") or explicit_entry.get("rule")
            if rule and isinstance(loc, dict) and loc.get("file"):
                var["basis"] = "context_inference"
                var["verified"] = False
                var["inference_rule"] = str(rule)
            else:
                var["basis"] = "common_sense_supplement"
                var["verified"] = False
                findings.append(E.make_finding(
                    policy, "Y06", field + ".inference_rule", rule,
                    "context_inference claimed without inference_rule+file; downgraded to common_sense_supplement",
                    limit="inference_rule_required_for_context_inference"))
        elif claimed == "common_sense_supplement":
            var["basis"] = "common_sense_supplement"
            var["verified"] = False
            note = explicit_entry.get("note") or explicit_entry.get("comment")
            if note:
                var["note"] = str(note)
            else:
                findings.append(E.make_finding(
                    policy, "Y07", field + ".note", None,
                    "common_sense_supplement is not labelled with a note",
                    limit="note_required_for_common_sense_supplement"))
        else:
            var["basis"] = "unresolved"
        if var.get("unit"):
            var["unit"] = str(var["unit"]).strip()
            res = D.parse_unit_expr(var["unit"], policy)
            if "error" in res:
                findings.append(E.make_finding(policy, "Y02", field + ".unit", var["unit"],
                                               "unit could not be parsed: %s" % res["error"],
                                               limit="parsable_unit_expression"))
                var["unit_dimension"] = None
            else:
                var["unit_dimension"] = D.dim_to_str(res["dim"], policy)
                var["unit_scale"] = res["scale"]
        if var["dimension"]:
            dd = D.parse_dimension_str(str(var["dimension"]), policy)
            if dd is None:
                findings.append(E.make_finding(policy, "Y08", field + ".dimension", var["dimension"],
                                               "declared dimension string could not be parsed",
                                               limit="parsable_dimension_string"))
            else:
                var["dimension"] = str(var["dimension"]).strip()
                var["dimension_vector"] = [str(x) for x in dd]
                if var.get("unit_dimension") and var["unit_dimension"] != D.dim_to_str(dd, policy):
                    findings.append(E.make_finding(
                        policy, "Y08", field + ".unit_dimension", var["unit_dimension"],
                        "declared unit dimension %s disagrees with declared dimension %s" % (var["unit_dimension"], D.dim_to_str(dd, policy)),
                        limit=D.dim_to_str(dd, policy)))
                    var["unit_dimension_consistent"] = False
                else:
                    var["unit_dimension_consistent"] = True
        return var, findings, uncertainty
    # no explicit note and no auto extraction
    var["basis"] = "unresolved"
    reason = "no definition found in the provided material and no symbol-notes.json entry"
    if name in policy.get("constants", {}):
        reason += " (the symbol also appears in the Skill constant table, but is not treated as defined without an original-text definition)"
    uid = "U-SYM-%03d" % next(uncertainty_counter)
    var["uncertainty_ids"].append(uid)
    uncertainty.append({"id": uid, "field": field, "reason": reason, "basis": "unresolved"})
    findings.append(E.make_finding(policy, "Y01", field, None,
                                   "symbol '%s' has no traceable definition" % name,
                                   limit="definition_present_in_material_or_explicit_unresolved"))
    return var, findings, uncertainty


def build_variables(parse_result, input_dir, work_dir, policy=None):
    if policy is None:
        policy = E.load_policy()
    corpus = []
    from eq_parse import collect_corpus
    inv = parse_result.get("inventory") or {}
    corpus = collect_corpus(input_dir, work_dir, inv, policy)
    text_index = _build_text_index(corpus)
    case = {}
    try:
        from eq_parse import load_case
        case = (load_case(input_dir, inv, policy) or {}).get("case") or {}
    except Exception:
        case = {}
    explicit_notes, provenance = load_explicit_notes(parse_result, work_dir, case, corpus, policy, input_dir)

    occ_by_name = {}
    for occ in parse_result.get("symbol_occurrences", []):
        occ_by_name.setdefault(occ.get("name"), []).append(occ)
    ordered = sorted(occ_by_name.items(), key=lambda kv: (-len(kv[1]), kv[0]))

    variables = []
    findings = []
    uncertainty = []
    counter = iter(range(1, 100000))
    for name, occs in ordered:
        entries = explicit_notes.get(name)
        explicit = entries[0] if entries else None
        auto = None
        if explicit is None:
            auto = auto_extract(name, text_index, policy)
        var, f, u = resolve_variable(name, occs, explicit, auto, corpus, input_dir, work_dir, policy, counter)
        var["note_provenance"] = provenance_for(name, provenance)
        variables.append(var)
        findings.extend(f)
        uncertainty.extend(u)
    max_syms = int(policy["limits"]["max_symbols_per_case"])
    truncated = 0
    if len(variables) > max_syms:
        truncated = len(variables) - max_syms
        variables = variables[:max_syms]
        findings.append(E.make_finding(policy, "P09", "variables.count", len(occ_by_name),
                                       "symbol count truncated to the declared limit", limit=max_syms))
    # unit / range low-severity notices for defined symbols
    for var in variables:
        fld = "variables." + var["name"]
        if var["basis"] != "unresolved":
            if not var.get("unit"):
                findings.append(E.make_finding(policy, "Y02", fld + ".unit", None,
                                               "definition has no unit", limit="unit_present_or_explicit_unknown"))
                uncertainty.append({"id": "U-SYMU-%03d" % (len(uncertainty) + 1), "field": fld + ".unit",
                                    "reason": "no unit in the material or notes; left null", "basis": "unresolved"})
            if not var.get("value_range"):
                findings.append(E.make_finding(policy, "Y03", fld + ".value_range", None,
                                               "definition has no value range", limit="range_present_or_explicit_unknown"))
    ded = {}
    for f in findings:
        key = (f.get("rule_id"), f.get("field"), str(f.get("offending_value"))[:80])
        if key not in ded:
            ded[key] = f
    findings = list(ded.values())[: int(policy["limits"]["max_findings"])]
    uncertainty = uncertainty[: int(policy["limits"]["max_uncertainty"])]
    summary = {
        "total": len(variables),
        "by_basis": {b: sum(1 for v in variables if v["basis"] == b) for b in BASES},
        "with_unit": sum(1 for v in variables if v.get("unit")),
        "with_range": sum(1 for v in variables if v.get("value_range")),
        "verified_original_definitions": sum(1 for v in variables if v["basis"] == "original_definition" and v.get("verified")),
        "unresolved": sum(1 for v in variables if v["basis"] == "unresolved"),
        "truncated": truncated,
    }
    return {
        "schema": "paper-equation-audit/variables-v1",
        "case_id": parse_result.get("case_id"),
        "variables": variables,
        "symbol_notes_provenance": provenance,
        "findings": findings,
        "uncertainty": uncertainty,
        "summary": summary,
    }


def provenance_for(name, provenance):
    return [p for p in provenance if p.get("name") == name]
