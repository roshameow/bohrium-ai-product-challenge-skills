#!/usr/bin/env python3
"""eq_parse.py - deterministic input inventory and equation discovery.

Advisory only.  Never raises to exit non-zero: malformed files become
findings/uncertainty entries and the pipeline continues with what is real.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E

TEXT_SUFFIXES = {".md", ".txt", ".tex", ".rst", ".yaml", ".yml", ".json", ".csv", ".tsv", ".xml", ".html", ".htm"}
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules", ".mypy_cache"}
RECOMPUTABLE_KEYS = {"values", "numeric_values", "data", "substitutions", "table", "measurements", "observations", "rows"}
METRIC_KEY_RE = re.compile(r"(acc|accuracy|f1|auc|rmse|mae|mse|error|precision|recall|score|loss|corr|r2|rho|kappa|iou|dice|bleu|rouge|wer|cer)", re.I)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def safe_read_text(path, policy):
    """Return (text, truncated, error). Never raises."""
    max_bytes = int(policy["limits"]["max_input_file_bytes"])
    try:
        size = path.stat().st_size
    except Exception as exc:
        return None, False, "stat_failed:%s" % exc
    if size > max_bytes:
        return None, True, "file_too_large:%d>%d" % (size, max_bytes)
    try:
        return path.read_text(encoding="utf-8"), False, None
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="latin-1"), False, "non_utf8_fallback_latin1"
        except Exception as exc:
            return None, False, "read_failed:%s" % exc
    except Exception as exc:
        return None, False, "read_failed:%s" % exc


def discover_inventory(input_dir, policy):
    input_dir = Path(input_dir)
    inv = {"input_dir": str(input_dir), "files": [], "errors": [], "case_file": None,
           "task_file": None, "resources_yaml": None, "truncated_scan": False}
    if not input_dir.exists():
        inv["errors"].append("input_dir_missing")
        return inv
    all_files = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        all_files.append(p)
    max_files = int(policy["limits"]["max_input_files_scanned"])
    if len(all_files) > max_files:
        inv["truncated_scan"] = True
        all_files = all_files[:max_files]
    for p in all_files:
        rel = p.relative_to(input_dir).as_posix()
        try:
            data = p.read_bytes()
            digest = sha256_bytes(data)
            size = len(data)
        except Exception as exc:
            inv["errors"].append("%s:%s" % (rel, exc))
            digest = None
            size = -1
        suffix = p.suffix.lower()
        rec = {
            "path": rel, "bytes": size, "sha256": digest, "suffix": suffix,
            "kind": "text" if suffix in TEXT_SUFFIXES else "other",
        }
        inv["files"].append(rec)
        if rel == "case.json" or (inv["case_file"] is None and p.name == "case.json"):
            inv["case_file"] = rel
        if rel == "task.md" or (inv["task_file"] is None and p.name in ("task.md", "instruction.md")):
            inv["task_file"] = rel
        if rel.endswith("environment/resources.yaml"):
            inv["resources_yaml"] = rel
    if inv["task_file"] is None:
        mds = [r["path"] for r in inv["files"] if r["path"].endswith(".md") and "/" not in r["path"]]
        if mds:
            inv["task_file"] = mds[0]
    if inv["case_file"] is None:
        cj = [r["path"] for r in inv["files"] if re.search(r"case.*\.json$", r["path"])]
        if cj:
            inv["case_file"] = cj[0]
    inv["file_count"] = len(inv["files"])
    inv["total_bytes"] = sum(r["bytes"] for r in inv["files"] if isinstance(r["bytes"], int) and r["bytes"] > 0)
    return inv


def load_case(input_dir, inventory, policy):
    info = {"case": None, "path": inventory.get("case_file"), "error": None}
    if not inventory.get("case_file"):
        return info
    p = Path(input_dir) / inventory["case_file"]
    text, trunc, err = safe_read_text(p, policy)
    if text is None:
        info["error"] = err or "unreadable"
        return info
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            info["case"] = obj
        else:
            info["error"] = "case_json_not_object"
    except Exception as exc:
        info["error"] = "case_json_parse_error:%s" % exc
    return info


def flatten_strings(obj, prefix=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.extend(flatten_strings(v, prefix + "." + str(k) if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(flatten_strings(v, "%s[%d]" % (prefix, i)))
    elif isinstance(obj, str):
        out.append((prefix, obj))
    return out


def case_id_of(case_info, input_dir):
    c = case_info.get("case") or {}
    for k in ("case_id", "caseId", "id", "name", "case"):
        v = c.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            return str(v).strip()
    base = Path(input_dir).name
    return base or "unknown-case"


def collect_corpus(input_dir, work_dir, inventory, policy):
    """Return list of {file, text, source} for definition/quote search."""
    corpus = []
    input_dir = Path(input_dir)
    max_chars = int(policy["limits"]["max_text_scan_chars"])
    seen = set()
    # input files in inventory
    for rec in inventory.get("files", []):
        rel = rec["path"]
        if rec["suffix"] not in TEXT_SUFFIXES and rec["kind"] != "text":
            continue
        if rec["suffix"] in (".csv", ".tsv") and rec["bytes"] > max_chars * 4:
            continue
        p = input_dir / rel
        text, trunc, err = safe_read_text(p, policy)
        if text is None:
            continue
        if len(text) > max_chars:
            text = text[:max_chars]
        corpus.append({"file": rel, "text": text, "source": "input"})
        seen.add(rel)
    # work context files authored/extracted by the Agent
    if work_dir:
        wd = Path(work_dir)
        if wd.exists():
            for p in sorted(wd.rglob("*")):
                if not p.is_file():
                    continue
                if any(part in SKIP_DIRS for part in p.parts):
                    continue
                if p.name in ("symbol-notes.json", "derivation-plan.json", "substitutions.json",
                              "inventory.json", "parse.json", "variables.json", "derivation.json",
                              "checks.json", "readback.json", "result.json"):
                    continue
                if p.suffix.lower() not in (".md", ".txt", ".tex", ".rst", ".xml", ".json"):
                    continue
                try:
                    rel = "work:" + p.relative_to(wd).as_posix()
                except Exception:
                    rel = "work:" + p.name
                text, trunc, err = safe_read_text(p, policy)
                if text is None:
                    continue
                if len(text) > max_chars:
                    text = text[:max_chars]
                corpus.append({"file": rel, "text": text, "source": "work"})
    return corpus


def strip_xml_text(raw):
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = re.sub(r"&[a-zA-Z#0-9]+;", " ", txt)
    return re.sub(r"[ \t]+", " ", txt)


def _looks_like_xml(path, policy, max_chars=4000):
    """Content test, not suffix test: the platform rejects `.xml` in a submission
    package, so a MathML/JATS document may legitimately arrive as `.txt`."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(max_chars).lstrip()
    except OSError:
        return False
    return head.startswith(("<", "<?xml")) and any(
        tag in head for tag in ("<math", "<m:", "<mfrac", "<mi", "<mrow", "<article", "<TEI", "<jats"))


