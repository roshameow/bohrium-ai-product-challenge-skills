#!/usr/bin/env python3
"""tex_complete.py - deterministic manuscript completion and requirement checks.

Two jobs, both deterministic and standard-library only:

1. repair_manuscript(): apply *safe, mechanically determinable* repairs to the
   output manuscript tree before analysis, recording every edit:
     * close an unclosed environment immediately before the next section /
       bibliography / \\end{document} boundary (or at EOF);
     * append \\end{document} when \\begin{document} exists without it;
     * switch \\documentclass to a supplied template class from a real .cls file;
     * resolve \\ref targets whose casefold matches one declared label, or infer a
       missing \\label for a unique matching section (e.g. \\ref{sec:results} and
       an unlabeled \\section{Results});
     * fix a \\cite key to a unique very close .bib key (ratio >= 0.85);
     * fill missing title/author/abstract/keywords/required sections from the
       supplied material, each with a verified `% @source` marker (never invented).
   Anything uncertain is left untouched and reported in the analysis instead.

2. evaluate_requirements(): turn explicit requirements in task.md / case.json
   (equation, table, figure, citation, bibliography, bilingual text, required
   file / field / section) into a checklist with met/unmet status, evidence,
   source quote + locator, and a C15 check record for unmet items.
"""
from __future__ import annotations

import difflib
import json
import pathlib
import re

import texcore as C

VERBATIM_ENVS = {"verbatim", "verbatim*", "Verbatim", "lstlisting", "minted", "comment"}
BOUNDARY_RE = re.compile(
    r"^[ \t]*\\(?:part|chapter|section|subsection|subsubsection|appendix|"
    r"bibliographystyle|bibliography|printbibliography|"
    r"end\s*\{document\}|begin\s*\{thebibliography\})")
ENV_TOKEN_RE = re.compile(r"\\(begin|end)\s*\{([A-Za-z*]+)\}")
REQ_PATH_RE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]*)\}")
REF_CMD_FAMILY = ["ref", "eqref", "autoref", "pageref", "cref", "Cref", "nameref", "vref", "Vref"]
SEC_LABEL_PREFIXES = {"sec", "section", "chap", "chapter", "subsec", "ssec", "app", "appendix"}
MAX_REPAIRS = 200


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _mask_keep_len(text):
    """Replace comment spans and verbatim bodies with spaces, preserving offsets."""
    out = list(text)
    n = len(text)
    i = 0
    while i < n:
        c = text[i]
        if c == "%" and (i == 0 or text[i - 1] != "\\"):
            j = text.find("\n", i)
            if j < 0:
                j = n
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        i += 1
    masked = "".join(out)
    for env in sorted(VERBATIM_ENVS):
        pat = re.compile(r"\\begin\s*\{" + re.escape(env) + r"\}(.*?)\\end\s*\{"
                         + re.escape(env) + r"\}", re.S)

        def repl(m):
            body = re.sub(r"[^\n]", " ", m.group(1))
            return m.group(0)[:m.start(1) - m.start(0)] + body + m.group(0)[m.end(1) - m.start(0):]

        masked = pat.sub(repl, masked)
    return masked


def _line_starts(text):
    starts = [0]
    for m in re.finditer(r"\n", text):
        starts.append(m.end())
    return starts


def _line_of(pos, starts):
    lo, hi = 0, len(starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if starts[mid] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1


def _slug(text):
    s = re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold())
    return " ".join(s.split())


def _latex_escape(text):
    s = str(text or "")
    for a, b in (("\\", r"\textbackslash{}"), ("{", r"\{"), ("}", r"\}"),
                 ("$", r"\$"), ("&", r"\&"), ("#", r"\#"), ("_", r"\_"),
                 ("%", r"\%"), ("~", r"\textasciitilde{}"), ("^", r"\textasciicircum{}")):
        s = s.replace(a, b)
    return s


def _marker_line(locator, quote, policy):
    max_q = int((policy.get("limits") or {}).get("max_quote_chars", 600))
    q = C.norm_ws(quote).replace("::", ":").replace("\n", " ")
    if len(q) > max_q:
        q = q[:max_q].rstrip()
    return "% @source {} :: {}".format(locator, q)


def _record(rule, target, line, summary, offending, limit, locator=None, quote=None):
    rec = {
        "kind": "repaired",
        "rule": rule,
        "target": target,
        "line": line,
        "summary": str(summary)[:240],
        "basis_field": "repair.%s" % rule,
        "offending_value": offending,
        "limit": limit,
    }
    if locator:
        rec["source_locator"] = locator
    if quote:
        rec["quote"] = C.norm_ws(quote)[:300]
    return rec


# ---------------------------------------------------------------------------
# repairs
# ---------------------------------------------------------------------------

