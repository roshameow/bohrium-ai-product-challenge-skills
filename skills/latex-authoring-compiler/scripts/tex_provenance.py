#!/usr/bin/env python3
"""tex_provenance.py - bind manuscript units to source locators with quotes.

Deterministic, standard-library only:
  * builds source units from the supplied material (JSON pointers, markdown/text
    paragraphs, .tex paragraphs, .bib fields);
  * binds each manuscript unit via an explicit `% @source <locator> :: <quote>`
    marker or via a verbatim span match (>= min_provenance_match_chars);
  * verifies quotes (whitespace-normalised, verbatim, length-bounded);
  * ingests an optional Agent claims ledger with the same quote rule;
  * flags numbers that do not appear anywhere in the declared source material;
  * records manuscript changes against the input originals (line-level diff);
  * emits one P01 check record with an attributed basis.
"""
from __future__ import annotations

import difflib
import json
import pathlib
import re

import texcore as C


# ---------------------------------------------------------------------------
# Source units
# ---------------------------------------------------------------------------

def _json_strings(node, pointer="", out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        for k in sorted(node.keys(), key=str):
            v = node[k]
            esc = str(k).replace("~", "~0").replace("/", "~1")
            _json_strings(v, pointer + "/" + esc, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _json_strings(v, pointer + "/%d" % i, out)
    elif isinstance(node, (str, int, float)) and not isinstance(node, bool):
        s = str(node)
        if len(s.strip()) >= 2:
            out.append((pointer or "/", s))
    return out


def _paragraph_units(text, rel, max_units):
    units = []
    lines = text.splitlines()
    buf = []
    start = None
    end = None
    is_tex = rel.endswith(".tex")
    boundary = re.compile(r"^\s*\\(?:part|chapter|section|subsection|subsubsection|"
                          r"begin|end|label|bibliography|bibliographystyle|addbibresource)\b")

    def flush():
        nonlocal buf, start, end
        if buf:
            block = "\n".join(buf)
            if len(C.norm_ws(block)) >= 2:
                units.append({"locator": "%s#L%d-L%d" % (rel, start, end),
                              "text": block, "source_id": rel,
                              "locator_kind": "line_range"})
            buf = []
            start = None
            end = None

    for i, raw in enumerate(lines, start=1):
        masked = C.strip_comments(raw) if is_tex else raw
        if not masked.strip():
            flush()
            if len(units) >= max_units:
                return units[:max_units]
            continue
        if is_tex and boundary.match(raw) and buf:
            flush()
        if start is None:
            start = i
        buf.append(raw)
        end = i
    flush()
    return units[:max_units]


def build_source_units(discover, policy):
    limits = policy.get("limits") or {}
    max_units = max(1000, int(limits.get("max_units", 2000)) * 2)
    sources = []
    units = []
    seen_locs = set()

    def add(rel, kind, us):
        nonlocal units
        sources.append({"source_id": rel, "path": rel, "kind": kind, "units": len(us)})
        for u in us:
            loc = u["locator"]
            if loc in seen_locs:
                continue
            seen_locs.add(loc)
            norm = C.norm_ws(u["text"])
            if not norm:
                continue
            units.append({
                "source_id": rel,
                "source_kind": kind,
                "locator": loc,
                "locator_kind": u.get("locator_kind", "text"),
                "text": norm[:4000],
                "text_cf": norm[:4000].casefold(),
            })
            if len(units) >= max_units:
                break

    for rec in discover.get("files") or []:
        kind = rec.get("kind")
        rel = rec["rel"]
        text = rec.get("text")
        if text is None:
            continue
        if kind == "tex" and rel in discover.get("tex_files", []):
            # only source tex files in input are evidence for copied text
            add(rel, kind, _paragraph_units(text, rel, max_units))
        elif kind == "material":
            if rel.lower().endswith(".json"):
                try:
                    obj = json.loads(text)
                except Exception:  # noqa: BLE001
                    obj = None
                if obj is not None:
                    us = [{"locator": "%s#%s" % (rel, ptr), "text": val,
                           "source_id": rel, "locator_kind": "json_pointer"}
                          for ptr, val in _json_strings(obj)]
                    add(rel, kind, us[:max_units])
                else:
                    add(rel, kind, _paragraph_units(text, rel, max_units))
            else:
                add(rel, kind, _paragraph_units(text, rel, max_units))
        elif kind == "bib":
            parsed = C.parse_bib(text)
            us = []
            for e in parsed["entries"]:
                for f in sorted(e.get("fields") or {}):
                    val = C.norm_ws(e["fields"][f])
                    if val:
                        us.append({
                            "locator": "%s#%s.%s" % (rel, e["key"], f),
                            "text": val,
                            "source_id": rel,
                            "locator_kind": "bib_field",
                        })
            add(rel, kind, us[:max_units])
        if len(units) >= max_units:
            break
    # Add grouped view per source file for result evidence
    by_source = {}
    for u in units:
        by_source.setdefault(u["source_id"], []).append(u)
    source_records = []
    for s in sources:
        rec = dict(s)
        rec["units"] = len(by_source.get(s["source_id"], []))
        if rec["units"] == 0:
            # keep source record only if file had readable text
            rec["units"] = 0
        source_records.append(rec)
    return {"sources": source_records, "units": units}


def verify_quote(source_units_by_loc, locator, quote, policy):
    limits = policy.get("limits") or {}
    min_chars = int(limits.get("min_quote_chars", 4))
    max_chars = int(limits.get("max_quote_chars", 600))
    q = C.norm_ws(quote)
    if locator not in source_units_by_loc:
        return False, "locator_not_found", None
    if len(q) < min_chars:
        return False, "quote_too_short_lt_%d" % min_chars, None
    if len(q) > max_chars:
        q = q[:max_chars]
    unit = source_units_by_loc[locator]
    if C.norm_ws(q) in unit["text"]:
        return True, "verbatim_substring", q
    return False, "quote_not_in_declared_locator", None


# ---------------------------------------------------------------------------
# Auto matching
# ---------------------------------------------------------------------------

def _longest_common(a, b):
    if not a or not b:
        return 0, 0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    m = sm.find_longest_match(0, len(a), 0, len(b))
    return m.size, m.b


def _ngrams(text, n):
    return {text[i:i + n] for i in range(0, max(0, len(text) - n + 1))}


def _auto_match_unit(unit_text, source_units, ngram_index, n, policy, max_candidates=6):
    limits = policy.get("limits") or {}
    min_q = int(limits.get("min_quote_chars", 4))
    max_q = int(limits.get("max_quote_chars", 600))
    text = C.norm_ws(unit_text)
    text_cf = text.casefold()
    if len(text_cf) < min_q:
        return []
    candidates = []
    if len(text_cf) < n:
        # short heading-like unit: direct substring check, longest first
        for idx, su in enumerate(source_units):
            pos = su["text_cf"].find(text_cf)
            if pos >= 0:
                candidates.append((len(text_cf), idx, pos))
        candidates = sorted(candidates, key=lambda x: (-x[0], x[1]))[:1]
    else:
        counts = {}
        for gram in _ngrams(text_cf, n):
            for idx in ngram_index.get(gram, ()):
                counts[idx] = counts.get(idx, 0) + 1
        if not counts:
            return []
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_candidates]
        for idx, _count in top:
            su = source_units[idx]
            size, s_pos = _longest_common(text_cf, su["text_cf"])
            if size < min(n, len(text_cf)):
                continue
            candidates.append((size, idx, s_pos))
        candidates.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for size, idx, s_pos in candidates[:3]:
        if size < min(n, len(text_cf)) and len(text_cf) >= n:
            continue
        su = source_units[idx]
        # slice the quote from normalised source text (same length as casefold for ASCII/CJK)
        src_text = su["text"]
        # find the matching span in original (non-folded) text by searching the folded slice
        span_cf = su["text_cf"][s_pos:s_pos + size].strip()
        required_chars = min(n, len(text_cf))
        if len(span_cf) < max(min_q, required_chars):
            continue
        q = span_cf[:max_q]
        if len(q) < min_q:
            continue
        # case-preserving quote: locate span_cf case-insensitively in src_text
        low = src_text.casefold()
        real_pos = low.find(span_cf[:min(len(span_cf), 80)])
        if real_pos >= 0:
            real_q = src_text[real_pos:real_pos + len(q)]
        else:
            real_q = q
        if C.norm_ws(real_q).casefold() not in su["text_cf"]:
            continue
        if len(C.norm_ws(real_q)) < max(min_q, required_chars):
            continue
        out.append({
            "source_id": su["source_id"],
            "locator": su["locator"],
            "quote": C.norm_ws(real_q),
            "quote_verified": True,
            "match_kind": "auto_verbatim_span",
            "match_chars": int(size),
        })
        if len(out) >= int(limits.get("max_evidence_per_unit", 8)):
            break
    return out


# ---------------------------------------------------------------------------
# Explicit markers
# ---------------------------------------------------------------------------

MARKER_RE = re.compile(r"%\s*@source\s+(\S+)(?:\s*::\s*(.*))?$")


def scan_markers(manuscript_root, source_units_by_loc, policy):
    markers = []
    root = pathlib.Path(manuscript_root)
    if not root.is_dir():
        return markers
    for p in sorted(root.rglob("*.tex")):
        rel = p.relative_to(root).as_posix()
        text = C.read_text(p) or ""
        for i, line in enumerate(text.splitlines(), start=1):
            m = MARKER_RE.search(line.strip())
            if not m:
                continue
            locator = m.group(1).strip()
            quote = (m.group(2) or "").strip()
            rec = {"file": rel, "line": i, "locator": locator, "quote": quote,
                   "verified": False, "reason": ""}
            if quote:
                ok, reason, q = verify_quote(source_units_by_loc, locator, quote, policy)
                rec["verified"] = ok
                rec["reason"] = reason
                rec["quote_verified_text"] = q
            else:
                rec["reason"] = "marker_has_no_quote"
            markers.append(rec)
    return markers


# ---------------------------------------------------------------------------
# Claims ledger
# ---------------------------------------------------------------------------

def ingest_claims(claims_path, analysis_units, source_units_by_loc, policy):
    limits = policy.get("limits") or {}
    max_claims = int(limits.get("max_claims", 5000))
    result = {"path": None, "declared": 0, "verified": [], "rejected": [],
              "decisions": [], "abstentions": []}
    if not claims_path:
        return result
    p = pathlib.Path(claims_path)
    result["path"] = p.name
    raw = C.read_json(p, None)
    if raw is None:
        result["rejected"].append({"claim_index": None, "reason": "claims_file_unreadable"})
        result["decisions"].append(C.decision(
            "CLAIMS_UNREADABLE", "claims.path", p.name, "readable JSON",
            "optional claims ledger did not parse; auto provenance is still used", "minor"))
        return result
    claims = raw.get("claims") if isinstance(raw, dict) else raw
    if not isinstance(claims, list):
        claims = []
    result["declared"] = len(claims)
    unit_by_id = {u["unit_id"]: u for u in analysis_units}
    for idx, claim in enumerate(claims[:max_claims]):
        if not isinstance(claim, dict):
            result["rejected"].append({"claim_index": idx, "reason": "claim_not_object"})
            continue
        locator = str(claim.get("locator") or claim.get("source_locator") or "").strip()
        quote = str(claim.get("quote") or "").strip()
        uid = str(claim.get("unit_id") or "").strip()
        text = str(claim.get("text") or "").strip()
        if not uid and text:
            tnorm = C.norm_match(text)
            for u in analysis_units:
                if tnorm and tnorm in C.norm_match(u["text"]):
                    uid = u["unit_id"]
                    break
        target = unit_by_id.get(uid)
        if target is None:
            result["rejected"].append({"claim_index": idx, "reason": "unit_not_found",
                                       "unit_id": uid, "field": "claims.unit_id",
                                       "offending_value": uid or None,
                                       "limit": "existing manuscript unit_id"})
            continue
        if not locator:
            # allow source_id lookup by quote
            ok, reason, q = False, "missing_locator", None
        else:
            ok, reason, q = verify_quote(source_units_by_loc, locator, quote, policy)
        if ok:
            if len(target.get("bindings") or []) < int(limits.get("max_evidence_per_unit", 8)):
                target["bindings"].append({
                    "source_id": source_units_by_loc[locator]["source_id"],
                    "locator": locator,
                    "quote": q,
                    "quote_verified": True,
                    "match_kind": "verified_claim",
                    "match_chars": len(q),
                })
            result["verified"].append({"claim_index": idx, "unit_id": uid,
                                       "locator": locator, "quote": q})
        else:
            result["rejected"].append({
                "claim_index": idx, "unit_id": uid, "locator": locator,
                "reason": reason, "field": "claims.quote",
                "offending_value": quote[:120], "limit": "verbatim substring at declared locator",
            })
            result["abstentions"].append({
                "candidate": "claim:%d" % idx,
                "reason": "claim_rejected:%s" % reason,
                "field": "claims.quote",
                "offending_value": quote[:120],
                "limit": "verbatim substring at declared locator",
                "severity": "major",
                "locator": {"unit_id": uid, "source_locator": locator},
                "resolution_hint": "copy an exact short quote from the declared source locator",
                "basis": C.basis("claims.quote", quote[:120], "verbatim substring at declared locator"),
            })
            result["decisions"].append(C.decision(
                "CLAIM_REJECTED", "claims.quote", quote[:80],
                "verbatim substring at declared locator",
                "claim %d rejected: %s" % (idx, reason), "major"))
    return result


# ---------------------------------------------------------------------------
# Change records (diff against input)
# ---------------------------------------------------------------------------

def diff_manuscript(manuscript_root, input_root, source_map, created_records, policy):
    limits = policy.get("limits") or {}
    max_records = int(limits.get("max_change_records", 500))
    records = []
    root = pathlib.Path(manuscript_root)
    input_root = pathlib.Path(input_root) if input_root else None

    def add(kind, target, source, summary, basis_field, offending, limit, line_out=None,
            line_src=None):
        if len(records) >= max_records:
            return
        rec = {
            "change_id": "CH%03d" % (len(records) + 1),
            "kind": kind,
            "target": target,
            "source": source,
            "line_output": line_out,
            "line_source": line_src,
            "summary": str(summary)[:240],
            "basis": C.basis(basis_field, offending, limit),
        }
        records.append(rec)

    for rec in created_records or []:
        add(rec.get("kind", "created"), rec.get("target"), rec.get("source"),
            rec.get("summary", ""), rec.get("basis_field", "change.origin"),
            rec.get("offending_value", rec.get("target")),
            rec.get("limit", "recorded build action"))

    source_map = source_map or {}
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in (".tex", ".bib", ".cls", ".sty", ".bst"):
                continue
            rel = p.relative_to(root).as_posix()
            in_rel = source_map.get(rel)
            if not in_rel or input_root is None:
                continue
            src_path = input_root / in_rel
            if not src_path.is_file():
                continue
            old = C.read_text(src_path) or ""
            new = C.read_text(p) or ""
            if old == new:
                continue
            old_lines = old.splitlines()
            new_lines = new.splitlines()
            sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    continue
                old_snip = " / ".join(x.strip() for x in old_lines[i1:i2] if x.strip())[:160]
                new_snip = " / ".join(x.strip() for x in new_lines[j1:j2] if x.strip())[:160]
                if tag == "insert":
                    add("added", rel, in_rel, "added: " + (new_snip or "(blank lines)"),
                        "change.diff", {"added_lines": [j1 + 1, j2]}, "traceable edit",
                        [j1 + 1, j2], None)
                elif tag == "delete":
                    add("removed", rel, in_rel, "removed: " + (old_snip or "(blank lines)"),
                        "change.diff", {"removed_lines": [i1 + 1, i2]}, "traceable edit",
                        None, [i1 + 1, i2])
                elif tag == "replace":
                    add("modified", rel, in_rel,
                        "modified: [%s] -> [%s]" % (old_snip, new_snip),
                        "change.diff", {"old_lines": [i1 + 1, i2], "new_lines": [j1 + 1, j2]},
                        "traceable edit", [j1 + 1, j2], [i1 + 1, i2])
    return records


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def build_provenance(discover, analysis, manuscript_root, input_root, policy,
                     claims_path=None, source_map=None, created_records=None,
                     input_manuscript_text=None):
    limits = policy.get("limits") or {}
    min_q = int(limits.get("min_quote_chars", 4))
    max_q = int(limits.get("max_quote_chars", 600))
    n_match = int(limits.get("min_provenance_match_chars", 12))
    n_match_cjk = int(limits.get("min_provenance_match_chars_cjk", 8))
    max_ev = int(limits.get("max_evidence_per_unit", 8))
    min_cov = float(limits.get("min_provenance_coverage", 0.6))

    src = build_source_units(discover, policy)
    source_units = src["units"]
    by_loc = {u["locator"]: u for u in source_units}

    # n-gram index over source units
    ngram_index = {}
    for idx, su in enumerate(source_units):
        t = su["text_cf"]
        n = n_match_cjk if C.is_cjk(t) else n_match
        if len(t) < n:
            continue
        for g in _ngrams(t, n):
            # cap posting list size for pathological repeated text
            lst = ngram_index.setdefault(g, [])
            if len(lst) < 200:
                lst.append(idx)

    units = []
    for u in analysis.get("units") or []:
        units.append(dict(u, bindings=[], numbers_verified=[], numbers_unverified=[]))
    unit_by_id = {u["unit_id"]: u for u in units}

    # explicit markers
    markers = scan_markers(manuscript_root, by_loc, policy)
    marker_abstentions = []
    marker_decisions = []
    # attach marker to nearest following unit in the same file
    for mk in markers:
        cands = [u for u in units if u["file"] == mk["file"] and u["line_start"] >= mk["line"]]
        if not cands:
            cands = [u for u in units if u["file"] == mk["file"]]
        target = min(cands, key=lambda x: (x["line_start"], x["unit_id"])) if cands else None
        if target is None:
            mk["reason"] = mk["reason"] or "no_target_unit"
            continue
        mk["unit_id"] = target["unit_id"]
        if mk["verified"]:
            if len(target["bindings"]) < max_ev and not any(
                    b["locator"] == mk["locator"] and b["quote"] == mk["quote_verified_text"]
                    for b in target["bindings"]):
                target["bindings"].append({
                    "source_id": by_loc[mk["locator"]]["source_id"],
                    "locator": mk["locator"],
                    "quote": mk["quote_verified_text"],
                    "quote_verified": True,
                    "match_kind": "explicit_marker",
                    "match_chars": len(mk["quote_verified_text"]),
                })
        else:
            marker_abstentions.append({
                "candidate": "unit:%s" % target["unit_id"],
                "reason": "marker_rejected:%s" % mk["reason"],
                "field": "provenance.marker",
                "offending_value": mk["locator"],
                "limit": "marker quote verbatim in declared locator",
                "severity": "minor",
                "locator": {"file": mk["file"], "line": mk["line"]},
                "resolution_hint": "fix the @source locator/quote or remove the marker",
                "basis": C.basis("provenance.marker", mk["locator"],
                                 "marker quote verbatim in declared locator"),
            })
            marker_decisions.append(C.decision(
                "MARKER_REJECTED", "provenance.marker", mk["locator"],
                "marker quote verbatim in declared locator",
                "marker at %s:%d rejected: %s" % (mk["file"], mk["line"], mk["reason"]), "minor"))

    # auto matching for units without explicit bindings
    material_units = [su for su in source_units if su.get("source_kind") in ("material", "bib")]
    has_material = bool(material_units)
    for u in units:
        if not u["bindings"]:
            n = n_match_cjk if C.is_cjk(u["text"]) else n_match
            matches = _auto_match_unit(u["text"], source_units, ngram_index, n, policy)
            for m in matches:
                if len(u["bindings"]) >= max_ev:
                    break
                # confirm quote in declared locator too
                ok, _reason, q = verify_quote(by_loc, m["locator"], m["quote"], policy)
                if ok:
                    m["quote"] = q
                    u["bindings"].append(m)
        # prefer a verified material/bib binding when the unit has none yet
        if has_material and not any(
                by_loc.get(b["locator"], {}).get("source_kind") != "tex" for b in u["bindings"]):
            utext = C.norm_ws(u["text"])
            utext_cf = utext.casefold()
            found = None
            if len(utext) >= min_q:
                for su in material_units:
                    pos = su["text_cf"].find(utext_cf)
                    if pos >= 0:
                        q = su["text"][pos:pos + min(len(utext), max_q)]
                        ok, _r, qv = verify_quote(by_loc, su["locator"], q, policy)
                        if ok:
                            found = {
                                "source_id": su["source_id"], "locator": su["locator"],
                                "quote": qv, "quote_verified": True,
                                "match_kind": "auto_verbatim_span",
                                "match_chars": len(utext),
                            }
                            break
            if found and len(u["bindings"]) < max_ev:
                u["bindings"].append(found)
        # sort bindings: material/bib first, then longest match, then locator
        u["bindings"].sort(key=lambda b: (
            by_loc.get(b.get("locator"), {}).get("source_kind") == "tex",
            -int(b.get("match_chars") or 0), str(b.get("locator"))))

    # claims ledger (after auto so claims add/override evidence)
    claims = ingest_claims(claims_path, units, by_loc, policy)

    # numbers grounding: prefer non-draft material sources when present
    all_source_cf = "\n".join(su["text_cf"] for su in source_units)
    material_cf = "\n".join(su["text_cf"] for su in source_units
                             if su.get("source_kind") in ("material", "bib"))
    grounding_cf = material_cf if material_cf.strip() else all_source_cf
    unsupported_numbers = []
    for u in units:
        if u.get("kind") == "heading":
            continue
        nums = C.extract_numbers(u["text"])
        if not nums:
            continue
        if material_cf.strip():
            quote_pool = " ".join(
                C.norm_ws(b["quote"]) for b in u["bindings"]
                if by_loc.get(b.get("locator"), {}).get("source_kind") != "tex").casefold()
        else:
            quote_pool = " ".join(C.norm_ws(b["quote"]) for b in u["bindings"]).casefold()
        for num in nums:
            in_quotes = bool(re.search(r"(?<![0-9A-Za-z_.])" + re.escape(num.casefold()) + r"(?![0-9A-Za-z_])", quote_pool))
            in_source = bool(re.search(r"(?<![0-9A-Za-z_.])" + re.escape(num.casefold()) + r"(?![0-9A-Za-z_])", grounding_cf))
            if in_quotes or in_source:
                u["numbers_verified"].append(num)
            else:
                u["numbers_unverified"].append(num)
                if len(unsupported_numbers) < 200:
                    unsupported_numbers.append({
                        "unit_id": u["unit_id"],
                        "unit_locator": u["locator"],
                        "number": num,
                        "field": "provenance.numbers",
                        "offending_value": num,
                        "limit": "number present in declared source material",
                        "basis": C.basis("provenance.numbers", num,
                                         "number present in declared source material"),
                    })

    bound_units = [u for u in units if u["bindings"]]
    total = len(units)
    coverage = round(len(bound_units) / total, 4) if total else 0.0
    material_bound_units = [u for u in units if any(
        by_loc.get(b.get("locator"), {}).get("source_kind") != "tex" for b in u["bindings"])]
    material_coverage = round(len(material_bound_units) / total, 4) if total else 0.0
    has_material_sources = bool(material_units)
    effective_coverage = material_coverage if has_material_sources else coverage
    explicit_bound = sum(1 for u in units if any(b["match_kind"] == "explicit_marker"
                                                 for b in u["bindings"]))
    claim_bound = sum(1 for u in units if any(b["match_kind"] == "verified_claim"
                                              for b in u["bindings"]))

    # uncertainties + abstentions from unmapped units and numbers
    uncertainties = []
    abstentions = list(marker_abstentions)
    for u in units:
        if not u["bindings"]:
            reason = "no_source_material" if not source_units else "provenance_unmapped"
            if len(abstentions) < 150:
                abstentions.append({
                    "candidate": "unit:%s" % u["unit_id"],
                    "reason": reason,
                    "field": "provenance.unit",
                    "offending_value": u["locator"],
                    "limit": "verified source locator + quote",
                    "severity": "minor" if source_units else "major",
                    "locator": {"file": u["file"], "line": u["line_start"]},
                    "resolution_hint": "add a source quote or a verified claim for this unit",
                    "basis": C.basis("provenance.unit", u["locator"],
                                     "verified source locator + quote"),
                })
            if len(uncertainties) < 200:
                uncertainties.append({
                    "id": "UQ%03d" % (len(uncertainties) + 1),
                    "kind": "provenance_unmapped",
                    "field": "provenance.unit",
                    "reason": reason,
                    "location": u["locator"],
                    "basis": C.basis("provenance.unit", u["locator"],
                                     "verified source locator + quote"),
                })
    for item in unsupported_numbers:
        abstentions.append({
            "candidate": "number:%s@%s" % (item["number"], item["unit_id"]),
            "reason": "unsupported_number",
            "field": "provenance.numbers",
            "offending_value": item["number"],
            "limit": "number present in declared source material",
            "severity": "major",
            "locator": {"unit_id": item["unit_id"], "unit_locator": item["unit_locator"]},
            "resolution_hint": "confirm the number against the material or add the source locator",
            "basis": item["basis"],
        })
        if len(uncertainties) < 200:
            uncertainties.append({
                "id": "UQ%03d" % (len(uncertainties) + 1),
                "kind": "unsupported_number",
                "field": "provenance.numbers",
                "reason": "number not found in declared source material: %s" % item["number"],
                "location": item["unit_locator"],
                "basis": item["basis"],
            })
    abstentions.extend(claims.get("abstentions") or [])

    # structural major findings also create human-confirmation uncertainties
    for chk in analysis.get("checks") or []:
        if chk.get("status") == "review":
            for iss in chk.get("issues") or []:
                if iss.get("severity") in ("critical", "major") and len(uncertainties) < 300:
                    uncertainties.append({
                        "id": "UQ%03d" % (len(uncertainties) + 1),
                        "kind": "structural_review",
                        "check_id": chk["check_id"],
                        "field": iss["basis"]["field"],
                        "reason": iss["message"],
                        "location": (iss.get("locations") or [{}])[0],
                        "basis": iss["basis"],
                    })

    # change records
    change_records = diff_manuscript(manuscript_root, input_root, source_map,
                                     created_records, policy)
    for ab in analysis.get("abstentions") or []:
        abstentions.append(dict(ab))

    # P01 check
    catalog = {c["check_id"]: c for c in (policy.get("check_catalog") or [])}
    p01_req = catalog.get("P01", {}).get("requirement", "")
    rejected_claims = len(claims.get("rejected") or [])
    p01_issues = []
    if not source_units:
        status = "abstain"
        p01_issues.append({
            "message": "no readable source material to bind provenance to",
            "severity": "major",
            "locations": [],
            "basis": C.basis("provenance.sources", 0, 1),
            "suggestion": "supply material files or a verified claims ledger",
        })
    else:
        if effective_coverage < min_cov:
            p01_issues.append({
                "message": "provenance coverage %.4f below min_provenance_coverage=%s"
                           % (effective_coverage, min_cov),
                "severity": "major",
                "locations": [],
                "basis": C.basis("provenance.coverage", effective_coverage, min_cov),
                "suggestion": "bind more units with explicit @source markers or verified claims",
            })
        if unsupported_numbers:
            p01_issues.append({
                "message": "%d numeric token(s) are not grounded in source material"
                           % len(unsupported_numbers),
                "severity": "major",
                "locations": [],
                "basis": C.basis("provenance.numbers", [x["number"] for x in unsupported_numbers[:10]],
                                 "present in declared source material"),
                "suggestion": "verify numbers against the material or drop them",
            })
        if rejected_claims:
            p01_issues.append({
                "message": "%d claim(s) rejected because quote/locator did not verify"
                           % rejected_claims,
                "severity": "major",
                "locations": [],
                "basis": C.basis("claims.rejected", rejected_claims, 0),
                "suggestion": "copy verbatim quotes from the declared locator",
            })
        status = "review" if p01_issues else "pass"
    p01 = {
        "check_id": "P01",
        "name": "provenance_coverage",
        "requirement": p01_req,
        "severity": "major",
        "status": status,
        "observed": {
            "units_total": total,
            "units_bound": len(bound_units),
            "coverage": coverage,
            "material_bound_units": len(material_bound_units),
            "material_coverage": material_coverage,
            "effective_coverage": effective_coverage,
            "explicit_marker_bound": explicit_bound,
            "claim_bound": claim_bound,
            "source_units": len(source_units),
            "source_files": len(src["sources"]),
            "unsupported_numbers": len(unsupported_numbers),
            "claims_verified": len(claims.get("verified") or []),
            "claims_rejected": rejected_claims,
        },
        "expected": "units bound with verified source quote and locator; numbers grounded",
        "limit": "coverage >= %.2f and 0 unsupported numbers/rejected claims" % min_cov,
        "basis": C.basis("provenance.coverage", effective_coverage, min_cov),
        "issues": p01_issues,
    }

    decisions = list(marker_decisions) + list(claims.get("decisions") or [])
    compact_units = []
    for u in units[:200]:
        compact_units.append({
            "unit_id": u["unit_id"],
            "kind": u["kind"],
            "section": u["section"],
            "locator": u["locator"],
            "bindings": [{"source_id": b["source_id"], "locator": b["locator"],
                          "quote": b["quote"], "quote_verified": b["quote_verified"],
                          "match_kind": b["match_kind"]} for b in u["bindings"]],
            "numbers_verified": u["numbers_verified"],
            "numbers_unverified": u["numbers_unverified"],
        })

    return {
        "sources": src["sources"],
        "source_units_total": len(source_units),
        "units_total": total,
        "units_bound": len(bound_units),
        "coverage": coverage,
        "material_bound_units": len(material_bound_units),
        "material_coverage": material_coverage,
        "effective_coverage": effective_coverage,
        "explicit_marker_bound": explicit_bound,
        "claim_bound": claim_bound,
        "verified_claims": len(claims.get("verified") or []),
        "rejected_claims": rejected_claims,
        "claims_declared": claims.get("declared", 0),
        "unsupported_numbers": unsupported_numbers,
        "rejected_claims_detail": claims.get("rejected") or [],
        "units": compact_units,
        "all_units": units,
        "markers": markers,
        "change_records": change_records,
        "uncertainties": uncertainties,
        "abstentions": abstentions,
        "decisions": decisions,
        "check": p01,
        "inputs": {"source_map": source_map or {},
                   "claims_ledger": claims.get("path")},
    }
