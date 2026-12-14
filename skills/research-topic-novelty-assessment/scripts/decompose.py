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

# --- second-pass question decomposition -------------------------------------
# The first pass only recognises a few declarative phrasings ("effect of X on
# Y", "whether X improves Y", "compared with Z", "we expect ...").  A case
# that states its question **as a question** ("Does adding X improve Y over Z,
# and under which conditions?") states the same five components and is not
# recognised.  The second pass reads the interrogative form and falls back to
# the case's own claim sentences for the expectation, recording where each
# component came from.  It only fills components the first pass left empty.
_INTERROG_RE = re.compile(
    r"^\s*(?:does|do|can|could|will|would|is|are|should|whether|"
    r"是否|能否|可否)\s+(.{4,170}?)\s+"
    r"(improve[sd]?|reduce[sd]?|increase[sd]?|change[sd]?|predict[sd]?|"
    r"outperform[s]?|affect[s]?|explain[s]?|generalise[s]?|generalize[s]?|"
    r"yield[s]?|hold[s]?|lead[s]?\s+to|result[s]?\s+in|decouple[sd]?|"
    r"提升|提高|降低|改善|预测)\s+(.{4,240})$", re.I)
_BASELINE_PHRASE_RE = re.compile(
    r"(?:over|than|compared\s+(?:with|to)|relative\s+to|versus|vs\.?|"
    r"against|beyond|优于|相比(?:于)?)\s+([^.;,，。；]{3,90})", re.I)
_CLAIM_EXPECT_RE = re.compile(
    r"\b(improve[sd]?|reduce[sd]?|increase[sd]?|outperform[s]?|"
    r"generalise[s]?|generalize[s]?|predict[sd]?|lower[s]?|higher|better|worse|"
    r"is\s+required|are\s+required|must|should)\b", re.I)
# A comparative/evaluative claim states the expectation; a "we predict" clause is
# weaker evidence of one, so it is only used when no stronger claim exists.
_STRONG_EXPECT_RE = re.compile(
    r"\b(improve[sd]?|reduce[sd]?|increase[sd]?|outperform[s]?|"
    r"generalise[s]?|generalize[s]?|lower[s]?|higher|better|worse|"
    r"is\s+required|are\s+required)\b", re.I)
_METRIC_CUES = (
    "spearman", "pearson", "correlation", "相关系数", "mean absolute error",
    "root-mean-square", "rmse", "mae", "auc", "roc", "f1", "f1-score",
    "accuracy", "precision", "recall", "calibration", "perplexity", "r2",
    "ranking", "排序", "误差", "准确率", "召回率", "精确率", "ngd",
    "success rate", "pass@", "coverage", "latency", "throughput")
_SCOPE_TAIL_RE = re.compile(
    r"[,;，；]\s*(?:and\s+)?(?:under\s+which|under\s+what|and\s+under|"
    r"in\s+which\s+conditions|under\s+the\s+conditions|以及在什么|在何种).*$",
    re.I)


def _trim_scope_tail(text):
    """Drop a trailing "and under which ... conditions" clause from an object."""
    text = _SCOPE_TAIL_RE.sub("", text or "")
    return text.strip(" .,;，。；")


def _is_interrogative(text):
    """True when the case writes its own question as a question."""
    text = (text or "").strip()
    if not text:
        return False
    if re.search(r"[?？]\s*$", text):
        return True
    return bool(re.match(
        r"^\s*(?:does|do|can|could|will|would|is|are|should|whether|"
        r"是否|能否|可否)\b", text, re.I))


def _metric_cues(text):
    low = (text or "").lower()
    out = []
    for cue in _METRIC_CUES:
        if cue in low and cue not in out:
            out.append(cue)
    return out[:6]