def is_xml_entry(entry):
    """True when a corpus entry is XML by content (used by the text-candidate pass)."""
    file = str(entry.get("file") or "").lower()
    if file.endswith((".xml", ".mathml", ".mml")):
        return True
    head = str(entry.get("text") or "").lstrip()[:4000]
    return head.startswith(("<", "<?xml")) and any(
        tag in head for tag in ("<math", "<m:", "<mfrac", "<mi", "<mrow", "<article", "<TEI", "<jats"))


def _find_xml_files(input_dir, inventory, policy):
    root = Path(input_dir)
    xmls = [r for r in inventory.get("files", [])
            if r["suffix"] in (".xml", ".mathml", ".mml")
            or (r["suffix"] in (".txt", ".md", ".json") and _looks_like_xml(root / r["path"], policy))]
    # priority: formula-specific files first, publisher-source last (enrichment only)
    def prio(rec):
        p = rec["path"].lower()
        if "formula" in p:
            return 0
        if "publisher" in p or "source" in p:
            return 1
        return 2
    xmls.sort(key=lambda r: (prio(r), r["path"]))
    return xmls


def _candidate_equations_from_text(corpus, policy):
    """Extract LaTeX-delimited and plain-text equation candidates from corpus."""
    latex_cands = []
    plain_cands = []
    for entry in corpus:
        f = entry["file"]
        text = entry["text"]
        if is_xml_entry(entry):
            # strip formula markup; equations in prose attributes are rare
            plain_text = strip_xml_text(text)
            if "formula" in f.lower() or "publisher" in f.lower() or "source" in f.lower():
                continue
            text_for_lines = plain_text
        else:
            text_for_lines = text
        if f.endswith((".md", ".txt", ".tex", ".rst", ".json")):
            src_text = text
            if f.endswith(".json"):
                try:
                    obj = json.loads(text)
                    src_text = "\n".join(v for _, v in flatten_strings(obj))
                except Exception:
                    src_text = ""
            for c in E.extract_latex_candidates(src_text):
                latex_cands.append({
                    "raw": c["raw"], "fmt": "latex", "file": f, "line": c["line"],
                    "delimiter": c.get("delimiter"), "source": entry["source"],
                })
        if f.endswith(".json"):
            continue
        for c in E.extract_plain_candidates(text_for_lines):
            raw = c["raw"]
            if any("\u4e00" <= ch <= "\u9fff" for ch in raw):
                continue
            plain_cands.append({"raw": raw, "fmt": "plain", "file": f, "line": c["line"],
                                "delimiter": None, "source": entry["source"]})
    return latex_cands, plain_cands


