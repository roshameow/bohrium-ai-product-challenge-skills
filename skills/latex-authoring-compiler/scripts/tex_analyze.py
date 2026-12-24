#!/usr/bin/env python3
"""tex_analyze.py - deterministic LaTeX structural analyzer (standard library).

Parses a manuscript tree (single main .tex or multi-file \\input/\\include),
resolves labels/refs/citations/bibliography/floats/includes, checks section
hierarchy, template compliance and math/environment balance. Produces a check
catalogue with attributed bases {field, offending_value, limit} and explicit
abstentions for missing required elements. Never edits the manuscript and never
raises on malformed input; callers always exit 0.
"""
from __future__ import annotations

import difflib
import pathlib
import re

import texcore as C


def _loc(file, line):
    return {"file": str(file), "line": int(line)}


def _finding(check_id, name, requirement, severity, status, observed, expected,
             limit, basis_field, issues, extra=None):
    rec = {
        "check_id": check_id,
        "name": name,
        "requirement": requirement,
        "severity": severity,
        "status": status,
        "observed": observed,
        "expected": expected,
        "limit": limit,
        "basis": C.basis(basis_field, observed, limit),
        "issues": issues,
    }
    if extra:
        rec.update(extra)
    return rec


def _issue(message, severity, locations, basis, suggestion=None, extra=None):
    rec = {
        "message": str(message)[:500],
        "severity": severity,
        "locations": locations or [],
        "basis": basis,
    }
    if suggestion:
        rec["suggestion"] = str(suggestion)[:300]
    if extra:
        rec.update(extra)
    return rec


def _find_command_arg(text, name, start=0):
    pat = re.compile(r"\\" + re.escape(name) + r"(?![A-Za-z])\*?")
    m = pat.search(text, start)
    if not m:
        return None, -1
    i = m.end()
    while i < len(text) and text[i] in " \t":
        i += 1
    if i < len(text) and text[i] == "[":
        _, after = C.extract_optional(text, i)
        if after != i:
            i = after
            while i < len(text) and text[i] in " \t":
                i += 1
    if i < len(text) and text[i] == "{":
        val, after = C.extract_braced(text, i)
        if val is not None:
            return val, m.start()
    return None, m.start()


def _masked(text):
    return C.mask_verbatim(C.strip_comments(text))


def _read_tree(root, max_files):
    root = pathlib.Path(root)
    out = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".tex", ".bib", ".cls", ".sty", ".bst"):
            rel = p.relative_to(root).as_posix()
            if len(out) >= max_files and p.suffix.lower() == ".tex":
                continue
            t = C.read_text(p)
            if t is not None:
                out[rel] = t
    return out


def _resolve_candidates(base_dirs, target, extra_exts):
    target = str(target or "").strip()
    if not target:
        return None
    target = target.replace("\\", "/")
    variants = [target]
    if not pathlib.PurePosixPath(target).suffix:
        variants += [target + e for e in extra_exts]
    for base in base_dirs:
        if base is None:
            continue
        for v in variants:
            cand = pathlib.Path(base) / v
            if cand.is_file():
                return cand
    return None


def _expand_includes(main_rel, tex_map, input_root, max_depth=20):
    """Return expanded lines [{file,line,text}] and include records."""
    lines = []
    includes = []
    resolved = {}

    def walk(rel, stack):
        if rel not in tex_map:
            return
        if len(stack) > max_depth:
            return
        base_dir = pathlib.Path(rel).parent
        for idx, raw in enumerate(tex_map[rel].splitlines(), start=1):
            lines.append({"file": rel, "line": idx, "text": raw})
            masked = C.strip_comments(raw)
            for rec in C.find_commands(masked, ["input", "include", "subfile"]):
                target = (rec.get("arg") or "").strip()
                inc = {"directive": rec["cmd"], "target": target, "file": rel,
                       "line": idx, "resolved": None, "cycle": False}
                if not target:
                    inc["missing"] = True
                    includes.append(inc)
                    continue
                bases = [pathlib.Path(rel).parent, pathlib.Path(".")]
                if input_root is not None:
                    bases.append(pathlib.Path(input_root))
                cand = _resolve_candidates(bases, target, [".tex"])
                if cand is None:
                    inc["missing"] = True
                    includes.append(inc)
                    continue
                try:
                    cand_rel = cand.resolve().relative_to(pathlib.Path(rel).resolve().parent).as_posix()
                except Exception:  # noqa: BLE001
                    cand_rel = cand.name
                inc["resolved"] = cand_rel
                includes.append(inc)
                # Map resolved absolute path back to a tex_map key when possible
                key = None
                for k, v in tex_map.items():
                    try:
                        if pathlib.Path(k).resolve() == cand.resolve():
                            key = k
                            break
                    except OSError:
                        continue
                if key is None:
                    t = C.read_text(cand)
                    if t is not None:
                        key = cand_rel
                        tex_map[key] = t
                if key in stack:
                    inc["cycle"] = True
                    includes[-1]["cycle"] = True
                    continue
                if key:
                    walk(key, stack + [key])

    walk(main_rel, [main_rel])
    return lines, includes


def _line_lookup(expanded_lines):
    """Build char offsets -> (file,line) for expanded_text."""
    text_parts = []
    offsets = []
    pos = 0
    for ln in expanded_lines:
        offsets.append((pos, ln["file"], ln["line"]))
        text_parts.append(ln["text"])
        pos += len(ln["text"]) + 1
    return "\n".join(text_parts), offsets


def _pos_to_loc(offsets, pos):
    lo, hi = 0, len(offsets) - 1
    best = (offsets[0][1], offsets[0][2]) if offsets else ("<input>", 1)
    while lo <= hi:
        mid = (lo + hi) // 2
        if offsets[mid][0] <= pos:
            best = (offsets[mid][1], offsets[mid][2])
            lo = mid + 1
        else:
            hi = mid - 1
    return {"file": best[0], "line": best[1]}


def _section_key(title):
    return re.sub(r"[^a-z0-9\u3400-\u9fff]+", " ", str(title or "").casefold()).strip()


