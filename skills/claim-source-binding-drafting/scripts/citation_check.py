#!/usr/bin/env python3
"""Claim <-> citation binding check.

  python3 scripts/citation_check.py --ledger /app/work/ledger.json --draft /app/work/draft.md

For every citation marker in the draft this script resolves it against the
ledger's `citations[]` entries and answers the statement's "引得对" question:

* the marker resolves to a bibliography entry, or it does not;
* for author-year markers the printed authors / year agree with the entry;
* the citation supports the sentence it sits in (`bound`) or does not
  (`decorative` -> `citation_unbound`); when only a title/abstract/entry-level
  record exists we abstain (`unverifiable`, graded `A2_verbatim_insufficient`);
* a sentence carrying more than `overcitation_marker_count` markers is reported
  as `advisory` over-citation.

Advisory only: always exits 0. No threshold blocks a valid input.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P  # noqa: E402

ATTRIBUTION_CUES = ["已有研究", "既往研究", "据报道", "文献", "综述", "前人", "已有报道",
                    "previous studies", "reported", "earlier work", "prior work", "in the literature",
                    "according to"]


_ABBREV_END = re.compile(
    r"(?:\bet\s+al|\be\.g|\bi\.e|\bfig|\beq|\bvs|\bno|\bdr|\bmr|\bmrs|\bms|\bprof)$",
    re.IGNORECASE)
_INITIAL_END = re.compile(r"(?:^|[^A-Za-z])[A-Z]$")
_REF_ENTRY_PREFIX = re.compile(r"^\s*(?:\[\d+\]|【\d+】)\s+")


def _period_is_boundary(text: str, idx: int) -> bool:
    if idx + 1 < len(text) and not text[idx + 1].isspace():
        return False
    before = text[max(0, idx - 12):idx]
    return not (_ABBREV_END.search(before) or _INITIAL_END.search(before))


def _sentence_bounds(text: str) -> list[tuple[int, int]]:
    bounds: list[tuple[int, int]] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in "。！？!?\n;；" or (ch == "." and _period_is_boundary(text, i)):
            bounds.append((start, i + 1))
            start = i + 1
    if start < len(text):
        bounds.append((start, len(text)))
    return bounds


def sentence_span(text: str, pos: int) -> tuple[int, int, str]:
    text = text or ""
    for start, end in _sentence_bounds(text):
        if start <= pos < end:
            return start, end, P.norm_ws(text[start:end])
    return 0, len(text), P.norm_ws(text)


def _reference_entry_marker(text: str, pos: int) -> bool:
    line_start = text.rfind("\n", 0, pos) + 1
    if text[line_start:pos].strip():
        return False
    line_end = text.find("\n", pos)
    if line_end == -1:
        line_end = len(text)
    line = text[pos:line_end]
    if not _REF_ENTRY_PREFIX.match(line):
        return False
    # A year in a sentence is not a bibliography heading.
    context = text[:line_start].splitlines()
    for previous in reversed(context):
        label = previous.strip().lstrip('#').strip().rstrip(':：').casefold()
        if label in {'references','bibliography','参考文献','引用文献'}:
            return True
        if previous.lstrip().startswith('#'):
            break
    return bool(re.search(r'(?i)\bdoi\s*:\s*10\.\d{4,9}/', line)
                and re.search(r'\((?:19|20)\d{2}[a-z]?\)\.',line))


def prose_citation_markers(text: str, policy: dict) -> list[dict]:
    return [m for m in P.citation_markers(text or "", policy)
            if not _reference_entry_marker(text or "", m["start"])]


def resolve_marker(marker: dict, ledger: dict) -> list[dict]:
    entries = ledger.get("citations", [])
    text = marker["marker"]
    if marker["kind"] in {"citation_bracket", "citation_numeric_bracket_full"}:
        nums = [int(n) for n in re.findall(r"\d+", text)]
        wanted: list[int] = []
        for chunk in re.findall(r"\d+(?:[-,–—]\d+)*", text):
            parts = re.split(r"[-,–—]", chunk)
            if len(parts) >= 2:
                try:
                    lo, hi = int(parts[0]), int(parts[1])
                    wanted.extend(range(lo, hi + 1))
                except ValueError:
                    pass
            else:
                wanted.append(int(parts[0]))
        wanted = wanted or nums
        return [e for e in entries if e.get("marker_number") in wanted and len(wanted) <= 12]
    year = None
    ym = re.search(r"(?:19|20)\d{2}", text)
    if ym:
        year = ym.group(0)
    surname = re.findall(r"[A-Z][A-Za-z\u00C0-\u024F'\-]{1,}", text)
    surname = [s for s in surname if s.lower() not in {"ci", "et", "al"}]
    out = []
    for e in entries:
        if year and (e.get("year") or "")[:4] != year:
            continue
        if surname and not any(s.lower() in (e.get("authors_raw") or "").lower() for s in surname):
            continue
        out.append(e)
    return out


def audit(draft: str, ledger: dict, policy: dict) -> list[dict]:
    findings: list[dict] = []
    th = policy.get("thresholds", {})
    overlap_min = th.get("locator_overlap_min", 2)
    over_count = th.get("overcitation_marker_count", 3)
    entries = ledger.get("citations", [])
    markers = prose_citation_markers(draft or "", policy)

    by_sentence: dict[tuple[int, int], list[dict]] = {}
    spans = _sentence_bounds(draft or '')
    cursor = 0
    for m in sorted(markers, key=lambda x: x['start']):
        while cursor+1 < len(spans) and spans[cursor][1] <= m['start']:
            cursor += 1
        key = spans[cursor]
        by_sentence.setdefault(key, []).append(m)

    for (lo, hi), group in by_sentence.items():
        sent = P.norm_ws(draft[lo:hi])
        claim_role = P.claim_role_of(sent, ledger)
        if len(group) > over_count:
            findings.append({
                "check": "C05", "finding_type": "advisory",
                "severity": P.severity_of("advisory", claim_role, policy),
                "criticality": P.criticality_for(claim_role, policy),
                "criticality_basis": f"claim_role={claim_role or 'none'}",
                "quote": sent[:180],
                "basis": {"field": "citation.marker_count", "value": len(group),
                          "limit": f"overcitation_marker_count={over_count}"},
                "reason_zh": "同一句挂的引用标记超过公开阈值，易被读成装饰性堆叠；请说明每条引用各支撑哪一部分",
            })
        for m in group:
            resolved = resolve_marker(m, ledger)
            if not entries:
                findings.append({
                    "check": "C01", "finding_type": "pending_recheck",
                    "severity": None, "severity_confirmed": False,
                    "criticality": P.criticality_for(claim_role, policy),
                    "criticality_basis": f"claim_role={claim_role or 'none'}",
                    "quote": sent[:180], "citation": m["marker"],
                    "abstain_grade": "A2_verbatim_insufficient",
                    "basis": {"field": "ledger.citations", "value": 0,
                              "limit": "至少需要 1 条文献条目才能判定支持关系"},
                    "reason_zh": "材料没有给出文献条目，无法判断该引用是否支撑本句；按 A2 弃权",
                })
                continue
            if not resolved:
                findings.append({
                    "check": "C02", "finding_type": "citation_mismatch",
                    "severity": P.severity_of("citation_mismatch", claim_role, policy),
                    "criticality": P.criticality_for(claim_role, policy),
                    "criticality_basis": f"claim_role={claim_role or 'none'}",
                    "quote": sent[:180], "citation": m["marker"],
                    "basis": {"field": "citation.marker", "value": m["marker"],
                              "limit": f"账本条目标记 {[e.get('marker') for e in entries][:10]}"},
                    "reason_zh": "正文引用标记在参考文献条目中找不到对应条目（错配）",
                })
                continue
            for e in resolved:
                if m["kind"] == "citation_author_year":
                    printed_year = re.search(r"(?:19|20)\d{2}", m["marker"])
                    if printed_year and (e.get("year") or "")[:4] != printed_year.group(0):
                        findings.append({
                            "check": "C03", "finding_type": "citation_mismatch",
                            "severity": P.severity_of("citation_mismatch", claim_role, policy),
                            "criticality": P.criticality_for(claim_role, policy),
                            "criticality_basis": f"claim_role={claim_role or 'none'}",
                            "quote": sent[:180], "citation": m["marker"],
                            "basis": {"field": "citation.year", "value": printed_year.group(0),
                                      "limit": f"条目年份 {e.get('year')}"},
                            "reason_zh": "正文印的年份与文献条目不一致",
                        })
                sent_tokens = P.tokens_for_overlap(sent)
                entry_tokens = P.tokens_for_overlap(
                    f"{e.get('title', '')} {e.get('journal', '')} {e.get('authors_raw', '')}")
                overlap = len(sent_tokens & entry_tokens)
                if overlap >= overlap_min or P.has_any(sent, ATTRIBUTION_CUES):
                    findings.append({
                        "check": "C04", "finding_type": "checked_pass",
                        "severity": None, "criticality": P.criticality_for(claim_role, policy),
                        "criticality_basis": f"claim_role={claim_role or 'none'}",
                        "quote": sent[:180], "citation": m["marker"], "citation_kind": "supporting",
                        "overlap": overlap,
                        "basis": {"field": "citation.support", "value": overlap,
                                  "limit": f"locator_overlap_min={overlap_min} 或归属线索词"},
                        "reason_zh": "引用与所支撑句有可核对的对应（词元重叠或归属线索）",
                    })
                else:
                    findings.append({
                        "check": "C04", "finding_type": "citation_unbound",
                        "severity": P.severity_of("citation_unbound", claim_role, policy),
                        "criticality": P.criticality_for(claim_role, policy),
                        "criticality_basis": f"claim_role={claim_role or 'none'}",
                        "quote": sent[:180], "citation": m["marker"], "citation_kind": "decorative",
                        "overlap": overlap,
                        "basis": {"field": "citation.support", "value": overlap,
                                  "limit": f"locator_overlap_min={overlap_min} 且无归属线索词"},
                        "reason_zh": "该引用与所在句既无词元对应也无归属线索；按装饰性引用报告",
                    })
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Claim<->citation binding check (advisory).")
    ap.add_argument("--ledger")
    ap.add_argument("--draft")
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    ledger = P.load_json(pathlib.Path(args.ledger)) if args.ledger else {}
    draft = P.read_text(pathlib.Path(args.draft)) if args.draft else ""
    findings = audit(draft, ledger, policy)
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["finding_type"]] = counts.get(f["finding_type"], 0) + 1
    payload = {"schema": "citation-binding-report/v1",
               "markers": len(prose_citation_markers(draft, policy)),
               "entries": len(ledger.get("citations", [])),
               "counts": counts, "findings": findings,
               "verdict": "review" if any(f["finding_type"] in
                                          {"citation_unbound", "citation_mismatch", "advisory"}
                                          for f in findings) else "clean",
               "advisory_note_zh": "本报告是建议层，退出码恒 0；unverifiable 按 A2 分级弃权，不是错误。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"citation_check: markers={payload['markers']} entries={payload['entries']} counts={counts}")
    return 0


if __name__ == "__main__":
    main()
