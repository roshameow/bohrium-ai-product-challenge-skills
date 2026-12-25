#!/usr/bin/env python3
"""texcore.py - shared standard-library helpers for the LaTeX authoring skill.

Pure Python 3.8+ standard library. No network, no external binaries. All
thresholds come from resources/latex-policy.json (single constant source).
Every decision helper emits the attributed basis {field, offending_value, limit}.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import unicodedata

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
POLICY_PATH = PKG_ROOT / "resources" / "latex-policy.json"

TEX_TEXT_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst", ".txt", ".md", ".json",
                 ".yaml", ".yml", ".csv", ".tsv"}
GRAPHICS_EXTS = {".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg"}
BINARY_EXTS = {".docx", ".pptx", ".xlsx", ".zip", ".gz", ".tgz", ".pyc", ".so", ".dylib"}


def load_policy(root=None):
    path = pathlib.Path(root) / "resources" / "latex-policy.json" if root else POLICY_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def decision(code, field, offending_value, limit, detail="", severity="info"):
    """Attributed decision record: every record carries the same three basis keys."""
    return {
        "code": str(code),
        "field": str(field),
        "offending_value": offending_value,
        "limit": limit,
        "detail": str(detail)[:500],
        "severity": str(severity),
    }


def basis(field, offending_value, limit):
    return {"field": str(field), "offending_value": offending_value, "limit": limit}


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path, max_bytes=None):
    """Read UTF-8 text; returns None for missing, binary or unreadable files."""
    try:
        p = pathlib.Path(path)
        if not p.is_file():
            return None
        raw = p.read_bytes()
        if max_bytes is not None and len(raw) > max_bytes:
            raw = raw[:max_bytes]
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return None


def read_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def write_json(path, payload):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
                 encoding="utf-8")
    return p


def write_text(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def norm_ws(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_match(text):
    return norm_ws(text).casefold()


def find_line(text, pos):
    return str(text or "")[:max(0, int(pos))].count("\n") + 1


def line_col(text, pos):
    pos = max(0, int(pos))
    line = text[:pos].count("\n") + 1
    col = pos - (text.rfind("\n", 0, pos) + 1) + 1
    return line, col


def is_cjk(text):
    return bool(re.search(r"[\u3400-\u9fff]", str(text or "")))


def strip_comments(text):
    """Remove LaTeX % comments while preserving every newline (positions stable)."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            out.append(ch)
            out.append(text[i + 1])
            i += 2
            continue
        if ch == "%":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def mask_verbatim(text):
    """Blank the bodies of verbatim-like environments, keeping line count."""
    names = ("verbatim", "verbatim*", "lstlisting", "minted", "alltt")
    out = list(text)
    for name in names:
        pat = re.compile(r"\\begin\{" + re.escape(name) + r"\}(.*?)\\end\{" + re.escape(name) + r"\}",
                         re.S)
        for m in pat.finditer(text):
            start, end = m.span(1)
            for k in range(start, end):
                if out[k] != "\n":
                    out[k] = " "
    return "".join(out)


def extract_braced(text, open_index):
    """Given index of '{', return (content, index_after_closing_brace) or (None, -1)."""
    if open_index >= len(text) or text[open_index] != "{":
        return None, -1
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_index + 1:i], i + 1
        i += 1
    return None, -1


def extract_optional(text, open_index):
    if open_index >= len(text) or text[open_index] != "[":
        return None, open_index
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[open_index + 1:i], i + 1
        i += 1
    return None, open_index


def find_commands(text, names):
    """Find LaTeX commands \\name*?[opt]...[opt]...{arg} and return records.

    Each record: {cmd, star, opts, arg, start, line, end}.
    """
    if not names:
        return []
    pat = re.compile(r"\\(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![A-Za-z])")
    out = []
    for m in pat.finditer(text):
        cmd = m.group(1)
        i = m.end()
        star = False
        if i < len(text) and text[i] == "*":
            star = True
            i += 1
        opts = []
        while True:
            j = i
            while j < len(text) and text[j] in " \t":
                j += 1
            if j < len(text) and text[j] == "[":
                val, after = extract_optional(text, j)
                if val is None:
                    break
                opts.append(val)
                i = after
            else:
                break
        j = i
        while j < len(text) and text[j] in " \t":
            j += 1
        arg = None
        end = i
        if j < len(text) and text[j] == "{":
            val, after = extract_braced(text, j)
            if val is not None:
                arg = val
                end = after
        out.append({"cmd": cmd, "star": star, "opts": opts, "arg": arg,
                    "start": m.start(), "line": find_line(text, m.start()), "end": end})
    return out