def _repair_environments(rel, text, records, skipped):
    """Close unclosed environments before structural boundaries; append \\end{document}."""
    masked = _mask_keep_len(text)
    starts = _line_starts(text)
    events = []  # (pos, kind, payload)
    for m in ENV_TOKEN_RE.finditer(masked):
        events.append((m.start(), m.group(1), m.group(2)))
    for m in re.finditer(BOUNDARY_RE.pattern, masked, re.M):
        # line-leading boundary commands (leading blanks are only spaces/tabs)
        events.append((m.start(), "boundary", m.group(0).strip()))
    events.sort(key=lambda e: (e[0], 0 if e[1] in ("end", "boundary") else 1))

    insertions = []  # (pos, order, text, record)
    stack = []
    counter = 0
    is_doc_boundary = lambda payload: payload.startswith("\\end") and "{document}" in payload.replace(" ", "")
    for pos, kind, payload in events:
        if kind == "boundary":
            if is_doc_boundary(payload):
                # close open envs before \end{document}, but not document itself
                pass
            closable = [e for e in stack if e != "document"]
            if closable:
                counter += 1
                block = "\n".join("\\end{%s}" % e for e in reversed(closable))
                ln = _line_of(pos, starts)
                insertions.append((pos, counter, block + "\n",
                                   [e for e in reversed(closable)], ln))
                stack = [e for e in stack if e == "document"]
            continue
        if kind == "begin":
            if payload in VERBATIM_ENVS:
                # verbatim body is masked; the tokens themselves still occur once
                pass
            stack.append(payload)
            continue
        if kind == "end":
            if payload in stack:
                idx = len(stack) - 1 - stack[::-1].index(payload)
                above = stack[idx + 1:]
                if above:
                    counter += 1
                    ln = _line_of(pos, starts)
                    block = "\n".join("\\end{%s}" % e for e in reversed(above)) + "\n"
                    insertions.append((pos, counter, block, [e for e in reversed(above)], ln))
                stack = stack[:idx]
            else:
                skipped.append({"rule": "close_unclosed_envs", "file": rel,
                                "reason": "unmatched \\end{%s}" % payload,
                                "line": _line_of(pos, starts)})
    trailing = [e for e in stack if e != "document"]
    if trailing:
        counter += 1
        pos = len(text)
        ln = len(text.splitlines())
        block = "\n".join("\\end{%s}" % e for e in reversed(trailing)) + "\n"
        insertions.append((pos, counter, block, [e for e in reversed(trailing)], ln))
        stack = [e for e in stack if e == "document"]

    new_text = text
    if insertions:
        parts = []
        last = 0
        for pos, _order, block, envs, ln in sorted(insertions, key=lambda x: (x[0], x[1])):
            if pos < last:
                pos = last
            parts.append(new_text[last:pos])
            if pos == len(new_text) and new_text and not new_text.endswith("\n"):
                parts.append("\n")
            parts.append(block)
            last = pos
            for e in envs:
                records.append(_record(
                    "close_unclosed_envs", rel, ln,
                    "inserted \\end{%s} to close an unclosed environment" % e,
                    "\\begin{%s} without \\end{%s}" % (e, e), "balanced environments"))
        parts.append(new_text[last:])
        new_text = "".join(parts)

    masked2 = _mask_keep_len(new_text)
    has_begin = re.search(r"\\begin\s*\{document\}", masked2) is not None
    has_end = re.search(r"\\end\s*\{document\}", masked2) is not None
    if has_begin and not has_end:
        if new_text and not new_text.endswith("\n"):
            new_text += "\n"
        new_text += "\\end{document}\n"
        records.append(_record(
            "append_end_document", rel, len(new_text.splitlines()),
            "appended \\end{document} (document environment was never closed)",
            "\\begin{document} without \\end{document}", "balanced document environment"))
    return new_text


def _replace_documentclass(text, target, rel, records):
    masked = _mask_keep_len(text)
    m = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", masked)
    if not m:
        return text, False
    old = m.group(2).strip()
    if old == target:
        return text, False
    opts = m.group(1)
    new_cmd = "\\documentclass%s{%s}" % ("[%s]" % opts if opts else "", target)
    new_text = text[:m.start()] + new_cmd + text[m.end():]
    records.append(_record(
        "switch_documentclass", rel, _line_of(m.start(), _line_starts(text)),
        "switched \\documentclass{%s} to supplied template class %s" % (old, target),
        old, target))
    return new_text, True


def _rewrite_cmd_arg(text, cmd, old, new, rel, records, rule):
    """Replace one key inside \\cmd[...]{a,b} across the text (all occurrences)."""
    changed = 0
    out = []
    last = 0
    pat = re.compile(r"\\%s(?![A-Za-z])\*?((?:\s*\[[^\]]*\])*)\s*\{([^}]*)\}" % re.escape(cmd))
    for m in pat.finditer(text):
        arg = m.group(2)
        items = arg.split(",")
        new_items = []
        hit = False
        for it in items:
            if it.strip() == old:
                lead = it[:len(it) - len(it.lstrip())]
                trail = it[len(it.rstrip()):]
                new_items.append(lead + new + trail)
                hit = True
            else:
                new_items.append(it)
        if not hit:
            continue
        changed += 1
        out.append(text[last:m.start(2)])
        out.append(",".join(new_items))
        last = m.end(2)
        records.append(_record(
            rule, rel, _line_of(m.start(), _line_starts(text)),
            "rewrote \\%s{%s} to \\%s{%s}" % (cmd, old, cmd, new),
            old, new))
    if not changed:
        return text, 0
    out.append(text[last:])
    return "".join(out), changed


def _section_has_label(sec, labels, sections):
    others = [s["line"] for s in sections
              if s["file"] == sec["file"] and s["line"] > sec["line"]]
    upper = min(others) if others else sec["line"] + 6
    upper = min(upper, sec["line"] + 8)
    for lb in labels:
        if lb["file"] == sec["file"] and sec["line"] <= lb["line"] <= max(sec["line"] + 1, upper):
            return True
    return False


def _insert_after_line(text, line_no, block):
    lines = text.splitlines()
    if line_no < 1:
        line_no = 0
    if line_no > len(lines):
        line_no = len(lines)
    lines.insert(line_no, block)
    return "\n".join(lines) + ("\n" if text.endswith("\n") or not text else "")


def _insert_before_line(text, line_no, block):
    lines = text.splitlines()
    idx = max(0, min(len(lines), line_no - 1))
    lines.insert(idx, block)
    return "\n".join(lines) + ("\n" if text.endswith("\n") or not text else "")


def _material_quote_and_locator(discover, text, fallback_locator, fallback_quote, policy):
    """Locate a paragraph in material sources; return (locator, quote)."""
    quote = C.norm_ws(text)
    max_q = int((policy.get("limits") or {}).get("max_quote_chars", 600))
    if len(quote) > max_q:
        quote = quote[:max_q].rstrip()
    locator = fallback_locator
    try:
        import tex_build as B
        found = B._locate_in_materials(discover, text, fallback=fallback_locator)
        if found:
            locator = found
    except Exception:  # noqa: BLE001
        pass
    if not locator:
        locator = fallback_locator or "material"
    return locator, (quote or C.norm_ws(fallback_quote or ""))