def _looks_meaningful_plain(raw):
    s = raw.strip()
    if not s or len(s) > 240:
        return False
    if s.count("=") < 1:
        return False
    if any(tok in s for tok in ("http://", "https://", "|")):
        return False
    if s.startswith(("{", "[", "\"", "'")):
        return False
    # conditions / prose with relational operators are handled by the explicit-metric
    # extractor, not turned into pseudo-equations
    if re.search(r"(>=|<=|≥|≤|≠)", s):
        return False
    if ":" in s:
        return False
    if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*\s*=\s*(\"[^\"]*\"|'[^']*'|null|true|false)\s*;?$", s):
        return False
    # reject prose: several multi-letter words outside a maths-looking context
    word_runs = [w for w in re.findall(r"[A-Za-z]{2,}", s)]
    known = {"sin", "cos", "tan", "exp", "log", "ln", "sqrt", "abs", "max", "min",
             "sinh", "cosh", "tanh", "pi", "dimensionless", "eV", "keV", "MeV",
             "kg", "mol", "deg", "rad", "ohm", "torr", "bar"}
    unknown_words = [w for w in word_runs if w not in known and not re.search(r"[_^]", s)]
    if len(unknown_words) >= 2 and not re.search(r"[\^_√∑∫∂∇\u2212\u00d7\u00b7\u00f7]", s):
        return False
    if s.lower().startswith(("reported", "the ", "where ", "and ", "note", "condition", "symbols")):
        return False
    # require something that looks mathematical beyond a bare key=value assignment
    if re.search(r"[\^_√∑∫∂∇+\-*/\u00d7\u00b7\u22c5\u00f7\u2212\u2013\u2014\u00b1]", s):
        return True
    if re.match(r"^[A-Za-zα-ωΑ-Ω][A-Za-z0-9α-ωΑ-Ω_]*\s*=\s*[A-Za-zα-ωΑ-Ω0-9]", s):
        return True
    return False


def _extract_numeric_metrics_from_case(case):
    out = []
    if not isinstance(case, dict):
        return out

    def consider_string(kp, kl, v, leaf_path):
        m = re.match(r"^\s*([-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$", v)
        if m and (METRIC_KEY_RE.search(kl) or leaf_path in {"metrics", "explicit_metrics", "reported_metrics"}):
            out.append({"metric": kp, "op": "=", "value": float(m.group(1)), "kind": "numeric_string",
                        "source": {"file": "case.json", "json_path": kp}})
            return
        if re.search(r"(>=|<=|≥|≤|>|<|==|=)\s*[-+]?\d", v):
            cond = _parse_condition_string(kp, v)
            if cond:
                out.append(cond)

    def walk(obj, path):
        if isinstance(obj, dict):
            for k, v in obj.items():
                kp = "%s.%s" % (path, k) if path else str(k)
                kl = str(k).lower()
                if "contract" in path.lower() or "contract" in kl:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if path.lower().split(".")[-1] in RECOMPUTABLE_KEYS or METRIC_KEY_RE.search(kl) or path.lower().split(".")[-1] in {"metrics", "reported_metrics", "explicit_metrics", "results"}:
                        out.append({"metric": kp, "op": "=", "value": float(v), "kind": "numeric_field",
                                    "source": {"file": "case.json", "json_path": kp}})
                elif isinstance(v, str):
                    consider_string(kp, kl, v, path.lower().split(".")[-1])
                else:
                    walk(v, kp)
        elif isinstance(obj, list):
            parent_leaf = path.lower().split(".")[-1]
            for i, v in enumerate(obj):
                kp = "%s[%d]" % (path, i)
                if isinstance(v, str):
                    consider_string(kp, parent_leaf, v, parent_leaf)
                else:
                    walk(v, kp)

    walk(case, "")
    return out