def parse_bib(text):
    """Parse BibTeX entries with nested braces; returns entries + issues."""
    entries = []
    issues = []
    i = 0
    n = len(text)
    while i < n:
        at = text.find("@", i)
        if at < 0:
            break
        line = find_line(text, at)
        if text.startswith("@", at) and (at == 0 or not text[at - 1].isalnum()):
            j = at + 1
            while j < n and text[j].isspace():
                j += 1
            k = j
            while k < n and (text[k].isalpha() or text[k] == "_"):
                k += 1
            etype = text[j:k].lower()
            if not etype:
                i = at + 1
                continue
            while k < n and text[k].isspace():
                k += 1
            if k >= n or text[k] not in "{(":
                i = at + 1
                continue
            opener = text[k]
            closer = "}" if opener == "{" else ")"
            if etype in ("comment", "preamble", "string"):
                # skip full block
                depth = 0
                q = k
                while q < n:
                    if text[q] == opener:
                        depth += 1
                    elif text[q] == closer:
                        depth -= 1
                        if depth == 0:
                            q += 1
                            break
                    q += 1
                i = q
                continue
            # key runs to first comma
            comma = text.find(",", k + 1)
            if comma < 0:
                issues.append({"kind": "unterminated_entry", "line": line})
                break
            key = text[k + 1:comma].strip()
            # find matching close brace for the whole entry
            depth = 0
            q = k
            end = -1
            while q < n:
                ch = text[q]
                if ch == "\\":
                    q += 2
                    continue
                if ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        end = q
                        break
                q += 1
            if end < 0:
                issues.append({"kind": "unterminated_entry", "key": key, "line": line})
                break
            body = text[comma + 1:end]
            fields, field_order = parse_bib_fields(body)
            entries.append({"type": etype, "key": key, "fields": fields,
                            "field_order": field_order, "line": line})
            i = end + 1
        else:
            i = at + 1
    return {"entries": entries, "issues": issues}