def _material_for_completion(discover, policy):
    try:
        import tex_build as B
        mat = B._extract_material_structure(discover, policy)
    except Exception:  # noqa: BLE001
        mat = {"title": "", "authors": [], "abstract": "", "keywords": [], "sections": [],
               "references": [], "source_used": []}
    return mat


def _material_section_for(required_title, material, policy):
    key = _slug(required_title)
    for sec in material.get("sections") or []:
        h = _slug(sec.get("heading"))
        if not h or not (sec.get("paragraphs") or []):
            continue
        if h == key or h.startswith(key) or key in h:
            return sec
    terms = None
    for canonical, vals in (policy.get("section_hint_terms") or {}).items():
        norm = [str(canonical).casefold()] + [str(v).casefold() for v in vals]
        if str(required_title).casefold() in norm:
            terms = norm
            break
    if terms:
        for sec in material.get("sections") or []:
            h = str(sec.get("heading") or "").casefold()
            if h and any(t == h or t in h for t in terms) and (sec.get("paragraphs") or []):
                return sec
    return None


def _canonical_order(title, policy):
    t = str(title or "").casefold()
    order = ["introduction", "methods", "results", "discussion", "conclusion"]
    for canonical in order:
        terms = [canonical] + [str(x).casefold() for x in
                               (policy.get("section_hint_terms") or {}).get(canonical, [])]
        if any(x == t or x in t for x in terms):
            return order.index(canonical)
    return len(order)


def _complete_from_material(discover, analysis, hints, manuscript_root, main_rel,
                            policy, records, skipped, decisions):
    if not discover.get("material_files"):
        return 0
    mat = _material_for_completion(discover, policy)
    added = 0
    main_path = pathlib.Path(manuscript_root) / main_rel
    text = C.read_text(main_path)
    if text is None:
        return 0
    required_fields = [f.casefold() for f in (hints.get("required_fields") or [])]
    required_sections = list(hints.get("required_sections") or [])

    # --- front matter: title / author -----------------------------------------
    if "title" in required_fields and not (analysis.get("title") or "").strip() \
            and (mat.get("title") or "").strip():
        title_tex = _latex_escape(mat["title"])
        masked = _mask_keep_len(text)
        if re.search(r"\\title\s*\{\s*\}", masked):
            text2 = re.sub(r"\\title\s*\{\s*\}", lambda _m: "\\title{%s}" % title_tex, text, count=1)
            rule = "fill_title_from_material"
        else:
            m = re.search(r"\\begin\s*\{document\}", masked)
            if not m:
                skipped.append({"rule": "fill_title_from_material", "file": main_rel,
                                "reason": "no \\begin{document}"})
                m = None
            line_no = _line_of(m.start(), _line_starts(text)) if m else None
            text2 = _insert_before_line(text, line_no, "\\title{%s}\n" % title_tex) if line_no else text
            rule = "fill_title_from_material"
        if text2 != text:
            records.append(_record(
                rule, main_rel, 1, "filled required title from supplied material",
                None, "required field title present", locator=(mat.get("source_used") or ["material"])[0]))
            text = text2
            added += 1
    if "author" in required_fields and not (analysis.get("author") or "").strip() \
            and (mat.get("authors") or []):
        author_tex = " \\and ".join(_latex_escape(a) for a in mat["authors"])
        masked = _mask_keep_len(text)
        if re.search(r"\\author\s*\{\s*\}", masked):
            text2 = re.sub(r"\\author\s*\{\s*\}", lambda _m: "\\author{%s}" % author_tex, text, count=1)
        else:
            m = re.search(r"\\begin\s*\{document\}", masked)
            text2 = text
            if m:
                line_no = _line_of(m.start(), _line_starts(text))
                text2 = _insert_before_line(text, line_no, "\\author{%s}\n" % author_tex)
        if text2 != text:
            records.append(_record(
                "fill_author_from_material", main_rel, 1,
                "filled required author from supplied material", None,
                "required field author present",
                locator=(mat.get("source_used") or ["material"])[0]))
            text = text2
            added += 1

    # --- abstract -------------------------------------------------------------
    if "abstract" in required_fields and not (analysis.get("abstract") or "").strip() \
            and (mat.get("abstract") or "").strip():
        quote_loc, quote = _material_quote_and_locator(
            discover, mat["abstract"], (mat.get("source_used") or ["material"])[0], mat["abstract"], policy)
        block = "%s\n\\begin{abstract}\n%s\n\\end{abstract}\n" % (
            _marker_line(quote_loc, quote, policy), _latex_escape(mat["abstract"]))
        masked = _mask_keep_len(text)
        m_mk = re.search(r"\\maketitle\b[^\n]*", masked)
        m_bd = re.search(r"\\begin\s*\{document\}", masked)
        if m_mk:
            line_no = _line_of(m_mk.end(), _line_starts(text))
            text2 = _insert_after_line(text, line_no, "\n" + block)
        elif m_bd:
            line_no = _line_of(m_bd.end(), _line_starts(text))
            text2 = _insert_after_line(text, line_no, "\n" + block)
        else:
            text2 = text
        if text2 != text:
            records.append(_record(
                "fill_abstract_from_material", main_rel, 1,
                "inserted required abstract from supplied material with @source marker",
                None, "required field abstract present", locator=quote_loc, quote=quote))
            text = text2
            added += 1

    # --- keywords -------------------------------------------------------------
    if "keywords" in required_fields and not (analysis.get("keywords") or "").strip() \
            and (mat.get("keywords") or []):
        kw_text = ", ".join(_latex_escape(str(k)) for k in mat["keywords"])
        masked = _mask_keep_len(text)
        pre_lines = []
        if not re.search(r"\\providecommand\s*\{\\keywords\}|\\newcommand\s*\{\\keywords\}|\\def\s*\\keywords\b", masked):
            pre_lines.append("\\providecommand{\\keywords}[1]{\\par\\noindent\\textbf{Keywords:} #1\\par}")
        m_bd = re.search(r"\\begin\s*\{document\}", masked)
        if not m_bd:
            skipped.append({"rule": "fill_keywords_from_material", "file": main_rel,
                            "reason": "no \\begin{document}"})
        else:
            if pre_lines:
                bd_line = _line_of(m_bd.start(), _line_starts(text))
                text = _insert_before_line(text, bd_line, "\n".join(pre_lines) + "\n")
                masked = _mask_keep_len(text)
                m_bd = re.search(r"\\begin\s*\{document\}", masked)
            bd_line = _line_of(m_bd.start(), _line_starts(text))
            m_mk = re.search(r"\\maketitle\b[^\n]*", masked)
            m_abs = re.search(r"\\end\s*\{abstract\}", masked)
            if m_abs:
                ins_line = _line_of(m_abs.end(), _line_starts(text))
                text2 = _insert_after_line(text, ins_line, "\\keywords{%s}" % kw_text)
            elif m_mk:
                ins_line = _line_of(m_mk.end(), _line_starts(text))
                text2 = _insert_after_line(text, ins_line, "\\keywords{%s}" % kw_text)
            else:
                text2 = _insert_after_line(text, bd_line, "\\keywords{%s}" % kw_text)
            if text2 != text:
                records.append(_record(
                    "fill_keywords_from_material", main_rel, 1,
                    "inserted required keywords from supplied material and a safe \\keywords definition",
                    None, "required field keywords present",
                    locator=(mat.get("source_used") or ["material"])[0]))
                text = text2
                added += 1

    # --- required sections ----------------------------------------------------
    existing_titles = [s.get("title_plain") or s.get("title") or "" for s in (analysis.get("sections") or [])]
    sec_index = 0
    for req in required_sections:
        try:
            import tex_analyze as A
            if any(A._matches_required_section(t, req, policy) for t in existing_titles):
                continue
        except Exception:  # noqa: BLE001
            if any(_slug(t) == _slug(req) for t in existing_titles):
                continue
        sec = _material_section_for(req, mat, policy)
        if not sec:
            skipped.append({"rule": "fill_required_section_from_material", "file": main_rel,
                            "reason": "no matching material section for '%s'" % req})
            continue
        heading = sec.get("heading") or req
        sec_index += 1
        slug = re.sub(r"[^a-z0-9]+", "-", str(req).casefold()).strip("-") or ("sec%d" % sec_index)
        label = "sec:%s" % slug
        block_lines = ["", "\\section{%s}" % _latex_escape(heading), "\\label{%s}" % label]
        for para in sec.get("paragraphs") or []:
            q = C.norm_ws(para)
            if not q:
                continue
            fallback_loc = "%s#/sections" % ((mat.get("source_used") or ["material"])[0])
            loc, quote = _material_quote_and_locator(discover, para, fallback_loc, para, policy)
            block_lines.append("")
            block_lines.append(_marker_line(loc, quote, policy))
            block_lines.append(_latex_escape(para))
        block = "\n".join(block_lines) + "\n"
        # choose insertion point before bibliography / end document / later section
        masked = _mask_keep_len(text)
        lines = text.splitlines()
        insert_at = None
        order_req = _canonical_order(req, policy)
        existing = [s for s in (analysis.get("sections") or []) if s.get("file") == main_rel]
        for s in existing:
            if _canonical_order(s.get("title_plain") or s.get("title"), policy) > order_req:
                insert_at = s.get("line")
                break
        if insert_at is None:
            for pat in (r"\\bibliographystyle\b", r"\\bibliography\b", r"\\printbibliography\b",
                        r"\\begin\s*\{thebibliography\}", r"\\end\s*\{document\}"):
                m = re.search(pat, masked)
                if m:
                    insert_at = _line_of(m.start(), _line_starts(text))
                    break
        if insert_at is None:
            insert_at = len(lines) + 1
        line_no = max(1, min(len(lines) + 1, int(insert_at)))
        text = _insert_before_line(text, line_no, block)
        existing_titles.append(heading)
        records.append(_record(
            "fill_required_section_from_material", main_rel, line_no,
            "inserted required section '%s' from supplied material with @source markers" % req,
            "missing required section: %s" % req, "required section present",
            locator=sec.get("locator_base")))
        added += 1
    if added:
        main_path.write_text(text, encoding="utf-8")
    return added