_COND_RE = re.compile(r"(?P<metric>[A-Za-zα-ωΑ-Ω][A-Za-z0-9α-ωΑ-Ω_\-\. ]{0,40}?)\s*(?P<op>>=|<=|≥|≤|>|<|==|=|约等于|小于等于|大于等于|小于|大于)\s*(?P<value>[-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def _normalize_op(op):
    return {"≥": ">=", "≤": "<=", "==": "=", "大于等于": ">=", "小于等于": "<=",
            "大于": ">", "小于": "<", "约等于": "="}.get(op, op)


def _parse_condition_string(metric_prefix, s):
    m = _COND_RE.search(s)
    if not m:
        return None
    metric = m.group("metric").strip()
    if metric_prefix and not metric_prefix.endswith(metric):
        metric = metric_prefix + "." + metric if metric_prefix else metric
    return {
        "metric": metric,
        "op": _normalize_op(m.group("op")),
        "value": float(m.group("value")),
        "kind": "condition_string",
        "raw": s[:160],
        "source": {"file": "case.json", "json_path": metric_prefix},
    }


def _extract_conditions_from_text(corpus, policy):
    out = []
    for entry in corpus:
        f = entry["file"]
        if f.startswith("work:") and not f.endswith((".md", ".txt")):
            continue
        if f.endswith(".json"):
            continue
        scan_text = entry["text"]
        if f.endswith((".xml", ".html", ".htm")):
            scan_text = strip_xml_text(scan_text)
        for idx, line in enumerate(scan_text.splitlines(), start=1):
            s = line.strip()
            if len(s) > 240 or not s:
                continue
            if s.startswith("<"):
                continue
            if not re.search(r"(>=|<=|≥|≤|>|<)", s):
                continue
            if any(ch in s for ch in "{}[]"):
                continue
            for m in _COND_RE.finditer(s):
                metric = m.group("metric").strip()
                metric = re.sub(r"^(?:and|or|where|if|that|the|reported|condition)\s+", "", metric, flags=re.I).strip()
                if not metric or any("\u4e00" <= ch <= "\u9fff" for ch in metric):
                    continue
                if len(metric) > 40 or any(w in metric.lower() for w in ("http", "output", "file", "path", "id")):
                    continue
                out.append({
                    "metric": metric, "op": _normalize_op(m.group("op")), "value": float(m.group("value")),
                    "kind": "text_condition", "raw": s[:160],
                    "source": {"file": f, "line": idx, "quote": s[:160]},
                })
    return out


def _detect_recomputable_data(input_dir, inventory, case, corpus):
    reasons = []
    if isinstance(case, dict):
        for k in RECOMPUTABLE_KEYS:
            v = case.get(k)
            if isinstance(v, (list, dict)) and len(v) > 0:
                reasons.append({"kind": "case_field", "field": k, "size": len(v)})
        for k in ("formula_representation", "formulas", "equation_representation", "has_formulas"):
            v = case.get(k)
            if isinstance(v, bool):
                reasons.append({"kind": "case_flag", "field": k, "value": v})
    for rec in inventory.get("files", []):
        if rec["suffix"] in (".csv", ".tsv"):
            reasons.append({"kind": "tabular_file", "file": rec["path"]})
        if rec["suffix"] == ".json" and rec["path"] != inventory.get("case_file"):
            base = Path(rec["path"]).name
            if base in ("symbol-notes.json", "derivation-plan.json", "substitutions.json"):
                continue
            try:
                p = Path(input_dir) / rec["path"]
                obj = json.loads(p.read_text(encoding="utf-8"))
                if _contains_numeric_data(obj):
                    reasons.append({"kind": "json_data_file", "file": rec["path"]})
            except Exception:
                pass
    return reasons


def _contains_numeric_data(obj, depth=0):
    if depth > 6:
        return False
    if isinstance(obj, bool):
        return False
    if isinstance(obj, (int, float)):
        return True
    if isinstance(obj, list):
        return len(obj) > 0 and any(_contains_numeric_data(x, depth + 1) for x in obj[:50])
    if isinstance(obj, dict):
        return len(obj) > 0 and any(_contains_numeric_data(v, depth + 1) for k, v in list(obj.items())[:50]
                                    if str(k).lower() not in ("line", "version", "count", "round", "year", "id"))
    return False


def _first_equation_number(ast):
    """First \\tag / MathML display-number node in the AST (order-preserving)."""
    if not isinstance(ast, dict):
        return None
    if ast.get("type") == "tag":
        return str(ast.get("value") or "") or None
    for key in ("children", "rows", "num", "den", "base", "sup", "sub", "radicand", "index", "arg"):
        v = ast.get(key)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, list):
                    for sub in item:
                        got = _first_equation_number(sub)
                        if got:
                            return got
                else:
                    got = _first_equation_number(item)
                    if got:
                        return got
        elif isinstance(v, dict):
            got = _first_equation_number(v)
            if got:
                return got
    return None