def parse_bib_fields(body):
    fields = {}
    order = []
    i = 0
    n = len(body)
    while i < n:
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        m = re.match(r"([A-Za-z][A-Za-z0-9_\-]*)\s*=", body[i:])
        if not m:
            i += 1
            continue
        name = m.group(1).lower()
        i += m.end()
        while i < n and body[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if body[i] == "{":
            val, after = extract_braced(body, i)
            if val is None:
                break
            i = after
        elif body[i] == '"':
            j = i + 1
            buf = []
            while j < n:
                if body[j] == "\\" and j + 1 < n:
                    buf.append(body[j:j + 2])
                    j += 2
                    continue
                if body[j] == '"':
                    break
                buf.append(body[j])
                j += 1
            val = "".join(buf)
            i = j + 1 if j < n else n
        else:
            j = i
            while j < n and body[j] not in ",\r\n":
                j += 1
            val = body[i:j].strip()
            i = j
        if name not in fields:
            order.append(name)
        fields[name] = norm_ws(val)
        while i < n and body[i] in " \t\r\n":
            i += 1
        if i < n and body[i] == ",":
            i += 1
    return fields, order


NUM_RE = re.compile(r"(?<![A-Za-z0-9_.])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])")


def extract_numbers(text):
    out = []
    seen = set()
    for m in NUM_RE.finditer(str(text or "")):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def strip_latex_to_text(tex):
    """Best-effort plain text for matching/counting (not a renderer)."""
    t = strip_comments(tex or "")
    t = mask_verbatim(t)
    # drop structural command arguments that are not scientific content
    t = re.sub(r"\\(?:label|ref|eqref|autoref|pageref|nameref|cref|Cref|vref|Vref)"
               r"\*?(?:\[[^\]]*\])?\{[^}]*\}", " ", t)
    t = re.sub(r"\\[A-Za-z]*cite[A-Za-z]*\*?(?:\[[^\]]*\]){0,2}\{[^}]*\}", " ", t)
    t = re.sub(r"\\(?:includegraphics|bibliography|bibliographystyle|addbibresource|"
               r"documentclass|usepackage|RequirePackage|input|include|subfile|"
               r"keywords?|title|author|date)\*?(?:\[[^\]]*\])?\{[^}]*\}", " ", t)
    t = re.sub(r"\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?", " ", t)
    t = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", t)
    t = t.replace("{", " ").replace("}", " ").replace("~", " ")
    t = re.sub(r"\\.", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def normalize_text_key(text):
    t = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"\s+", " ", t).strip().casefold()


def extract_case_id(case, fallback):
    if isinstance(case, dict):
        for key in ("case_id", "caseId", "caseID", "id"):
            v = case.get(key)
            if isinstance(v, (str, int)) and str(v).strip():
                return str(v).strip()
        for container in ("case", "meta", "metadata", "input"):
            sub = case.get(container)
            if isinstance(sub, dict):
                for key in ("case_id", "caseId", "id"):
                    v = sub.get(key)
                    if isinstance(v, (str, int)) and str(v).strip():
                        return str(v).strip()
    return fallback


def extract_contract_fields(case):
    if not isinstance(case, dict):
        return []
    oc = case.get("output_contract") or case.get("outputContract")
    if oc is None:
        for key in ("output", "contract"):
            sub = case.get(key)
            if isinstance(sub, dict):
                oc = sub.get("output_contract") or sub
                break
    names = []
    if isinstance(oc, dict):
        props = oc.get("properties")
        if isinstance(props, dict) and props:
            names = list(props.keys())
        elif isinstance(oc.get("required"), list) and oc.get("required"):
            names = [str(x) for x in oc["required"]]
        elif isinstance(oc.get("fields"), (list, dict)):
            f = oc["fields"]
            names = list(f.keys()) if isinstance(f, dict) else [
                str(x.get("name") if isinstance(x, dict) else x) for x in f]
        elif oc and not any(k in oc for k in ("type", "$schema", "additionalProperties", "description")):
            names = list(oc.keys())
    elif isinstance(oc, list):
        names = [str(x.get("name") if isinstance(x, dict) else x) for x in oc]
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


def extract_list(value):
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    if isinstance(value, str):
        parts = re.split(r"[,;，；\n]+", value)
        return [p.strip() for p in parts if p.strip()]
    return []


def _pdf_material(path, rel, limits, size=0):
    """Extract text from a supplied PDF; return file record + honest summary."""
    summary = {"rel": rel, "ok": False, "method": "none", "pages": 0, "chars": 0,
               "unmapped_ratio": 0.0, "warnings": []}
    try:
        import tex_pdf  # local import: avoids an import cycle
        res = tex_pdf.extract_text(
            path,
            min_chars=int(limits.get("min_pdf_text_chars", 200)),
            max_pages=int(limits.get("max_pdf_pages", 200)),
            max_chars=int(limits.get("max_source_chars", 1500000)),
            timeout_s=int(limits.get("version_probe_timeout_s", 5)))
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "method": "none", "pages": 0, "chars": 0, "text": "",
               "warnings": ["pdf extractor error: %s" % type(exc).__name__],
               "unmapped_ratio": 0.0}
    summary.update({"ok": bool(res.get("ok")), "method": res.get("method"),
                    "pages": res.get("pages", 0), "chars": res.get("chars", 0),
                    "unmapped_ratio": res.get("unmapped_ratio", 0.0),
                    "warnings": list(res.get("warnings") or [])})
    text = res.get("text") if res.get("ok") else ""
    record = None
    if text:
        record = {"rel": rel, "ext": ".pdf", "bytes": size, "kind": "material",
                  "text": text, "extraction": {
                      "method": res.get("method"), "pages": res.get("pages", 0),
                      "chars": res.get("chars", 0),
                      "unmapped_ratio": res.get("unmapped_ratio", 0.0),
                      "note": "text extracted from the supplied PDF; locators are line ranges of this extracted text (=== page N === markers), not original PDF coordinates"}}
    return {"text": text, "summary": summary, "file_record": record}