def repair_manuscript(discover, hints, analysis_pre, manuscript_root, input_dir, work_dir,
                      policy, build, enabled=True):
    """Apply safe deterministic repairs to the output manuscript tree."""
    manuscript_root = pathlib.Path(manuscript_root)
    result = {"enabled": bool(enabled), "applied_count": 0, "records": [], "decisions": [],
              "skipped": [], "rules": {}}
    records = result["records"]
    skipped = result["skipped"]
    decisions = result["decisions"]
    if not enabled:
        decisions.append(C.decision(
            "REPAIR_DISABLED", "repair.enabled", False, "repair enabled by default",
            "deterministic repairs were skipped by --no-repair", "info"))
        return result
    if not analysis_pre.get("ok"):
        return result
    main_rel = analysis_pre.get("main_file")
    if not main_rel:
        return result

    # --- environment balance on every .tex file -------------------------------
    for p in sorted(manuscript_root.rglob("*.tex")):
        rel = p.relative_to(manuscript_root).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        new_text = _repair_environments(rel, text, records, skipped)
        if new_text != text:
            p.write_text(new_text, encoding="utf-8")

    # --- template class -------------------------------------------------------
    main_path = manuscript_root / main_rel
    text = C.read_text(main_path) or ""
    template = analysis_pre.get("template") or {}
    target_class = template.get("class")
    if target_class and template.get("class_file") and \
            (analysis_pre.get("documentclass") or {}).get("name") != target_class:
        text, changed = _replace_documentclass(text, target_class, main_rel, records)
        if changed:
            main_path.write_text(text, encoding="utf-8")

    # --- refs: casefold match or infer missing section label -------------------
    labels = analysis_pre.get("labels") or []
    label_names = {lb["name"] for lb in labels}
    sections = analysis_pre.get("sections") or []
    label_names_cf = {}
    for name in sorted(label_names):
        label_names_cf.setdefault(name.casefold(), []).append(name)
    unresolved = []
    seen_ref = set()
    for r in analysis_pre.get("refs") or []:
        t = r.get("target")
        if not t or t in label_names or (t, r.get("file")) in seen_ref:
            continue
        seen_ref.add((t, r.get("file")))
        unresolved.append(r)
    for r in unresolved[:MAX_REPAIRS]:
        target = r["target"]
        cmd = r.get("command") or "ref"
        rel = r.get("file") or main_rel
        fpath = manuscript_root / rel
        if not fpath.is_file():
            continue
        ftext = C.read_text(fpath) or ""
        # (a) casefold-identical declared label
        cf = label_names_cf.get(target.casefold())
        if cf and len(cf) == 1 and cf[0] != target:
            new_text, n = _rewrite_cmd_arg(ftext, cmd, target, cf[0], rel, records,
                                           "fix_ref_case")
            if n:
                fpath.write_text(new_text, encoding="utf-8")
                continue
        # (b) infer label on a unique matching unlabeled section
        prefix = target.split(":", 1)[0].casefold() if ":" in target else ""
        if prefix and prefix not in SEC_LABEL_PREFIXES:
            continue
        suffix = target.split(":", 1)[1] if ":" in target else target
        want = _slug(suffix)
        if not want:
            continue
        cands = []
        for s in sections:
            if s.get("file") != main_rel or s.get("starred"):
                continue
            st = _slug(s.get("title_plain") or s.get("title"))
            if st and (st == want or st.replace(" ", "-") == _slug(suffix)):
                if not _section_has_label(s, labels, sections):
                    cands.append(s)
        if len(cands) == 1:
            sec = cands[0]
            line_no = sec["line"]
            new_text = _insert_after_line(ftext, line_no, "\\label{%s}" % target)
            fpath.write_text(new_text, encoding="utf-8")
            labels.append({"name": target, "file": main_rel, "line": line_no + 1})
            label_names.add(target)
            records.append(_record(
                "infer_section_label", main_rel, line_no,
                "inserted \\label{%s} on the unique section '%s' matching the reference"
                % (target, sec.get("title_plain") or sec.get("title")),
                target, "declared label"))
            # if the section was in another file (not main), skip silently handled above

    # --- citation keys: unique very close bib key -----------------------------
    analysis_now = analysis_pre
    try:
        import tex_analyze as A
        analysis_now = A.analyze(manuscript_root, input_dir, policy, hints)
    except Exception:  # noqa: BLE001
        pass
    bib_keys = sorted({e["key"] for e in (analysis_now.get("bib") or {}).get("entries") or []} |
                      {(b or {}).get("key") for b in (analysis_now.get("bib") or {}).get("inline_bibitems") or [] if isinstance(b, dict)})
    bib_keys = [k for k in bib_keys if k]
    all_label_names = {lb["name"] for lb in analysis_now.get("labels") or []}
    for c in analysis_now.get("citations") or []:
        key = c.get("key")
        if not key or key == "*" or key in bib_keys:
            continue
        matches = difflib.get_close_matches(key, bib_keys, n=2, cutoff=0.85)
        if not matches:
            continue
        if len(matches) > 1:
            try:
                if difflib.SequenceMatcher(None, key, matches[0]).ratio() - \
                        difflib.SequenceMatcher(None, key, matches[1]).ratio() < 0.05:
                    continue
            except Exception:  # noqa: BLE001
                continue
        rel = c.get("file") or main_rel
        fpath = manuscript_root / rel
        if not fpath.is_file():
            continue
        ftext = C.read_text(fpath) or ""
        new_text, n = _rewrite_cmd_arg(ftext, c.get("command") or "cite", key, matches[0],
                                       rel, records, "fix_citation_key")
        if n:
            fpath.write_text(new_text, encoding="utf-8")

    # --- make a used \keywords command compile in any class -------------------
    try:
        main_text = C.read_text(main_path) or ""
        masked_main = _mask_keep_len(main_text)
        uses_kw = False
        for rec_kw in C.find_commands(masked_main, ["keywords", "keyword"]):
            if rec_kw.get("arg") is None:
                continue
            pre = masked_main[max(0, rec_kw["start"] - 48):rec_kw["start"]]
            if re.search(r"\\(?:providecommand|newcommand|renewcommand|def|DeclareRobustCommand)\s*\{?\s*$", pre):
                continue
            uses_kw = True
            break
        def_re = r"\\(?:providecommand|newcommand|renewcommand|def|DeclareRobustCommand)\s*\{?\s*\\keywords?\b"
        defined = bool(re.search(def_re, masked_main)) or \
            bool(re.search(r"\\newenvironment\s*\{keywords?\}", masked_main))
        if not defined:
            for k_rec in discover.get("files") or []:
                if k_rec.get("kind") == "template":
                    tpl_t = k_rec.get("text") or ""
                    if re.search(def_re, tpl_t) or re.search(r"\\newenvironment\s*\{keywords?\}", tpl_t):
                        defined = True
                        break
        if uses_kw and not defined:
            m_bd = re.search(r"\\begin\s*\{document\}", masked_main)
            if m_bd:
                line_no = _line_of(m_bd.start(), _line_starts(main_text))
                new_main = _insert_before_line(
                    main_text, line_no,
                    "\\providecommand{\\keywords}[1]{\\par\\noindent\\textbf{Keywords:} #1\\par}")
                main_path.write_text(new_main, encoding="utf-8")
                records.append(_record(
                    "define_keywords_command", main_rel, line_no,
                    "defined \\keywords with \\providecommand so the used command compiles in any class",
                    "\\keywords used without a definition", "command defined before use"))
    except Exception:  # noqa: BLE001
        pass

    # --- fill missing required fields/sections from material ------------------
    try:
        import tex_analyze as A
        analysis_now = A.analyze(manuscript_root, input_dir, policy, hints)
    except Exception:  # noqa: BLE001
        pass
    added = _complete_from_material(discover, analysis_now, hints, manuscript_root, main_rel,
                                    policy, records, skipped, decisions)

    # summary bookkeeping
    result["applied_count"] = len(records)
    by_rule = {}
    for rec in records:
        by_rule[rec["rule"]] = by_rule.get(rec["rule"], 0) + 1
    result["rules"] = by_rule
    if records:
        decisions.append(C.decision(
            "REPAIRS_APPLIED", "repair.applied", by_rule,
            "only safe mechanically determinable repairs; every edit recorded as change_record",
            "applied %d deterministic repair(s): %s" % (len(records), ", ".join(sorted(by_rule))),
            "info"))
    else:
        decisions.append(C.decision(
            "NO_REPAIR_NEEDED", "repair.applied", 0,
            "only safe mechanically determinable repairs",
            "no deterministic repair was needed or possible; see suggested_fixes", "info"))
    if skipped:
        result["skipped"] = skipped[:50]
    return result


