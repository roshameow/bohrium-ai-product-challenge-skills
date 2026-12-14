#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Decompose a research idea into a testable question, novelty claims and
feasibility premises.

The decomposition is *structural*, not generative: it reads the real case
material (and the optional Agent-authored ``spec.json``), tags sentences with
the cue lexicon, and reports which of the five components of a testable
question it could actually find.  A component it cannot find is reported as
missing instead of being invented.
"""

from __future__ import annotations

import re

import lexicon
from textutil import content_terms, one_line, split_sentences, tokens

IDEA_KEYS = ("research_idea", "idea", "proposal", "research_question",
             "research_problem", "question", "hypothesis", "objective",
             "aim", "goal", "topic", "study", "plan", "brief", "summary",
             "novelty_statement", "contribution", "contributions",
             "research_goal", "problem_statement", "proposed_work",
             "project", "abstract")
CLAIM_KEYS = ("claims", "novelty_claims", "contributions", "innovation",
              "innovations", "contributions_claimed", "novelty")
PREMISE_KEYS = ("premises", "constraints", "resources", "conditions",
                "requirements", "feasibility", "assumptions")

_COMPARE_RE = re.compile(
    r"(?:effect|impact|influence)\s+of\s+(.{3,80}?)\s+on\s+(.{3,80}?)(?:[.,;。；]|$)",
    re.I)
_WHETHER_RE = re.compile(
    r"whether\s+(.{3,120}?)\s+(improves?|reduces?|increases?|changes?|predicts?|"
    r"outperforms?|affects?|explains?|generalises?|generalizes?)\s+(.{3,120}?)(?:[.,;。；]|$)",
    re.I)
_COMPARED_RE = re.compile(
    r"(?:compared\s+(?:with|to)|relative\s+to|versus|vs\.?|than|against)\s+"
    r"([^.;,，。；]{3,90})", re.I)
_EXPECT_RE = re.compile(
    r"(?:we\s+(?:expect|predict|hypothesi[sz]e|anticipate|conjecture)|"
    r"expected\s+to|should\s+(?:show|improve|reduce|increase)|"
    r"aim(?:s)?\s+to\s+(?:show|test|demonstrate)|预期|假设|推测|应当|预期结果)"
    r"[^.;。；]{0,200}", re.I)
_FALSIFY_RE = re.compile(
    r"(?:falsif\w*|refut\w*|disconfirm\w*|would\s+be\s+rejected\s+if|"
    r"证伪|推翻|否证)[^.;。；]{0,240}", re.I)
_SCOPE_RE = re.compile(
    r"(?:scope|within|limited\s+to|focus(?:es)?\s+on|in\s+the\s+context\s+of|"
    r"范围|限定|聚焦|针对)[^.;。；]{0,200}", re.I)
_OPERATIONAL_RE = re.compile(
    r"(?:operationali[sz]\w*|measur\w*\s+(?:by|as|with)|quantif\w*|"
    r"指标|测量|量化|操作化)[^.;。；]{0,200}", re.I)


# ---------------------------------------------------------------------------
# Idea discovery
# ---------------------------------------------------------------------------

def _strings(node, path="$", out=None, depth=0):
    if out is None:
        out = []
    if depth > 12:
        return out
    if isinstance(node, str):
        s = one_line(node)
        if len(s) >= 25:
            out.append((path, s))
    elif isinstance(node, dict):
        for key, value in node.items():
            _strings(value, path + "/" + str(key), out, depth + 1)
    elif isinstance(node, list):
        for i, value in enumerate(node[:40]):
            _strings(value, path + "/%d" % i, out, depth + 1)
    return out


def _task_text(input_dir):
    if not input_dir:
        return ""
    path = __import__("os").path.join(input_dir, "task.md")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ""
    if len(text) > 40000:
        text = text[:40000]
    return text


def find_idea(case, spec=None, task_text=""):
    """Return (idea_text, source_pointer) using spec first, then case keys."""
    if spec:
        for key in ("research_idea", "idea", "question_statement"):
            value = spec.get(key)
            if isinstance(value, str) and len(value.strip()) >= 15:
                return one_line(value), "spec.json:" + key
    best = None
    for path, text in _strings(case):
        leaf = path.rsplit("/", 1)[-1].lower()
        score = 0
        if leaf in IDEA_KEYS:
            score += 10
        if any(k in leaf for k in ("idea", "proposal", "question", "hypothes",
                                   "novelty", "contribution", "objective")):
            score += 5
        if any(k in path.lower() for k in ("research", "study", "proposal")):
            score += 2
        if 40 <= len(text) <= 3000:
            score += 3
        elif len(text) > 3000:
            score -= 2
        if score and (best is None or score > best[0]):
            best = (score, text, path)
    if best:
        return best[1], best[2]
    # fall back to the longest case string that is not a contract
    candidates = [(len(t), t, p) for p, t in _strings(case)
                  if "contract" not in p.lower() and "schema" not in p.lower()]
    if candidates:
        candidates.sort(key=lambda x: (-x[0], x[2]))
        return candidates[0][1], candidates[0][2]
    # last resort: the task statement itself, when it carries the case question
    if task_text:
        blocks = [b.strip() for b in re.split(r"\n\s*\n", task_text) if b.strip()]
        best = None
        for block in blocks:
            low = block.lower()
            if any(k in low for k in ("skill.md", "/app/", "output_contract",
                                      "submission")):
                continue
            signal = ("?" in block or "？" in block or any(
                k in low for k in ("we propose", "we hypothes", "research question",
                                   "研究问题", "研究设想", "本课题")))
            if not signal:
                continue
            if best is None or len(block) > len(best):
                best = block
        if best:
            return one_line(best)[:2000], "task.md:case_question"
    return "", ""


# ---------------------------------------------------------------------------
# Question decomposition
# ---------------------------------------------------------------------------

def _first_match(regex, text):
    m = regex.search(text)
    if not m:
        return None
    return one_line(m.group(0)).strip(" .,;。；")


def _noun_phrase(text):
    """A deterministic subject candidate: the longest content-bearing clause."""
    clause = re.split(r"[.;。；!?！？]|\b(?:which|that|where|while|because)\b",
                      text, maxsplit=1)[0]
    clause = one_line(clause)
    if len(clause) > 180:
        words = clause.split()
        clause = " ".join(words[:28])
    return clause


def decompose_question(idea, corpus=None, spec=None):
    """Return the five components of a testable question plus explicit gaps."""
    spec_q = (spec or {}).get("question") or {}
    idea = one_line(idea or "")
    if spec_q.get("testable_question"):
        qtext = one_line(spec_q["testable_question"])
        parts = {k: spec_q.get(k) for k in
                 ("object", "variables", "comparison_baseline",
                  "expected_conclusion", "falsification_conditions",
                  "scope", "operationalisation")}
        missing = [k for k in ("object", "variables", "comparison_baseline",
                               "expected_conclusion",
                               "falsification_conditions")
                   if not parts.get(k)]
        return {
            "original_idea": idea,
            "testable_question": qtext,
            "object": parts.get("object"),
            "variables": _as_list(parts.get("variables")),
            "comparison_baseline": parts.get("comparison_baseline"),
            "expected_conclusion": parts.get("expected_conclusion"),
            "falsification_conditions": _as_list(
                parts.get("falsification_conditions")),
            "scope": parts.get("scope"),
            "operationalisation": _as_list(parts.get("operationalisation")),
            "components_missing": missing,
            "derivation": {k: "spec.json" for k in parts},
            "ambiguities": _ambiguities(parts),
            "status": "complete" if not missing else "partial",
        }

    sentences = [s for _, _, s in split_sentences(idea)] or [idea]
    subject = _noun_phrase(idea)
    variables = []
    baseline = None
    expected = None
    falsify = []
    scope = _first_match(_SCOPE_RE, idea)

    m = _COMPARE_RE.search(idea)
    if m:
        variables = [one_line(m.group(1)), one_line(m.group(2))]
    else:
        m2 = _WHETHER_RE.search(idea)
        if m2:
            variables = [one_line(m2.group(1)), one_line(m2.group(3))]
    if not variables:
        variables = _guess_variables(idea)

    m = _COMPARED_RE.search(idea)
    if m:
        baseline = one_line(m.group(1)).strip(" .,;。；")

    expected = _first_match(_EXPECT_RE, idea)
    if not expected:
        for sentence in sentences:
            if lexicon.has_cue(sentence, ("we show", "we find", "results show",
                                          "表明", "显示", "发现")):
                expected = one_line(sentence)[:400]
                break
    falsify = [one_line(x) for x in _FALSIFY_RE.findall(idea)]
    if not falsify and expected:
        falsify = [_derive_falsifier(expected)]
    operational = [one_line(x) for x in _OPERATIONAL_RE.findall(idea)]

    missing = []
    if not subject:
        missing.append("object")
    if not variables:
        missing.append("variables")
    if not baseline:
        missing.append("comparison_baseline")
    if not expected:
        missing.append("expected_conclusion")
    if not falsify:
        missing.append("falsification_conditions")

    if not idea:
        qtext = ""
    elif variables and baseline:
        qtext = ("Does %s change %s, relative to %s, under the scope stated "
                 "in the case?" % (variables[0], subject, baseline))
    elif variables:
        qtext = "Does %s change %s?" % (variables[0], subject)
    else:
        qtext = "Is the claim '%s' testable as stated?" % subject[:200]

    parts = {
        "object": subject,
        "variables": variables,
        "comparison_baseline": baseline,
        "expected_conclusion": expected,
        "falsification_conditions": falsify,
        "scope": scope,
        "operationalisation": operational,
    }
    return {
        "original_idea": idea,
        "testable_question": qtext,
        "object": subject or None,
        "variables": variables,
        "comparison_baseline": baseline,
        "expected_conclusion": expected,
        "falsification_conditions": falsify,
        "scope": scope,
        "operationalisation": operational,
        "components_missing": missing,
        "derivation": {
            "object": "case idea text (subject clause)",
            "variables": "case idea text (comparison/effect phrasing)"
                         if variables else "not found",
            "comparison_baseline": "case idea text (compared-with phrasing)"
                                   if baseline else "not found",
            "expected_conclusion": "case idea text (expectation cue)"
                                   if expected else "not found",
            "falsification_conditions":
                "case idea text (falsification cue)" if _FALSIFY_RE.search(idea)
                else ("engine-derived from the expected conclusion; must be "
                      "confirmed by the author" if falsify else "not found"),
        },
        "ambiguities": _ambiguities(parts),
        "status": "complete" if not missing else "partial",
    }


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [one_line(str(v)) for v in value if str(v).strip()]
    return [one_line(str(value))]


def _derive_falsifier(expected):
    low = expected.lower()
    if any(k in low for k in ("improve", "increase", "higher", "outperform",
                              "提升", "提高", "优于")):
        return ("The expected conclusion is falsified if the intervention does "
                "not outperform the declared baseline on the declared outcome.")
    if any(k in low for k in ("reduce", "lower", "decrease", "降低", "下降")):
        return ("The expected conclusion is falsified if the outcome is not "
                "lower than the declared baseline.")
    return ("The expected conclusion is falsified if the measured outcome shows "
            "no difference from the declared baseline, or the difference is "
            "smaller than the declared practical threshold.")


def _guess_variables(idea):
    dims = lexicon.tag_dimensions(idea)
    found = []
    for sentence in split_sentences(idea) if idea else []:
        for _, _, text in [sentence]:
            if lexicon.has_cue(text, ("effect", "impact", "influence",
                                      "correlat", "predict", "difference",
                                      "影响", "相关", "预测", "差异")):
                found.append(one_line(text)[:200])
                break
    if found:
        return found[:3]
    return []


def _ambiguities(parts):
    out = []
    if not parts.get("comparison_baseline"):
        out.append("No explicit comparison baseline: the increment cannot be "
                   "separated from 'better than nothing'.")
    if not parts.get("expected_conclusion"):
        out.append("No expected conclusion: the claim has no stated success "
                   "condition.")
    if not parts.get("falsification_conditions"):
        out.append("No falsification condition: any outcome can be narrated as "
                   "consistent with the idea.")
    if not parts.get("variables"):
        out.append("No measured variables: the idea cannot be operationalised "
                   "as stated.")
    if not parts.get("operationalisation"):
        out.append("No operationalisation (metric/instrument): measurement is "
                   "undefined in the case text.")
    return out


# ---------------------------------------------------------------------------
# Novelty claims
# ---------------------------------------------------------------------------

def _case_text_for_claims(case):
    """Return (blocks, explicit) for the case fields that hold claims.

    ``explicit`` is True when the case declares its own claim list
    (``claims`` / ``contributions`` / ``创新点`` ...).  Declared claims are used
    verbatim and are never filtered by a novelty-cue lexicon: whether a
    sentence "sounds novel" is not the case's contract, and dropping a declared
    claim silently substitutes the idea sentence for it.
    """
    explicit = []
    implicit = []
    for path, text in _strings(case):
        low = path.lower()
        segments = [seg for seg in low.split("/") if seg and not seg.isdigit()]
        if any(seg in CLAIM_KEYS for seg in segments):
            explicit.append((path, text))
        elif any(k in low for k in ("claim", "innovat", "novelty",
                                    "contribution", "idea", "proposal",
                                    "hypothes")):
            implicit.append((path, text))
    if explicit:
        return explicit, True
    return implicit, False


def extract_claims(case, spec, idea, corpus=None):
    """Return a list of claim dicts. Order is stable and ids are C1..Cn."""
    claims = []
    raw = []
    if spec and isinstance(spec.get("claims"), list):
        for idx, item in enumerate(spec["claims"]):
            if isinstance(item, str):
                raw.append(("spec.json:claims[%d]" % idx, item, None, None, None))
            elif isinstance(item, dict) and item.get("text"):
                raw.append(("spec.json:claims[%d]" % idx, item["text"],
                            item.get("type"), item.get("id"),
                            list(item.get("elements") or [])))
    if not raw:
        seen = set()
        blocks, declared = _case_text_for_claims(case)
        for path, block in blocks:
            for _, _, sentence in split_sentences(block):
                text = one_line(sentence)
                if len(text) < 25 or len(text) > 700:
                    continue
                if not declared and not lexicon.has_cue(
                        text, lexicon.NOVELTY_CUES):
                    continue
                key = text[:120].lower()
                if key in seen:
                    continue
                seen.add(key)
                raw.append((path, text, None, None, None))
    if not raw and idea:
        for _, _, sentence in split_sentences(idea)[:4]:
            text = one_line(sentence)
            if len(text) >= 25:
                raw.append(("case:research_idea", text, None, None, None))
                break
    for idx, (pointer, text, forced_type, forced_id,
              forced_elements) in enumerate(raw[:12], start=1):
        scores = lexicon.classify_contribution(text)
        ctype = forced_type or lexicon.dominant_contribution(scores)
        if ctype == "evaluation":
            ctype = "evaluation"
        claims.append({
            "claim_id": str(forced_id) if forced_id else "C%d" % idx,
            "text": one_line(text)[:700],
            "source_pointer": pointer,
            "type": ctype,
            "type_scores": scores,
            "dimensions": lexicon.tag_dimensions(text),
            "elements": (list(forced_elements) if forced_elements
                         else _claim_elements(text)),
            "absolute_language": bool(lexicon.has_cue(
                text.lower(), lexicon.ABSOLUTE_NOVELTY_PHRASES)),
            "absolute_cue": lexicon.has_cue(text.lower(),
                                            lexicon.ABSOLUTE_NOVELTY_PHRASES),
        })
    return claims


_GENERIC = set("""
novel new first propose proposed introduce introduced present presented
contribution contributions paper study work we our this that approach method
results show shows demonstrate demonstrate find finds provide provides
""".split())


def _claim_elements(text, limit=14):
    terms = []
    canonical_seen = set()
    for tok in tokens(text):
        if tok in _GENERIC or len(tok) < 3:
            continue
        if tok in canonical_seen:
            continue
        canonical_seen.add(tok)
        terms.append(tok)
        if len(terms) >= limit:
            break
    # drop an element that is only a substring of a longer element of the same
    # claim ("single" when "single-cell" is already listed)
    pruned = []
    for term in terms:
        if any(term != other and term in other and len(other) > len(term) + 2
               for other in terms):
            continue
        pruned.append(term)
    return pruned or terms


# ---------------------------------------------------------------------------
# Feasibility premises
# ---------------------------------------------------------------------------

def extract_premises(case, spec, idea):
    premises = []
    if spec and isinstance(spec.get("premises"), list):
        for idx, item in enumerate(spec["premises"], start=1):
            if isinstance(item, str):
                item = {"text": item}
            if not isinstance(item, dict) or not item.get("text"):
                continue
            premises.append({
                "premise_id": str(item.get("id") or "P%d" % idx),
                "category": item.get("category") or _premise_category(item["text"]),
                "text": one_line(item["text"])[:500],
                "declared_status": item.get("declared_status") or "unknown",
                "source_pointer": "spec.json:premises[%d]" % (idx - 1),
            })
        return premises
    seen = set()
    for path, block in _claim_source_blocks(case) + [("case:research_idea", idea)]:
        for _, _, sentence in split_sentences(block):
            text = one_line(sentence)
            if len(text) < 20 or len(text) > 500:
                continue
            cats = lexicon.tag_premises(text)
            if not cats:
                continue
            key = text[:100].lower()
            if key in seen:
                continue
            seen.add(key)
            status = "unknown"
            low = text.lower()
            if lexicon.has_cue(low, lexicon.AVAILABILITY_NEGATIVE):
                status = "unavailable"
            elif lexicon.has_cue(low, lexicon.AVAILABILITY_POSITIVE):
                status = "available"
            premises.append({
                "premise_id": "P%d" % (len(premises) + 1),
                "category": cats[0],
                "text": text[:500],
                "declared_status": status,
                "source_pointer": path,
            })
            if len(premises) >= 12:
                return premises
    return premises


def _claim_source_blocks(case):
    out = []
    for path, text in _strings(case):
        leaf = path.rsplit("/", 1)[-1].lower()
        if leaf in PREMISE_KEYS or any(k in leaf for k in
                                       ("constraint", "resource", "condition",
                                        "requirement", "feasib", "assumption",
                                        "budget", "timeline")):
            out.append((path, text))
    return out


def _premise_category(text):
    cats = lexicon.tag_premises(text)
    return cats[0] if cats else "other"


def search_plan(case, spec, idea, claims, question):
    if spec and isinstance(spec.get("search_plan"), dict):
        plan = dict(spec["search_plan"])
        plan.setdefault("queries", [])
        plan.setdefault("include", [])
        plan.setdefault("exclude", [])
        plan["source"] = "spec.json"
        return plan
    queries = []
    if idea:
        queries.append(one_line(idea)[:240])
    if question.get("testable_question"):
        queries.append(question["testable_question"][:240])
    for claim in claims[:5]:
        queries.append(claim["text"][:200])
    terms = content_terms(" ".join([idea or ""] + [c["text"] for c in claims]),
                          limit=24)
    if terms:
        queries.append(" OR ".join(terms[:12]))
    include = []
    for claim in claims[:3]:
        include.extend(claim.get("elements", [])[:3])
    return {
        "queries": queries[:8],
        "include": sorted(set(include))[:12],
        "exclude": [],
        "date_range": None,
        "languages": ["en", "zh"],
        "source": "engine-derived from the case idea and claims",
        "note": ("Offline retrieval over the supplied corpus only; this is not "
                 "a systematic database search and cannot establish global "
                 "novelty."),
    }
