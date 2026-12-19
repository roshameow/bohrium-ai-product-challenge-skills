#!/usr/bin/env python3
"""Argument-chain extraction: claim <- warrant <- premise <- evidence.

Walks the supplied text sentence by sentence and

  1. tags each sentence with the chain node types it carries (policy `chain.node_types`),
  2. classifies the *voice* of the sentence (author claim / cited view / assumed
     scenario / quoted material / hypothetical) so that a later finding can never
     be pinned on the author for something they merely reported (policy rule A11),
  3. for every claim links the nearest upstream warrant / premise / evidence inside
     the same section and records which link is missing (policy `chain.link_rules`),
  4. flags near-duplicate premise/claim pairs whose content overlap exceeds
     `circular_overlap_min` with no independent evidence marker in between (F02).

Every node keeps the verbatim sentence and its locator, so a finding can cite the
chain step that is missing. Advisory: exits 0, never refuses.

Usage:
  python3 scripts/chain_extract.py --text /app/work/material.md --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
POLICY_PATH = HERE.parent / "resources" / "argument-review-policy.json"
SENT_SPLIT = re.compile(r"(?<=[。；！？\n])")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$", re.M)


def load_policy(path: pathlib.Path | str = POLICY_PATH) -> dict:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return {}


def _toks(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"[A-Za-z][A-Za-z\-]{2,}", text or ""):
        out.add(m.group(0).lower())
    for m in re.finditer(r"[\u4e00-\u9fff]{2,}", text or ""):
        seg = m.group(0)
        for i in range(len(seg) - 1):
            out.add(seg[i:i + 2])
    return out


def sections_of(text: str) -> list[dict]:
    marks = [(m.start(), m.group(2).strip()) for m in HEADING.finditer(text)]
    if not marks:
        return [{"heading": "", "locator": "document", "start": 0, "end": len(text),
                 "text": text}]
    out = []
    for i, (pos, head) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        out.append({"heading": head, "locator": f"§{head}", "start": pos, "end": end,
                    "text": text[pos:end]})
    return out


def sentences(section: dict, offset: int = 0) -> list[dict]:
    out = []
    cursor = 0
    for chunk in SENT_SPLIT.split(section["text"]):
        if not chunk.strip():
            cursor += len(chunk)
            continue
        pos = section["text"].find(chunk, cursor)
        cursor = pos + len(chunk)
        s = chunk.strip()
        if len(s) < 4 or s.startswith("#"):
            continue
        out.append({"text": s, "locator": section["locator"], "heading": section["heading"],
                    "char_offset": offset + section["start"] + max(pos, 0)})
    return out


def classify_voice(sentence: str, voice_guard: dict) -> str:
    for v in voice_guard.get("voices", []):
        for cue in v.get("cues", []):
            try:
                if re.search(cue, sentence):
                    return v["voice_id"]
            except re.error:
                continue
    return "author_claim"


def tag_nodes(sentence: str, node_types: list[dict]) -> list[str]:
    found = []
    for node in node_types:
        for cue in node.get("cues", []):
            try:
                if re.search(cue, sentence):
                    found.append(node["node_id"])
                    break
            except re.error:
                continue
    return found


def extract(text: str, pol: dict) -> dict:
    chain_cfg = pol.get("chain", {})
    node_types = chain_cfg.get("node_types", [])
    voice_guard = pol.get("voice_guard", {})
    th = pol.get("thresholds", {})
    circ_min = float(th.get("circular_overlap_min", 0.55))
    evidence_rx = None
    for n in node_types:
        if n["node_id"] == "evidence":
            evidence_rx = n.get("cues", [r"$^"])[0]
    evidence_re = re.compile(evidence_rx or r"$^")

    sents: list[dict] = []
    for sec in sections_of(text):
        sents.extend(sentences(sec, 0))
    for i, s in enumerate(sents):
        s["index"] = i
        s["voice"] = classify_voice(s["text"], voice_guard)
        s["nodes"] = tag_nodes(s["text"], node_types)
        s["has_evidence"] = bool(evidence_re.search(s["text"]))

    chains: list[dict] = []
    circular: list[dict] = []
    for i, s in enumerate(sents):
        if "claim" not in s["nodes"]:
            continue
        window = [x for x in sents[max(0, i - 4):i] if x["heading"] == s["heading"]]
        link = {"warrant": None, "premise": None, "evidence": None}
        for node in ("warrant", "premise", "evidence"):
            for x in reversed(window):
                if node in x["nodes"] or (node == "evidence" and x["has_evidence"]):
                    link[node] = {"index": x["index"], "text": x["text"][:240],
                                  "locator": x["locator"]}
                    break
        missing = [n for n in ("warrant", "premise", "evidence") if link[n] is None]
        chains.append({
            "claim": {"index": i, "text": s["text"][:300], "locator": s["locator"],
                      "voice": s["voice"]},
            "warrant": link["warrant"], "premise": link["premise"], "evidence": link["evidence"],
            "missing_links": missing,
            "defect_classes": ([c for c, miss in
                                (("unsupported_leap", "warrant"), ("unstated_assumption", "premise"),
                                 ("unsupported_leap", "evidence")) if miss in missing] or []),
        })
        # circularity: a claim restating an upstream sentence with no evidence in between
        for x in reversed(window):
            tc, tx = _toks(s["text"]), _toks(x["text"])
            if not tc or not tx:
                continue
            overlap = len(tc & tx) / min(len(tc), len(tx))
            if overlap < circ_min:
                continue
            between = sents[x["index"] + 1:i]
            if any(b["has_evidence"] for b in between):
                continue
            circular.append({"claim_index": i, "premise_index": x["index"],
                             "overlap": round(overlap, 4),
                             "claim": s["text"][:200], "premise": x["text"][:200],
                             "locator": s["locator"], "defect_class": "circular_reasoning",
                             "limit_key": "circular_overlap_min", "limit": circ_min})
            break

    voices: dict[str, int] = {}
    for s in sents:
        voices[s["voice"]] = voices.get(s["voice"], 0) + 1
    node_counts: dict[str, int] = {}
    for s in sents:
        for n in s["nodes"]:
            node_counts[n] = node_counts.get(n, 0) + 1
    with_evidence = sum(1 for c in chains if c["evidence"] is not None)
    return {
        "sentences": len(sents),
        "voices": voices,
        "node_counts": node_counts,
        "chains": chains,
        "chain_count": len(chains),
        "chains_with_evidence": with_evidence,
        "chains_missing_warrant": sum(1 for c in chains if "warrant" in c["missing_links"]),
        "circular_pairs": circular,
        "voice_guard_rule": voice_guard.get("rule_zh", ""),
        "link_rules": chain_cfg.get("link_rules", []),
        "note_zh": ("链抽取是确定性的句级标注：它只说明材料里有没有写出 warrant/premise/evidence，"
                    "不判断内容是否正确；缺失一律作为证据交给复核者，并由规则 A11 的声音守卫过滤误判。"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract claim-warrant-premise-evidence chains (advisory).")
    ap.add_argument("--text", required=True)
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    path = pathlib.Path(args.text)
    if not path.is_file():
        print(json.dumps({"text": str(path), "status": "unverifiable",
                          "note_zh": "文件不存在；无输出（advisory 层，不拒答）"}, ensure_ascii=False))
        return 0
    pol = load_policy(args.policy)
    payload = extract(path.read_text(encoding="utf-8", errors="replace"), pol)
    payload["text"] = str(path)
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"sentences={payload['sentences']} chains={payload['chain_count']} "
              f"with_evidence={payload['chains_with_evidence']} "
              f"missing_warrant={payload['chains_missing_warrant']} "
              f"circular={len(payload['circular_pairs'])}")
        print("voices:", json.dumps(payload["voices"], ensure_ascii=False))
        print("nodes :", json.dumps(payload["node_counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