# ---------------------------------------------------------------------------
# task requirements
# ---------------------------------------------------------------------------

REQ_CUE_CN = ["必须", "须", "需要", "至少", "包含", "包括", "给出", "加入", "添加",
              "补充", "提供", "写出", "写入", "保留", "要有", "应有", "配齐", "附上",
              "列出", "标注", "存在", "使用"]
REQ_CUE_EN = re.compile(
    r"\b(?:must|should|shall|need(?:s)?\s+to|include(?:s|d|ing)?|contain(?:s|ed|ing)?|"
    r"provide(?:s|d|ing)?|add(?:s|ed|ing)?|insert(?:s|ed)?|write(?:s|ten)?|"
    r"require(?:s|d)?|ensure|keep|is\s+present|are\s+present|has\s+to)\b", re.I)
REQ_TERMS = [
    ("math", re.compile(r"公式|方程|等式|\bequations?\b|\bformula(?:s|e)?\b|\bmath(?:ematics)?\b", re.I)),
    ("table", re.compile(r"表格|三线表|\btables?\b|\btabular\b|\blongtable\b", re.I)),
    ("figure", re.compile(r"插图|配图|\bfigures?\b|\bfig\.\s*\d", re.I)),
    ("citations", re.compile(r"引用文献|文献引用|引用标|引文|\bcitations?\b|\\cite|\bcite\b", re.I)),
    ("bibliography", re.compile(r"参考文献|\bbibliography\b|\breferences?\s+list\b|\breference\s+list\b", re.I)),
    ("bibliography_word", re.compile(r"\breferences?\b", re.I)),
    ("bilingual", re.compile(r"双语|中英|中文.{0,6}英文|英文.{0,6}中文|\bbilingual\b|chinese\s+and\s+english", re.I)),
]
FIELD_TERMS = [
    ("abstract", re.compile(r"\babstract\b|摘要", re.I)),
    ("keywords", re.compile(r"\bkeywords?\b|关键词", re.I)),
]
SECTION_TERMS = {
    "Introduction": re.compile(r"\bintroduction\b|引言|绪论", re.I),
    "Methods": re.compile(r"\bmethods?\b|\bmethodology\b|方法", re.I),
    "Results": re.compile(r"\bresults?\b|结果", re.I),
    "Discussion": re.compile(r"\bdiscussion\b|讨论", re.I),
    "Conclusion": re.compile(r"\bconclusions?\b|结论", re.I),
}
RESOLVE_WORD_RE = re.compile(r"解析|有效|定义|resolve[sd]?|valid|defined|correct|正确", re.I)
REF_MENTION_RE = re.compile(r"\\ref|cross[- ]?reference|交叉引用|引用标签", re.I)
CITE_MENTION_RE = re.compile(r"\\cite|citation\s+key|引用键", re.I)


