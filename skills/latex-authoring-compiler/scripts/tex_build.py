#!/usr/bin/env python3
"""tex_build.py - assemble/copy the editable manuscript tree under /app/output.

Rules:
  * If /app/output/manuscript already contains a .tex file (e.g. edited by the
    Agent), it is PRESERVED and analyzed as-is; use --refresh-manuscript to
    rebuild from /input.
  * If /input contains .tex sources, they are copied verbatim (text files only)
    preserving relative paths; every file is recorded in change_records.
  * If /input has no .tex but has material, a minimal editable manuscript is
    assembled with `% @source <locator> :: <quote>` provenance markers. The
    assembly is honest about defaults (documentclass choice is a decision).
  * Never modifies /input.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil

import texcore as C


def _latex_escape(text):
    s = str(text or "")
    reps = [
        ("\\", r"\textbackslash{}"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("$", r"\$"),
        ("&", r"\&"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("%", r"\%"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ]
    for a, b in reps:
        s = s.replace(a, b)
    return s


def _marker_line(locator, quote, policy):
    max_q = int((policy.get("limits") or {}).get("max_quote_chars", 600))
    q = C.norm_ws(quote).replace("::", ":")
    if len(q) > max_q:
        q = q[:max_q]
    return "% @source " + str(locator) + " :: " + q


def _flatten_json_strings(node, pointer="", out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        for k in sorted(node.keys(), key=str):
            esc = str(k).replace("~", "~0").replace("/", "~1")
            _flatten_json_strings(node[k], pointer + "/" + esc, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _flatten_json_strings(v, pointer + "/%d" % i, out)
    elif isinstance(node, (str, int, float)) and not isinstance(node, bool):
        s = str(node)
        if s.strip():
            out.append((pointer or "/", s))
    return out


def _locate_in_materials(discover, text, fallback=""):
    """Find the exact source locator of a paragraph in supplied material."""
    target = C.norm_ws(text)
    if not target:
        return fallback
    for rec in discover.get("files") or []:
        if rec.get("kind") != "material":
            continue
        rel = rec["rel"]
        body = rec.get("text") or ""
        if rel.lower().endswith(".json"):
            try:
                obj = json.loads(body)
            except Exception:  # noqa: BLE001
                continue
            for ptr, val in _flatten_json_strings(obj):
                if C.norm_ws(val) == target:
                    return "%s#%s" % (rel, ptr)
        else:
            lines = body.splitlines()
            # paragraph blocks separated by blank lines (matches _paragraph_units locators)
            i = 0
            while i < len(lines):
                if not lines[i].strip():
                    i += 1
                    continue
                j = i
                while j < len(lines) and lines[j].strip():
                    j += 1
                block_norm = C.norm_ws("\n".join(lines[i:j]))
                if block_norm and (block_norm == target
                                   or (len(target) >= 8 and target in block_norm)
                                   or (len(block_norm) >= 8 and block_norm in target)):
                    return "%s#L%d-L%d" % (rel, i + 1, j)
                i = j
            for i, line in enumerate(lines, start=1):
                if C.norm_ws(line) == target or (len(target) >= 8 and target in C.norm_ws(line)):
                    return "%s#L%d-L%d" % (rel, i, i)
    return fallback


_PLAIN_HEADINGS = {
    "abstract", "摘要", "introduction", "引言", "绪论", "background", "背景",
    "methods", "method", "methodology", "方法", "materials and methods",
    "results", "result", "结果", "discussion", "讨论", "conclusion", "conclusions",
    "结论", "related work", "limitations", "future work", "references", "参考文献",
    "acknowledgements", "acknowledgments", "致谢", "appendix", "附录",
    "experimental setup", "experiments", "评估", "evaluation",
}


def _plain_heading_key(line):
    s = line.strip()
    if not s or len(s) > 90:
        return None
    if s.endswith(".") and len(s) > 2:
        return None
    cand = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXivx]+\.)\s+", "", s).strip()
    cand = cand.strip("*#:").strip()
    key = re.sub(r"\s+", " ", cand.casefold())
    if key in _PLAIN_HEADINGS:
        return key
    return None


def _plain_text_material(text, rel):
    """Heuristically split a plain-text/PDF-extracted paper into sections."""
    lines = (text or "").splitlines()
    marks = []
    for idx, line in enumerate(lines):
        key = _plain_heading_key(line)
        if key:
            marks.append((idx, key))
    if len(marks) < 2:
        return [], "", None
    abstract = ""
    abstract_loc = None
    sections = []
    for mi, (idx, key) in enumerate(marks):
        end = marks[mi + 1][0] if mi + 1 < len(marks) else len(lines)
        body_lines = [ln.strip() for ln in lines[idx + 1:end] if ln.strip()]
        if key in ("references", "参考文献", "acknowledgements", "acknowledgments",
                   "致谢", "appendix", "附录"):
            continue
        paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", "\n".join(body_lines))
                 if p.strip()]
        if not paras and body_lines:
            paras = [re.sub(r"\s+", " ", " ".join(body_lines)).strip()]
        if not paras:
            continue
        heading = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXivx]+\.)\s+", "", lines[idx].strip()).strip(" *#:")
        if key in ("abstract", "摘要") and not abstract:
            abstract = " ".join(paras)
            abstract_loc = "%s#L%d-L%d" % (rel, idx + 1, end)
            continue
        sections.append({"heading": heading or key.title(), "paragraphs": paras,
                         "locator_base": "%s#L%d-L%d" % (rel, idx + 1, end)})
    return sections, abstract, abstract_loc


def _template_class_from_discover(discover):
    for rec in discover.get("files") or []:
        if rec.get("kind") == "template" and rec["rel"].endswith(".cls"):
            t = rec.get("text") or ""
            m = re.search(r"\\ProvidesClass\s*\{([^}]+)\}", t)
            if m:
                load = re.search(r"\\LoadClass(?:\[[^\]]*\])?\s*\{([^}]+)\}", t)
                return {"file": rec["rel"], "provided": m.group(1).strip(),
                        "loaded": load.group(1).strip() if load else None}
    return None


def _find_material_objects(discover):
    objs = []
    for rec in discover.get("files") or []:
        rel = rec["rel"]
        if rec.get("kind") == "material" and rel.lower().endswith(".json"):
            try:
                obj = json.loads(rec.get("text") or "")
            except Exception:  # noqa: BLE001
                continue
            if isinstance(obj, (dict, list)):
                objs.append((rel, obj))
    return objs


def _first_key(obj, keys, default=None):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] not in (None, "", []):
                return obj[k]
    return default


def _as_text_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in re.split(r"\n\s*\n", value) if p.strip()]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                t = _first_key(item, ["text", "content", "paragraph", "body", "claim", "sentence"])
                if isinstance(t, str) and t.strip():
                    out.append(t.strip())
        return out
    if isinstance(value, dict):
        t = _first_key(value, ["text", "content", "paragraph", "body"])
        return [str(t).strip()] if t else []
    return []


def _extract_material_structure(discover, policy):
    """Derive title/authors/abstract/keywords/sections/references from material."""
    result = {
        "title": "", "authors": [], "abstract": "", "keywords": [],
        "sections": [], "references": [], "source_used": [],
    }
    case = discover.get("case") or {}
    for key in ("title", "manuscript_title"):
        if isinstance(case.get(key), str) and case[key].strip():
            result["title"] = case[key].strip()
            break
    for key in ("authors", "author"):
        v = case.get(key)
        if isinstance(v, str) and v.strip():
            result["authors"] = [v.strip()]
        elif isinstance(v, list):
            result["authors"] = [str(x).strip() for x in v if str(x).strip()]
        if result["authors"]:
            break
    for key in ("abstract",):
        if isinstance(case.get(key), str) and case[key].strip():
            result["abstract"] = case[key].strip()

    objs = _find_material_objects(discover)
    # prefer material.json / primary-material.json
    objs.sort(key=lambda kv: (0 if "material" in kv[0].lower() else 1, kv[0]))
    for rel, obj in objs:
        if not isinstance(obj, dict):
            continue
        used = False
        if not result["title"]:
            t = _first_key(obj, ["title", "manuscript_title", "name"])
            if isinstance(t, str) and t.strip():
                result["title"] = t.strip()
                used = True
        if not result["authors"]:
            a = _first_key(obj, ["authors", "author"])
            if isinstance(a, str) and a.strip():
                result["authors"] = [a.strip()]
                used = True
            elif isinstance(a, list):
                result["authors"] = [str(x).strip() for x in a if str(x).strip()]
                used = True
        if not result["abstract"]:
            ab = _first_key(obj, ["abstract", "summary"])
            if isinstance(ab, str) and ab.strip():
                result["abstract"] = ab.strip()
                used = True
        if not result["keywords"]:
            kw = _first_key(obj, ["keywords", "keyword"])
            if isinstance(kw, str):
                result["keywords"] = [x.strip() for x in re.split(r"[,;，；]", kw) if x.strip()]
                used = True
            elif isinstance(kw, list):
                result["keywords"] = [str(x).strip() for x in kw if str(x).strip()]
                used = True
        secs = _first_key(obj, ["sections", "outline"])
        if isinstance(secs, list) and secs and not result["sections"]:
            source_sections = secs
            for i, sec in enumerate(source_sections):
                if isinstance(sec, dict):
                    heading = str(_first_key(sec, ["heading", "title", "name", "section"], "Section %d" % (i + 1)))
                    body = _first_key(sec, ["paragraphs", "content", "text", "body", "items"])
                    paras = _as_text_list(body)
                    if not paras:
                        # collect other string fields as paragraphs
                        for k in sorted(sec.keys()):
                            if k not in ("heading", "title", "name", "section") and isinstance(sec[k], str):
                                paras.append(sec[k])
                else:
                    heading = "Section %d" % (i + 1)
                    paras = _as_text_list(sec)
                if paras:
                    for p in paras:
                        p_loc = "%s#/sections/%d" % (rel, i)
                        if len(p) >= 2:
                            pass
                    result["sections"].append({"heading": heading, "paragraphs": paras,
                                               "locator_base": "%s#/sections/%d" % (rel, i)})
                used = True
            result["source_used"].append(rel)
        refs = _first_key(obj, ["references", "bibliography", "bib"])
        if isinstance(refs, list) and refs and not result["references"]:
            result["references"] = refs
            used = True
        # nested manuscript/body objects
        for container in ("manuscript", "content", "body"):
            sub = obj.get(container)
            if isinstance(sub, dict) and not result["sections"]:
                secs2 = _first_key(sub, ["sections", "outline"])
                if isinstance(secs2, list) and secs2:
                    result["sections"] = []
                    for i, sec in enumerate(secs2):
                        if isinstance(sec, dict):
                            heading = str(_first_key(sec, ["heading", "title", "name"], "Section %d" % (i + 1)))
                            paras = _as_text_list(_first_key(sec, ["paragraphs", "content", "text", "body"]))
                        else:
                            heading, paras = "Section %d" % (i + 1), _as_text_list(sec)
                        result["sections"].append({
                            "heading": heading, "paragraphs": paras,
                            "locator_base": "%s#/%s/sections/%d" % (rel, container, i)})
                    if not result["title"]:
                        t = _first_key(sub, ["title", "name"])
                        if isinstance(t, str):
                            result["title"] = t
                    used = True
                    break
        if used:
            result["source_used"].append(rel)

    if not result["sections"]:
        # fall back to markdown/text/PDF-extracted materials: `#` headings
        for rec in discover.get("files") or []:
            if rec.get("kind") != "material" or rec.get("rel", "").lower().endswith(".json"):
                continue
            text = rec.get("text") or ""
            lines = text.splitlines()
            cur = None
            buf = []
            start = 1
            found_heading = False
            for i, line in enumerate(lines, start=1):
                m = re.match(r"^\s{0,3}(#{1,3})\s+(.*\S)\s*$", line)
                if m:
                    found_heading = True
                    if buf and cur is not None:
                        paras = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(buf)) if p.strip()]
                        if paras:
                            result["sections"].append({
                                "heading": cur, "paragraphs": paras,
                                "locator_base": "%s#L%d-L%d" % (rec["rel"], start, i - 1)})
                    cur = m.group(2).strip()
                    buf = []
                    start = i
                    continue
                if line.strip():
                    if cur is None:
                        cur = "Source Material"
                        start = i
                    buf.append(line)
                else:
                    buf.append("")
            if buf and cur is not None and found_heading:
                paras = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(buf)) if p.strip()]
                if paras:
                    result["sections"].append({"heading": cur, "paragraphs": paras,
                                               "locator_base": "%s#L%d-L%d" % (rec["rel"], start, len(lines))})
            if not found_heading:
                secs, abstract, _aloc = _plain_text_material(text, rec["rel"])
                if secs:
                    result["sections"] = secs
                    if abstract and not result["abstract"]:
                        result["abstract"] = abstract
                    result["source_used"].append(rec["rel"])
                    break
                # single-block fallback: keep prior behaviour (one Source Material section)
                paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
                if paras:
                    result["sections"] = [{"heading": "Source Material", "paragraphs": paras,
                                           "locator_base": "%s#L1-L%d" % (rec["rel"], len(lines))}]
                    result["source_used"].append(rec["rel"])
                    break
            if result["sections"]:
                result["source_used"].append(rec["rel"])
                break
    if not result["sections"]:
        # plain-text / PDF-extracted paper: numbered or named headings
        for rec in discover.get("files") or []:
            if rec.get("kind") != "material" or rec.get("rel", "").lower().endswith(".json"):
                continue
            text = rec.get("text") or ""
            secs, abstract, _aloc = _plain_text_material(text, rec["rel"])
            if secs:
                result["sections"] = secs
                if abstract and not result["abstract"]:
                    result["abstract"] = abstract
                result["source_used"].append(rec["rel"])
                break
    if not result["sections"]:
        # last resort: any material text paragraphs under "Source Material"
        paras = []
        rel0 = None
        for rec in discover.get("files") or []:
            if rec.get("kind") == "material" and rec["rel"].lower().endswith((".md", ".txt")):
                ps = [p.strip() for p in re.split(r"\n\s*\n", rec.get("text") or "") if p.strip()]
                if ps:
                    paras = ps
                    rel0 = rec["rel"]
                    break
        if paras:
            result["sections"].append({"heading": "Source Material", "paragraphs": paras,
                                       "locator_base": "%s#L1" % rel0})
            result["source_used"].append(rel0)
    if not result["abstract"] and result["sections"]:
        for sec in result["sections"]:
            if sec["heading"].strip().casefold() in ("abstract", "摘要"):
                result["abstract"] = " ".join(sec["paragraphs"])
                break
    return result


def _bib_from_references(refs, default_key_prefix="ref"):
    entries = []
    for i, ref in enumerate(refs):
        if isinstance(ref, str):
            key = "%s%d" % (default_key_prefix, i + 1)
            entries.append("@misc{%s,\n  title = {%s},\n  year = {n.d.}\n}" % (key, _latex_escape(ref)))
            continue
        if not isinstance(ref, dict):
            continue
        key = str(_first_key(ref, ["key", "id", "citation_key", "cite_key"], "ref%d" % (i + 1)))
        key = re.sub(r"[^A-Za-z0-9_:\-]", "_", key)
        etype = str(_first_key(ref, ["type", "entry_type", "bibtype"], "misc")).lower()
        if etype not in ("article", "inproceedings", "book", "misc", "phdthesis", "techreport", "incollection"):
            etype = "misc"
        fields = []
        for f in ("author", "title", "year", "journal", "booktitle", "publisher", "volume", "number", "pages", "doi", "url", "note", "school"):
            v = ref.get(f)
            if v is None and f == "title":
                v = ref.get("name")
            if v is not None and str(v).strip():
                fields.append("  %s = {%s}" % (f, _latex_escape(str(v)).replace("\\&", "&")))
        if not any(x.strip().startswith("title =") for x in fields):
            fields.insert(0, "  title = {%s}" % _latex_escape(str(ref.get("name") or key)))
        if not any(x.strip().startswith("year =") for x in fields):
            fields.append("  year = {n.d.}")
        entries.append("@%s{%s,\n%s\n}" % (etype, key, ",\n".join(fields)))
    return "\n\n".join(entries) + ("\n" if entries else "")


def build_manuscript(discover, input_root, manuscript_root, work_dir, policy, refresh=False):
    """Create, preserve, or copy the editable manuscript. Returns build info."""
    input_root = pathlib.Path(input_root)
    manuscript_root = pathlib.Path(manuscript_root)
    work_dir = pathlib.Path(work_dir)
    max_quote = int((policy.get("limits") or {}).get("max_quote_chars", 600))
    decisions = []
    created = []
    assembly = []
    source_map = {}

    existing_tex = sorted(p.relative_to(manuscript_root).as_posix()
                          for p in manuscript_root.rglob("*.tex")) if manuscript_root.is_dir() else []
    if existing_tex and not refresh:
        # preserve agent/previous output; look up saved source map
        saved = C.read_json(work_dir / "manuscript-build.json", {}) if work_dir else {}
        source_map = saved.get("source_map") or {}
        if not source_map:
            input_by_name = {}
            for rel in discover.get("tex_files", []) + discover.get("bib_files", []) + discover.get("template_files", []):
                input_by_name.setdefault(pathlib.PurePosixPath(rel).name, rel)
            for p in sorted(manuscript_root.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".tex", ".bib", ".cls", ".sty", ".bst"):
                    rel = p.relative_to(manuscript_root).as_posix()
                    in_rel = input_by_name.get(p.name)
                    if in_rel:
                        source_map[rel] = in_rel
        return {
            "action": "preserved_existing",
            "manuscript_root": str(manuscript_root),
            "main_hint": existing_tex[0],
            "source_map": source_map,
            "created_records": [],
            "assembly_records": [],
            "decisions": [C.decision(
                "MANUSCRIPT_PRESERVED", "manuscript.action", "existing_output",
                "existing output/manuscript kept unless --refresh-manuscript", 
                "existing editable manuscript preserved (%d .tex files)" % len(existing_tex), "info")],
            "materials": {},
        }

    if refresh and manuscript_root.exists():
        # remove previous generated text tree only (inside output dir)
        for p in sorted(manuscript_root.rglob("*"), reverse=True):
            try:
                if p.is_file() or p.is_symlink():
                    p.unlink()
                elif p.is_dir():
                    p.rmdir()
            except OSError:
                pass

    manuscript_root.mkdir(parents=True, exist_ok=True)

    if discover.get("tex_files"):
        copied_any = False
        for rec in discover.get("files") or []:
            if rec.get("kind") not in ("tex", "bib", "template"):
                continue
            if rec["rel"].startswith("case") and rec["rel"].endswith(".json"):
                continue
            rel = rec["rel"]
            dest = manuscript_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(rec.get("text") or "", encoding="utf-8")
            source_map[rel] = rel
            created.append({
                "kind": "copied", "target": rel, "source": rel,
                "summary": "copied from input/%s (%d bytes)" % (rel, dest.stat().st_size),
                "basis_field": "change.origin", "offending_value": rel,
                "limit": "copy preserves input source",
            })
            copied_any = True
        decisions.append(C.decision(
            "MANUSCRIPT_COPIED", "manuscript.action", "copied_from_input", "input .tex copied verbatim",
            "copied %d text source files into output/manuscript" % len(created), "info"))
        return {
            "action": "copied_from_input" if copied_any else "created_empty",
            "manuscript_root": str(manuscript_root),
            "main_hint": next((r for r in ["main.tex", "manuscript.tex"] if (manuscript_root / r).exists()), None),
            "source_map": source_map,
            "created_records": created,
            "assembly_records": [],
            "decisions": decisions,
            "materials": {},
        }

    # --- assemble from material -------------------------------------------------
    tmpl = _template_class_from_discover(discover)
    material = _extract_material_structure(discover, policy)
    cls_name = "article"
    if tmpl:
        cls_name = tmpl["provided"]
        # copy template files
        for rec in discover.get("files") or []:
            if rec.get("kind") != "template":
                continue
            rel = rec["rel"]
            dest = manuscript_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(rec.get("text") or "", encoding="utf-8")
            source_map[rel] = rel
            created.append({
                "kind": "copied", "target": rel, "source": rel,
                "summary": "template file copied from input/%s" % rel,
                "basis_field": "change.origin", "offending_value": rel,
                "limit": "template file preserved",
            })
        decisions.append(C.decision(
            "TEMPLATE_CLASS_USED", "manuscript.documentclass", cls_name,
            "class provided by template file %s" % tmpl["file"],
            "assembled manuscript uses the supplied template class", "info"))
    else:
        decisions.append(C.decision(
            "DEFAULT_DOCUMENTCLASS_USED", "manuscript.documentclass", cls_name,
            "article when no template class is supplied",
            "assembled manuscript defaults to \\documentclass{article}", "info"))

    if not material["sections"] and not material["abstract"]:
        return {
            "action": "no_manuscript_source",
            "manuscript_root": str(manuscript_root),
            "main_hint": None,
            "source_map": {},
            "created_records": [],
            "assembly_records": [],
            "decisions": decisions + [C.decision(
                "NO_TEX_OR_MATERIAL", "manuscript.action", None, "input .tex or material",
                "no .tex and no structured material to assemble a manuscript", "major")],
            "materials": material,
        }

    cjk = any(C.is_cjk(p) for s in material["sections"] for p in s["paragraphs"]) or C.is_cjk(material["title"] or "")
    lines = []
    lines.append("% Generated by latex_pipeline.py (editable source; provenance markers below).")
    lines.append("\\documentclass{%s}" % cls_name)
    if not cjk:
        lines.append("\\usepackage[utf8]{inputenc}")
    lines.append("\\usepackage{amsmath,amssymb}")
    if cjk and cls_name == "article" and not tmpl:
        lines.append("\\usepackage{ctex}")
        decisions.append(C.decision(
            "CJK_PACKAGE_ADDED", "manifest.packages", "ctex", "CJK content detected in default article",
            "added \\usepackage{ctex} for CJK content; compile with xelatex if available", "info"))
    lines.append("\\usepackage{graphicx}")
    if material["keywords"]:
        lines.append("\\providecommand{\\keywords}[1]{\\par\\noindent\\textbf{Keywords:} #1\\par}")
        decisions.append(C.decision(
            "KEYWORDS_COMMAND_DEFINED", "manifest.packages", "\\keywords",
            "a class-independent definition so the keywords line compiles in any class",
            "defined \\keywords via \\providecommand before its use", "info"))
    if material["title"]:
        lines.append("\\title{%s}" % _latex_escape(material["title"]))
    else:
        lines.append("\\title{}")
    lines.append("\\author{%s}" % " \\and ".join(_latex_escape(a) for a in material["authors"]))
    lines.append("\\begin{document}")
    lines.append("\\maketitle")
    if material["abstract"]:
        lines.append("\\begin{abstract}")
        lines.append(_latex_escape(material["abstract"]))
        lines.append("\\end{abstract}")
    if material["keywords"]:
        lines.append("\\keywords{%s}" % ", ".join(_latex_escape(k) for k in material["keywords"]))

    sec_counter = 0
    for sec in material["sections"]:
        sec_counter += 1
        heading = sec["heading"].strip() or "Section %d" % sec_counter
        lines.append("")
        lines.append("\\section{%s}" % _latex_escape(heading))
        base = sec.get("locator_base") or ""
        for pi, para in enumerate(sec["paragraphs"]):
            q = C.norm_ws(para)
            if len(q) > max_quote:
                q = q[:max_quote]
            locator = _locate_in_materials(discover, para, fallback=sec.get("locator_base") or "material")
            lines.append("")
            lines.append(_marker_line(locator, q, policy))
            lines.append(_latex_escape(para))
            assembly.append({
                "kind": "assembled", "target": "main.tex", "source": locator,
                "summary": "section '%s' paragraph %d assembled from material" % (heading, pi + 1),
                "basis_field": "change.origin", "offending_value": locator,
                "limit": "material source locator", "source_locator": locator, "quote": q,
            })

    bib_stems = []
    if material["references"]:
        bib_text = _bib_from_references(material["references"])
        if bib_text:
            (manuscript_root / "references.bib").write_text(bib_text, encoding="utf-8")
            created.append({
                "kind": "created", "target": "references.bib", "source": None,
                "summary": "bibliography generated from material references list",
                "basis_field": "change.origin", "offending_value": "references.bib",
                "limit": "entries traceable to material references",
            })
            bib_stems.append("references")
    elif discover.get("bib_files"):
        # no references in structured material: copy the supplied .bib files so
        # the assembled manuscript can actually cite/resolve the bibliography
        for rec in discover.get("files") or []:
            if rec.get("kind") != "bib":
                continue
            rel = rec["rel"]
            dest = manuscript_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(rec.get("text") or "", encoding="utf-8")
            source_map[rel] = rel
            created.append({
                "kind": "copied", "target": rel, "source": rel,
                "summary": "copied supplied .bib into the editable manuscript tree",
                "basis_field": "change.origin", "offending_value": rel,
                "limit": "supplied bibliography preserved",
            })
            stem = rel[:-4] if rel.lower().endswith(".bib") else rel
            if stem not in bib_stems:
                bib_stems.append(stem)
        decisions.append(C.decision(
            "INPUT_BIB_COPIED", "manuscript.bibliography", bib_stems,
            "supplied .bib files are copied and referenced by the assembled manuscript",
            "added \\bibliography{%s} for %d supplied .bib file(s)" % (",".join(bib_stems), len(bib_stems)),
            "info"))
    if bib_stems:
        has_cite = any("\\cite" in ln for ln in lines)
        lines.append("")
        lines.append("\\bibliographystyle{plain}")
        lines.append("\\bibliography{%s}" % ",".join(bib_stems))
        if not has_cite:
            lines.append("\\nocite{*}")
            decisions.append(C.decision(
                "NOCITE_ALL_ADDED", "manuscript.citations", "*",
                "an assembled manuscript has no in-text \\cite yet; \\nocite{*} lists the supplied references without attributing claims",
                "added \\nocite{*} so the supplied bibliography renders; add \\cite at claim level when citing",
                "info"))
    lines.append("")
    lines.append("\\end{document}")
    text = "\n".join(lines) + "\n"
    (manuscript_root / "main.tex").write_text(text, encoding="utf-8")
    created.append({
        "kind": "created", "target": "main.tex", "source": None,
        "summary": "manuscript assembled from material (%d sections, %d paragraphs)"
                   % (len(material["sections"]),
                      sum(len(s["paragraphs"]) for s in material["sections"])),
        "basis_field": "change.origin", "offending_value": "main.tex",
        "limit": "assembled editable source",
    })
    decisions.append(C.decision(
        "MANUSCRIPT_ASSEMBLED", "manuscript.action", "assembled_from_material",
        "no input .tex; material sections used",
        "assembled %d sections with @source provenance markers" % len(material["sections"]), "info"))
    return {
        "action": "assembled_from_material",
        "manuscript_root": str(manuscript_root),
        "main_hint": "main.tex",
        "source_map": source_map,
        "created_records": created,
        "assembly_records": assembly,
        "decisions": decisions,
        "materials": material,
    }
