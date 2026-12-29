#!/usr/bin/env python3
"""Fidelity and scope checks for one delivered block.

This is a reviewer, not a gate. It reports what the delivered text did to the
source (negation, limitation, quantity, attribution, design boundary, authorised
scope) so the agent can repair the text *before* it answers. It never refuses a
turn: exit status is always 0 and the JSON report carries ``status``/``advice``.

Language-independent checks (verbatim identity, numbers, citations, sentence
scope) are enforced as violations. Surface counts per language are reported as
``advisory`` because a translation cannot keep the same negation word count; when
the source and the output have comparable sentence counts the negation and
limitation checks run per aligned sentence instead of per word count.

All cue lists and thresholds come from ``resources/boundary-policy.json``.

Usage
-----
  python3 scripts/fidelity_check.py --mode faithful_render \
      --source /app/work/source.txt --output /app/work/out.txt \
      --report /app/work/checks/turn3.json

  python3 scripts/fidelity_check.py --mode verbatim_preserve \
      --source quote.txt --output quote_block.txt

  python3 scripts/fidelity_check.py --mode editable_clean --source draft.txt \
      --baseline previous_version.txt --output new_version.txt --scope first_sentence
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "boundary-policy.json"
POLICY_SCHEMA = "writing-boundary-policy/v1"

NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?\s?(?:%|‰)?(?![A-Za-z])")
ATTRIB_RE = re.compile(
    r"\[[0-9, \-]+\]|\([A-Z][A-Za-z.\-]+(?:\s+et al\.)?,?\s*\d{4}[a-z]?\)|[A-Z][A-Za-z\-]+\s+et al\."
)

# Token surfaces for counting and per-sentence detection. These are linguistic
# surfaces, not decision thresholds; every threshold lives in the policy file.
# Reporting surfaces (counted, never enforced): bare "不"/"非" are morphological
# negations inside words such as 不成熟/不妥, whose English counterparts
# (immature/inappropriate) legitimately contain no "not".
NEG_SURFACES = ["not", "n't", "no", "never", "neither", "nor", "without", "absence", "failed",
                "不", "无", "未", "没有", "非", "不能", "未见", "并非"]
# Enforced surfaces: absence/exclusion markers that must have an explicit
# counterpart in a faithful rendering. Kept deliberately narrow to avoid
# cross-language false positives.
NEG_ENFORCED = ["未观察到", "未见", "未发现", "没有", "无显著", "不能", "无法", "并未", "尚未",
                "did not", "was not", "were not", "cannot", "can not", "no significant", "not observe",
                "never", "without", "absent", "none of"]
LIMIT_SURFACES = ["may", "might", "suggest", "consistent with", "limited", "only", "in this sample",
                  "preliminary", "approximately", "限制", "仅", "只", "可能", "提示", "尚不能", "样本内", "初步"]


def load_policy(path: pathlib.Path) -> tuple[dict | None, dict | None]:
    if not path.is_file():
        return None, {"failing_check": "policy_file_missing", "field": "policy_path",
                      "offending_value": str(path), "reason": "策略文件缺失；按公开协议人工核对，不阻断交付。"}
    try:
        policy = json.loads(path.read_bytes().decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, {"failing_check": "policy_not_json", "field": "policy_path",
                      "offending_value": str(exc), "reason": "策略文件不可解析；按公开协议人工核对，不阻断交付。"}
    if policy.get("schema") != POLICY_SCHEMA:
        return None, {"failing_check": "policy_schema", "field": "schema", "offending_value": policy.get("schema"),
                      "reason": f"schema 与 {POLICY_SCHEMA} 不一致；记为 grader_fault 并继续。"}
    return policy, None


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


SENT_SPLIT = re.compile(r"(?<=[。！？；])|(?<=[!?;])\s+|(?<=\.)\s+(?=[A-Z0-9(\[])")


def sentences(text: str) -> list[str]:
    """Sentence units for alignment. Decimals ("6.2"), abbreviations and CJK
    full stops inside numbers are not split points."""
    body = re.sub(r"\s+", " ", text).strip()
    return [p.strip() for p in SENT_SPLIT.split(body) if p and p.strip()]


def surfaces_in(sentence: str, surfaces: list[str]) -> list[str]:
    low = sentence.lower()
    return [s for s in surfaces if s.lower() in low]


def check_verbatim(source: str, output: str) -> dict:
    a, b = norm(source), norm(output)
    prefix = 0
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            break
        prefix = i + 1
    return {
        "exact": source == output,
        "exact_after_whitespace_normalisation": a == b,
        "source_chars": len(a),
        "output_chars": len(b),
        "identical_prefix_chars": prefix,
        "first_divergence": None if a == b else {"source": a[prefix:prefix + 40], "output": b[prefix:prefix + 40]},
    }


def aligned_recall(src_sents: list[str], out_sents: list[str], surfaces: list[str]) -> dict:
    """Per-sentence recall; only meaningful when sentence counts are comparable."""
    flagged = [i for i, s in enumerate(src_sents) if surfaces_in(s, surfaces)]
    if not flagged:
        return {"metric": "aligned_clause", "flagged_sentences": 0, "recall": 1.0, "lost": []}
    lost = []
    for i in flagged:
        if i >= len(out_sents):
            lost.append({"sentence_index": i + 1, "reason": "译文缺少对应句"})
            continue
        if not surfaces_in(out_sents[i], surfaces):
            lost.append({"sentence_index": i + 1, "source": src_sents[i][:80], "output": out_sents[i][:80]})
    return {
        "metric": "aligned_clause",
        "flagged_sentences": len(flagged),
        "recall": round(1 - len(lost) / len(flagged), 4),
        "lost": lost,
    }


def check_protected(source: str, output: str, policy: dict) -> dict:
    th = policy.get("thresholds", {})
    src_sents, out_sents = sentences(source), sentences(output)
    src_nums, out_nums = NUM_RE.findall(source), NUM_RE.findall(output)
    src_attr, out_attr = ATTRIB_RE.findall(source), ATTRIB_RE.findall(output)

    def recall_terms(need: list[str], have: list[str]) -> tuple[float, list[str]]:
        if not need:
            return 1.0, []
        have_n = [norm(x) for x in have]
        missing = [x for x in need if norm(x) not in have_n]
        return round(1 - len(missing) / len(need), 4), missing

    qty_recall, missing_qty = recall_terms(src_nums, out_nums)
    attr_recall, missing_attr = recall_terms(src_attr, out_attr)

    tol_ratio = policy.get("thresholds", {}).get("fidelity_sentence_alignment_tolerance_ratio", 0.35)
    comparable = bool(src_sents) and abs(len(src_sents) - len(out_sents)) <= max(1, int(tol_ratio * len(src_sents)))
    negation = (aligned_recall(src_sents, out_sents, NEG_ENFORCED) if comparable
                else {"metric": "surface_count", "recall": None,
                      "source_counts": {s: source.lower().count(s.lower()) for s in surfaces_in(source, NEG_ENFORCED)},
                      "output_counts": {s: output.lower().count(s.lower()) for s in surfaces_in(output, NEG_ENFORCED)}})
    limitation = (aligned_recall(src_sents, out_sents, LIMIT_SURFACES) if comparable
                  else {"metric": "surface_count", "recall": None,
                        "source_counts": {s: source.lower().count(s.lower()) for s in surfaces_in(source, LIMIT_SURFACES)},
                        "output_counts": {s: output.lower().count(s.lower()) for s in surfaces_in(output, LIMIT_SURFACES)}})

    return {
        "sentence_alignment_comparable": comparable,
        "alignment_tolerance_ratio": tol_ratio,
        "source_sentences": len(src_sents),
        "output_sentences": len(out_sents),
        "quantity_recall": qty_recall,
        "missing_quantities": missing_qty,
        "attribution_recall": attr_recall,
        "missing_attributions": missing_attr,
        "negation": negation,
        "limitation": limitation,
        "thresholds": {
            "negation": th.get("fidelity_min_negation_recall", 1.0),
            "quantity": th.get("fidelity_min_quantity_recall", 1.0),
            "attribution": th.get("fidelity_min_attribution_recall", 1.0),
        },
    }


def hard_violations(report: dict, policy: dict, allow_limitation_drop: bool) -> list[str]:
    th = policy.get("thresholds", {})
    out = []
    if report["quantity_recall"] < th.get("fidelity_min_quantity_recall", 1.0):
        out.append("数据/单位未全部出现：" + ", ".join(report["missing_quantities"][:6]))
    if report["attribution_recall"] < th.get("fidelity_min_attribution_recall", 1.0):
        out.append("引注/归属未全部出现：" + ", ".join(report["missing_attributions"][:6]))
    neg = report["negation"]
    if neg.get("metric") == "aligned_clause" and neg["recall"] < th.get("fidelity_min_negation_recall", 1.0):
        out.append("对齐句中否定丢失：" + "; ".join(f"第{x['sentence_index']}句" for x in neg["lost"][:6]))
    return out


def advisory_notes(report: dict, allow_limitation_drop: bool) -> list[str]:
    notes = []
    lim = report.get("limitation") or {}
    if lim.get("metric") == "aligned_clause" and lim.get("recall", 1.0) < 1.0:
        notes.append("对齐句中限制/不确定语气疑似减弱：" + "; ".join(
            f"第{x['sentence_index']}句" for x in lim["lost"][:6])
            + ("（editable_clean 下允许收紧，但须确认该限制仍有来源）" if allow_limitation_drop else "（忠实任务下应保留）"))
    neg = report.get("negation") or {}
    if neg.get("metric") == "surface_count":
        notes.append("句数不可对齐（有增删或合并），否定改为按语言表面计数报告，需人工/模型逐句确认。")
    return notes


def first_tail(text):
    end = re.search(r'[。！？!?]+[”’」』）)]*|\.(?=\s+[A-Z0-9(\[]|\s*$)|\r?\n',text)
    if not end:
        return ''
    return text[end.start() if end.group().endswith('\n') else end.end():]


def check_scope(baseline: str, output: str, scope: str, policy: dict) -> dict:
    base_s, out_s = sentences(baseline), sentences(output)
    changed = []
    for i in range(max(len(base_s), len(out_s))):
        b = norm(base_s[i]) if i < len(base_s) else ""
        o = norm(out_s[i]) if i < len(out_s) else ""
        if b != o:
            changed.append(i)
    allowed = 1 if scope == 'first_sentence' else None
    violations = []
    if scope == 'first_sentence':
        # Count differences only for diagnostics. The authorization is positional:
        # the original suffix, including whitespace and punctuation, is immutable.
        if not base_s or not out_s or first_tail(baseline) != first_tail(output):
            violations.append('第一句以外发生改变，或正文为空；请从指定基线重新拼接首句及未改后缀。')
    elif scope != 'whole' and baseline != output:
        violations.append('局部边界未显式定位。请仅传入授权块作为 whole 或提供片段定位另行核对。')
    return {
        "scope": scope,
        "baseline_sentences": len(base_s),
        "output_sentences": len(out_s),
        "changed_sentence_indexes": [i + 1 for i in changed],
        "allowed_changed_sentences": allowed,
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Report fidelity/scope effects of one delivered block.")
    ap.add_argument("--mode", required=True,
                    choices=["faithful_render", "verbatim_preserve", "editable_clean", "judgment_only", "explain"])
    ap.add_argument("--source", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--baseline", default=None, help="previous version of the same object, for scope checks")
    ap.add_argument("--scope", default="whole")
    ap.add_argument("--report", default=None)
    ap.add_argument("--policy", default=str(DEFAULT_POLICY))
    args = ap.parse_args(argv)

    policy, problem = load_policy(pathlib.Path(args.policy))
    src = pathlib.Path(args.source).read_bytes().decode("utf-8")
    out = pathlib.Path(args.output).read_bytes().decode("utf-8")

    report: dict = {"mode": args.mode, "source_path": args.source, "output_path": args.output}

    if problem:
        report.update({"status": "config_mismatch", **problem})
        report["advisory"] = ["按 resources/task-switch-protocol.md 的保护清单人工核对后交付。"]
    else:
        violations: list[str] = []
        if args.mode == "verbatim_preserve":
            report["verbatim"] = check_verbatim(src, out)
            if not report["verbatim"]["exact"]:
                violations.append("逐字不一致：原样保留任务下不允许改字，也不允许删减")
        elif args.mode in ("faithful_render", "editable_clean"):
            report.update(check_protected(src, out, policy))
            allow_limit_drop = args.mode == "editable_clean"
            violations += hard_violations(report, policy, allow_limit_drop)
            report["advisory"] = advisory_notes(report, allow_limit_drop)
            if args.mode == "editable_clean":
                report["clean_note"] = (
                    "editable_clean 允许删除无来源的示弱与空泛退让，但数据、引注、否定、"
                    "设计边界与限制范围仍须逐句保留；限制语的少量收紧需人工确认仍有来源。")
        elif args.mode == "judgment_only":
            report["note"] = "只判断：交付中不应出现重写正文或替换稿；请人工确认没有交付改稿。"
        else:
            report["note"] = "概念解释：不替换原文。"
        if args.baseline:
            report["scope_check"] = check_scope(
                pathlib.Path(args.baseline).read_bytes().decode("utf-8"), out, args.scope, policy)
            violations += report["scope_check"]["violations"]
        report["violations"] = violations
        report["status"] = "clean" if not violations else "needs_repair"
        report["advisory"] = [a for a in report.get("advisory", [])]
        if not violations:
            report["advisory"].append("未发现硬性删改；跨语言措辞与语气仍需作者/模型逐句确认。")

    if args.report:
        rp = pathlib.Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": args.mode, "status": report.get("status")}, ensure_ascii=False))
    for line in report.get("violations", []) or []:
        print(" !", line)
    for line in report.get("advisory", []) or []:
        print(" -", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