def _question_second_pass(idea, claims=None, case=None):
    """Interrogative + claim-anchored reading of the five components.

    Returns ``(parts, derivation)`` with only the components a deterministic
    reading of the case text supports.  Nothing is invented: the expectation is
    only taken from a sentence the case itself writes as a claim, and the
    derivation records which sentence supplied it.
    """
    idea = one_line(idea or "")
    parts = {}
    derivation = {}
    text = idea
    interrogative = bool(re.match(
        r"^\s*(?:does|do|can|could|will|would|is|are|should|whether|"
        r"是否|能否|可否)\b", idea, re.I)) or bool(re.search(r"[?？]\s*$", idea))

    m = _INTERROG_RE.match(idea)
    intervention = outcome = None
    if m:
        intervention = _trim_scope_tail(one_line(m.group(1)))
        outcome = _trim_scope_tail(one_line(m.group(3)))
    elif interrogative:
        # "Can X under condition Y ..." without a recognised verb: keep the
        # question as the object, do not fabricate variables.
        intervention = None

    baseline = None
    b = _BASELINE_PHRASE_RE.search(idea)
    if b:
        baseline = one_line(b.group(1)).strip(" .,;。；")

    expected = None
    expected_src = None
    claim_list = [c for c in (claims or []) if isinstance(c, dict)]
    strong = [c for c in claim_list if _STRONG_EXPECT_RE.search(
        one_line(c.get("text") or ""))]
    ordered = strong + [c for c in claim_list if c not in strong]
    for claim in ordered:
        ctext = one_line(claim.get("text") or "")
        if not ctext:
            continue
        if not _CLAIM_EXPECT_RE.search(ctext):
            continue
        if baseline is None:
            cb = _BASELINE_PHRASE_RE.search(ctext)
            if cb:
                baseline = one_line(cb.group(1)).strip(" .,;。；")
                parts["comparison_baseline"] = baseline
                derivation["comparison_baseline"] = (
                    "case claim %s (compared-with phrasing in the claim text)"
                    % claim.get("claim_id"))
        if expected is None:
            expected = ctext[:400]
            expected_src = claim.get("claim_id")

    if intervention and outcome:
        parts["variables"] = [intervention, outcome]
        # the research object of an interrogative is the phenomenon studied
        # (the outcome clause), which is what the corpus must be about
        parts["object"] = outcome
        derivation["object"] = ("case question text (interrogative: outcome "
                                "clause)")
        derivation["variables"] = ("case question text (interrogative: "
                                   "intervention / outcome clause)")
    if baseline and "comparison_baseline" not in parts:
        parts["comparison_baseline"] = baseline
        derivation["comparison_baseline"] = (
            "case question text (compared-with phrasing)"
            if b else "case claim text (compared-with phrasing)")
    if expected:
        parts["expected_conclusion"] = expected
        derivation["expected_conclusion"] = (
            "case claim %s (case-stated expectation)" % expected_src)
    metrics = _metric_cues(idea)
    if not metrics:
        metrics = _metric_cues(" ".join(
            one_line(c.get("text") or "") for c in claim_list))
    if metrics:
        parts["operationalisation"] = metrics
        derivation["operationalisation"] = (
            "case text (metric cue in the question or a claim)")
    return parts, derivation

_OPERATIONAL_RE = re.compile(
    r"(?:operationali[sz]\w*|measur\w*\s+(?:by|as|with)|quantif\w*|"
    r"指标|测量|量化|操作化)[^.;。；]{0,200}", re.I)


# ---------------------------------------------------------------------------
# Idea discovery
# ---------------------------------------------------------------------------

def _long_enough(text, latin_min=25, cjk_min=6):
    """Length test that does not silently drop CJK statements.

    A Chinese sentence carries the same content in far fewer characters, so the
    Latin 25-character floor would discard every short Chinese precondition or
    claim.  A string is long enough when it has at least ``cjk_min`` CJK
    characters and ten characters in total, or ``latin_min`` characters.
    """
    text = text or ""
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if cjk >= cjk_min:
        return True
    return len(text) >= latin_min


def _strings(node, path="$", out=None, depth=0):
    if out is None:
        out = []
    if depth > 12:
        return out
    if isinstance(node, str):
        s = one_line(node)
        if _long_enough(s):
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