def build_parse_result(input_dir, work_dir, policy=None):
    if policy is None:
        policy = E.load_policy()
    input_dir = Path(input_dir)
    inventory = discover_inventory(input_dir, policy)
    case_info = load_case(input_dir, inventory, policy)
    corpus = collect_corpus(input_dir, work_dir, inventory, policy)
    findings = []
    records = []
    parse_errors = []

    if not inventory["files"]:
        findings.append(E.make_finding(policy, "H05", "input.files", 0,
                                       "no readable input files were found under the input directory"))
    if case_info.get("error"):
        findings.append(E.make_finding(policy, "P01", "case.json", case_info["error"],
                                       "case.json could not be parsed: %s" % case_info["error"]))

    # ---- MathML from XML files -------------------------------------------
    seen_sig = {}
    xml_files = _find_xml_files(input_dir, inventory, policy)
    formula_file_used = False
    for rec in xml_files:
        path = input_dir / rec["path"]
        raw, trunc, err = safe_read_text(path, policy)
        if raw is None:
            parse_errors.append({"file": rec["path"], "error": err or "unreadable"})
            continue
        res = E.parse_mathml_text(raw, rel_file=rec["path"], policy=policy)
        for errrec in res.get("errors", []):
            parse_errors.append({"file": errrec.get("file"), "error": errrec.get("error")})
            f = errrec.get("finding")
            if f:
                findings.append(f)
        for fobj in res.get("formulas", []):
            sig = E.structure_signature(fobj["ast"])
            key = (fobj["source_id"], sig)
            if key in seen_sig:
                continue
            seen_sig[key] = rec["path"]
            records.append({
                "source_id": fobj["source_id"], "origin_format": "mathml",
                "locator": fobj["locator"], "ast": fobj["ast"],
                "annotation_latex": fobj.get("annotation_latex"),
                "parse_flags": fobj.get("flags", []),
                "display_label": fobj.get("label"),
                "equation_number": fobj.get("equation_number"),
            })
            if "formula" in rec["path"].lower():
                formula_file_used = True
    mathml_count = len(records)

    # ---- LaTeX and plain-text candidates from corpus --------------------
    latex_cands, plain_cands = _candidate_equations_from_text(corpus, policy)
    seen_raw = set()
    for fobj in records:
        # avoid extracting the same formula text if an annotation duplicates it
        if fobj.get("annotation_latex"):
            seen_raw.add(fobj["annotation_latex"].strip())
    for cand in latex_cands:
        raw = cand["raw"].strip()
        if not raw or raw in seen_raw:
            continue
        seen_raw.add(raw)
        records.append({
            "source_id": "text-latex-" + str(len(records) + 1),
            "origin_format": "latex",
            "locator": {"file": cand["file"], "line": cand["line"], "quote": raw[:200],
                        "delimiter": cand.get("delimiter")},
            "ast": None, "raw_input": raw, "parse_flags": [], "annotation_latex": None,
        })
    for cand in plain_cands:
        raw = cand["raw"].strip()
        if not raw or raw in seen_raw:
            continue
        if any(r.get("raw_input", "").strip().find(raw) >= 0 for r in records if r.get("raw_input")):
            continue
        if not _looks_meaningful_plain(raw):
            continue
        seen_raw.add(raw)
        records.append({
            "source_id": "text-plain-" + str(len(records) + 1),
            "origin_format": "plain",
            "locator": {"file": cand["file"], "line": cand["line"], "quote": raw[:200]},
            "ast": None, "raw_input": raw, "parse_flags": [], "annotation_latex": None,
        })

    # ---- parse / normalise / measure every record ----------------------
    max_eq = int(policy["limits"]["max_equations_per_case"])
    if len(records) > max_eq:
        findings.append(E.make_finding(policy, "P09", "equations.count", len(records),
                                       "found %d candidates, truncated to %d" % (len(records), max_eq),
                                       limit=max_eq))
        records = records[:max_eq]
    max_nodes = int(policy["limits"]["max_ast_nodes_per_equation"])

    out_records = []
    all_symbols = []
    for idx, rec in enumerate(records):
        eq_id = "eq-%03d" % (idx + 1)
        flags = list(rec.get("parse_flags") or [])
        origin = rec.get("origin_format")
        if rec.get("ast") is None:
            raw = rec.get("raw_input") or ""
            if origin == "latex":
                rec["ast"] = E.parse_latex(raw, policy=policy, flags=flags)
            else:
                rec["ast"] = E.parse_plain_text(raw, policy=policy, flags=flags)
        ast = rec["ast"]
        metrics = E.ast_metrics(ast)
        canonical = E.to_latex(ast, policy)
        digest = E.structure_signature(ast)
        # round-trip check (skip when opaque nodes exist)
        rt_check = {
            "field": "%s.canonical_latex_roundtrip" % eq_id,
            "verdict": "skipped", "offending_value": None,
            "limit": policy["rules"]["S01"]["limit"],
        }
        if not E.has_unknown(ast):
            try:
                rt_flags = []
                reparsed = E.parse_latex(canonical, policy=policy, flags=rt_flags)
                same = E.structure_signature(reparsed) == E.structure_signature(ast)
                rt_check["verdict"] = "pass" if same else "fail"
                rt_check["offending_value"] = None if same else canonical[:160]
                if not same:
                    findings.append(E.make_finding(
                        policy, "S01", "%s.canonical_latex_roundtrip" % eq_id, canonical[:160],
                        "canonical LaTeX re-parsed to a different structural form",
                        locator=rec.get("locator")))
            except Exception as exc:
                rt_check["verdict"] = "skipped"
                rt_check["reason"] = "roundtrip_exception:%s" % exc
        else:
            rt_check["reason"] = "ast_contains_opaque_nodes"
        if metrics["nodes"] > max_nodes:
            findings.append(E.make_finding(policy, "S02", "%s.ast.nodes" % eq_id, metrics["nodes"],
                                           "AST node count exceeds the declared limit", limit=max_nodes))
        syms = E.collect_symbols(ast, equation_id=eq_id)
        for s in syms:
            s["locator"] = rec.get("locator")
            all_symbols.append(s)
        for fl in flags:
            if isinstance(fl, dict) and "rule_id" in fl:
                fl = dict(fl)
                fl.setdefault("equation_id", eq_id)
                if "locator" not in fl and rec.get("locator"):
                    fl["locator"] = rec.get("locator")
                findings.append(fl)
        # annotation agreement
        ann_check = None
        ann = rec.get("annotation_latex")
        if ann:
            try:
                ann_flags = []
                ann_ast = E.parse_latex(ann, policy=policy, flags=ann_flags)
                ann_check = {
                    "annotation": ann[:300],
                    "agreement": E.structure_signature(ann_ast) == E.structure_signature(ast),
                    "annotation_structure": E.structure_signature(ann_ast)[:400],
                }
            except Exception as exc:
                ann_check = {"annotation": ann[:300], "agreement": None, "error": str(exc)[:120]}
        out_records.append({
            "equation_id": eq_id,
            "source_id": rec.get("source_id"),
            "origin_format": origin,
            "locator": rec.get("locator") or {},
            "raw_input": (rec.get("raw_input") or "")[:400] if rec.get("raw_input") else None,
            "canonical_latex": canonical,
            "structure_digest": digest,
            "metrics": metrics,
            "checks": {"roundtrip": rt_check},
            "annotation_check": ann_check,
            "symbols_used": [s["name"] for s in syms],
            "ast": ast,
        })
        number = rec.get("equation_number") or _first_equation_number(ast)
        if number:
            out_records[-1]["equation_number"] = number

    # ---- capabilities / missing-branch detection -----------------------
    case = case_info.get("case") or {}
    explicit_flag = None
    for k in ("formula_representation", "formulas", "equation_representation", "has_formulas"):
        if isinstance(case, dict) and k in case:
            v = case.get(k)
            if isinstance(v, (list, dict, tuple)) and len(v) == 0:
                explicit_flag = False
            elif v is None or v is False:
                explicit_flag = False
            elif v is True or (isinstance(v, (list, dict)) and len(v) > 0):
                explicit_flag = True
            break
    heuristic_candidates = []
    if explicit_flag is False and mathml_count == 0:
        heuristic_candidates = [r for r in out_records if r.get("origin_format") in ("latex", "plain")]
        out_records = [r for r in out_records if r.get("origin_format") == "mathml"]
    formula_representation = len(out_records) > 0
    recomputable_reasons = _detect_recomputable_data(input_dir, inventory, case, corpus)
    # only keep positive signals (explicit false flags do not create data)
    recomputable_positive = [r for r in recomputable_reasons if not (r.get("kind") == "case_flag" and r.get("value") is False)]
    recomputable_data = len(recomputable_positive) > 0
    explicit_metrics = _extract_numeric_metrics_from_case(case) + _extract_conditions_from_text(corpus, policy)
    # de-duplicate metrics on (metric, op, value)
    ded = {}
    for m in explicit_metrics:
        key = (str(m.get("metric")), str(m.get("op")), float(m.get("value")))
        if key not in ded:
            ded[key] = m
    explicit_metrics = list(ded.values())

    capabilities = {
        "formula_representation": formula_representation,
        "explicit_formula_representation_flag": explicit_flag,
        "heuristic_candidates_not_counted": [
            {"equation_id": h.get("equation_id"), "origin_format": h.get("origin_format"),
             "canonical_latex": h.get("canonical_latex")} for h in heuristic_candidates
        ],
        "mathml_formulas_found": mathml_count,
        "equation_candidates": len(out_records),
        "recomputable_data": recomputable_data,
        "recomputable_signals": recomputable_reasons,
        "explicit_metrics_found": len(explicit_metrics),
        "xml_files_scanned": len(xml_files),
        "corpus_files_scanned": len(corpus),
        "case_file": inventory.get("case_file"),
        "task_file": inventory.get("task_file"),
        "resources_yaml": inventory.get("resources_yaml"),
        "input_errors": parse_errors + list(inventory.get("errors", [])),
    }
    if not formula_representation:
        msg = "no formula representation (MathML/LaTeX/plain equation) was found in the input"
        if explicit_flag is False:
            msg += "; the case explicitly declares that no formula representation is present"
        findings.append(E.make_finding(policy, "H01", "capabilities.formula_representation", False, msg))
    if not recomputable_data:
        findings.append(E.make_finding(policy, "H02", "capabilities.recomputable_data", False,
                                       "no recomputable raw data or numeric substitution values were found in the input"))

    result = {
        "schema": "paper-equation-audit/parse-v1",
        "case_id": case_id_of(case_info, input_dir),
        "case_file": case_info.get("path"),
        "case_error": case_info.get("error"),
        "inventory": inventory,
        "corpus_files": [{"file": c["file"], "chars": len(c["text"]), "source": c["source"]} for c in corpus],
        "capabilities": capabilities,
        "explicit_metrics": explicit_metrics,
        "equations": out_records,
        "symbol_occurrences": all_symbols,
        "findings": findings,
    }
    return result