def discover_input(input_dir, policy):
    """Inventory supplied material; never raises on missing/unreadable input."""
    root = pathlib.Path(input_dir)
    info = {
        "root": str(root),
        "exists": root.is_dir(),
        "files": [],
        "skipped": [],
        "warnings": [],
        "case": {},
        "case_id": "",
        "contract_fields": [],
        "task_md": "",
        "tex_files": [],
        "bib_files": [],
        "template_files": [],
        "material_files": [],
        "graphics": [],
        "other_files": [],
        "pdf_extractions": [],
    }
    limits = policy.get("limits") or {}
    max_files = int(limits.get("max_input_files", 200))
    max_bytes = int(limits.get("max_input_bytes", 8000000))
    max_chars = int(limits.get("max_source_chars", 1500000))
    if not root.is_dir():
        info["warnings"].append("input directory does not exist")
        return info
    candidates = [p for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()]
    if len(candidates) > max_files:
        info["warnings"].append("input file count %d exceeds max_input_files=%d; truncated"
                                % (len(candidates), max_files))
        candidates = candidates[:max_files]
    total_chars = 0
    for p in candidates:
        rel = p.relative_to(root).as_posix()
        ext = p.suffix.lower()
        try:
            size = p.stat().st_size
        except OSError:
            continue
        rec = {"rel": rel, "ext": ext, "bytes": size, "kind": "other"}
        if ext == ".pdf":
            # A supplied PDF can be source material (a paper/notes) or a figure.
            # Try text extraction; keep it as graphic when there is no usable
            # text layer (honest record in pdf_extractions / warnings).
            pdf_rec = _pdf_material(p, rel, limits, size)
            info["pdf_extractions"].append(pdf_rec["summary"])
            if pdf_rec["text"]:
                info["material_files"].append(rel)
                info["files"].append(pdf_rec["file_record"])
                if pdf_rec["summary"].get("warnings"):
                    info["warnings"].append("pdf %s: %s" % (rel, "; ".join(pdf_rec["summary"]["warnings"])))
                continue
            rec["kind"] = "graphic"
            info["graphics"].append(rel)
            info["files"].append(rec)
            if pdf_rec["summary"].get("warnings"):
                info["warnings"].append("pdf %s kept as graphic: %s"
                                        % (rel, "; ".join(pdf_rec["summary"]["warnings"])))
            continue
        if ext in BINARY_EXTS or ext in GRAPHICS_EXTS:
            rec["kind"] = "graphic" if ext in GRAPHICS_EXTS else "binary"
            if rec["kind"] == "graphic":
                info["graphics"].append(rel)
            else:
                info["other_files"].append(rel)
            info["files"].append(rec)
            continue
        if rel.lower() == "case.json" or (p.name.lower() == "case.json" and "/" not in rel):
            text = read_text(p, max_bytes)
            rec["kind"] = "case"
            rec["text"] = text or ""
            if text:
                try:
                    info["case"] = json.loads(text)
                except Exception as exc:  # noqa: BLE001
                    info["warnings"].append("case.json parse error: %s" % type(exc).__name__)
            info["files"].append(rec)
            continue
        if ext in TEX_TEXT_EXTS:
            if total_chars >= max_chars:
                info["skipped"].append({"rel": rel, "reason": "max_source_chars_reached"})
                continue
            text = read_text(p, max_bytes)
            if text is None:
                info["skipped"].append({"rel": rel, "reason": "unreadable_or_binary"})
                continue
            total_chars += len(text)
            rec["text"] = text
            if ext == ".tex":
                rec["kind"] = "tex"
                info["tex_files"].append(rel)
            elif ext == ".bib":
                rec["kind"] = "bib"
                info["bib_files"].append(rel)
            elif ext in (".cls", ".sty", ".bst"):
                rec["kind"] = "template"
                info["template_files"].append(rel)
            elif p.name.lower() in ("task.md", "task.txt", "prompt.md") or rel.lower() == "task.md":
                rec["kind"] = "task"
                if not info["task_md"]:
                    info["task_md"] = text
            else:
                rec["kind"] = "material"
                info["material_files"].append(rel)
            info["files"].append(rec)
        else:
            rec["kind"] = "other"
            info["other_files"].append(rel)
            info["files"].append(rec)
    info["case_id"] = extract_case_id(info["case"], root.name)
    info["contract_fields"] = extract_contract_fields(info["case"])
    if not info["task_md"]:
        for rec in info["files"]:
            if rec.get("kind") == "material" and rec["rel"] in ("task.txt",):
                info["task_md"] = rec.get("text", "")
                break
    return info


