#!/usr/bin/env python3
"""eqcore.py - deterministic equation IR, parsers, renderer and metrics.

Pure Python standard library (3.9+).  Advisory only: this module never calls
sys.exit and never deliberately rejects input.  Callers catch exceptions and
record honest findings/uncertainty instead of failing closed.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
POLICY_REL = Path("resources") / "equation-policy.json"


# --------------------------------------------------------------------------
# policy (single constant source)
# --------------------------------------------------------------------------
def policy_path(skill_root=None):
    root = Path(skill_root) if skill_root else SKILL_ROOT
    return root / POLICY_REL


def load_policy(skill_root=None):
    p = policy_path(skill_root)
    return json.loads(p.read_text(encoding="utf-8"))


def policy_digest(policy):
    blob = json.dumps(policy, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def make_finding(policy, rule_id, field, offending_value, message=None, locator=None, limit=None):
    """Every decision carries {field, offending_value, limit} (+ rule metadata)."""
    rule = policy.get("rules", {}).get(rule_id, {})
    f = {
        "rule_id": rule_id,
        "category": rule.get("category", "general"),
        "severity": rule.get("severity", "info"),
        "field": str(field),
        "offending_value": offending_value if offending_value is not None else None,
        "limit": limit if limit is not None else rule.get("limit", "declared_policy"),
        "message": message or rule.get("description", rule_id),
    }
    if locator:
        f["locator"] = locator
    return f


def make_check(policy, field, verdict, offending_value=None, limit=None, measured=None, extra=None):
    """Uniform check record: verdict + {field, offending_value, limit}."""
    c = {
        "field": str(field),
        "verdict": verdict if verdict in policy.get("verdicts", ["pass", "fail", "skipped"]) else "skipped",
        "offending_value": offending_value if offending_value is not None else None,
        "limit": limit if limit is not None else "declared_policy",
    }
    if measured is not None:
        if isinstance(measured, dict):
            c.update(measured)
        else:
            c["measured"] = measured
    if extra:
        c.update(extra)
    return c


def canonical_num(x):
    try:
        f = float(x)
        if math.isnan(f) or math.isinf(f):
            return str(x)
        if f == int(f) and abs(f) < 1e15:
            return str(int(f))
        return ("%.12g" % f)
    except Exception:
        return str(x)


# --------------------------------------------------------------------------
# AST constructors
# --------------------------------------------------------------------------
def N(type_, **kw):
    d = {"type": type_}
    d.update(kw)
    return d


def n_number(v):
    return N("number", value=str(v))


def n_ident(name, greek=None, multi_char=None, role="variable"):
    if greek is None:
        greek = len(name) == 1 and ("\u0370" <= name <= "\u03ff")
    if multi_char is None:
        multi_char = len(name) > 1
    return N("identifier", name=name, greek=bool(greek), multi_char=bool(multi_char), role=role)


def n_op(v):
    n = N("operator", value=v)
    norm = norm_operator(v)
    if norm != v:
        n["norm"] = norm
    return n


def n_text(v):
    return N("text", value=str(v))


def n_tag(v):
    return N("tag", value=str(v).strip())


def _tag_text(node):
    """Recover the plain number text from a parsed \\tag argument."""
    if not isinstance(node, dict):
        return ""
    t = node.get("type")
    if t == "number":
        return str(node.get("value", ""))
    if t == "identifier":
        return str(node.get("name", ""))
    if t == "text":
        return str(node.get("value", ""))
    if t == "row":
        return "".join(_tag_text(c) for c in node.get("children", []))
    return ""


def _is_equation_number(txt):
    s = str(txt or "").strip()
    if not s:
        return False
    return re.fullmatch(r"\(\s*\d+[a-zA-Z]?\s*\)", s) is not None


def _normalize_number(txt):
    return re.sub(r"[()\s]", "", str(txt or ""))


def n_unknown(raw, reason="unknown"):
    return N("unknown", raw=str(raw), reason=reason)


def n_row(items):
    if len(items) == 0:
        return N("row", children=[])
    if len(items) == 1:
        return items[0]
    return N("row", children=items)


def n_fraction(num, den):
    return N("fraction", num=num, den=den)


def n_sup(base, sup):
    return N("superscript", base=base, sup=sup)


def n_sub(base, sub):
    return N("subscript", base=base, sub=sub)


def n_subsup(base, sub, sup):
    return N("subsup", base=base, sub=sub, sup=sup)


def n_sqrt(radicand, index=None):
    return N("sqrt", radicand=radicand, index=index)


def n_fenced(open_, close, children):
    return N("fenced", open=str(open_), close=str(close), children=list(children))


def n_table(rows, env="aligned"):
    return N("table", rows=rows, env=env)


def n_function(name, arg=None):
    return N("function", name=str(name), arg=arg)


def n_accent(base, accent):
    return N("accent", base=base, accent=str(accent))


def apply_scripts(base, sup=None, sub=None):
    if isinstance(base, dict) and base.get("type") == "function":
        scr = dict(base.get("script") or {})
        if sup is not None:
            scr["sup"] = sup
        if sub is not None:
            scr["sub"] = sub
        nb = dict(base)
        nb["script"] = scr
        return nb
    if sup is not None and sub is not None:
        if base.get("type") == "subscript":
            return n_subsup(base["base"], base["sub"], sup)
        if base.get("type") == "superscript":
            return n_subsup(base["base"], sub, base["sup"])
        return n_subsup(base, sub, sup)
    if sup is not None:
        if base.get("type") == "subscript":
            return n_subsup(base["base"], base["sub"], sup)
        return n_sup(base, sup)
    if sub is not None:
        if base.get("type") == "superscript":
            return n_subsup(base["base"], sub, base["sup"])
        return n_sub(base, sub)
    return base


OP_NORM = {
    "\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2010": "-",
    "\u00d7": "*", "\u22c5": "*", "\u00b7": "*", "\u00f7": "/",
    "\uff0b": "+", "\uff0d": "-", "\uff1d": "=",
}


def norm_operator(v):
    v = str(v).strip()
    if v in OP_NORM:
        return OP_NORM[v]
    return v


RELOPS = {"=", "\u2248", "\u2264", "\u2265", "<", ">", "\u2260", "\u2261", "\u221d", "\u2192"}
ADDOPS = {"+", "-"}
MULOPS = {"*", "/"}


# --------------------------------------------------------------------------
# AST inspection / metrics / signature
# --------------------------------------------------------------------------
def iter_nodes(ast, path=""):
    if not isinstance(ast, dict):
        return
    yield ast, path
    t = ast.get("type")
    if t in ("row", "fenced"):
        for i, c in enumerate(ast.get("children", [])):
            yield from iter_nodes(c, path + ".children[%d]" % i)
    elif t == "fraction":
        yield from iter_nodes(ast.get("num"), path + ".num")
        yield from iter_nodes(ast.get("den"), path + ".den")
    elif t == "superscript":
        yield from iter_nodes(ast.get("base"), path + ".base")
        yield from iter_nodes(ast.get("sup"), path + ".sup")
    elif t == "subscript":
        yield from iter_nodes(ast.get("base"), path + ".base")
        yield from iter_nodes(ast.get("sub"), path + ".sub")
    elif t == "subsup":
        yield from iter_nodes(ast.get("base"), path + ".base")
        yield from iter_nodes(ast.get("sub"), path + ".sub")
        yield from iter_nodes(ast.get("sup"), path + ".sup")
    elif t == "sqrt":
        yield from iter_nodes(ast.get("radicand"), path + ".radicand")
        if ast.get("index") is not None:
            yield from iter_nodes(ast.get("index"), path + ".index")
    elif t == "table":
        for ri, row in enumerate(ast.get("rows", [])):
            for ci, cell in enumerate(row):
                yield from iter_nodes(cell, path + ".rows[%d][%d]" % (ri, ci))
    elif t == "function":
        if ast.get("arg") is not None:
            yield from iter_nodes(ast.get("arg"), path + ".arg")
    elif t == "accent":
        yield from iter_nodes(ast.get("base"), path + ".base")


def has_unknown(ast):
    for n, _ in iter_nodes(ast):
        if n.get("type") in ("unknown", "raw"):
            return True
    return False


def ast_depth(ast):
    d = 1
    t = ast.get("type")
    subs = []
    if t in ("row", "fenced"):
        subs = list(ast.get("children", []))
    elif t == "fraction":
        subs = [ast.get("num"), ast.get("den")]
    elif t in ("superscript", "subscript"):
        subs = [ast.get("base"), ast.get("sup") or ast.get("sub")]
    elif t == "subsup":
        subs = [ast.get("base"), ast.get("sub"), ast.get("sup")]
    elif t == "sqrt":
        subs = [ast.get("radicand")] + ([ast.get("index")] if ast.get("index") else [])
    elif t == "function":
        subs = [ast.get("arg")] if ast.get("arg") else []
    elif t == "accent":
        subs = [ast.get("base")]
    elif t == "table":
        subs = [c for r in ast.get("rows", []) for c in r]
    for s in subs:
        if isinstance(s, dict):
            d = max(d, 1 + ast_depth(s))
    return d


def ast_metrics(ast):
    m = {
        "nodes": 0, "depth": 0, "numbers": 0, "identifiers": 0, "operators": 0,
        "fractions": 0, "superscripts": 0, "subscripts": 0, "subsups": 0,
        "sqrts": 0, "fenced": 0, "tables": 0, "functions": 0, "texts": 0,
        "unknowns": 0, "greek_identifiers": 0, "multi_char_identifiers": 0,
    }
    key = {
        "number": "numbers", "identifier": "identifiers", "operator": "operators",
        "fraction": "fractions", "superscript": "superscripts", "subscript": "subscripts",
        "subsup": "subsups", "sqrt": "sqrts", "fenced": "fenced", "table": "tables",
        "function": "functions", "text": "texts", "unknown": "unknowns",
    }
    for n, _ in iter_nodes(ast):
        m["nodes"] += 1
        t = n.get("type")
        if t in key:
            m[key[t]] += 1
        if t == "identifier":
            if n.get("greek"):
                m["greek_identifiers"] += 1
            if n.get("multi_char"):
                m["multi_char_identifiers"] += 1
    m["depth"] = ast_depth(ast)
    return m


def _sig(ast):
    if not isinstance(ast, dict):
        return "none"
    t = ast.get("type")
    if t == "number":
        return "num:" + str(ast.get("value", "")).strip()
    if t == "identifier":
        return "id:" + str(ast.get("name", ""))
    if t == "operator":
        return "op:" + norm_operator(ast.get("value", ""))
    if t == "text":
        return "txt:" + str(ast.get("value", ""))
    if t == "tag":
        return "tag:" + str(ast.get("value", ""))
    if t == "fraction":
        return "frac(" + _sig(ast.get("num")) + "," + _sig(ast.get("den")) + ")"
    if t == "superscript":
        return "sup(" + _sig(ast.get("base")) + "," + _sig(ast.get("sup")) + ")"
    if t == "subscript":
        return "sub(" + _sig(ast.get("base")) + "," + _sig(ast.get("sub")) + ")"
    if t == "subsup":
        return "subsup(" + _sig(ast.get("base")) + "," + _sig(ast.get("sub")) + "," + _sig(ast.get("sup")) + ")"
    if t == "sqrt":
        idx = _sig(ast.get("index")) if ast.get("index") is not None else "-"
        return "sqrt(" + idx + "," + _sig(ast.get("radicand")) + ")"
    if t == "fenced":
        return "fence[" + str(ast.get("open")) + str(ast.get("close")) + "](" + ",".join(_sig(c) for c in ast.get("children", [])) + ")"
    if t == "table":
        rows = ";".join(",".join(_sig(c) for c in r) for r in ast.get("rows", []))
        return "table(" + rows + ")"
    if t == "function":
        scr = ast.get("script")
        sscript = ""
        if isinstance(scr, dict):
            if scr.get("sub") is not None:
                sscript += "_" + _sig(scr.get("sub"))
            if scr.get("sup") is not None:
                sscript += "^" + _sig(scr.get("sup"))
        return "fn:" + str(ast.get("name")) + sscript + "(" + _sig(ast.get("arg")) + ")"
    if t == "accent":
        return "acc:" + str(ast.get("accent")) + "(" + _sig(ast.get("base")) + ")"
    if t == "unknown":
        return "unknown:" + str(ast.get("raw", ""))
    if t == "row":
        return "row(" + ",".join(_sig(c) for c in ast.get("children", [])) + ")"
    return str(t)


def normalize_for_signature(ast):
    """Collapse single-child rows and empty wrappers so parse(render) compares structurally."""
    if not isinstance(ast, dict):
        return ast
    t = ast.get("type")
    if t == "row":
        kids = [normalize_for_signature(c) for c in ast.get("children", [])]
        flat = []
        for k in kids:
            if isinstance(k, dict) and k.get("type") == "row":
                flat.extend(k.get("children", []))
            else:
                flat.append(k)
        if len(flat) == 1:
            return flat[0]
        return {"type": "row", "children": flat}
    out = dict(ast)
    if t == "fraction":
        out["num"] = normalize_for_signature(ast.get("num"))
        out["den"] = normalize_for_signature(ast.get("den"))
    elif t == "superscript":
        out["base"] = normalize_for_signature(ast.get("base"))
        out["sup"] = normalize_for_signature(ast.get("sup"))
    elif t == "subscript":
        out["base"] = normalize_for_signature(ast.get("base"))
        out["sub"] = normalize_for_signature(ast.get("sub"))
    elif t == "subsup":
        out["base"] = normalize_for_signature(ast.get("base"))
        out["sub"] = normalize_for_signature(ast.get("sub"))
        out["sup"] = normalize_for_signature(ast.get("sup"))
    elif t == "sqrt":
        out["radicand"] = normalize_for_signature(ast.get("radicand"))
        if ast.get("index") is not None:
            out["index"] = normalize_for_signature(ast.get("index"))
    elif t == "fenced":
        out["children"] = [normalize_for_signature(c) for c in ast.get("children", [])]
        # an empty delimiter is rendered as '.' (\left. / \right.); normalise both
        # spellings so parse(render(ast)) compares equal to the original structure
        if str(out.get("open", "")) in ("", "None"):
            out["open"] = "."
        if str(out.get("close", "")) in ("", "None"):
            out["close"] = "."
        # MathML keeps plain delimiters as <mo> operators while the LaTeX parser
        # builds a fenced node for them: compare both as the same explicit fence.
        op, cl = str(out.get("open")), str(out.get("close"))
        if op in ("(", "[", "{") and cl in (")", "]", "}"):
            return {"type": "row", "children": [{"type": "operator", "value": op}]
                    + out["children"] + [{"type": "operator", "value": cl}]}
    elif t == "table":
        out["rows"] = [[normalize_for_signature(c) for c in r] for r in ast.get("rows", [])]
    elif t == "function":
        if ast.get("arg") is not None:
            arg = normalize_for_signature(ast.get("arg"))
            if isinstance(arg, dict) and arg.get("type") == "fenced" and len(arg.get("children", [])) == 1 and str(arg.get("open")) == "(" and str(arg.get("close")) == ")":
                arg = arg["children"][0]
            out["arg"] = arg
        if isinstance(ast.get("script"), dict):
            scr = dict(ast["script"])
            if scr.get("sup") is not None:
                scr["sup"] = normalize_for_signature(scr.get("sup"))
            if scr.get("sub") is not None:
                scr["sub"] = normalize_for_signature(scr.get("sub"))
            out["script"] = scr
    elif t == "accent":
        out["base"] = normalize_for_signature(ast.get("base"))
    return out


def structure_signature(ast):
    return _sig(normalize_for_signature(ast))


def collect_symbols(ast, equation_id=None):
    """Collect symbol occurrences, merging subscripted identifiers (E_k, x_1)."""
    occ = []

    def add(name, path, greek, multi):
        occ.append({
            "name": str(name), "path": path, "equation_id": equation_id,
            "greek": bool(greek), "multi_char": bool(multi), "role": "variable",
        })

    def walk(node, path):
        if not isinstance(node, dict):
            return
        t = node.get("type")
        if t == "identifier":
            if node.get("role") == "function_name":
                return
            add(node.get("name"), path, node.get("greek"), node.get("multi_char") or len(str(node.get("name", ""))) > 1)
            return
        if t in ("subscript", "subsup"):
            base = node.get("base")
            sub = node.get("sub")
            if isinstance(base, dict) and base.get("type") == "identifier" and isinstance(sub, dict) and sub.get("type") in ("identifier", "number"):
                subname = sub.get("name") if sub.get("type") == "identifier" else sub.get("value")
                nm = str(base.get("name")) + "_" + str(subname)
                add(nm, path, base.get("greek"), len(nm) > 1)
                if t == "subsup":
                    walk(node.get("sup"), path + ".sup")
                return
            walk(node.get("base"), path + ".base")
            walk(node.get("sub"), path + ".sub")
            if t == "subsup":
                walk(node.get("sup"), path + ".sup")
            return
        if t in ("row", "fenced"):
            for i, c in enumerate(node.get("children", [])):
                walk(c, path + ".children[%d]" % i)
        elif t == "fraction":
            walk(node.get("num"), path + ".num")
            walk(node.get("den"), path + ".den")
        elif t == "superscript":
            walk(node.get("base"), path + ".base")
            walk(node.get("sup"), path + ".sup")
        elif t == "sqrt":
            walk(node.get("radicand"), path + ".radicand")
            if node.get("index") is not None:
                walk(node.get("index"), path + ".index")
        elif t == "table":
            for ri, row in enumerate(node.get("rows", [])):
                for ci, cell in enumerate(row):
                    walk(cell, path + ".rows[%d][%d]" % (ri, ci))
        elif t == "function":
            if node.get("arg") is not None:
                walk(node.get("arg"), path + ".arg")
        elif t == "accent":
            walk(node.get("base"), path + ".base")

    walk(ast, "")
    return occ


# --------------------------------------------------------------------------
# LaTeX renderer
# --------------------------------------------------------------------------
_LATEX_OP_OUT = {
    "\u00d7": "\\times", "\u00b7": "\\cdot", "*": "\\cdot", "\u00f7": "\\div",
    "\u00b1": "\\pm", "\u2213": "\\mp", "\u2264": "\\le", "\u2265": "\\ge",
    "\u2248": "\\approx", "\u2260": "\\neq", "\u2261": "\\equiv", "\u2192": "\\to",
    "\u2190": "\\leftarrow", "\u21d2": "\\Rightarrow", "\u2202": "\\partial",
    "\u2207": "\\nabla", "\u2211": "\\sum", "\u220f": "\\prod", "\u222b": "\\int",
    "\u221e": "\\infty", "\u221d": "\\propto", "\u2026": "\\ldots", "\u22ef": "\\cdots",
    "\u2212": "-",
}
_LATEX_DELIM = {"(": "(", ")": ")", "[": "[", "]": "]", "{": "\\{", "}": "\\}", "|": "|", ".": "."}


def to_latex(ast, policy=None):
    if policy is None:
        try:
            policy = load_policy()
        except Exception:
            policy = {"greek_latex": {}}
    greek = policy.get("greek_latex", {})
    return _render(ast, greek)


def _render(ast, greek):
    if not isinstance(ast, dict):
        return ""
    t = ast.get("type")
    if t == "number":
        return str(ast.get("value", ""))
    if t == "identifier":
        name = str(ast.get("name", ""))
        if len(name) == 1 and name in greek:
            return greek[name]
        if len(name) == 1 and name.isalpha():
            return name
        if len(name) == 1 and name in ("\u221e",):
            return "\\infty"
        safe = name.replace("\\", "").replace("{", "").replace("}", "")
        return "\\mathrm{" + safe + "}"
    if t == "operator":
        v = str(ast.get("value", ""))
        if v in _LATEX_OP_OUT:
            return _LATEX_OP_OUT[v]
        return v
    if t == "text":
        safe = str(ast.get("value", "")).replace("{", " ").replace("}", " ")
        return "\\text{" + safe + "}"
    if t == "tag":
        return "\\tag{" + str(ast.get("value", "")) + "}"
    if t == "fraction":
        return "\\frac{" + _render(ast.get("num"), greek) + "}{" + _render(ast.get("den"), greek) + "}"
    if t == "superscript":
        return "{" + _render(ast.get("base"), greek) + "}^{" + _render(ast.get("sup"), greek) + "}"
    if t == "subscript":
        return "{" + _render(ast.get("base"), greek) + "}_{" + _render(ast.get("sub"), greek) + "}"
    if t == "subsup":
        return "{" + _render(ast.get("base"), greek) + "}_{" + _render(ast.get("sub"), greek) + "}^{" + _render(ast.get("sup"), greek) + "}"
    if t == "sqrt":
        idx = ast.get("index")
        if idx is not None:
            return "\\sqrt[" + _render(idx, greek) + "]{" + _render(ast.get("radicand"), greek) + "}"
        return "\\sqrt{" + _render(ast.get("radicand"), greek) + "}"
    if t == "fenced":
        op = _LATEX_DELIM.get(str(ast.get("open", "(")), str(ast.get("open", "(")))
        cl = _LATEX_DELIM.get(str(ast.get("close", ")")), str(ast.get("close", ")")))
        if cl == "":
            cl = "."
        inner = " ".join(_render(c, greek) for c in ast.get("children", []))
        return "\\left" + op + " " + inner + " \\right" + cl
    if t == "table":
        rows = []
        for row in ast.get("rows", []):
            rows.append(" & ".join(_render(c, greek) for c in row))
        env = str(ast.get("env", "aligned") or "aligned")
        if env not in ("aligned", "align", "array", "matrix", "pmatrix", "bmatrix", "cases"):
            env = "aligned"
        return "\\begin{" + env + "} " + " \\\\ ".join(rows) + " \\end{" + env + "}"
    if t == "function":
        name = str(ast.get("name", ""))
        base = ("\\" + name) if name.isalpha() else "\\operatorname{" + name + "}"
        out = base
        scr = ast.get("script")
        if isinstance(scr, dict):
            if scr.get("sub") is not None:
                out += "_{" + _render(scr.get("sub"), greek) + "}"
            if scr.get("sup") is not None:
                out += "^{" + _render(scr.get("sup"), greek) + "}"
        arg = ast.get("arg")
        if arg is None:
            return out
        if isinstance(arg, dict) and arg.get("type") == "fenced":
            out += _render(arg, greek)
        else:
            out += "\\left(" + _render(arg, greek) + " \\right)"
        return out
    if t == "accent":
        acc = str(ast.get("accent", "hat"))
        return "\\" + acc + "{" + _render(ast.get("base"), greek) + "}"
    if t == "unknown":
        return "\\text{?" + str(ast.get("raw", ""))[:20].replace("{", "").replace("}", "") + "}"
    if t == "row":
        return " ".join(_render(c, greek) for c in ast.get("children", []))
    return ""


# --------------------------------------------------------------------------
# MathML parser
# --------------------------------------------------------------------------
_MATHML_HINT = {
    "math", "mfrac", "msup", "msub", "msubsup", "msqrt", "mroot", "mfenced",
    "mtable", "mtr", "mtd", "mrow", "mi", "mn", "mo", "mtext", "semantics",
    "mstyle", "mpadded", "mphantom", "menclose", "mmultiscripts",
}


def localname(tag):
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.split("}", 1)[1]
    if ":" in tag:
        return tag.split(":", 1)[1]
    return tag


def _elem_children(el):
    return [c for c in list(el) if isinstance(c.tag, str)]


def _ancestors(el, parent_map):
    cur = el
    while cur in parent_map:
        cur = parent_map[cur]
        yield cur


def _xpath_of(el, parent_map):
    parts = []
    cur = el
    while cur in parent_map:
        parent = parent_map[cur]
        sibs = _elem_children(parent)
        idx = 1
        ln = localname(cur.tag)
        for s in sibs:
            if s is cur:
                break
            if localname(s.tag) == ln:
                idx += 1
        parts.append("%s[%d]" % (ln, idx))
        cur = parent
    parts.append("%s[1]" % localname(el.tag))
    return "/" + "/".join(reversed(parts))


def _math_open_positions(raw):
    return [m.start() for m in re.finditer(r"<[A-Za-z0-9_:.\-]*math[\s>/]", raw)]


def _line_at(raw, pos):
    if pos is None or pos < 0:
        return None, None
    return raw.count("\n", 0, pos) + 1, pos


def _quote_for_id(raw, ident):
    if not ident:
        return None, None
    pat = re.compile(r"<[^>]*\bid=[\"']" + re.escape(ident) + r"[\"'][^>]*>")
    m = pat.search(raw)
    if m:
        q = m.group(0)
        line, col = _line_at(raw, m.start())
        return q[:240], line
    pos = raw.find(ident)
    if pos >= 0:
        line, _ = _line_at(raw, pos)
        return ident, line
    return None, None


def _mathml_unknown(el, ln, policy, flags):
    flags.append(make_finding(policy, "P04", "mathml.element", ln,
                              "MathML element <%s> is not in the declared subset; preserved as unknown node" % ln))
    return N("unknown", raw="<%s>" % ln, reason="unsupported_mathml_element")


def _mathml_to_ast(el, policy, flags):
    ln = localname(el.tag)
    kids = _elem_children(el)
    attr = el.attrib or {}
    nid = attr.get("id")

    def attach(node):
        if node is not None and nid:
            node["xml_id"] = nid
        return node

    if ln in ("math", "mrow"):
        items = _mathml_children_nodes(el, policy, flags)
        return attach(n_row(items))
    if ln == "mi":
        txt = (el.text or "").strip()
        if not txt:
            return attach(n_row(_mathml_children_nodes(el, policy, flags)))
        role = "function_name" if txt in policy.get("functions", {}) else "variable"
        greek = len(txt) == 1 and txt in policy.get("greek_latex", {})
        multi = len(txt) > 1
        if multi and role != "function_name":
            flags.append(make_finding(policy, "P07", "mathml.mi", txt,
                                      "multi-character <mi> may be a product of symbols or a declared name"))
        return attach(N("identifier", name=txt, greek=bool(greek), multi_char=bool(multi), role=role))
    if ln == "mn":
        return attach(n_number((el.text or "").strip()))
    if ln == "mo":
        return attach(n_op((el.text or "").strip()))
    if ln == "mtext":
        txt = (el.text or "").strip()
        if _is_equation_number(txt):
            # a display-formula number such as (1) / (3a) is preserved as an
            # attributed equation-number node, not flattened into plain text
            return attach(n_tag(_normalize_number(txt)))
        return attach(n_text(txt))
    if ln in ("mspace", "annotation", "annotation-xml", "mglyph", "none"):
        return None
    if ln == "semantics":
        for c in kids:
            if localname(c.tag) not in ("annotation", "annotation-xml"):
                return attach(_mathml_to_ast(c, policy, flags))
        return None
    if ln in ("mstyle", "mpadded", "mphantom", "menclose", "merror", "mtd", "mth", "mtr"):
        return attach(n_row(_mathml_children_nodes(el, policy, flags)))
    if ln in ("mfrac", "msup", "msub", "msubsup", "mroot"):
        conv = []
        for c in kids:
            n = _mathml_to_ast(c, policy, flags)
            if n is not None:
                conv.append(n)
        need = {"mfrac": 2, "msup": 2, "msub": 2, "mroot": 2, "msubsup": 3}[ln]
        if len(conv) < need:
            flags.append(make_finding(policy, "P01", "mathml." + ln, len(conv),
                                      "<%s> needs %d children, found %d" % (ln, need, len(conv))))
            return attach(N("unknown", raw=ln, reason="insufficient_mathml_children"))
        if ln == "mfrac":
            node = n_fraction(conv[0], conv[1])
            if len(conv) > 2:
                node = n_row([node] + conv[2:])
        elif ln == "msup":
            node = n_sup(conv[0], conv[1])
        elif ln == "msub":
            node = n_sub(conv[0], conv[1])
        elif ln == "msubsup":
            node = n_subsup(conv[0], conv[1], conv[2])
        else:  # mroot
            node = n_sqrt(conv[0], index=conv[1])
        if len(conv) > need:
            node = n_row([node] + conv[need:])
        return attach(node)
    if ln == "msqrt":
        conv = _mathml_children_nodes(el, policy, flags)
        return attach(n_sqrt(n_row(conv), index=None))
    if ln == "mfenced":
        op = attr.get("open", "(")
        cl = attr.get("close", ")")
        sep = attr.get("separators", ",")
        sepch = sep[0] if sep else ""
        content = _mathml_children_nodes(el, policy, flags)
        joined = []
        for i, n in enumerate(content):
            if i > 0 and sepch:
                joined.append(n_op(sepch))
            joined.append(n)
        return attach(n_fenced(op, cl, joined))
    if ln == "mtable":
        rows = []
        for c in kids:
            cln = localname(c.tag)
            if cln == "mtr":
                cells = []
                for cell in _elem_children(c):
                    if localname(cell.tag) in ("mtd", "mth"):
                        cells.append(n_row(_mathml_children_nodes(cell, policy, flags)))
                    else:
                        nn = _mathml_to_ast(cell, policy, flags)
                        if nn is not None:
                            cells.append(nn)
                rows.append(cells)
            elif cln in ("mtd", "mth"):
                rows.append([n_row(_mathml_children_nodes(c, policy, flags))])
            else:
                nn = _mathml_to_ast(c, policy, flags)
                if nn is not None:
                    rows.append([nn])
        return attach(n_table(rows))
    if ln == "mmultiscripts":
        content = _mathml_children_nodes(el, policy, flags)
        flags.append(make_finding(policy, "P04", "mathml.element", "mmultiscripts",
                                  "mmultiscripts flattened into a row in document order"))
        return attach(n_row(content))
    return attach(_mathml_unknown(el, ln, policy, flags))


def _mathml_children_nodes(el, policy, flags):
    out = []
    txt = el.text or ""
    if txt.strip():
        out.append(n_text(txt.strip()))
    for c in _elem_children(el):
        n = _mathml_to_ast(c, policy, flags)
        if n is not None:
            out.append(n)
        if (c.tail or "").strip():
            out.append(n_text(c.tail.strip()))
    return out


def _display_number(el, parent_map):
    """Equation number carried by a sibling <mtext>(n)</mtext> of the <math> node."""
    par = parent_map.get(el)
    if par is None:
        return None
    kids = _elem_children(par)
    try:
        idx = kids.index(el)
    except ValueError:
        return None
    for sib in kids[idx + 1:]:
        if localname(sib.tag) != "mtext":
            continue
        txt = (sib.text or "").strip()
        if re.fullmatch(r"\(?\s*\d+[a-zA-Z]?\s*\)?", txt):
            return _normalize_number(txt)
        return None
    return None


def parse_mathml_text(raw, rel_file="inline.xml", policy=None):
    """Extract MathML formula nodes from XML text. Returns dict (never raises)."""
    if policy is None:
        policy = load_policy()
    res = {"formulas": [], "errors": [], "annotations": [], "file": rel_file}
    try:
        root = ET.fromstring(raw)
    except Exception as exc:
        res["errors"].append({
            "file": rel_file, "error": str(exc), "rule_id": "P01",
            "finding": make_finding(policy, "P01", "xml." + rel_file, str(exc)[:160],
                                    "XML could not be parsed as MathML: %s" % exc,
                                    locator={"file": rel_file, "line": None}),
        })
        return res

    parent_map = {}
    for p in root.iter():
        for c in p:
            parent_map[c] = p

    math_els = [el for el in root.iter() if isinstance(el.tag, str) and localname(el.tag) == "math"]
    if not math_els:
        cands = []
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            if localname(el.tag) in _MATHML_HINT - {"math", "mrow", "mtext"}:
                anc = list(_ancestors(el, parent_map))
                if not any(localname(a.tag) == "math" for a in anc):
                    cands.append(el)
        cand_set = set(cands)
        math_els = [e for e in cands if not any(a in cand_set for a in _ancestors(e, parent_map))]

    positions = _math_open_positions(raw)
    for i, el in enumerate(math_els):
        flags = []
        own_id = (el.attrib or {}).get("id")
        anc_id = None
        anc_tag = None
        for a in _ancestors(el, parent_map):
            aid = (a.attrib or {}).get("id")
            if aid:
                anc_id = aid
                anc_tag = localname(a.tag)
                break
        if own_id:
            source_id = own_id
        elif anc_id:
            source_id = anc_id
        else:
            source_id = "%s-formula-%03d" % (Path(rel_file).stem or "xml", i + 1)
        loc = {
            "file": rel_file, "source_id": source_id,
            "xpath": _xpath_of(el, parent_map), "line": None, "quote": None,
        }
        q, qline = _quote_for_id(raw, own_id or anc_id)
        if q:
            loc["quote"] = q
            loc["line"] = qline
        elif i < len(positions):
            line, col = _line_at(raw, positions[i])
            loc["line"] = line
            loc["line_position"] = col
            tail = raw[positions[i]:positions[i] + 240]
            gt = tail.find(">")
            if gt > 0:
                loc["quote"] = tail[:gt + 1]
        if loc["line"] is None:
            loc["line"] = 1
        try:
            node = _mathml_to_ast(el, policy, flags)
        except Exception as exc:
            flags.append(make_finding(policy, "P01", "mathml.node", str(exc)[:120],
                                      "MathML node conversion failed: %s" % exc))
            node = N("unknown", raw=localname(el.tag), reason="mathml_exception")
        annotation_latex = None
        for d in el.iter():
            if not isinstance(d.tag, str):
                continue
            if localname(d.tag) in ("annotation", "annotation-xml"):
                enc = str((d.attrib or {}).get("encoding", "")).lower()
                txt = (d.text or "").strip()
                if txt and ("tex" in enc or "latex" in enc):
                    annotation_latex = txt
                    res["annotations"].append({
                        "source_id": source_id, "file": rel_file, "encoding": enc, "latex": txt[:500],
                    })
                    break
        res["formulas"].append({
            "source_id": source_id,
            "kind": "mathml",
            "locator": loc,
            "ast": node,
            "annotation_latex": annotation_latex,
            "flags": flags,
            "label": anc_tag,
            **(({"equation_number": _display_number(el, parent_map)}) if _display_number(el, parent_map) else {}),
        })
    return res


# --------------------------------------------------------------------------
# LaTeX tokenizer + parser
# --------------------------------------------------------------------------
_LATEX_FUNCS = {
    "sin", "cos", "tan", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "exp", "log", "ln", "lg", "log10", "abs", "max", "min", "det", "dim",
    "lim", "mod", "sgn", "erf", "Pr", "operatorname",
}
_LATEX_TEXT_CMDS = {"text", "textrm", "textnormal", "mbox", "textbf", "textit"}
_LATEX_MATH_TEXT = {"mathrm", "mathbf", "mathit", "mathsf", "mathtt", "mathcal", "mathbb"}
_LATEX_ACCENTS = {"hat", "bar", "tilde", "dot", "ddot", "vec", "widehat", "overline", "underline"}
_SINGLE_CHAR_CMDS = {"{": "{", "}": "}", "|": "‖", "%": "%", "$": "$", "#": "#", "&": "&", "_": "_"}


def greek_cmd_map(policy):
    out = {}
    for ch, cmd in policy.get("greek_latex", {}).items():
        out[cmd.lstrip("\\")] = ch
    return out


def tokenize_latex(s, policy):
    toks = []
    i = 0
    n = len(s)
    greek = greek_cmd_map(policy)
    cmds = {k.lstrip("\\"): v for k, v in policy.get("latex_commands", {}).items()}
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if c == "%":
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == "\\":
            start = i
            if i + 1 < n and s[i + 1] == "\\":
                toks.append({"kind": "rowbreak", "value": "\\\\", "start": start, "end": i + 2})
                i += 2
                continue
            if i + 1 < n and s[i + 1] in ",;:! ":
                i += 2
                continue
            j = i + 1
            while j < n and s[j].isalpha():
                j += 1
            if j == i + 1 and j < n:
                name = s[j]
                j += 1
            else:
                name = s[i + 1:j]
            i = j
            if name == "quad" or name == "qquad":
                continue
            if name in greek:
                toks.append({"kind": "ident", "value": greek[name], "greek": True, "start": start, "end": i})
                continue
            if name in ("frac", "dfrac", "tfrac"):
                toks.append({"kind": "cmd", "value": "frac", "start": start, "end": i})
                continue
            if name == "sqrt":
                toks.append({"kind": "cmd", "value": "sqrt", "start": start, "end": i})
                continue
            if name in ("tag", "tag*"):
                toks.append({"kind": "cmd", "value": name, "start": start, "end": i})
                continue
            if name in ("left", "right"):
                toks.append({"kind": name, "value": name, "start": start, "end": i})
                continue
            if name in ("begin", "end"):
                k = i
                while k < n and s[k].isspace():
                    k += 1
                env = None
                if k < n and s[k] == "{":
                    e = s.find("}", k)
                    if e > 0:
                        env = s[k + 1:e].strip()
                        i = e + 1
                toks.append({"kind": name, "value": env or "aligned", "start": start, "end": i})
                continue
            if name in _LATEX_TEXT_CMDS:
                k = i
                while k < n and s[k].isspace():
                    k += 1
                raw_txt = ""
                if k < n and s[k] == "{":
                    depth = 1
                    e = k + 1
                    while e < n and depth > 0:
                        if s[e] == "{":
                            depth += 1
                        elif s[e] == "}":
                            depth -= 1
                            if depth == 0:
                                break
                        e += 1
                    raw_txt = s[k + 1:e]
                    i = min(e + 1, n)
                toks.append({"kind": "text", "value": raw_txt, "start": start, "end": i})
                continue
            if name in _LATEX_MATH_TEXT or name == "operatorname":
                k = i
                while k < n and s[k].isspace():
                    k += 1
                raw_txt = ""
                if k < n and s[k] == "{":
                    depth = 1
                    e = k + 1
                    while e < n and depth > 0:
                        if s[e] == "{":
                            depth += 1
                        elif s[e] == "}":
                            depth -= 1
                            if depth == 0:
                                break
                        e += 1
                    raw_txt = s[k + 1:e]
                    i = min(e + 1, n)
                kind = "func" if name == "operatorname" else "mathrm"
                toks.append({"kind": kind, "value": raw_txt, "start": start, "end": i})
                continue
            if name in _LATEX_FUNCS:
                toks.append({"kind": "func", "value": name, "start": start, "end": i})
                continue
            if name in cmds:
                toks.append({"kind": "op", "value": cmds[name], "start": start, "end": i})
                continue
            if name in _LATEX_ACCENTS:
                toks.append({"kind": "accent", "value": name, "start": start, "end": i})
                continue
            if name in _SINGLE_CHAR_CMDS:
                toks.append({"kind": "op", "value": _SINGLE_CHAR_CMDS[name], "start": start, "end": i})
                continue
            toks.append({"kind": "unknown_cmd", "value": name, "start": start, "end": i})
            continue
        if c == "{":
            toks.append({"kind": "lb", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "}":
            toks.append({"kind": "rb", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "[":
            toks.append({"kind": "lbr", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "]":
            toks.append({"kind": "rbr", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "(":
            toks.append({"kind": "lp", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == ")":
            toks.append({"kind": "rp", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "^":
            toks.append({"kind": "sup", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "_":
            toks.append({"kind": "sub", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "&":
            toks.append({"kind": "amp", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c.isdigit() or (c == "." and i + 1 < n and s[i + 1].isdigit()):
            m = re.match(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?", s[i:])
            txt = m.group(0) if m else c
            toks.append({"kind": "number", "value": txt, "start": i, "end": i + len(txt)})
            i += len(txt)
            continue
        if c.isalpha() or ("\u0370" <= c <= "\u03ff"):
            toks.append({"kind": "ident", "value": c, "greek": ("\u0370" <= c <= "\u03ff"), "start": i, "end": i + 1})
            i += 1
            continue
        if c == "!" and i + 1 < n and s[i + 1] == "=":
            toks.append({"kind": "op", "value": "\u2260", "start": i, "end": i + 2})
            i += 2
            continue
        if c in "+-*/=<>!,:;|'.":
            toks.append({"kind": "op", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c in "\u00d7\u00b7\u00f7\u00b1\u2213\u2264\u2265\u2248\u2260\u2261\u2192\u2190\u21d2\u2202\u2207\u2211\u220f\u222b\u221e\u221d\u2212\u2026\u22ef\u00ac":
            toks.append({"kind": "op", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        toks.append({"kind": "unknown", "value": c, "start": i, "end": i + 1})
        i += 1
    return toks


class _LatexParser:
    def __init__(self, toks, policy, flags, src=""):
        self.toks = list(toks)
        self.i = 0
        self.policy = policy
        self.flags = flags
        self.src = src

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self):
        t = self.peek()
        if t is not None:
            self.i += 1
        return t

    def flag(self, rule_id, field, offending_value, message=None):
        self.flags.append(make_finding(self.policy, rule_id, field, offending_value, message))

    def parse(self):
        node = self.parse_sequence(stop=set())
        leftover = []
        while self.peek() is not None:
            t = self.next()
            leftover.append(t)
        if leftover and not isinstance(node, dict):
            node = n_row([])
        if leftover:
            kinds = sorted(set(t["kind"] for t in leftover))
            self.flag("P02", "latex.leftover", ",".join(kinds),
                      "unconsumed tokens remained after parsing: %s" % kinds)
            extra = n_row([self._token_to_atom(t) for t in leftover])
            if node.get("type") == "row":
                node = n_row(list(node.get("children", [])) + [extra])
            elif node is not None:
                node = n_row([node, extra])
        return node

    def parse_sequence(self, stop):
        items = []
        while True:
            t = self.peek()
            if t is None:
                break
            if t["kind"] in stop:
                break
            if t["kind"] == "right" and "right" not in stop:
                break
            if t["kind"] == "end":
                break
            if t["kind"] in ("rb", "rbr", "rp") and t["kind"] not in stop:
                break
            if t["kind"] in ("amp", "rowbreak"):
                self.next()
                items.append(n_op(";"))
                continue
            atom = self.parse_scripted_atom()
            if atom is not None:
                items.append(atom)
        return n_row(items)

    def parse_scripted_atom(self):
        base = self.parse_atom()
        sup = None
        sub = None
        while True:
            t = self.peek()
            if t is None or t["kind"] not in ("sup", "sub"):
                break
            self.next()
            if t["kind"] == "sup":
                if sup is not None:
                    self.flag("P01", "latex.script", "^", "duplicate superscript; kept first")
                    self.parse_script_arg()
                    continue
                sup = self.parse_script_arg()
            else:
                if sub is not None:
                    self.flag("P01", "latex.script", "_", "duplicate subscript; kept first")
                    self.parse_script_arg()
                    continue
                sub = self.parse_script_arg()
        return apply_scripts(base, sup=sup, sub=sub)

    def parse_script_arg(self):
        t = self.peek()
        if t is None:
            self.flag("P01", "latex.script_arg", "eof", "script marker without an argument")
            return n_unknown("", reason="missing_script_arg")
        if t["kind"] == "lb":
            self.next()
            seq = self.parse_sequence(stop={"rb"})
            if self.peek() and self.peek()["kind"] == "rb":
                self.next()
            else:
                self.flag("P02", "latex.brace", "{", "missing closing brace in script argument")
            return seq
        if t["kind"] == "number" and len(t["value"]) > 1:
            # TeX single-token rule for unbraced scripts
            first = t["value"][0]
            rest = t["value"][1:]
            newtok = dict(t)
            newtok["value"] = rest
            newtok["start"] = t["start"] + 1
            self.toks[self.i] = newtok
            self.flag("P06", "latex.script", t["value"],
                      "unbraced multi-digit script takes only the first token in TeX; rest follows as a separate number")
            return n_number(first)
        node = self.parse_atom(scripted=False)
        nt = self.peek()
        if nt is not None and nt.get("start") == t.get("end") and nt["kind"] in ("ident", "number"):
            self.flag("P06", "latex.script", self.src[max(0, t["start"] - 1):nt["end"]],
                      "unbraced script argument is adjacent to another token")
        return node

    def parse_group_or_atom(self):
        t = self.peek()
        if t is None:
            self.flag("P01", "latex.argument", "eof", "missing argument")
            return n_unknown("", reason="missing_argument")
        if t["kind"] == "lb":
            self.next()
            seq = self.parse_sequence(stop={"rb"})
            if self.peek() and self.peek()["kind"] == "rb":
                self.next()
            else:
                self.flag("P02", "latex.brace", "{", "missing closing brace in group")
            return seq
        if t["kind"] == "number" and len(t["value"]) > 1:
            first = t["value"][0]
            rest = t["value"][1:]
            newtok = dict(t)
            newtok["value"] = rest
            newtok["start"] = t["start"] + 1
            self.toks[self.i] = newtok
            return n_number(first)
        return self.parse_atom(scripted=False)

    def _consume_atom_token(self, t):
        self.next()
        return self._token_to_atom(t)

    def _token_to_atom(self, t):
        k = t["kind"]
        if k == "number":
            return n_number(t["value"])
        if k == "ident":
            return n_ident(t["value"], greek=bool(t.get("greek")))
        if k == "op":
            return n_op(t["value"])
        if k == "text":
            return n_text(t["value"])
        if k == "unknown_cmd":
            self.flag("P03", "latex.command", "\\" + t["value"], "unknown LaTeX command preserved as opaque node")
            return n_unknown("\\" + t["value"], reason="unknown_latex_command")
        if k == "unknown":
            self.flag("P01", "latex.token", t["value"], "unrecognised character in LaTeX input")
            return n_unknown(t["value"], reason="unknown_latex_token")
        if k == "mathrm":
            raw = str(t.get("value", "")).strip()
            return self._mathrm_node(raw)
        if k == "func":
            return n_ident(t["value"], greek=False, multi_char=True, role="function_name")
        if k in ("lb", "rb", "lbr", "rbr", "lp", "rp", "sup", "sub", "amp", "rowbreak", "left", "right", "begin", "end"):
            return n_unknown(t.get("value", k), reason="unexpected_token_" + k)
        return n_unknown(str(t.get("value")), reason="unhandled_token")

    def _mathrm_node(self, raw):
        if not raw:
            return n_text("")
        if all(ch.isalpha() or ch == "_" for ch in raw):
            return n_ident(raw, greek=False, multi_char=True, role="mathrm")
        # composite unit-like content: tokenize conservatively as plain text
        return parse_plain_text(raw, self.policy)

    def parse_atom(self, scripted=True):
        t = self.peek()
        if t is None:
            self.flag("P01", "latex.atom", "eof", "unexpected end of input")
            return n_unknown("", reason="unexpected_eof")
        k = t["kind"]
        if k == "lb":
            self.next()
            seq = self.parse_sequence(stop={"rb"})
            if self.peek() and self.peek()["kind"] == "rb":
                self.next()
            else:
                self.flag("P02", "latex.brace", "{", "missing closing brace")
            return seq
        if k == "cmd":
            return self._parse_cmd()
        if k == "left":
            return self._parse_left_right()
        if k == "begin":
            return self._parse_environment()
        if k == "func":
            self.next()
            name = t["value"]
            sup = None
            sub = None
            while self.peek() is not None and self.peek()["kind"] in ("sup", "sub"):
                tk = self.next()
                arg = self.parse_script_arg()
                if tk["kind"] == "sup":
                    sup = arg
                else:
                    sub = arg
            arg = None
            nt = self.peek()
            if nt is not None and not (nt["kind"] in ("rb", "rbr", "rp", "amp", "rowbreak", "right", "end", "sup", "sub")):
                if nt["kind"] == "op" and nt["value"] in "+-*/=<>":
                    arg = None
                else:
                    arg = self.parse_scripted_atom()
            fn = n_function(name, arg=arg)
            if sup is not None or sub is not None:
                fn["script"] = {"sup": sup, "sub": sub}
            return fn
        if k == "accent":
            self.next()
            base = self.parse_group_or_atom()
            return n_accent(base, t["value"])
        if k == "lp":
            self.next()
            seq = self.parse_sequence(stop={"rp"})
            if self.peek() and self.peek()["kind"] == "rp":
                self.next()
            else:
                self.flag("P02", "latex.paren", "(", "missing closing parenthesis")
            children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
            return n_fenced("(", ")", children)
        if k == "lbr":
            self.next()
            seq = self.parse_sequence(stop={"rbr"})
            if self.peek() and self.peek()["kind"] == "rbr":
                self.next()
            else:
                self.flag("P02", "latex.bracket", "[", "missing closing bracket")
            children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
            return n_fenced("[", "]", children)
        if k in ("sup", "sub"):
            self.next()
            arg = self.parse_script_arg()
            base = n_unknown("", reason="script_without_base")
            self.flag("P02", "latex.script", t["value"], "script marker without a base")
            return apply_scripts(base, sup=arg if k == "sup" else None, sub=arg if k == "sub" else None)
        if k in ("rb", "rbr", "rp", "right", "end"):
            self.next()
            self.flag("P02", "latex.delimiter", t.get("value", k), "unexpected closing token")
            return n_unknown(t.get("value", k), reason="unexpected_closing")
        return self._consume_atom_token(t)

    def _parse_cmd(self):
        t = self.next()
        name = t["value"]
        if name == "frac":
            a = self.parse_group_or_atom()
            b = self.parse_group_or_atom()
            return n_fraction(a, b)
        if name in ("tag", "tag*"):
            # equation number: kept as an attributed node, rendered back as \tag{...}
            arg = self.parse_group_or_atom()
            return n_tag(_tag_text(arg))
        if name == "sqrt":
            idx = None
            if self.peek() is not None and self.peek()["kind"] == "lbr":
                self.next()
                idx = self.parse_sequence(stop={"rbr"})
                if self.peek() and self.peek()["kind"] == "rbr":
                    self.next()
                else:
                    self.flag("P02", "latex.bracket", "[", "missing closing bracket in sqrt index")
            arg = self.parse_group_or_atom()
            return n_sqrt(arg, index=idx)
        return n_unknown("\\" + name, reason="unhandled_cmd")

    def _read_delim(self):
        t = self.peek()
        if t is None:
            return ""
        self.next()
        v = str(t.get("value", ""))
        if v == ".":
            return ""
        if v in ("\\{", "\\}"):
            return v[1]
        return v

    def _parse_left_right(self):
        self.next()
        op = self._read_delim()
        seq = self.parse_sequence(stop={"right"})
        cl = ""
        if self.peek() is not None and self.peek()["kind"] == "right":
            self.next()
            cl = self._read_delim()
        else:
            self.flag("P02", "latex.left_right", "\\left" + op, "\\left without matching \\right")
        children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
        return n_fenced(op, cl, children)

    def _parse_environment(self):
        t = self.next()
        env = t.get("value", "aligned")
        rows = []
        cur = []
        while True:
            seq = self.parse_sequence(stop={"amp", "rowbreak", "end"})
            cur.append(seq)
            nt = self.peek()
            if nt is None:
                self.flag("P02", "latex.environment", env, "\\begin{%s} without \\end" % env)
                rows.append(cur)
                break
            if nt["kind"] == "amp":
                self.next()
                continue
            if nt["kind"] == "rowbreak":
                self.next()
                rows.append(cur)
                cur = []
                continue
            if nt["kind"] == "end":
                self.next()
                endenv = nt.get("value", "aligned")
                if endenv != env:
                    self.flag("P02", "latex.environment", endenv, "environment mismatch: begin %s end %s" % (env, endenv))
                rows.append(cur)
                break
        if env in ("pmatrix", "bmatrix", "matrix", "vmatrix"):
            op, cl = {"pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "matrix": ("", "")}[env]
            # the environment delimiters ARE the fence: keep one representation
            # so canonical LaTeX does not re-parse into a doubly fenced matrix
            node = n_table(rows, env="matrix")
            if op or cl:
                return n_fenced(op, cl, [node])
            return node
        return n_table(rows, env=env)


def parse_latex(text, policy=None, flags=None):
    if policy is None:
        policy = load_policy()
    if flags is None:
        flags = []
    s = str(text or "").strip()
    if not s:
        flags.append(make_finding(policy, "P08", "latex.input", "", "empty LaTeX input"))
        return N("row", children=[])
    try:
        toks = tokenize_latex(s, policy)
        if not toks:
            flags.append(make_finding(policy, "P08", "latex.input", s[:60], "LaTeX input produced no tokens"))
            return n_row([])
        nlb = sum(1 for t in toks if t["kind"] == "lb")
        nrb = sum(1 for t in toks if t["kind"] == "rb")
        if nlb != nrb:
            flags.append(make_finding(policy, "P02", "latex.brace", "%d/%d" % (nlb, nrb),
                                      "unbalanced braces in LaTeX input"))
        parser = _LatexParser(toks, policy, flags, src=s)
        node = parser.parse()
        return node if isinstance(node, dict) else n_row([])
    except Exception as exc:
        flags.append(make_finding(policy, "P01", "latex.input", str(exc)[:120],
                                  "LaTeX parsing failed: %s" % exc))
        return N("unknown", raw=s[:200], reason="parse_exception")


# --------------------------------------------------------------------------
# Plain-text equation parser (conservative)
# --------------------------------------------------------------------------
_PLAIN_FUNCS = {"sin", "cos", "tan", "exp", "log", "ln", "sqrt", "abs", "sinh", "cosh", "tanh", "max", "min"}
_PLAIN_CHARS = set("+-*/^_=<>()[]{}|,!'.:;%")


def _is_cjk(ch):
    o = ord(ch)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3000 <= o <= 0x303F


def tokenize_plain(s, policy):
    toks = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if _is_cjk(c):
            j = i
            while j < n and (_is_cjk(s[j]) or s[j].isspace()):
                if s[j].isspace() and not (j + 1 < n and _is_cjk(s[j + 1])):
                    break
                j += 1
            toks.append({"kind": "text", "value": s[i:j].strip(), "start": i, "end": j})
            i = j
            continue
        if c.isdigit() or (c == "." and i + 1 < n and s[i + 1].isdigit()):
            m = re.match(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?", s[i:])
            txt = m.group(0) if m else c
            toks.append({"kind": "number", "value": txt, "start": i, "end": i + len(txt)})
            i += len(txt)
            continue
        if c.isalpha() or ("\u0370" <= c <= "\u03ff"):
            j = i
            while j < n and (s[j].isalpha() or ("\u0370" <= s[j] <= "\u03ff")) and not _is_cjk(s[j]):
                j += 1
            word = s[i:j]
            if word in _PLAIN_FUNCS or word in policy.get("functions", {}):
                toks.append({"kind": "func", "value": word, "start": i, "end": j})
            elif len(word) > 1:
                toks.append({"kind": "ident", "value": word, "greek": False, "multi_char": True, "start": i, "end": j})
            else:
                toks.append({"kind": "ident", "value": word, "greek": ("\u0370" <= word <= "\u03ff"), "start": i, "end": j})
            i = j
            continue
        if c in ("^",):
            toks.append({"kind": "sup", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c in ("_",):
            toks.append({"kind": "sub", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "(":
            toks.append({"kind": "lp", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == ")":
            toks.append({"kind": "rp", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "[":
            toks.append({"kind": "lbr", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "]":
            toks.append({"kind": "rbr", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "{":
            toks.append({"kind": "lb", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "}":
            toks.append({"kind": "rb", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        if c == "\u221a":
            toks.append({"kind": "sqrt", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        two = s[i:i + 2]
        if two in ("!=", "<=", ">=", "=="):
            val = {"!=": "\u2260", "<=": "\u2264", ">=": "\u2265", "==": "="}[two]
            toks.append({"kind": "op", "value": val, "start": i, "end": i + 2})
            i += 2
            continue
        if c in _PLAIN_CHARS or c in "\u2212\u2013\u2014\u00d7\u00b7\u22c5\u00f7\u00b1\u2213\u2264\u2265\u2248\u2260\u2261\u2192\u2190\u2202\u2207\u2211\u220f\u222b\u221e\u221d\u2026":
            toks.append({"kind": "op", "value": c, "start": i, "end": i + 1})
            i += 1
            continue
        toks.append({"kind": "unknown", "value": c, "start": i, "end": i + 1})
        i += 1
    return toks


class _PlainParser:
    def __init__(self, toks, policy, flags, src=""):
        self.toks = list(toks)
        self.i = 0
        self.policy = policy
        self.flags = flags
        self.src = src

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self):
        t = self.peek()
        if t is not None:
            self.i += 1
        return t

    def flag(self, rule_id, field, offending_value, message=None):
        self.flags.append(make_finding(self.policy, rule_id, field, offending_value, message))

    def parse(self):
        node = self.parse_sequence(stop=set())
        leftover = []
        while self.peek() is not None:
            leftover.append(self.next())
        if leftover:
            kinds = sorted(set(t["kind"] for t in leftover))
            self.flag("P02", "plain.leftover", ",".join(kinds), "unconsumed tokens: %s" % kinds)
            extra = n_row([self._atom_from_token(t) for t in leftover])
            if node.get("type") == "row":
                node = n_row(list(node.get("children", [])) + [extra])
            elif node is not None:
                node = n_row([node, extra])
        return node

    def parse_sequence(self, stop):
        items = []
        while True:
            t = self.peek()
            if t is None:
                break
            if t["kind"] in stop:
                break
            if t["kind"] in ("rp", "rbr", "rb") and t["kind"] not in stop:
                break
            if t["kind"] == "op" and t["value"] == "/":
                self.next()
                items.append(n_op("/"))
                t1 = self.peek()
                if t1 is not None and t1["kind"] in ("ident", "number"):
                    t2 = self.toks[self.i + 1] if self.i + 1 < len(self.toks) else None
                    if t2 is not None and t2.get("start") == t1.get("end") and t2["kind"] in ("ident", "number") and t2["value"] not in self.policy.get("functions", {}):
                        self.flag("P05", "plain.division", self.src[t1["start"]:t2["end"]],
                                  "compound denominator without parentheses is scope-ambiguous")
                continue
            atom = self.parse_scripted_atom()
            if atom is not None:
                items.append(atom)
        return n_row(items)

    def parse_scripted_atom(self):
        base = self.parse_atom()
        sup = None
        sub = None
        while True:
            t = self.peek()
            if t is None or t["kind"] not in ("sup", "sub"):
                break
            self.next()
            arg = self.parse_script_arg()
            if t["kind"] == "sup":
                if sup is not None:
                    self.flag("P01", "plain.script", "^", "duplicate superscript; kept first")
                    continue
                sup = arg
            else:
                if sub is not None:
                    self.flag("P01", "plain.script", "_", "duplicate subscript; kept first")
                    continue
                sub = arg
        return apply_scripts(base, sup=sup, sub=sub)

    def parse_script_arg(self):
        t = self.peek()
        if t is None:
            self.flag("P01", "plain.script_arg", "eof", "script marker without an argument")
            return n_unknown("", reason="missing_script_arg")
        if t["kind"] in ("lp", "lb", "lbr"):
            return self.parse_atom()
        node = self._atom_from_token(self.next())
        nt = self.peek()
        if nt is not None and nt.get("start") == t.get("end") and nt["kind"] in ("ident", "number"):
            self.flag("P06", "plain.script", self.src[max(0, t["start"] - 1):nt["end"]],
                      "script argument is adjacent to another token; scope may be ambiguous")
        return node

    def _atom_from_token(self, t):
        k = t["kind"]
        if k == "number":
            return n_number(t["value"])
        if k == "ident":
            if t.get("multi_char"):
                self.flag("P07", "plain.identifier", t["value"],
                          "multi-character identifier may be a product of symbols or a declared name")
            return n_ident(t["value"], greek=bool(t.get("greek")), multi_char=bool(t.get("multi_char")))
        if k == "op":
            return n_op(t["value"])
        if k == "text":
            return n_text(t["value"])
        if k == "sqrt":
            return n_unknown("√", reason="sqrt_without_argument")
        if k == "unknown":
            self.flag("P01", "plain.token", t["value"], "unrecognised character in plain-text equation")
            return n_unknown(t["value"], reason="unknown_plain_token")
        return n_unknown(str(t.get("value")), reason="unhandled_plain_token")

    def parse_atom(self):
        t = self.peek()
        if t is None:
            return n_unknown("", reason="unexpected_eof")
        k = t["kind"]
        if k == "func":
            self.next()
            name = t["value"]
            arg = None
            nt = self.peek()
            if nt is not None and nt["kind"] in ("lp", "lbr", "lb", "ident", "number", "sqrt"):
                arg = self.parse_scripted_atom()
            return n_function(name, arg=arg)
        if k == "sqrt":
            self.next()
            nt = self.peek()
            if nt is not None and nt["kind"] in ("lp", "lb", "lbr", "number", "ident"):
                arg = self.parse_scripted_atom()
            else:
                arg = n_unknown("", reason="sqrt_without_argument")
            return n_sqrt(arg, index=None)
        if k == "lp":
            self.next()
            seq = self.parse_sequence(stop={"rp"})
            if self.peek() and self.peek()["kind"] == "rp":
                self.next()
            else:
                self.flag("P02", "plain.paren", "(", "missing closing parenthesis")
            children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
            return n_fenced("(", ")", children)
        if k == "lb":
            self.next()
            seq = self.parse_sequence(stop={"rb"})
            if self.peek() and self.peek()["kind"] == "rb":
                self.next()
            else:
                self.flag("P02", "plain.brace", "{", "missing closing brace")
            children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
            return n_fenced("{", "}", children)
        if k == "lbr":
            self.next()
            seq = self.parse_sequence(stop={"rbr"})
            if self.peek() and self.peek()["kind"] == "rbr":
                self.next()
            else:
                self.flag("P02", "plain.bracket", "[", "missing closing bracket")
            children = list(seq.get("children", [])) if seq.get("type") == "row" else [seq]
            return n_fenced("[", "]", children)
        if k in ("sup", "sub"):
            self.next()
            arg = self.parse_script_arg()
            base = n_unknown("", reason="script_without_base")
            self.flag("P02", "plain.script", t["value"], "script marker without a base")
            return apply_scripts(base, sup=arg if k == "sup" else None, sub=arg if k == "sub" else None)
        if k in ("rp", "rbr", "rb"):
            self.next()
            self.flag("P02", "plain.delimiter", t.get("value", k), "unexpected closing token")
            return n_unknown(t.get("value", k), reason="unexpected_closing")
        return self._atom_from_token(self.next())


def parse_plain_text(text, policy=None, flags=None):
    if policy is None:
        policy = load_policy()
    if flags is None:
        flags = []
    s = str(text or "").strip()
    if not s:
        flags.append(make_finding(policy, "P08", "plain.input", "", "empty plain-text equation"))
        return n_row([])
    try:
        toks = tokenize_plain(s, policy)
        if not toks:
            flags.append(make_finding(policy, "P08", "plain.input", s[:60], "plain-text input produced no tokens"))
            return n_row([])
        parser = _PlainParser(toks, policy, flags, src=s)
        node = parser.parse()
        return node if isinstance(node, dict) else n_row([])
    except Exception as exc:
        flags.append(make_finding(policy, "P01", "plain.input", str(exc)[:120],
                                  "plain-text parsing failed: %s" % exc))
        return N("unknown", raw=s[:200], reason="parse_exception")


# --------------------------------------------------------------------------
# discovery helpers for task.md / text files
# --------------------------------------------------------------------------
_LATEX_DELIMS = [
    ("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$"),
]


def extract_latex_candidates(text):
    """Return [{raw, line, delimiter}] for display/inline math delimiters."""
    out = []
    if not text:
        return out
    used = [False] * len(text)
    for open_d, close_d in _LATEX_DELIMS:
        start = 0
        while True:
            i = text.find(open_d, start)
            if i < 0:
                break
            if used[i]:
                start = i + 1
                continue
            j = text.find(close_d, i + len(open_d))
            if j < 0:
                break
            if any(used[i:j + len(close_d)]):
                start = i + 1
                continue
            raw = text[i + len(open_d):j].strip()
            for k in range(i, j + len(close_d)):
                used[k] = True
            if raw:
                line = text.count("\n", 0, i) + 1
                out.append({"raw": raw, "line": line, "delimiter": open_d, "start": i, "end": j + len(close_d)})
            start = j + len(close_d)
    # fenced ```latex blocks
    for m in re.finditer(r"```(?:latex|tex)\s*\n(.*?)```", text, flags=re.S):
        raw = m.group(1).strip()
        if raw:
            line = text.count("\n", 0, m.start()) + 1
            out.append({"raw": raw, "line": line, "delimiter": "```latex", "start": m.start(), "end": m.end()})
    out.sort(key=lambda x: x["start"])
    return out


_MATH_HINT = re.compile(r"[=+\-*/^_<>≤≥≈≠±×·÷√∑∫∂∇\u2212\u2013\u2014\u00b1]|\\[a-zA-Z]+")


def looks_like_equation_line(line):
    s = line.strip()
    if not s or len(s) > 300:
        return False
    if s.startswith(("#", "|", ">", "-", "*", "```", "http://", "https://")):
        return False
    if "=" not in s and not re.search(r"\\(frac|sqrt|sum|int)", s):
        return False
    if not _MATH_HINT.search(s):
        return False
    # exclude markdown table rows / JSON / meta lines
    if s.count("|") >= 2:
        return False
    if s.startswith("{") or s.startswith("["):
        return False
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*[:=]\s*\S+$", s) and " " not in s.replace("=", "") and len(s) < 40:
        # key=value config-like line; still allowed only if it has math symbols
        pass
    letters = sum(1 for c in s if c.isalpha())
    if letters == 0:
        return False
    return True


def extract_plain_candidates(text):
    out = []
    if not text:
        return out
    for idx, line in enumerate(text.splitlines(), start=1):
        if looks_like_equation_line(line):
            out.append({"raw": line.strip(), "line": idx})
    return out


def parse_equation(text, fmt, policy=None, flags=None):
    if fmt == "latex":
        return parse_latex(text, policy=policy, flags=flags)
    if fmt == "plain":
        return parse_plain_text(text, policy=policy, flags=flags)
    # auto
    f = []
    a = parse_latex(text, policy=policy, flags=f)
    if has_unknown(a) or not f:
        g = []
        b = parse_plain_text(text, policy=policy, flags=g)
        if not has_unknown(b):
            if flags is not None:
                flags.extend(g)
            return b
    if flags is not None:
        flags.extend(f)
    return a


def evaluate_ast(ast, env, policy=None):
    """Deterministic numeric evaluation of an AST expression (no relation ops).

    Raises ValueError for domain/undefined issues; callers treat that as a
    'skipped' sample point, never as a failed check by itself.
    """
    if policy is None:
        policy = load_policy()
    try:
        value = _eval(ast, env, policy)
        if isinstance(value, complex) or not math.isfinite(value):
            raise ValueError('not_finite_real')
        return value
    except (ZeroDivisionError, OverflowError) as exc:
        raise ValueError('undefined_or_overflow') from exc


def _to_float(v):
    if isinstance(v, Fraction):
        return float(v)
    return float(v)


def _eval_power(base, exp):
    """Real-domain power: reject complex results instead of returning complex numbers."""
    if base < 0 and abs(exp - round(exp)) > 1e-12:
        raise ValueError("negative_base_fractional_exponent")
    if base == 0 and exp < 0:
        raise ValueError("zero_negative_exponent")
    if base < 0 and abs(exp - round(exp)) <= 1e-12:
        exp = int(round(exp))
    return base ** exp


def _eval(ast, env, policy):
    if not isinstance(ast, dict):
        raise ValueError("not_a_node")
    t = ast.get("type")
    if t == "number":
        try:
            return float(ast.get("value"))
        except Exception:
            raise ValueError("bad_number")
    if t == "identifier":
        name = ast.get("name")
        if name in env:
            return float(env[name])
        if name in policy.get("constants", {}) and name not in env:
            # constants are only used when not shadowed by a declared symbol
            return float(policy["constants"][name])
        raise ValueError("unknown_symbol:" + str(name))
    if t == "operator":
        raise ValueError("bare_operator")
    if t == "fraction":
        den = _eval(ast.get("den"), env, policy)
        if abs(den) < 1e-300:
            raise ValueError("division_by_zero")
        return _eval(ast.get("num"), env, policy) / den
    if t == "superscript":
        base = _eval(ast.get("base"), env, policy)
        exp = _eval(ast.get("sup"), env, policy)
        return _eval_power(base, exp)
    if t in ('subscript', 'subsup'):
        # x, x_i and x_(i+1) are not interchangeable. There is no array
        # resolver: never substitute a scalar for an unsupported expression.
        name = _subscript_name(ast)
        if not name or name not in env:
            raise ValueError('unresolved_subscript:' + (name or 'compound'))
        base = float(env[name])
        if t == 'subscript':
            return base
        return _eval_power(base, _eval(ast.get('sup'), env, policy))
    if t == "sqrt":
        rad = _eval(ast.get("radicand"), env, policy)
        idx = ast.get("index")
        if idx is None:
            if rad < 0:
                raise ValueError("sqrt_negative")
            return math.sqrt(rad)
        n = _eval(idx, env, policy)
        if abs(n) < 1e-12:
            raise ValueError("zero_root_index")
        if rad < 0:
            # negative radicand: only odd integer roots are real
            if abs(n - round(n)) > 1e-12 or int(round(n)) % 2 == 0:
                raise ValueError("sqrt_negative")
        return math.copysign(abs(rad) ** (1.0 / n), rad) if rad < 0 else rad ** (1.0 / n)
    if t == "fenced":
        children = ast.get("children", [])
        return _eval_sequence(children, env, policy)
    if t == "table":
        raise ValueError("table_not_an_expression")
    if t == "function":
        return _eval_function(ast, env, policy)
    if t == "accent":
        return _eval(ast.get("base"), env, policy)
    if t == "text":
        raise ValueError("text_in_expression")
    if t == "tag":
        raise ValueError("tag_not_an_expression")
    if t == "unknown":
        raise ValueError("unknown_node")
    if t == "row":
        return _eval_sequence(ast.get("children", []), env, policy)
    raise ValueError("unhandled_node:" + str(t))


def _subscript_name(ast):
    base = ast.get("base")
    sub = ast.get("sub")
    if base and base.get("type") == "identifier" and sub and sub.get("type") in ("identifier", "number"):
        subname = sub.get("name") if sub.get("type") == "identifier" else sub.get("value")
        return str(base.get("name")) + "_" + str(subname)
    return None


def _eval_function(ast, env, policy):
    name = ast.get("name")
    arg = ast.get("arg")
    val = _eval(arg, env, policy) if arg is not None else None
    if val is None:
        raise ValueError("function_without_argument")
    if name == "sin":
        result = math.sin(val)
    elif name == "cos":
        result = math.cos(val)
    elif name == "tan":
        result = math.tan(val)
    elif name == "arcsin":
        result = math.asin(val)
    elif name == "arccos":
        result = math.acos(val)
    elif name == "arctan":
        result = math.atan(val)
    elif name == "sinh":
        result = math.sinh(val)
    elif name == "cosh":
        result = math.cosh(val)
    elif name == "tanh":
        result = math.tanh(val)
    elif name == "exp":
        result = math.exp(val)
    elif name in ("log", "ln"):
        if val <= 0:
            raise ValueError("log_domain")
        result = math.log(val)
    elif name in ("lg", "log10"):
        if val <= 0:
            raise ValueError("log_domain")
        result = math.log10(val)
    elif name == "abs":
        result = abs(val)
    elif name == "sqrt":
        if val < 0:
            raise ValueError("sqrt_negative")
        result = math.sqrt(val)
    elif name == "erf":
        result = math.erf(val)
    elif name == "sign":
        result = 1.0 if val > 0 else (-1.0 if val < 0 else 0.0)
    else:
        raise ValueError("unknown_function:" + str(name))
    scr = ast.get("script")
    if isinstance(scr, dict) and scr.get("sup") is not None:
        result = _eval_power(result, _eval(scr.get("sup"), env, policy))
    return result


def _eval_sequence(children, env, policy):
    """Evaluate a row with standard precedence (+,- then *,/) and implicit multiplication."""
    if not children:
        raise ValueError("empty_sequence")
    tokens = []
    for c in children:
        if c.get("type") == "operator":
            tokens.append(("op", norm_operator(c.get("value", ""))))
        else:
            tokens.append(("atom", c))
    # split by low-precedence ops; implicit multiplication between adjacent atoms
    def is_binary_op(val):
        return val in ("+", "-", "*", "/")

    # parse recursively: expr := term (('+'|'-') term)* ; term := unary (('*'|'/'|implicit) unary)*
    pos = [0]

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def parse_expr():
        val = parse_term()
        while True:
            tk = peek()
            if tk and tk[0] == "op" and tk[1] in ("+", "-"):
                pos[0] += 1
                rhs = parse_term()
                val = val + rhs if tk[1] == "+" else val - rhs
            else:
                break
        return val

    def parse_term():
        val = parse_unary()
        while True:
            tk = peek()
            if tk is None:
                break
            if tk[0] == "op" and tk[1] in ("*", "/"):
                pos[0] += 1
                rhs = parse_unary()
                if tk[1] == "*":
                    val = val * rhs
                else:
                    if abs(rhs) < 1e-300:
                        raise ValueError("division_by_zero")
                    val = val / rhs
            elif tk[0] == "atom":
                # implicit multiplication
                rhs = parse_unary()
                val = val * rhs
            else:
                break
        return val

    def parse_unary():
        tk = peek()
        if tk is None:
            raise ValueError("unexpected_end_of_expression")
        if tk[0] == "op" and tk[1] in ("+", "-"):
            pos[0] += 1
            v = parse_unary()
            return v if tk[1] == "+" else -v
        if tk[0] == "op":
            # stray binary operator
            raise ValueError("stray_operator:" + str(tk[1]))
        pos[0] += 1
        return _eval(tk[1], env, policy)

    val = parse_expr()
    if pos[0] != len(tokens):
        raise ValueError("trailing_tokens")
    return val


def split_relation(ast, policy):
    """Split a top-level row on relation operators. Returns (lhs, relation, rhs) or None."""
    if not isinstance(ast, dict):
        return None
    if ast.get("type") == "table":
        return None
    if ast.get("type") == "row":
        children = ast.get("children", [])
        for i, c in enumerate(children):
            if c.get("type") == "operator" and norm_operator(c.get("value", "")) in RELOPS:
                left = n_row(children[:i])
                right = n_row(children[i + 1:])
                return left, norm_operator(c.get("value", "")), right
        return None
    return None