def _matches_required_section(title, required, policy):
    title_l = str(title or "").casefold()
    req = str(required or "").casefold()
    terms = [req]
    for key, items in (policy.get("section_hint_terms") or {}).items():
        if req == key.casefold() or req in [str(x).casefold() for x in items]:
            terms += [str(x).casefold() for x in items] + [key.casefold()]
    for t in terms:
        if t and t in title_l:
            return True
    return False


def _check_environments(rel, text):
    masked = _masked(text)
    stack = []
    issues = []
    pat = re.compile(r"\\(begin|end)\s*\{([^}]*)\}")
    for m in pat.finditer(masked):
        kind, env = m.group(1), m.group(2).strip()
        line = C.find_line(masked, m.start())
        if kind == "begin":
            stack.append((env, line))
        else:
            if not stack:
                issues.append({"kind": "extra_end", "env": env, "file": rel, "line": line})
                continue
            if stack[-1][0] == env:
                stack.pop()
            else:
                match_idx = None
                for k in range(len(stack) - 1, -1, -1):
                    if stack[k][0] == env:
                        match_idx = k
                        break
                if match_idx is None:
                    issues.append({"kind": "mismatch_end", "env": env, "file": rel, "line": line,
                                   "open_env": stack[-1][0], "open_line": stack[-1][1]})
                else:
                    for env2, line2 in stack[match_idx + 1:]:
                        issues.append({"kind": "unclosed_env", "env": env2, "file": rel,
                                       "line": line2, "closed_by": env})
                    del stack[match_idx:]
    for env, line in stack:
        issues.append({"kind": "unclosed_env", "env": env, "file": rel, "line": line})
    return issues


def _check_balance(rel, text):
    masked = _masked(text)
    issues = []
    depth = 0
    first_neg = None
    escaped = False
    for i, ch in enumerate(masked):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0 and first_neg is None:
                first_neg = i
                depth = 0
    if first_neg is not None:
        issues.append({"kind": "extra_closing_brace", "file": rel,
                       "line": C.find_line(masked, first_neg)})
    if depth > 0:
        issues.append({"kind": "unclosed_brace", "file": rel, "line": 1, "depth": depth})
    # math delimiters (ignore \$ and escaped)
    dollars = 0
    i = 0
    n = len(masked)
    first_odd = None
    while i < n:
        ch = masked[i]
        if ch == "\\" and i + 1 < n:
            nxt = masked[i + 1]
            if nxt in "()[]":
                pass
            i += 2
            continue
        if ch == "$":
            dollars += 1
            if dollars % 2 == 1:
                first_odd = first_odd if first_odd is not None else i
            else:
                first_odd = None
            i += 1
            continue
        i += 1
    if dollars % 2 == 1:
        issues.append({"kind": "unbalanced_dollar", "file": rel,
                       "line": C.find_line(masked, first_odd or 0), "count": dollars})
    open_p, close_p = len(re.findall(r"\\\(", masked)), len(re.findall(r"\\\)", masked))
    if open_p != close_p:
        issues.append({"kind": "unbalanced_round_math", "file": rel, "line": 1,
                       "open": open_p, "close": close_p})
    open_b, close_b = len(re.findall(r"\\\[", masked)), len(re.findall(r"\\\]", masked))
    if open_b != close_b:
        issues.append({"kind": "unbalanced_bracket_math", "file": rel, "line": 1,
                       "open": open_b, "close": close_b})
    return issues


def _extract_units(expanded_lines, policy):
    """Extract manuscript text units (paragraphs, headings, captions) for provenance."""
    max_units = int((policy.get("limits") or {}).get("max_units", 2000))
    units = []
    current_section = ""
    in_body = False
    block = []
    block_loc = None
    block_end = None
    block_section = ""

    def flush():
        nonlocal block, block_loc, block_end, block_section
        if not block:
            return
        raw = "\n".join(block).strip()
        plain = C.strip_latex_to_text(raw)
        if len(plain) >= 2 and len(units) < max_units:
            kind = "paragraph"
            if re.search(r"\\begin\{(figure|table)\*?\}", raw):
                kind = "float"
            elif re.search(r"\\begin\{(equation|align|gather|multline)\*?\}", raw):
                kind = "equation"
            units.append({
                "unit_id": "U%03d" % (len(units) + 1),
                "kind": kind,
                "section": block_section,
                "file": block_loc["file"],
                "line_start": block_loc["line"],
                "line_end": block_end or block_loc["line"],
                "locator": "%s#L%d-L%d" % (block_loc["file"], block_loc["line"],
                                            block_end or block_loc["line"]),
                "raw_text": raw[:4000],
                "text": plain[:4000],
            })
        block = []
        block_loc = None
        block_end = None
        block_section = ""

    for ln in expanded_lines:
        file, line_no, raw = ln["file"], ln["line"], ln["text"]
        masked = C.strip_comments(raw)
        if "\\begin{document}" in masked:
            in_body = True
            continue
        if "\\end{document}" in masked:
            flush()
            break
        if not in_body:
            continue
        # section headings
        sec_rec = None
        for rec in C.find_commands(masked, list(policy.get("section_commands", {}).keys())):
            sec_rec = rec
            break
        if sec_rec is not None:
            flush()
            title = (sec_rec.get("arg") or "").strip()
            current_section = title
            plain = C.strip_latex_to_text(title)
            if plain and len(units) < max_units:
                units.append({
                    "unit_id": "U%03d" % (len(units) + 1),
                    "kind": "heading",
                    "section": title,
                    "file": file,
                    "line_start": line_no,
                    "line_end": line_no,
                    "locator": "%s#L%d-L%d" % (file, line_no, line_no),
                    "raw_text": masked[:4000],
                    "text": plain[:4000],
                })
            continue
        stripped = masked.strip()
        if not stripped:
            flush()
            continue
        if block_loc is None:
            block_loc = {"file": file, "line": line_no}
            block_section = current_section
        block.append(raw)
        block_end = line_no
    flush()

    return units


def _resolve_bib_files(manuscript_root, input_root, bib_refs, bib_map):
    resolved = []
    missing = []
    for ref in bib_refs:
        cand = _resolve_candidates([manuscript_root, input_root], ref, [".bib"])
        if cand is None:
            missing.append(ref)
        else:
            resolved.append(str(ref))
    return resolved, missing


