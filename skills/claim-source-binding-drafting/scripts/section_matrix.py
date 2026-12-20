#!/usr/bin/env python3
"""Section / declaration completeness against the declared template.

  python3 scripts/section_matrix.py --draft /app/work/draft.md --template imrad --json
  python3 scripts/section_matrix.py --list-templates

`resources/section-templates.json` is the reusable template registry. This script
only reports which required sections and declaration fields are present; a missing
row is reported as `missing_section` / `missing_declaration` by `draft_check.py`.
Advisory only: always exits 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P  # noqa: E402

SENT_END = re.compile(r"[。！？!?]|(?<=\.)\s+(?=[A-Z\u4e00-\u9fff])|\n")


def iter_sentences(text: str):
    """Yield (start, end, sentence) with exact offsets; never loses characters."""
    pos = 0
    for m in SENT_END.finditer(text or ""):
        end = m.end()
        seg = text[pos:end]
        if seg.strip():
            yield pos, end, P.norm_ws(seg)
        pos = end
    tail = (text or "")[pos:]
    if tail.strip():
        yield pos, len(text), P.norm_ws(tail)


def iter_paragraphs(text: str):
    pos = 0
    for chunk in re.split(r"(\n\s*\n)", text or ""):
        start = pos
        pos += len(chunk)
        if chunk.strip() and not re.fullmatch(r"\s*\n\s*\n|\s*", chunk):
            yield start, pos, chunk


def _heading_like(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return ""
    if stripped.startswith("#"):
        return stripped.lstrip("#").strip()
    if len(stripped) <= 40 and (stripped.startswith("**") and stripped.endswith("**")):
        return stripped.strip("*").strip()
    if len(stripped) <= 40 and re.match(r"^[0-9一二三四五六七八九十]+[.、)]\s*\S", stripped):
        return re.sub(r"^[0-9一二三四五六七八九十]+[.、)]\s*", "", stripped).strip()
    return ""


def detect_sections(draft: str, template: dict, policy: dict) -> tuple[dict, list[str]]:
    headings: list[str] = []
    for line in (draft or "").splitlines():
        h = _heading_like(line)
        if h:
            headings.append(h)
    found: set[str] = set()
    for head in headings:
        low = head.lower()
        for sec in template.get("sections", []):
            for alias in [sec.get("label_zh", "")] + sec.get("aliases", []):
                if alias and alias.lower() in low:
                    found.add(sec["id"])
                    break
    decls: set[str] = set()
    for dec in template.get("declarations", []):
        if declaration_present(draft, dec, policy):
            decls.add(dec["id"])
    return {"sections": sorted(found), "declarations": sorted(decls)}, headings


def declaration_present(draft: str, dec: dict, policy: dict) -> bool:
    low = (draft or "").lower()
    for alias in [dec.get("label_zh", "")] + dec.get("aliases", []):
        if alias and alias.lower() in low:
            return True
    return False


def completeness(draft: str, template_id: str, policy: dict, templates: dict) -> dict:
    template = templates.get("templates", {}).get(template_id, {})
    present, headings = detect_sections(draft, template, policy)
    required_sections = [s["id"] for s in template.get("sections", []) if s.get("required")]
    required_decls = [d["id"] for d in template.get("declarations", []) if d.get("required")]
    missing_sections = [s for s in required_sections if s not in present["sections"]]
    missing_decls = [d for d in required_decls if d not in present["declarations"]]
    th = policy.get("thresholds", {})
    sec_cov = (len(required_sections) - len(missing_sections)) / len(required_sections) if required_sections else 1.0
    decl_cov = (len(required_decls) - len(missing_decls)) / len(required_decls) if required_decls else 1.0
    return {
        "schema": "section-matrix-report/v1",
        "template": template_id,
        "template_label_zh": template.get("label_zh", ""),
        "required_sections": required_sections,
        "required_declarations": required_decls,
        "present_sections": present["sections"],
        "present_declarations": present["declarations"],
        "missing_sections": missing_sections,
        "missing_declarations": missing_decls,
        "section_coverage": round(sec_cov, 4),
        "declaration_coverage": round(decl_cov, 4),
        "section_coverage_min": th.get("section_coverage_min"),
        "declaration_coverage_min": th.get("declaration_coverage_min"),
        "headings_seen": headings[:40],
        "advisory_note_zh": "缺失项只能被显式标注为 missing；绝不自动补齐内容。退出码恒 0。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Section / declaration completeness (advisory).")
    ap.add_argument("--draft")
    ap.add_argument("--template", default=None)
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--list-templates", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    templates = P.load_templates(root)
    if args.list_templates:
        print(json.dumps({k: v.get("label_zh") for k, v in templates.get("templates", {}).items()},
                         ensure_ascii=False, indent=2))
        return 0
    draft = P.read_text(pathlib.Path(args.draft)) if args.draft else ""
    template_id = args.template or templates.get("default_template", "imrad")
    payload = completeness(draft, template_id, policy, templates)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"section_matrix[{template_id}]: sections {payload['section_coverage']} "
              f"declarations {payload['declaration_coverage']} "
              f"missing={payload['missing_sections'] + payload['missing_declarations']}")
    return 0


if __name__ == "__main__":
    main()