def _task_sentences(discover, case):
    """Yield (locator, sentence) for task.md lines and case.json task strings."""
    out = []
    task_md = discover.get("task_md") or ""
    for i, line in enumerate(task_md.splitlines(), start=1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        for sent in re.split(r"(?<=[。；;!?])\s*|(?<=\.)\s+(?=[A-Z0-9`\\\u4e00-\u9fff])", raw):
            sent = sent.strip()
            if sent:
                out.append(("task.md#L%d-L%d" % (i, i), sent))
    if isinstance(case, dict):
        for key in ("task", "instruction", "instructions", "prompt", "requirements", "requirement"):
            val = case.get(key)
            if isinstance(val, str) and val.strip():
                for sent in re.split(r"(?<=[。；;!?])\s*|(?<=\.)\s+(?=[A-Z0-9`\\\u4e00-\u9fff])", val.strip()):
                    sent = sent.strip()
                    if sent:
                        out.append(("case.json#/%s" % key, sent))
    return out


def _has_cue(sentence):
    if REQ_CUE_EN.search(sentence):
        return True
    return any(c in sentence for c in REQ_CUE_CN)


def _check_status(kind, analysis, discover, hints, policy, manuscript_root, input_dir):
    limits = policy.get("limits") or {}
    if kind == "math":
        n = len(analysis.get("math_environments_detail") or [])
        total = n + int((analysis.get("counts") or {}).get("inline_math", 0) or 0) + \
            int((analysis.get("counts") or {}).get("display_math", 0) or 0)
        return total >= 1, {"math_expressions": total, "math_environments": n}
    if kind == "table":
        tables = analysis.get("tables") or []
        floats = [f for f in analysis.get("floats") or [] if f.get("kind") == "table"]
        n = len(tables)
        return (n >= 1 or len(floats) >= 1), {"tables": n, "table_floats": len(floats)}
    if kind == "figure":
        figs = [f for f in analysis.get("floats") or [] if f.get("kind") == "figure"]
        n_graphics = sum(len(f.get("graphics") or []) for f in analysis.get("floats") or [])
        return (len(figs) >= 1 or n_graphics >= 1), {"figure_floats": len(figs), "graphics": n_graphics}
    if kind == "citations":
        all_c = analysis.get("citations") or []
        real = [c for c in all_c if c.get("key") not in (None, "", "*")]
        nocite = [c for c in all_c if c.get("key") == "*"]
        return len(real) >= 1, {"citations": len(real), "nocite_all": len(nocite)}
    if kind == "bibliography":
        entries = len((analysis.get("bib") or {}).get("entries") or [])
        items = len((analysis.get("bib") or {}).get("inline_bibitems") or [])
        files = len(discover.get("bib_files") or [])
        return (entries + items + files) >= 1, {"bib_entries": entries, "bibitems": items, "bib_files": files}
    if kind == "bilingual":
        body = analysis.get("expanded_text") or analysis.get("main_text") or ""
        has_cjk = C.is_cjk(body)
        has_latin = len(re.findall(r"[A-Za-z]{3,}", body)) >= 5
        return (has_cjk and has_latin), {"cjk": has_cjk, "latin_words": len(re.findall(r"[A-Za-z]{3,}", body))}
    if kind == "field:abstract":
        return bool((analysis.get("abstract") or "").strip()), {"abstract_present": bool((analysis.get("abstract") or "").strip())}
    if kind == "field:keywords":
        return bool((analysis.get("keywords") or "").strip()), {"keywords_present": bool((analysis.get("keywords") or "").strip())}
    if kind == "field:title":
        return bool((analysis.get("title") or "").strip()), {"title_present": bool((analysis.get("title") or "").strip())}
    if kind == "field:author":
        return bool((analysis.get("author") or "").strip()), {"author_present": bool((analysis.get("author") or "").strip())}
    if kind == "section":
        return None, {}
    return None, {}


def evaluate_requirements(discover, hints, analysis, policy, manuscript_root=None, input_dir=None):
    """Evaluate explicit requirements; returns requirement records + C15 check."""
    limits = policy.get("limits") or {}
    max_reqs = int(limits.get("max_requirements", 50))
    reqs = []
    case = discover.get("case") if isinstance(discover.get("case"), dict) else {}
    catalog = {c["check_id"]: c for c in (policy.get("check_catalog") or [])}

    def add(kind, text, locator, quote, status, evidence, severity="info",
            enforced_by="C15", remediation=""):
        if len(reqs) >= max_reqs:
            return
        if status not in ("met", "unmet", "not_applicable", "unverifiable"):
            status = "unverifiable"
        reqs.append({
            "requirement_id": "R%02d" % (len(reqs) + 1),
            "kind": kind,
            "requirement": str(text)[:300],
            "source_locator": locator,
            "source_quote": str(quote)[:300],
            "status": status,
            "evidence": evidence or {},
            "enforced_by": enforced_by,
            "severity": severity if status == "unmet" else "info",
            "remediation": remediation if status == "unmet" else "",
        })

    # 1) declared fields / sections from case.json (enforced by C06/C05)
    for field in hints.get("required_fields") or []:
        src = (hints.get("required_field_sources") or {}).get(field, "")
        if not (src.startswith("case.json") or src.startswith("task_hint")):
            continue
        if field not in ("abstract", "keywords", "title", "author"):
            continue
        ok, ev = _check_status("field:%s" % field, analysis, discover, hints, policy,
                               manuscript_root, input_dir)
        add("field:%s" % field, "required field '%s' is present" % field,
            src, "", "met" if ok else "unmet", ev,
            severity="major", enforced_by="C06",
            remediation="add the required field '%s' from the supplied material" % field)
    for sec in hints.get("required_sections") or []:
        src = (hints.get("required_section_sources") or {}).get(sec, "")
        title_plain = [s.get("title_plain") or s.get("title") or "" for s in analysis.get("sections") or []]
        try:
            import tex_analyze as A
            ok = any(A._matches_required_section(t, sec, policy) for t in title_plain)
        except Exception:  # noqa: BLE001
            ok = any(_slug(t) == _slug(sec) for t in title_plain)
        add("section:%s" % sec, "required section '%s' is present" % sec,
            src, "", "met" if ok else "unmet",
            {"section": sec, "sections": len(title_plain)},
            severity="major", enforced_by="C05",
            remediation="add the required section '%s' from the supplied material" % sec)

    # 2) declared required files (enforced by C13 when present, C15 otherwise)
    for rel in hints.get("required_files") or []:
        ok = False
        for base in [manuscript_root, input_dir]:
            if base is None:
                continue
            bp = pathlib.Path(base) / rel
            if bp.is_file():
                ok = True
                break
            if (pathlib.Path(base)).is_dir() and any(
                    p.name == pathlib.Path(rel).name for p in pathlib.Path(base).rglob("*") if p.is_file()):
                ok = True
                break
        add("required_file", "required file '%s' is present" % rel,
            "case.json#/required_files", "", "met" if ok else "unmet",
            {"file": rel, "present": ok}, severity="major", enforced_by="C13",
            remediation="provide the required file '%s' in the manuscript tree" % rel)

    # 3) task sentence requirements (C15 for artifacts / fields / bilingual)
    seen_kinds = set()
    for locator, sent in _task_sentences(discover, case):
        if not _has_cue(sent):
            continue
        matched_any = False
        for kind, rx in REQ_TERMS:
            if not rx.search(sent):
                continue
            matched_any = True
            if kind in seen_kinds:
                continue
            # avoid treating "reference" mentions inside ref-resolution clauses as bibliography
            if kind == "bibliography" and re.search(r"cross[-\s]?reference", sent, re.I) \
                    and not re.search(r"参考文献|bibliography|references\s+list", sent, re.I):
                continue
            ok, ev = _check_status(kind, analysis, discover, hints, policy, manuscript_root, input_dir)
            if ok is None:
                continue
            seen_kinds.add(kind)
            remediation = {
                "math": "add the required equation (equation/align environment with \\label and \\ref) built from values in the supplied material",
                "table": "add the required table float (\\begin{table} + tabular + \\caption + \\label) using values from the supplied material; do not scale with \\resizebox",
                "figure": "add the required figure float (\\begin{figure} + \\includegraphics + \\caption + \\label) or remove the requirement",
                "citations": "cite the supplied references with \\cite{<key>} where the material supports the claim; use only keys present in the .bib",
                "bibliography": "add a references section/\\bibliography{...} entry list traceable to the supplied references",
                "bilingual": "provide both Chinese and English text (e.g. a bilingual abstract) from the supplied material",
            }.get(kind, "complete the requirement from the supplied material")
            add(kind, sent, locator, sent, "met" if ok else "unmet", ev,
                severity="major", enforced_by="C15", remediation=remediation)
        if "bibliography" not in seen_kinds and any(k == "bibliography_word" for k, _rx in REQ_TERMS if _rx.search(sent)):
            if not re.search(r"cross[-\s]?reference|unresolved|\\ref\b|section\s+hierarchy|交叉引用|解析", sent, re.I):
                ok, ev = _check_status("bibliography", analysis, discover, hints, policy, manuscript_root, input_dir)
                if ok is not None:
                    seen_kinds.add("bibliography")
                    add("bibliography", sent, locator, sent, "met" if ok else "unmet", ev,
                        severity="major", enforced_by="C15",
                        remediation="add a references section/\\bibliography{...} entry list traceable to the supplied references")
        for field, rx in FIELD_TERMS:
            if not rx.search(sent) or not _has_cue(sent):
                continue
            matched_any = True
            key = "field:%s" % field
            if key in seen_kinds or field in (hints.get("required_fields") or []):
                continue
            ok, ev = _check_status(key, analysis, discover, hints, policy, manuscript_root, input_dir)
            seen_kinds.add(key)
            add(key, sent, locator, sent, "met" if ok else "unmet", ev,
                severity="major", enforced_by="C15",
                remediation="add the required %s from the supplied material" % field)
        for sec, rx in SECTION_TERMS.items():
            if not rx.search(sent) or not _has_cue(sent):
                continue
            if any(str(s).casefold() == sec.casefold() for s in (hints.get("required_sections") or [])):
                continue
            title_plain = [s.get("title_plain") or s.get("title") or "" for s in analysis.get("sections") or []]
            try:
                import tex_analyze as A
                ok = any(A._matches_required_section(t, sec, policy) for t in title_plain)
            except Exception:  # noqa: BLE001
                ok = any(_slug(t) == _slug(sec) for t in title_plain)
            key = "section:%s" % sec
            if key in seen_kinds:
                continue
            seen_kinds.add(key)
            matched_any = True
            add(key, sent, locator, sent, "met" if ok else "unmet",
                {"section": sec}, severity="major", enforced_by="C15",
                remediation="add the %s section from the supplied material" % sec)
        # resolver requirements for refs / citations (enforced by C08/C09)
        if RESOLVE_WORD_RE.search(sent) and REF_MENTION_RE.search(sent):
            c08 = next((c for c in analysis.get("checks") or [] if c.get("check_id") == "C08"), None)
            ok = bool(c08 and c08.get("status") == "pass")
            key = "refs_resolved"
            if key not in seen_kinds:
                seen_kinds.add(key)
                add(key, sent, locator, sent, "met" if ok else "unmet",
                    {"c08_status": c08.get("status") if c08 else None},
                    severity="major", enforced_by="C08",
                    remediation="declare the missing \\label or use a \\ref target that exists")
        if RESOLVE_WORD_RE.search(sent) and CITE_MENTION_RE.search(sent):
            c09 = next((c for c in analysis.get("checks") or [] if c.get("check_id") == "C09"), None)
            ok = bool(c09 and c09.get("status") == "pass")
            key = "citations_resolved"
            if key not in seen_kinds:
                seen_kinds.add(key)
                add(key, sent, locator, sent, "met" if ok else "unmet",
                    {"c09_status": c09.get("status") if c09 else None},
                    severity="major", enforced_by="C09",
                    remediation="add the missing .bib entry or fix the citation key")
        if not matched_any:
            continue

    # 4) C15 check record
    c15_issues = []
    unmet_c15 = [r for r in reqs if r["status"] == "unmet" and r["enforced_by"] == "C15"]
    for r in unmet_c15[:int(limits.get("max_findings_per_check", 50))]:
        c15_issues.append({
            "message": "task requirement not met (%s): %s" % (r["kind"], r["requirement"]),
            "severity": "major",
            "locations": [{"locator": r.get("source_locator")}],
            "basis": C.basis("task_requirements.%s" % r["kind"], r["requirement"],
                             "requirement met in the manuscript"),
            "suggestion": r.get("remediation") or "complete this requirement from the supplied material",
        })
    issue = {
        "check_id": "C15",
        "name": "task_requirements",
        "requirement": catalog.get("C15", {}).get("requirement",
                                                  "explicit task requirements (equations, tables, figures, citations, bibliography, bilingual text, required files/fields) are met"),
        "severity": "major",
        "status": "review" if c15_issues else "pass",
        "observed": {
            "requirements": len(reqs),
            "met": sum(1 for r in reqs if r["status"] == "met"),
            "unmet": sum(1 for r in reqs if r["status"] == "unmet"),
            "unmet_c15": len(unmet_c15),
        },
        "expected": "every explicit requirement is met",
        "limit": "unmet_c15 == 0",
        "basis": C.basis("task_requirements.unmet",
                         [r["kind"] for r in unmet_c15], 0) if c15_issues
        else C.basis("task_requirements.unmet", 0, 0),
        "issues": c15_issues,
    }
    suggested = []
    for r in unmet_c15:
        suggested.append({
            "finding": "unmet_requirement",
            "location": {"locator": r.get("source_locator")},
            "fix": r.get("remediation") or "complete the requirement from the supplied material",
            "basis": r["enforced_by"] and C.basis("task_requirements.%s" % r["kind"],
                                                  r["requirement"], "requirement met"),
        })
    return {"requirements": reqs, "check": issue, "suggested_fixes": suggested,
            "measured": {"requirements": len(reqs),
                         "requirements_met": sum(1 for r in reqs if r["status"] == "met"),
                         "requirements_unmet": sum(1 for r in reqs if r["status"] == "unmet")}}