def analyze(manuscript_root, input_root, policy, hints=None, tex_override=None):
    """Analyze the manuscript tree rooted at manuscript_root."""
    manuscript_root = pathlib.Path(manuscript_root)
    input_root = pathlib.Path(input_root) if input_root else None
    hints = hints or {"required_fields": list(policy.get("required_frontmatter_default") or []),
                      "required_sections": [], "required_field_sources": {},
                      "required_section_sources": {}, "template_class": None}
    limits = policy.get("limits") or {}
    catalog = {c["check_id"]: c for c in (policy.get("check_catalog") or [])}
    max_tex = int(limits.get("max_tex_files", 40))

    tex_files = []
    bib_map = {}
    template_map = {}
    if manuscript_root.is_dir():
        for p in sorted(manuscript_root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(manuscript_root).as_posix()
            ext = p.suffix.lower()
            text = C.read_text(p)
            if text is None:
                continue
            if ext == ".tex":
                if len(tex_files) < max_tex:
                    tex_files.append(rel)
                    tex_map_extra = None
            elif ext == ".bib":
                bib_map[rel] = text
            elif ext in (".cls", ".sty", ".bst"):
                template_map[rel] = text

    tex_map = {}
    if manuscript_root.is_dir():
        for rel in tex_files:
            t = C.read_text(manuscript_root / rel)
            if t is not None:
                tex_map[rel] = t
    if tex_override:
        tex_map.update({k: v for k, v in tex_override.items() if v is not None})
        tex_files = sorted(set(tex_files) | set(tex_map.keys()))

    checks = []
    abstentions = []
    suggested = []
    decisions = []

    def add_abstention(candidate, reason, field, offending_value, limit, severity="major",
                       locator=None, resolution_hint=""):
        abstentions.append({
            "abstention_id": "A%03d" % (len(abstentions) + 1),
            "candidate": str(candidate)[:200],
            "reason": str(reason),
            "field": str(field),
            "offending_value": offending_value,
            "limit": limit,
            "severity": severity,
            "location": locator,
            "resolution_hint": str(resolution_hint)[:300],
            "basis": C.basis(field, offending_value, limit),
        })

    # C01 manuscript present
    if not tex_map:
        checks.append(_finding(
            "C01", "manuscript_present", catalog.get("C01", {}).get("requirement", ""),
            "critical", "abstain", {"tex_files": 0}, "at least one readable .tex manuscript",
            "tex_files >= 1", "manuscript.tex_files", [
                _issue("no readable .tex manuscript in the output tree",
                       "critical", [], C.basis("manuscript.tex_files", 0, ">=1"))],
            extra={"basis": C.basis("manuscript.tex_files", 0, 1)}))
        add_abstention("manuscript", "no_tex_manuscript", "manuscript.tex_files", 0, 1,
                       severity="critical", resolution_hint="provide or assemble a .tex manuscript")
        return {
            "ok": False,
            "main_file": None,
            "tex_files": [],
            "checks": checks,
            "abstentions": abstentions,
            "suggested_fixes": suggested,
            "decisions": decisions,
            "units": [],
            "counts": {"tex_files": 0, "sections": 0, "labels": 0, "refs": 0,
                       "citations": 0, "bib_entries": 0, "floats": 0, "units": 0},
            "labels": [], "refs": [], "citations": [], "sections": [], "floats": [],
            "bib": {"entries": [], "duplicates": [], "inline_bibitems": []},
            "template": {}, "main_text": "", "documentclass": {},
            "title": "", "author": "", "abstract": "", "keywords": "",
            "packages": [], "includes": [], "missing_includes": [], "missing_graphics": [],
            "environment_issues": [], "brace_issues": [], "placeholders": [],
            "required_fields": hints.get("required_fields", []),
            "required_sections": hints.get("required_sections", []),
        }

    # main file selection
    main_file = None
    prefs = ["main.tex", "manuscript.tex", "article.tex", "paper.tex", "document.tex"]
    for cand in prefs:
        if cand in tex_map:
            main_file = cand
            break
    if main_file is None:
        with_doc = [rel for rel, t in sorted(tex_map.items())
                    if "\\documentclass" in C.strip_comments(t) or "\\begin{document}" in C.strip_comments(t)]
        main_file = with_doc[0] if with_doc else sorted(tex_map.keys())[0]

    main_text = tex_map.get(main_file, "")
    main_masked = _masked(main_text)

    expanded_lines, includes = _expand_includes(main_file, dict(tex_map), input_root)
    expanded_text, offsets = _line_lookup(expanded_lines)

    # --- preamble / front matter -------------------------------------------------
    doc_rec = C.find_commands(main_masked, ["documentclass"])
    documentclass = {}
    if doc_rec:
        rec = doc_rec[0]
        documentclass = {
            "name": (rec.get("arg") or "").strip(),
            "options": rec.get("opts") or [],
            "file": main_file,
            "line": rec.get("line", 1),
        }
    packages = []
    for rec in C.find_commands(main_masked, ["usepackage", "RequirePackage"]):
        names = [x.strip() for x in (rec.get("arg") or "").split(",") if x.strip()]
        for n in names:
            packages.append({"name": n, "options": rec.get("opts") or [],
                             "file": main_file, "line": rec.get("line", 1)})
    title_val, title_pos = _find_command_arg(main_masked, "title")
    author_val, author_pos = _find_command_arg(main_masked, "author")
    date_val, _ = _find_command_arg(main_masked, "date")
    abstract_val = ""
    m_abs = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", main_masked, re.S)
    if m_abs:
        abstract_val = m_abs.group(1)
    keywords_val = ""
    kw_val, _ = _find_command_arg(main_masked, "keywords")
    if kw_val is None:
        kw_val, _ = _find_command_arg(main_masked, "keyword")
    if kw_val is not None:
        keywords_val = kw_val
    else:
        m_kw = re.search(r"\\begin\{keywords?\}(.*?)\\end\{keywords?\}", main_masked, re.S)
        if m_kw:
            keywords_val = m_kw.group(1)
    title_plain = C.strip_latex_to_text(title_val or "")
    author_plain = C.strip_latex_to_text((author_val or "").replace("\\and", ","))
    abstract_plain = C.strip_latex_to_text(abstract_val or "")
    keywords_plain = C.strip_latex_to_text(keywords_val or "")

    begin_document = "\\begin{document}" in main_masked
    end_document = "\\end{document}" in main_masked
    if not begin_document:
        # maybe main includes a body file with \begin{document}; check expanded
        begin_document = any("\\begin{document}" in C.strip_comments(l["text"]) for l in expanded_lines)

    # --- sections ----------------------------------------------------------------
    section_levels = policy.get("section_commands") or {}
    sections = []
    for rec in C.find_commands(expanded_text, list(section_levels.keys())):
        loc = _pos_to_loc(offsets, rec["start"])
        title = (rec.get("arg") or "").strip()
        sections.append({
            "index": len(sections) + 1,
            "command": rec["cmd"],
            "level": int(section_levels.get(rec["cmd"], 1)),
            "title": title,
            "title_plain": C.strip_latex_to_text(title),
            "starred": bool(rec.get("star")),
            "file": loc["file"],
            "line": loc["line"],
        })
        if len(sections) >= int(limits.get("max_sections", 300)):
            break

    # --- labels / refs / citations ----------------------------------------------
    labels = []
    for rec in C.find_commands(expanded_text, ["label"]):
        name = (rec.get("arg") or "").strip()
        if name:
            loc = _pos_to_loc(offsets, rec["start"])
            labels.append({"name": name, "file": loc["file"], "line": loc["line"]})
        if len(labels) >= int(limits.get("max_labels", 2000)):
            break
    label_names = {}
    for lb in labels:
        label_names.setdefault(lb["name"], []).append(lb)

    refs = []
    for rec in C.find_commands(expanded_text, policy.get("ref_commands") or []):
        arg = rec.get("arg") or ""
        targets = [x.strip() for x in arg.split(",") if x.strip()]
        loc = _pos_to_loc(offsets, rec["start"])
        for t in targets:
            refs.append({"command": rec["cmd"], "target": t, "file": loc["file"],
                         "line": loc["line"]})
        if len(refs) >= int(limits.get("max_refs", 5000)):
            break

    citations = []
    cite_cmds = policy.get("citation_commands") or []
    for rec in C.find_commands(expanded_text, cite_cmds):
        arg = rec.get("arg") or ""
        keys = [x.strip() for x in arg.split(",") if x.strip()]
        loc = _pos_to_loc(offsets, rec["start"])
        for k in keys:
            citations.append({"command": rec["cmd"], "key": k, "file": loc["file"],
                              "line": loc["line"]})
        if len(citations) >= int(limits.get("max_citations", 3000)):
            break

    # --- bibliography ------------------------------------------------------------
    bib_entries = []
    bib_issues = []
    if not bib_map and input_root is not None and input_root.is_dir():
        for p in sorted(input_root.rglob("*.bib")):
            t = C.read_text(p)
            if t is not None:
                bib_map[p.relative_to(input_root).as_posix()] = t
    for rel, text in sorted(bib_map.items()):
        parsed = C.parse_bib(text)
        for e in parsed["entries"]:
            e["source"] = rel
            bib_entries.append(e)
        for iss in parsed["issues"]:
            bib_issues.append({"file": rel, "issue": iss})
        if len(bib_entries) >= int(limits.get("max_bib_entries", 2000)):
            break
    inline_bibitems = []
    for rec in C.find_commands(expanded_text, ["bibitem"]):
        key = (rec.get("arg") or "").strip()
        if key:
            loc = _pos_to_loc(offsets, rec["start"])
            inline_bibitems.append({"key": key, "file": loc["file"], "line": loc["line"]})
    bib_by_key = {}
    bib_duplicates = []
    for e in bib_entries:
        if e["key"] in bib_by_key:
            bib_duplicates.append(e)
        else:
            bib_by_key[e["key"]] = e
    inline_keys = {b["key"] for b in inline_bibitems}
    all_keys = set(bib_by_key.keys()) | inline_keys

    bib_refs = []
    bib_ref_locs = []
    for rec in C.find_commands(expanded_text, ["bibliography"]):
        for name in [x.strip() for x in (rec.get("arg") or "").split(",") if x.strip()]:
            bib_refs.append(name)
            loc = _pos_to_loc(offsets, rec["start"])
            bib_ref_locs.append({"file": loc["file"], "line": loc["line"], "ref": name})
    for rec in C.find_commands(expanded_text, ["addbibresource"]):
        name = (rec.get("arg") or "").strip()
        if name:
            bib_refs.append(name)
            loc = _pos_to_loc(offsets, rec["start"])
            bib_ref_locs.append({"file": loc["file"], "line": loc["line"], "ref": name})
    bib_resolved, bib_missing_files = _resolve_bib_files(manuscript_root, input_root, bib_refs, bib_map)

    # --- floats / graphics / includes --------------------------------------------
    floats = []
    float_envs = policy.get("float_environments") or {"figure": "figure", "table": "table"}
    begin_pat = re.compile(r"\\begin\{(figure\*?|table\*?)\}(?:\[([^\]]*)\])?")
    for m in begin_pat.finditer(expanded_text):
        env = m.group(1)
        placement = m.group(2) or ""
        end_tok = "\\end{%s}" % env
        end_idx = expanded_text.find(end_tok, m.end())
        block = expanded_text[m.end():end_idx] if end_idx >= 0 else expanded_text[m.end():m.end() + 2000]
        loc = _pos_to_loc(offsets, m.start())
        cap_val, _ = _find_command_arg(block, "caption")
        lab_rec = C.find_commands(block, ["label"])
        label = (lab_rec[0].get("arg") or "").strip() if lab_rec else ""
        graphics = []
        for rec in C.find_commands(block, ["includegraphics"]):
            g = (rec.get("arg") or "").strip()
            if g:
                graphics.append(g)
        floats.append({
            "environment": env,
            "kind": float_envs.get(env, "figure"),
            "placement": placement,
            "has_caption": bool(cap_val and C.strip_latex_to_text(cap_val).strip()),
            "caption": C.strip_latex_to_text(cap_val or "")[:300],
            "label": label,
            "has_label": bool(label),
            "graphics": graphics,
            "resizebox": "\\resizebox" in block,
            "tabular": bool(re.search(r"\\begin\{(tabular|tabularx|longtable)\*?\}", block)),
            "file": loc["file"],
            "line": loc["line"],
        })
        if len(floats) >= int(limits.get("max_floats", 500)):
            break

    # graphics resolution
    missing_graphics = []
    graphic_records = []
    for fl in floats:
        for g in fl["graphics"]:
            target_dir = pathlib.Path(fl["file"]).parent if fl.get("file") else pathlib.Path(".")
            cand = _resolve_candidates(
                [manuscript_root / target_dir, manuscript_root, input_root],
                g, [".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg"])
            graphic_records.append({"path": g, "file": fl["file"], "line": fl["line"],
                                    "resolved": cand is not None})
            if cand is None:
                missing_graphics.append({"path": g, "file": fl["file"], "line": fl["line"]})

    missing_includes = [inc for inc in includes if inc.get("missing") or inc.get("cycle")]

    # --- per-file env/brace checks -----------------------------------------------
    environment_issues = []
    brace_issues = []
    for rel, text in sorted(tex_map.items()):
        if rel not in set(l["file"] for l in expanded_lines) and rel != main_file:
            # still inspect every supplied tex file for local balance
            pass
        for iss in _check_environments(rel, text):
            iss["check"] = "C03"
            environment_issues.append(iss)
        for iss in _check_balance(rel, text):
            iss["check"] = "C04"
            brace_issues.append(iss)

    # --- placeholders ------------------------------------------------------------
    placeholders = []
    for pat in policy.get("placeholder_patterns") or []:
        try:
            rx = re.compile(pat)
        except re.error:
            continue
        for m in rx.finditer(expanded_text):
            loc = _pos_to_loc(offsets, m.start())
            placeholders.append({"match": m.group(0)[:60], "pattern": pat,
                                 "file": loc["file"], "line": loc["line"]})
        if len(placeholders) > int(limits.get("max_findings_per_check", 50)):
            break

    # ---------------------------------------------------------------------------
    # Build check records
    # ---------------------------------------------------------------------------
    def cat(cid):
        return catalog.get(cid, {})

    # C01 pass
    checks.append(_finding(
        "C01", "manuscript_present", cat("C01").get("requirement", ""), "critical", "pass",
        {"tex_files": len(tex_map), "main_file": main_file},
        "at least one readable .tex manuscript", "tex_files >= 1", "manuscript.tex_files",
        [], extra={"basis": C.basis("manuscript.tex_files", len(tex_map), 1)}))

    # C02 document structure
    c02_issues = []
    if not documentclass.get("name"):
        c02_issues.append(_issue("missing \\documentclass", "major", [_loc(main_file, 1)],
                                 C.basis("documentclass", None, "present"),
                                 suggestion="add \\documentclass{article} or the supplied template class"))
    if not begin_document:
        c02_issues.append(_issue("missing \\begin{document}", "major", [_loc(main_file, 1)],
                                 C.basis("document.body", None, "present")))
    if begin_document and not end_document:
        c02_issues.append(_issue("missing \\end{document}", "major", [_loc(main_file, 1)],
                                 C.basis("document.end", None, "present")))
    checks.append(_finding(
        "C02", "document_structure", cat("C02").get("requirement", ""), "major",
        "review" if c02_issues else "pass",
        {"documentclass": documentclass.get("name"), "begin_document": begin_document,
         "end_document": end_document},
        "documentclass and balanced document environment present",
        "issues == 0", "documentclass", c02_issues))

    # C03 environment balance
    c03_issues = []
    for iss in environment_issues[:int(limits.get("max_findings_per_check", 50))]:
        c03_issues.append(_issue(
            "environment issue: %s (%s)" % (iss.get("kind"), iss.get("env")), "major",
            [_loc(iss.get("file"), iss.get("line", 1))],
            C.basis("environments", iss.get("env"), "balanced")))
    checks.append(_finding(
        "C03", "environment_balance", cat("C03").get("requirement", ""), "major",
        "review" if c03_issues else "pass",
        {"issues": len(environment_issues)}, "every \\begin has matching \\end",
        "issues == 0", "environments", c03_issues))

    # C04 brace & math balance
    c04_issues = []
    for iss in brace_issues[:int(limits.get("max_findings_per_check", 50))]:
        c04_issues.append(_issue(
            "balance issue: %s" % iss.get("kind"), "major",
            [_loc(iss.get("file"), iss.get("line", 1))],
            C.basis("balance", iss.get("kind"), "balanced")))
    checks.append(_finding(
        "C04", "brace_and_math_balance", cat("C04").get("requirement", ""), "major",
        "review" if c04_issues else "pass",
        {"issues": len(brace_issues)}, "braces and math delimiters balanced",
        "issues == 0", "balance", c04_issues))

    # C05 section hierarchy
    family = (policy.get("documentclass_families") or {}).get(documentclass.get("name", ""), "article")
    top_allowed = 1 if family == "article" else 0
    c05_issues = []
    prev_level = None
    for sec in sections:
        lvl = sec["level"]
        if family == "article" and sec["command"] == "chapter":
            c05_issues.append(_issue(
                "\\chapter used in article-family class %s" % documentclass.get("name"),
                "major", [_loc(sec["file"], sec["line"])],
                C.basis("section.level", lvl, family + " top level %d" % top_allowed),
                suggestion="use \\section or switch to report/book class"))
        if prev_level is None:
            if lvl > top_allowed:
                c05_issues.append(_issue(
                    "first section level skips from document top to %s" % sec["command"],
                    "major", [_loc(sec["file"], sec["line"])],
                    C.basis("section.level", lvl, top_allowed),
                    suggestion="promote to %s" % ("\\section" if top_allowed == 1 else "\\chapter")))
        elif lvl > prev_level + 1:
            c05_issues.append(_issue(
                "section level jumps from %d to %d at '%s'" % (prev_level, lvl, sec["title"]),
                "major", [_loc(sec["file"], sec["line"])],
                C.basis("section.level", lvl, prev_level + 1),
                suggestion="insert the missing intermediate level or promote this heading"))
        prev_level = lvl if prev_level is None or lvl < prev_level else prev_level
    checks.append(_finding(
        "C05", "section_hierarchy", cat("C05").get("requirement", ""), "major",
        "review" if c05_issues else "pass",
        {"sections": len(sections), "issues": len(c05_issues),
         "family": family, "top_level": top_allowed},
        "no skipped section levels", "issues == 0", "section.level", c05_issues))

    # C06 front matter required + abstentions
    present = {
        "title": bool(title_plain.strip()),
        "author": bool(author_plain.strip()),
        "abstract": bool(abstract_plain.strip()),
        "keywords": bool(keywords_plain.strip()),
        "documentclass": bool(documentclass.get("name")),
    }
    required_fields = list(hints.get("required_fields") or [])
    c06_issues = []
    for field in required_fields:
        if present.get(field, False):
            continue
        src = (hints.get("required_field_sources") or {}).get(field, "requirement")
        explicit = src not in ("policy_default",)
        sev = "critical" if explicit else "major"
        c06_issues.append(_issue(
            "required front-matter field '%s' is missing (%s)" % (field, src), sev,
            [_loc(main_file, 1)], C.basis("frontmatter.%s" % field, None, "present"),
            suggestion="add \\%s{...} before \\begin{document}" % field))
        add_abstention(field, "missing_required_field:%s" % field, "frontmatter.%s" % field,
                       None, "present", severity=sev, locator=_loc(main_file, 1),
                       resolution_hint="provide the declared %s field" % field)
    checks.append(_finding(
        "C06", "front_matter_required", cat("C06").get("requirement", ""), "major",
        "review" if c06_issues else "pass",
        {k: present.get(k, False) for k in ("title", "author", "abstract", "keywords")},
        "required fields present: %s" % ",".join(required_fields),
        "issues == 0", "frontmatter", c06_issues))

    # C07 labels unique
    c07_issues = []
    duplicate_labels = []
    for name, occ in sorted(label_names.items()):
        if len(occ) > 1:
            duplicate_labels.append(name)
            c07_issues.append(_issue(
                "duplicate label '%s' (%d definitions)" % (name, len(occ)), "major",
                [_loc(o["file"], o["line"]) for o in occ],
                C.basis("labels.unique", name, "unique"),
                suggestion="rename one label and update refs"))
    checks.append(_finding(
        "C07", "labels_unique", cat("C07").get("requirement", ""), "major",
        "review" if c07_issues else "pass",
        {"labels": len(labels), "duplicates": duplicate_labels},
        "every label name unique", "duplicates == 0", "labels.duplicate", c07_issues))

    # C08 refs resolved
    c08_issues = []
    unresolved_refs = []
    label_suggestions = {}
    for r in refs:
        if r["target"] not in label_names:
            unresolved_refs.append(r["target"])
            matches = difflib.get_close_matches(r["target"], list(label_names.keys()), n=3, cutoff=0.5)
            label_suggestions[r["target"]] = matches
            c08_issues.append(_issue(
                "reference \\%s{%s} is undefined" % (r["command"], r["target"]), "major",
                [_loc(r["file"], r["line"])],
                C.basis("refs.target", r["target"], "declared label"),
                suggestion=("closest declared labels: " + ", ".join(matches)) if matches
                else "declare a matching \\label or fix the reference"))
            if len(c08_issues) >= int(limits.get("max_findings_per_check", 50)):
                break
    checks.append(_finding(
        "C08", "refs_resolved", cat("C08").get("requirement", ""), "major",
        "review" if c08_issues else "pass",
        {"refs": len(refs), "unresolved": sorted(set(unresolved_refs))},
        "every ref target resolves", "unresolved == 0", "refs.unresolved", c08_issues))

    # C09 citations resolved
    c09_issues = []
    unresolved_cites = []
    cite_suggestions = {}
    wildcard = any(c["key"] == "*" for c in citations)
    for c in citations:
        if c["key"] == "*":
            continue
        if c["key"] not in all_keys:
            unresolved_cites.append(c["key"])
            matches = difflib.get_close_matches(c["key"], sorted(all_keys), n=3, cutoff=0.55)
            cite_suggestions[c["key"]] = matches
            c09_issues.append(_issue(
                "citation key '%s' is not in any .bib or \\bibitem" % c["key"], "major",
                [_loc(c["file"], c["line"])],
                C.basis("citations.key", c["key"], "declared bib key"),
                suggestion=("closest bib keys: " + ", ".join(matches)) if matches
                else "add a matching .bib entry or fix the key"))
            if len(c09_issues) >= int(limits.get("max_findings_per_check", 50)):
                break
    checks.append(_finding(
        "C09", "citations_resolved", cat("C09").get("requirement", ""), "major",
        "review" if c09_issues else "pass",
        {"citations": len(citations), "bib_keys": len(all_keys),
         "unresolved": sorted(set(unresolved_cites))},
        "every citation key resolves", "unresolved == 0", "citations.unresolved", c09_issues))

    # C10 bibliography validity
    c10_issues = []
    for miss in bib_missing_files:
        locs = [_loc(x["file"], x["line"]) for x in bib_ref_locs if x["ref"] == miss]
        c10_issues.append(_issue(
            "referenced bibliography file '%s' is missing" % miss, "major", locs,
            C.basis("bibliography.file", miss, "existing file"),
            suggestion="place %s.bib next to the manuscript" % miss))
    for dup in bib_duplicates[:20]:
        c10_issues.append(_issue(
            "duplicate bib key '%s'" % dup["key"], "major",
            [_loc(dup.get("source", "<bib>"), dup.get("line", 1))],
            C.basis("bibliography.key", dup["key"], "unique")))
    required_map = policy.get("bib_required_fields") or {}
    for e in bib_entries:
        req_fields = required_map.get(e["type"], required_map.get("default", []))
        missing = [f for f in req_fields if not str(e["fields"].get(f, "")).strip()]
        if missing:
            c10_issues.append(_issue(
                "bib entry '%s' (%s) missing fields: %s" % (e["key"], e["type"], ",".join(missing)),
                "major", [_loc(e.get("source", "<bib>"), e.get("line", 1))],
                C.basis("bibliography.fields", missing, "required for %s" % e["type"]),
                suggestion="complete the entry fields"))
            if len(c10_issues) >= int(limits.get("max_findings_per_check", 50)):
                break
    cited_keys = {c["key"] for c in citations if c["key"] != "*"}
    uncited = sorted(k for k in bib_by_key if k not in cited_keys and not wildcard)
    checks.append(_finding(
        "C10", "bibliography_valid", cat("C10").get("requirement", ""), "major",
        "review" if c10_issues else "pass",
        {"bib_entries": len(bib_entries), "duplicates": len(bib_duplicates),
         "missing_files": bib_missing_files, "uncited_entries": len(uncited),
         "uncited_keys": uncited[:50]},
        "referenced bib files exist, unique keys, required fields present",
        "issues == 0", "bibliography.issues", c10_issues))

    # C11 floats valid
    c11_issues = []
    for fl in floats:
        loc = [_loc(fl["file"], fl["line"])]
        if fl["kind"] == "figure" and float_envs.get(fl["environment"]) == "figure":
            pass
        if not fl["has_caption"]:
            c11_issues.append(_issue(
                "%s without caption at line %d" % (fl["environment"], fl["line"]), "major", loc,
                C.basis("float.caption", fl["environment"], "caption present"),
                suggestion="add \\caption{...}"))
        if not fl["has_label"]:
            c11_issues.append(_issue(
                "%s without \\label at line %d" % (fl["environment"], fl["line"]), "major", loc,
                C.basis("float.label", fl["environment"], "label present"),
                suggestion="add \\label{%s:%d}" % ("fig" if fl["kind"] == "figure" else "tab", fl["line"])))
        bad_chars = sorted(set(ch for ch in fl["placement"]
                               if ch not in (policy.get("float_valid_placements") or "htbp!H")))
        if bad_chars:
            c11_issues.append(_issue(
                "invalid float placement '%s' at line %d" % (fl["placement"], fl["line"]),
                "minor", loc,
                C.basis("float.placement", fl["placement"],
                        policy.get("float_valid_placements", "htbp!H"))))
        if fl["has_label"] and fl["label"] not in {r["target"] for r in refs}:
            c11_issues.append(_issue(
                "float label '%s' is never referenced" % fl["label"], "info", loc,
                C.basis("float.referenced", fl["label"], "referenced in text")))
    for mg in missing_graphics:
        c11_issues.append(_issue(
            "graphics file '%s' not found for include at %s:%s"
            % (mg["path"], mg["file"], mg["line"]), "major",
            [_loc(mg["file"], mg["line"])],
            C.basis("float.graphic", mg["path"], "existing file"),
            suggestion="place the graphic under the manuscript tree or fix the path"))
    checks.append(_finding(
        "C11", "floats_valid", cat("C11").get("requirement", ""), "major",
        "review" if c11_issues else "pass",
        {"floats": len(floats), "figures": sum(1 for f in floats if f["kind"] == "figure"),
         "tables": sum(1 for f in floats if f["kind"] == "table"),
         "missing_graphics": len(missing_graphics)},
        "floats have captions, labels, valid placement and existing graphics",
        "major issues == 0", "float.issues", c11_issues))

    # C12 includes resolved
    c12_issues = []
    for inc in includes:
        if inc.get("missing"):
            c12_issues.append(_issue(
                "\\%s{%s} target does not exist" % (inc["directive"], inc["target"]), "major",
                [_loc(inc["file"], inc["line"])],
                C.basis("includes.target", inc["target"], "existing file")))
        elif inc.get("cycle"):
            c12_issues.append(_issue(
                "include cycle at \\%s{%s}" % (inc["directive"], inc["target"]), "major",
                [_loc(inc["file"], inc["line"])],
                C.basis("includes.cycle", inc["target"], "acyclic includes")))
    checks.append(_finding(
        "C12", "includes_resolved", cat("C12").get("requirement", ""), "major",
        "review" if c12_issues else "pass",
        {"includes": len(includes), "tex_files": len(tex_map),
         "missing": len(missing_includes)},
        "every include resolves without cycles", "issues == 0", "includes.issues", c12_issues))

    # C13 template compliance
    template_class = None
    template_info = {}
    for rel, text in sorted(template_map.items()):
        if rel.endswith(".cls"):
            m = re.search(r"\\ProvidesClass\s*\{([^}]+)\}", text)
            if m:
                template_class = m.group(1).strip()
                load = re.search(r"\\LoadClass(?:\[[^\]]*\])?\s*\{([^}]+)\}", text)
                template_info = {"class_file": rel, "provided_class": template_class,
                                 "loaded_class": load.group(1).strip() if load else None}
                break
    if hints.get("template_class"):
        template_class = template_class or str(hints.get("template_class")).strip()
    c13_issues = []
    if template_class and documentclass.get("name") and documentclass["name"] != template_class:
        c13_issues.append(_issue(
            "documentclass '%s' does not match template class '%s'"
            % (documentclass["name"], template_class), "major",
            [_loc(main_file, documentclass.get("line", 1))],
            C.basis("template.class", documentclass["name"], template_class),
            suggestion="set \\documentclass{%s} and copy the template class file" % template_class))
    elif template_class and not documentclass.get("name"):
        c13_issues.append(_issue(
            "supplied template class '%s' is not selected by \\documentclass" % template_class,
            "major", [_loc(main_file, 1)],
            C.basis("template.class", None, template_class)))
    # required files from case.json
    case = {}
    required_files = []
    for key in ("required_files", "requiredFiles"):
        pass
    checks.append(_finding(
        "C13", "template_compliance", cat("C13").get("requirement", ""), "major",
        "review" if c13_issues else "pass",
        {"template_class": template_class, "documentclass": documentclass.get("name"),
         "template_files": sorted(template_map.keys())},
        "documentclass matches supplied template class",
        "issues == 0", "template.class", c13_issues))

    # C14 placeholders
    c14_issues = []
    for ph in placeholders[:int(limits.get("max_findings_per_check", 50))]:
        c14_issues.append(_issue(
            "placeholder '%s' remains" % ph["match"], "minor", [_loc(ph["file"], ph["line"])],
            C.basis("placeholders", ph["match"], "none")))
    checks.append(_finding(
        "C14", "placeholders_scan", cat("C14").get("requirement", ""), "minor",
        "review" if c14_issues else "pass",
        {"placeholders": len(placeholders)}, "no TODO/FIXME/empty cite/ref placeholders",
        "issues == 0", "placeholders", c14_issues))

    # required sections (abstentions + C05 supplemental? Put into C06? separate check row)
    required_sections = list(hints.get("required_sections") or [])
    section_titles = [s["title"] for s in sections]
    missing_sections = []
    seen_missing_sections = set()
    for req in required_sections:
        if not any(_matches_required_section(t, req, policy) for t in section_titles):
            key = str(req).casefold()
            if key in seen_missing_sections:
                continue
            seen_missing_sections.add(key)
            missing_sections.append(req)
            add_abstention(
                "section:%s" % req, "missing_required_section:%s" % req,
                "sections.required", req, "present", severity="critical",
                locator=_loc(main_file, 1),
                resolution_hint="add the required section '%s' or document why it does not apply" % req)
    # attach missing section review issues to C05 (hierarchy) as a separate field
    for req in missing_sections:
        checks[4]["issues"].append(_issue(
            "required section '%s' is missing" % req, "critical",
            [_loc(main_file, 1)], C.basis("sections.required", req, "present")))
    if missing_sections:
        checks[4]["status"] = "review"
        checks[4]["basis"] = C.basis("sections.required", missing_sections, 0)

    # suggestions from structural findings
    for r in refs:
        if r["target"] not in label_names:
            matches = label_suggestions.get(r["target"]) or difflib.get_close_matches(
                r["target"], list(label_names.keys()), n=2, cutoff=0.5)
            suggested.append({
                "finding": "undefined_ref", "location": _loc(r["file"], r["line"]),
                "target": r["target"],
                "fix": ("use \\ref{%s}" % matches[0]) if matches else "define \\label{%s} or correct the target" % r["target"],
                "basis": C.basis("refs.target", r["target"], "declared label"),
            })
    for c in citations:
        if c["key"] != "*" and c["key"] not in all_keys:
            matches = cite_suggestions.get(c["key"]) or difflib.get_close_matches(
                c["key"], sorted(all_keys), n=2, cutoff=0.55)
            suggested.append({
                "finding": "undefined_citation", "location": _loc(c["file"], c["line"]),
                "key": c["key"],
                "fix": ("use \\cite{%s}" % matches[0]) if matches else "add a .bib entry with key '%s' or correct the key" % c["key"],
                "basis": C.basis("citations.key", c["key"], "declared bib key"),
            })
    for fl in floats:
        if not fl["has_label"]:
            suggested.append({
                "finding": "float_missing_label", "location": _loc(fl["file"], fl["line"]),
                "fix": "add \\label{%s:<slug>} inside the %s" % (
                    "fig" if fl["kind"] == "figure" else "tab", fl["environment"]),
                "basis": C.basis("float.label", fl["environment"], "label present"),
            })
        if not fl["has_caption"]:
            suggested.append({
                "finding": "float_missing_caption", "location": _loc(fl["file"], fl["line"]),
                "fix": "add \\caption{...} inside the %s" % fl["environment"],
                "basis": C.basis("float.caption", fl["environment"], "caption present"),
            })
    for req in missing_sections:
        suggested.append({
            "finding": "missing_required_section", "location": _loc(main_file, 1),
            "fix": "add a section matching '%s' or revise the task constraints" % req,
            "basis": C.basis("sections.required", req, "present"),
        })
    for issue in c05_issues:
        suggested.append({
            "finding": "section_hierarchy", "location": issue["locations"][0] if issue["locations"] else {},
            "fix": issue.get("suggestion", "fix the section hierarchy"),
            "basis": issue["basis"],
        })
    suggested = suggested[:int(limits.get("max_suggested_fixes", 100))]

    # unit extraction
    units = _extract_units(expanded_lines, policy)

    # counts
    counts = {
        "tex_files": len(tex_map),
        "sections": len(sections),
        "labels": len(labels),
        "refs": len(refs),
        "citations": len(citations),
        "bib_entries": len(bib_entries),
        "floats": len(floats),
        "figures": sum(1 for f in floats if f["kind"] == "figure"),
        "tables": sum(1 for f in floats if f["kind"] == "table"),
        "includes": len(includes),
        "units": len(units),
        "environment_issues": len(environment_issues),
        "brace_issues": len(brace_issues),
        "placeholders": len(placeholders),
        "required_fields": len(required_fields),
        "required_sections": len(required_sections),
        "missing_required_fields": sum(1 for i in c06_issues if i["severity"] in ("critical", "major")),
        "missing_required_sections": len(missing_sections),
    }

    return {
        "ok": True,
        "main_file": main_file,
        "tex_files": sorted(tex_map.keys()),
        "documentclass": documentclass,
        "packages": packages,
        "title": title_plain,
        "author": author_plain,
        "abstract": abstract_plain,
        "keywords": keywords_plain,
        "date": C.strip_latex_to_text(date_val or ""),
        "begin_document": begin_document,
        "end_document": end_document,
        "sections": sections,
        "labels": labels,
        "refs": refs,
        "citations": citations,
        "bib": {
            "entries": [{"key": e["key"], "type": e["type"], "fields": e["fields"],
                         "source": e.get("source"), "line": e.get("line")}
                        for e in bib_entries],
            "duplicates": [d["key"] for d in bib_duplicates],
            "inline_bibitems": inline_bibitems,
            "referenced_files": bib_refs,
            "resolved_files": bib_resolved,
            "missing_files": bib_missing_files,
            "uncited_keys": uncited,
            "issues": bib_issues,
        },
        "floats": floats,
        "includes": includes,
        "missing_includes": missing_includes,
        "missing_graphics": missing_graphics,
        "graphics": graphic_records,
        "environment_issues": environment_issues,
        "brace_issues": brace_issues,
        "placeholders": placeholders,
        "template": {"class": template_class, **template_info,
                     "files": sorted(template_map.keys())},
        "main_text": main_text,
        "expanded_text": expanded_text,
        "units": units,
        "required_fields": required_fields,
        "required_sections": required_sections,
        "missing_required_fields": [f for f in required_fields if not present.get(f, False)],
        "missing_required_sections": missing_sections,
        "checks": checks,
        "abstentions": abstentions,
        "suggested_fixes": suggested,
        "decisions": decisions,
        "counts": counts,
    }