def decompose_question(idea, corpus=None, spec=None, claims=None):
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

    # second pass: interrogative question + claim-anchored expectation.  Only
    # components the first pass could not read are filled, and the derivation
    # records which case sentence supplied each one.
    fb, fb_derivation = _question_second_pass(idea, claims, corpus.get("case")
                                             if isinstance(corpus, dict) else None)
    derivation_variables = derivation_baseline = derivation_expected = None
    fb_object = fb.get("object")
    if not variables and fb.get("variables"):
        variables = fb["variables"]
        derivation_variables = fb_derivation.get("variables")
    if not baseline and fb.get("comparison_baseline"):
        baseline = fb["comparison_baseline"]
        derivation_baseline = fb_derivation.get("comparison_baseline")
    if not expected and fb.get("expected_conclusion"):
        expected = fb["expected_conclusion"]
        derivation_expected = fb_derivation.get("expected_conclusion")
    if not operational and fb.get("operationalisation"):
        operational = fb["operationalisation"]
    if not falsify and expected:
        falsify = [_derive_falsifier(expected)]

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
    elif _is_interrogative(idea):
        # the case already writes its question as a question: keep it verbatim
        qtext = idea if len(idea) <= 600 else idea[:600]
    elif variables and baseline:
        qtext = ("Does %s change %s, relative to %s, under the scope stated "
                 "in the case?" % (variables[0], subject, baseline))
    elif variables:
        qtext = "Does %s change %s?" % (variables[0], subject)
    else:
        qtext = "Is the claim '%s' testable as stated?" % subject[:200]

    parts = {
        "object": fb_object or subject,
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
        "object": fb_object or subject or None,
        "variables": variables,
        "comparison_baseline": baseline,
        "expected_conclusion": expected,
        "falsification_conditions": falsify,
        "scope": scope,
        "operationalisation": operational,
        "components_missing": missing,
        "derivation": {
            "object": (fb_derivation.get("object") or
                       "case idea text (subject clause)"),
            "variables": (derivation_variables or
                          ("case idea text (comparison/effect phrasing)"
                           if variables else "not found")),
            "comparison_baseline": (derivation_baseline or
                                    ("case idea text (compared-with phrasing)"
                                     if baseline else "not found")),
            "expected_conclusion": (derivation_expected or
                                    ("case idea text (expectation cue)"
                                     if expected else "not found")),
            "falsification_conditions":
                "case idea text (falsification cue)" if _FALSIFY_RE.search(idea)
                else (("engine-derived from %s; must be confirmed by the "
                       "author" % derivation_expected) if (falsify and
                                                          derivation_expected)
                      else ("engine-derived from the expected conclusion; "
                            "must be confirmed by the author" if falsify
                            else "not found")),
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
        idea_block = path == "case:research_idea"
        for _, _, sentence in split_sentences(block):
            text = one_line(sentence)
            if not _long_enough(text, latin_min=20, cjk_min=6) or \
                    len(text) > 500:
                continue
            # a question is not a precondition: "... and under which docking,
            # data and compute conditions?" names the conditions to check, it
            # does not state one
            if _is_interrogative(text):
                continue
            cats = lexicon.tag_premises(text)
            key_cat = _premise_category_from_key(path)
            # the idea block has no key that declares it a capability list, so a
            # sentence from it is a precondition only when it explicitly claims
            # or denies availability; otherwise the brief's own question would
            # be reported as an unmet feasibility premise
            if idea_block and key_cat is None and not lexicon.has_cue(
                    text.lower(), lexicon.AVAILABILITY_POSITIVE) and not \
                    lexicon.has_cue(text.lower(), lexicon.AVAILABILITY_NEGATIVE):
                continue
            if not cats and not key_cat:
                continue
            if not cats:
                cats = [key_cat]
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


_PREMISE_KEY_HINTS = ("constraint", "resource", "condition", "requirement",
                      "feasib", "assumption", "budget", "timeline", "schedule",
                      "team", "compute")

# Keys under which a case states what it wants assessed rather than what it has.
_NON_PREMISE_KEYS = ("research_question", "question", "questions", "proposal",
                     "claims", "claim", "idea", "research_idea", "hypothesis",
                     "novelty", "contribution", "innovation", "objective",
                     "objectives", "title", "abstract")

# A case that groups its constraints by name (``constraints: {data: ...,
# compute: ..., time_window: ..., personnel: ...}``) declares the same five
# premise types the brief asks to be checked.  The case's own key is used as the
# category label when the sentence carries no recognised cue, so a declared
# precondition is not silently dropped.
_PREMISE_KEY_CATEGORY = {
    "data": "data", "dataset": "data", "datasets": "data", "corpus": "data",
    "samples": "data", "compute": "compute", "gpu": "compute",
    "hardware": "compute", "cluster": "compute",
    "experimental_conditions": "instrument", "experiment": "instrument",
    "instrument": "instrument", "equipment": "instrument", "wet_lab": "instrument",
    "time_window": "time", "timeline": "time", "duration": "time",
    "schedule": "time", "time": "time",
    "personnel": "personnel", "team": "personnel", "staff": "personnel",
    "expertise": "personnel",
    "access": "access", "permissions": "access", "permission": "access",
    "assumptions": "assumption", "assumption": "assumption",
    # Chinese constraint keys (数据/算力/时间/人员/假设)
    "数据": "data", "数据集": "data", "语料": "data",
    "算力": "compute", "计算资源": "compute", "硬件": "compute",
    "实验条件": "instrument", "设备": "instrument", "仪器": "instrument",
    "时间": "time", "时间窗": "time", "周期": "time", "工期": "time",
    "人员": "personnel", "团队": "personnel", "人力": "personnel",
    "权限": "access", "访问": "access",
    "假设": "assumption", "假定": "assumption",
}


def _claim_source_blocks(case):
    out = []
    for path, text in _strings(case):
        leaf = path.rsplit("/", 1)[-1].lower()
        segments = [seg.lower() for seg in path.split("/") if seg and
                    not seg.isdigit()]
        # the case's own question/proposal/claims are the object of assessment,
        # never a stated precondition, even when they mention data or compute
        if any(seg in _NON_PREMISE_KEYS for seg in segments):
            continue
        hit = (leaf in PREMISE_KEYS or
               any(k in leaf for k in _PREMISE_KEY_HINTS) or
               any(seg in PREMISE_KEYS or any(k in seg for k in _PREMISE_KEY_HINTS)
                   for seg in segments[:-1]))
        if hit:
            out.append((path, text))
    return out


def _premise_category_from_key(path):
    for segment in reversed([seg.lower() for seg in path.split("/")
                             if seg and not seg.isdigit()]):
        if segment in _PREMISE_KEY_CATEGORY:
            return _PREMISE_KEY_CATEGORY[segment]
        for key, cat in _PREMISE_KEY_CATEGORY.items():
            if key in segment:
                return cat
    return None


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
        plan.setdefault(
            "query_provenance",
            [_provenance_row(q, "spec.json:search_plan", None, None)
             for q in plan["queries"] if isinstance(q, str)])
        return plan
    plan = _engine_search_plan(idea, claims, question)
    protocol, protocol_path = declared_protocol(case)
    if protocol:
        return _apply_declared_protocol(plan, protocol, protocol_path)
    return plan


def _provenance_row(query, origin, pointer, target_claim):
    return {"query": query, "origin": origin, "pointer": pointer,
            "target_claim": target_claim}


def _engine_search_plan(idea, claims, question):
    queries = []
    provenance = []
    if idea:
        queries.append(one_line(idea)[:240])
        provenance.append(_provenance_row(queries[-1],
                                          "engine:research_idea",
                                          "$/research_idea", None))
    if question.get("testable_question"):
        queries.append(question["testable_question"][:240])
        provenance.append(_provenance_row(queries[-1],
                                          "engine:testable_question",
                                          "$/research_question", None))
    for claim in claims[:5]:
        queries.append(claim["text"][:200])
        provenance.append(_provenance_row(queries[-1], "engine:claim",
                                          "$/claims", claim.get("claim_id")))
    terms = content_terms(" ".join([idea or ""] + [c["text"] for c in claims]),
                          limit=24)
    if terms:
        queries.append(" OR ".join(terms[:12]))
        provenance.append(_provenance_row(queries[-1],
                                          "engine:expansion_terms", None, None))
    include = []
    for claim in claims[:3]:
        include.extend(claim.get("elements", [])[:3])
    return {
        "queries": queries[:8],
        "query_provenance": provenance[:8],
        "include": sorted(set(include))[:12],
        "exclude": [],
        "date_range": None,
        "languages": ["en", "zh"],
        "source": "engine-derived from the case idea and claims",
        "note": ("Offline retrieval over the supplied corpus only; this is not "
                 "a systematic database search and cannot establish global "
                 "novelty."),
    }


# --- case-declared search / screening protocol ------------------------------
# A case may state the protocol the reviewer is expected to follow: the search
# strings, the databases, the date range, the languages and the include/exclude
# criteria.  That protocol is an input, not decoration: it is carried into
# ``prior_art.search_plan`` verbatim, the engine's own retrieval terms are kept
# as an augmentation, and the screening table maps each source onto the declared
# criteria.  A case without a protocol is unaffected.
PROTOCOL_KEYS = ("search_protocol", "screening_protocol", "protocol",
                 "search_plan", "retrieval_protocol", "search_strategy",
                 "review_protocol", "systematic_review_protocol",
                 "检索方案", "筛选方案", "纳排标准")
_PROTOCOL_QUERY_KEYS = ("search_strings", "queries", "search_queries",
                        "search_terms", "strings", "syntax", "检索式")
_PROTOCOL_INCLUDE_KEYS = ("inclusion_criteria", "include", "inclusion",
                          "include_criteria", "纳入标准", "纳入条件")
_PROTOCOL_EXCLUDE_KEYS = ("exclusion_criteria", "exclude", "exclusion",
                          "exclude_criteria", "排除标准", "排除条件")
_PROTOCOL_DATE_KEYS = ("date_range", "years", "period", "publication_years",
                       "年份范围")
_PROTOCOL_LANG_KEYS = ("languages", "language", "语言")
_PROTOCOL_DB_KEYS = ("databases", "sources_searched", "databases_searched",
                     "数据库")
_PROTOCOL_STAGE_KEYS = ("screening_stages", "stages", "phases", "筛选阶段")


def _protocol_value(protocol, keys):
    for key in keys:
        for actual in protocol:
            if str(actual).lower() == key:
                value = protocol[actual]
                if isinstance(value, str):
                    return [one_line(value)]
                if isinstance(value, list):
                    out = []
                    for item in value:
                        text = one_line(item if isinstance(item, str) else
                                        (item.get("text") or item.get("name") or
                                         item.get("criterion") or ""
                                         if isinstance(item, dict) else str(item)))
                        if text:
                            out.append(text)
                    return out
                if isinstance(value, dict):
                    out = []
                    for k, v in value.items():
                        text = one_line(v if isinstance(v, str) else str(v))
                        if text:
                            out.append(text if k in text else "%s: %s" % (k, text))
                    return out
                if isinstance(value, (int, float)):
                    return [str(value)]
    return []


def declared_protocol(case):
    """Best case-declared search/screening protocol, with its JSON pointer."""
    best = None

    def score(protocol):
        hits = 0
        for keys in (_PROTOCOL_QUERY_KEYS, _PROTOCOL_INCLUDE_KEYS,
                     _PROTOCOL_EXCLUDE_KEYS, _PROTOCOL_DATE_KEYS,
                     _PROTOCOL_LANG_KEYS, _PROTOCOL_DB_KEYS,
                     _PROTOCOL_STAGE_KEYS):
            if _protocol_value(protocol, keys):
                hits += 1
        return hits

    def walk(node, path, depth=0):
        nonlocal best
        if depth > 8:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                low = str(key).lower()
                if low in PROTOCOL_KEYS and isinstance(value, dict):
                    hits = score(value)
                    if hits >= 2 and (best is None or hits > best[0]):
                        best = (hits, value, path + "/" + str(key))
                walk(value, path + "/" + str(key), depth + 1)
        elif isinstance(node, list):
            for i, value in enumerate(node[:40]):
                walk(value, path + "/%d" % i, depth + 1)

    walk(case if isinstance(case, dict) else {}, "$")
    if not best:
        return None, None
    return best[1], best[2]


def _apply_declared_protocol(plan, protocol, protocol_path):
    queries = _protocol_value(protocol, _PROTOCOL_QUERY_KEYS)
    include = _protocol_value(protocol, _PROTOCOL_INCLUDE_KEYS)
    exclude = _protocol_value(protocol, _PROTOCOL_EXCLUDE_KEYS)
    dates = _protocol_value(protocol, _PROTOCOL_DATE_KEYS)
    langs = _protocol_value(protocol, _PROTOCOL_LANG_KEYS)
    dbs = _protocol_value(protocol, _PROTOCOL_DB_KEYS)
    stages = _protocol_value(protocol, _PROTOCOL_STAGE_KEYS)
    merged = dict(plan)
    if queries:
        merged["queries"] = queries[:12]
    if include:
        merged["include"] = include[:20]
    if exclude:
        merged["exclude"] = exclude[:20]
    if dates:
        merged["date_range"] = dates[0] if len(dates) == 1 else dates
    if langs:
        merged["languages"] = langs
    if dbs:
        merged["databases"] = dbs
    if stages:
        merged["screening_stages"] = stages
    merged["declared"] = protocol
    merged["declared_path"] = protocol_path
    merged["protocol_mode"] = str(
        next((v for k, v in protocol.items()
              if str(k).lower() in ("mode", "type", "design")), "prospective"))
    merged["source"] = ("case-declared protocol (queries, criteria, date range, "
                        "languages) + engine-derived retrieval terms")
    merged["applied"] = {
        "queries": "case-declared" if queries else "engine-derived",
        "include": "case-declared" if include else "engine-derived",
        "exclude": "case-declared" if exclude else "none declared",
        "date_range": dates[0] if dates else "none declared",
    }
    # Provenance: every applied query names where it came from, so the search
    # trace is independently re-checkable rather than a bare string list.
    provenance = []
    for query in merged.get("queries", []):
        if not isinstance(query, str):
            continue
        if query in [q for q in (queries or []) if isinstance(q, str)] and queries:
            row = _provenance_row(query, "declared:search_protocol",
                                  protocol_path, None)
        else:
            prior = next((p for p in plan.get("query_provenance", [])
                          if p.get("query") == query), None)
            row = (dict(prior) if prior else
                   _provenance_row(query, "engine:augmentation",
                                   protocol_path, None))
        provenance.append(row)
    merged["query_provenance"] = provenance
    merged["note"] = (
        "Offline retrieval over the supplied corpus only. The declared "
        "protocol is applied to this corpus; it is not a systematic database "
        "search and cannot establish global novelty.")
    return merged
