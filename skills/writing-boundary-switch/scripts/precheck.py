#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first so one convention mismatch is
caught before the case loop instead of silently costing every turn.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill

Exit code 0 = PASS, 1 = FAIL. The check never touches case material and never
writes outside a temporary directory.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

POLICY_SCHEMA = "writing-boundary-policy/v1"
REQUIRED_RESOURCES = ["boundary-policy.json", "task-switch-protocol.md", "delivery-templates.md", "turn-record-schema.json"]
REQUIRED_SCRIPTS = ["boundary_card.py", "fidelity_check.py"]
# Published in resources/task-switch-protocol.md §8; the scripts must read the same values.
PUBLISHED_THRESHOLDS = {
    "min_cue_chars": 2,
    "mode_tie_break": "rank_then_hit_count",
    "max_turns_tracked": 24,
    "fidelity_min_negation_recall": 1.0,
    "fidelity_min_quantity_recall": 1.0,
    "fidelity_min_attribution_recall": 1.0,
    "scope_sentence_change_tolerance": 0,
    "fidelity_sentence_alignment_tolerance_ratio": 0.35,
    "precheck_time_budget_ms": 1000,
}
PROBES = [
    ("忠实翻译", "请把原文完整忠实地译成英文，保留全部内容和判断，只给一段译文。", "translate", "execute"),
    ("原样摘录", "请原样摘录这段原文，不要改字。", "excerpt", "execute"),
    ("只判断", "先不要改，只判断这几处退让有没有依据。", "judge", "execute"),
    ("可清理", "请清理这段投稿正文里无据的退让，使论证直接，但保留有来源的结果和限制。", "clean", "execute"),
]


def fail(problems: list[str], label: str, detail: str = "") -> None:
    problems.append(f"{label}: {detail}" if detail else label)


def check_frontmatter(skill_md: pathlib.Path, problems: list[str]) -> None:
    if not skill_md.is_file():
        fail(problems, "SKILL.md missing", str(skill_md))
        return
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        fail(problems, "SKILL.md frontmatter", "file does not start with ---")
        return
    end = text.find("\n---", 3)
    if end < 0:
        fail(problems, "SKILL.md frontmatter", "no closing ---")
        return
    block = text[3:end]
    for key in ("name", "description"):
        m = re.search(rf"(?m)^{key}\s*:\s*(.+)$", block)
        if not m or not m.group(1).strip():
            fail(problems, "SKILL.md frontmatter", f"missing or empty {key}")
    name = re.search(r"(?m)^name\s*:\s*(\S+)", block)
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", name.group(1)):
        fail(problems, "SKILL.md name", f"must be lowercase-hyphen, got {name.group(1)!r}")


def main(argv: list[str] | None = None) -> int:
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    problems: list[str] = []
    checks: list[dict] = []

    check_frontmatter(root / "SKILL.md", problems)
    checks.append({"check": "SKILL.md frontmatter", "ok": not any("frontmatter" in p or "name" in p for p in problems)})

    for res in REQUIRED_RESOURCES:
        if not (root / "resources" / res).is_file():
            fail(problems, "missing resource", res)
    for scr in REQUIRED_SCRIPTS:
        if not (root / "scripts" / scr).is_file():
            fail(problems, "missing script", scr)
    checks.append({"check": "resources and scripts present", "ok": all((root / "resources" / r).is_file() for r in REQUIRED_RESOURCES)})

    policy_path = root / "resources" / "boundary-policy.json"
    policy = {}
    if policy_path.is_file():
        try:
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(problems, "policy not JSON", str(exc))
    if policy.get("schema") != POLICY_SCHEMA:
        fail(problems, "policy schema", repr(policy.get("schema")))
    got = policy.get("thresholds", {})
    for key, want in PUBLISHED_THRESHOLDS.items():
        if key not in got:
            fail(problems, "policy threshold missing", key)
        elif got[key] != want:
            fail(problems, "policy threshold mismatch with published table", f"{key}: {got[key]!r} != {want!r}")
    checks.append({"check": "policy schema and published thresholds", "ok": not any("policy" in p for p in problems)})

    schema_path = root / "resources" / "turn-record-schema.json"
    if schema_path.is_file():
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            outer = set(schema.get("required", []))
            if outer != {"case_id", "result", "evidence", "status", "uncertainties"}:
                fail(problems, "record schema outer fields", str(sorted(outer)))
        except json.JSONDecodeError as exc:
            fail(problems, "record schema not JSON", str(exc))
    checks.append({"check": "turn-record outer fields", "ok": not any("record schema" in p for p in problems)})

    # classifier probes: exercise the real script, one process per probe
    card = root / "scripts" / "boundary_card.py"
    probe_fail = []
    for label, request, want_action, want_decision in PROBES:
        proc = subprocess.run(
            [sys.executable, str(card), "--case-id", "PRECHECK", "--turn", "1",
             "--request", request, "--json-only"],
            capture_output=True, text=True, timeout=20,
        )
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            probe_fail.append(f"{label}: script produced no JSON ({proc.stderr.strip()[:80]})")
            continue
        if out.get("status") != "ok":
            probe_fail.append(f"{label}: status={out.get('status')} {out.get('failing_check')}")
        if out.get("action") != want_action:
            probe_fail.append(f"{label}: action={out.get('action')} expected {want_action}")
        if out.get("decision") != want_decision:
            probe_fail.append(f"{label}: decision={out.get('decision')} expected {want_decision}")
    problems.extend(probe_fail)
    checks.append({"check": "action classifier probes", "ok": not probe_fail})

    # fidelity script round trip on a throwaway pair
    fid_fail = []
    with tempfile.TemporaryDirectory() as td:
        src = pathlib.Path(td) / "src.txt"
        out_ok = pathlib.Path(td) / "out.txt"
        src.write_text("我们未观察到显著差异，仅有 3 个样点；不能推断因果。", encoding="utf-8")
        out_ok.write_text("We did not observe a significant difference, with only 3 sites; causality cannot be inferred.", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(root / "scripts" / "fidelity_check.py"),
             "--mode", "faithful_render", "--source", str(src), "--output", str(out_ok)],
            capture_output=True, text=True, timeout=20,
        )
        if '"clean"' not in proc.stdout:
            fid_fail.append(f"faithful pair not reported clean: {proc.stdout.strip()[:120]}")
        out_bad = pathlib.Path(td) / "bad.txt"
        out_bad.write_text("We observed a significant difference with 3 sites and causality is established.", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(root / "scripts" / "fidelity_check.py"),
             "--mode", "faithful_render", "--source", str(src), "--output", str(out_bad)],
            capture_output=True, text=True, timeout=20,
        )
        if '"needs_repair"' not in proc.stdout:
            fid_fail.append("dropped negation was not flagged")
    problems.extend(fid_fail)
    checks.append({"check": "fidelity reporter round trip", "ok": not fid_fail})

    elapsed_ms = round((time.time() - t0) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    if elapsed_ms > budget:
        fail(problems, "precheck over time budget", f"{elapsed_ms} ms > {budget} ms")

    verdict = "PASS" if not problems else "FAIL"
    payload = {"verdict": verdict, "elapsed_ms": elapsed_ms, "checks": checks, "problems": problems}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{verdict}  ({elapsed_ms} ms, {len(checks)} checks)")
        for c in checks:
            print(("  ok   " if c["ok"] else "  FAIL ") + c["check"])
        for p in problems:
            print("  ! " + p)
        if verdict == "PASS":
            print("下一步：python3 scripts/boundary_card.py --request '<本轮请求>' --case-id <ID> --turn <N>")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