def case_hints(case, task_text, policy):
    """Extract explicit or clearly triggered requirements from case.json/task.md."""
    hints = {
        "required_fields": list(policy.get("required_frontmatter_default") or []),
        "required_sections": [],
        "required_field_sources": {f: "policy_default" for f in
                                   (policy.get("required_frontmatter_default") or [])},
        "required_section_sources": {},
        "template_class": None,
        "required_files": [],
        "task_trigger_found": False,
    }
    if isinstance(case, dict):
        for key in ("required_fields", "requiredFields"):
            for f in extract_list(case.get(key)):
                fl = f.lower()
                if fl not in hints["required_fields"]:
                    hints["required_fields"].append(fl)
                hints["required_field_sources"][fl] = "case.json.%s" % key
        for key in ("required_sections", "requiredSections"):
            for s in extract_list(case.get(key)):
                if s not in hints["required_sections"]:
                    hints["required_sections"].append(s)
                hints["required_section_sources"][s] = "case.json.%s" % key
        for key in ("template_class", "templateClass", "documentclass"):
            v = case.get(key)
            if isinstance(v, str) and v.strip():
                hints["template_class"] = v.strip().lstrip("\\")
    # declared required files (case.json: required_files / requiredFiles / required_artifacts)
    req_files = []
    if isinstance(case, dict):
        for key in ("required_files", "requiredFiles", "required_artifacts", "requiredArtifacts"):
            raw = case.get(key)
            if isinstance(raw, str):
                raw = [raw]
            if not isinstance(raw, list):
                continue
            for item in raw:
                if isinstance(item, dict):
                    item = item.get("path") or item.get("file") or item.get("name")
                if isinstance(item, str) and item.strip() and item.strip() not in req_files:
                    req_files.append(item.strip())
    hints["required_files"] = req_files
    task = str(task_text or "")
    triggers = policy.get("task_hint_triggers") or []
    low = task.casefold()
    trigger_positions = []
    for t in triggers:
        idx = low.find(str(t).casefold())
        if idx >= 0:
            trigger_positions.append(idx)
    if trigger_positions:
        hints["task_trigger_found"] = True
        # windows around each trigger: the requirement clause only, not the whole task
        windows = []
        for pos in trigger_positions:
            windows.append(task[max(0, pos - 40):pos + 240])
        clause = " ".join(windows)
        clause_low = clause.casefold()
        def _same_field(existing, candidate):
            return str(existing).casefold() == str(candidate).casefold()

        def _same_section(existing, candidate):
            a = str(existing).casefold()
            b = str(candidate).casefold()
            if a == b:
                return True
            for key, terms in (policy.get("section_hint_terms") or {}).items():
                norm = [key.casefold()] + [str(t).casefold() for t in terms]
                if a in norm and b in norm:
                    return True
            return False

        for field, terms in (policy.get("required_frontmatter_when_hinted") or {}).items():
            if any(str(t).casefold() in clause_low for t in terms):
                if not any(_same_field(f, field) for f in hints["required_fields"]):
                    hints["required_fields"].append(field)
                hints["required_field_sources"].setdefault(field, "task_hint_clause")
        for section, terms in (policy.get("section_hint_terms") or {}).items():
            if any(str(t).casefold() in clause_low for t in terms):
                if not any(_same_section(s, section) for s in hints["required_sections"]):
                    hints["required_sections"].append(section)
                hints["required_section_sources"].setdefault(section, "task_hint_clause")
    return hints


def safe_tree_manifest(root, base=None):
    """Return sorted relative file entries with bytes + sha256 for output artifacts."""
    root = pathlib.Path(root)
    out = []
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.as_posix():
            rel = p.relative_to(base or root).as_posix()
            out.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    return out
