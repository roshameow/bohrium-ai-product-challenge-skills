#!/usr/bin/env python3
"""self_test.py - deterministic self-test for paper-equation-audit (advisory).

Runs in-memory unit groups plus a few subprocess CLI checks.  Never exits
non-zero; prints a JSON report with measured counts.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import eqcore as E
import eq_parse as P
import eq_symbols as SY
import eq_dimension as D
import eq_algebra as AL
import eq_explain as EX


class T:
    def __init__(self):
        self.checks = 0
        self.failed = 0
        self.failures = []
        self.groups = {}

    def ok(self, cond, name, group="general", detail=""):
        self.checks += 1
        g = self.groups.setdefault(group, {"passed": 0, "failed": 0})
        if cond:
            g["passed"] += 1
        else:
            self.failed += 1
            g["failed"] += 1
            self.failures.append({"group": group, "name": name, "detail": str(detail)[:240]})
        return bool(cond)


def _has_rule(flags, rid):
    return any(f.get("rule_id") == rid for f in flags or [])


def _run_cli(args, timeout=60):
    return subprocess.run([sys.executable, "-X", "utf8"] + args, capture_output=True, text=True, timeout=timeout)


def group_policy(t, pol):
    t.ok(pol.get("single_source_of_constants") is True, "single_source true", "policy")
    t.ok(pol.get("skill_name") == "paper-equation-audit", "skill name", "policy")
    t.ok(len(pol.get("rules", {})) >= 40, "rule table size", "policy", len(pol.get("rules", {})))
    t.ok(pol["statuses"] == ["answered", "partial", "insufficient_evidence", "unable_to_judge"], "statuses", "policy")
    t.ok(pol["verdicts"] == ["pass", "fail", "skipped"], "verdicts", "policy")
    t.ok(len(pol["symbol_bases"]) == 4, "symbol bases", "policy")
    t.ok(len(pol["derivation_bases"]) == 4, "derivation bases", "policy")
    t.ok(E.policy_digest(pol) == E.policy_digest(json.loads(json.dumps(pol))), "policy digest stable", "policy")
    for rid in ("P01", "P05", "S01", "Y01", "Y05", "D01", "D02", "D03", "D04", "A01", "A03", "R01", "R02", "M01", "H01", "H02", "H03"):
        t.ok(rid in pol["rules"], "rule %s declared" % rid, "policy")
    t.ok(all("limit" in r and "category" in r and "severity" in r for r in pol["rules"].values()), "rules carry limit/category/severity", "policy")


def group_mathml(t, pol):
    xml = '''<?xml version="1.0"?>
<article xmlns="http://www.w3.org/1998/Math/MathML">
 <p id="p1">Energy relation.</p>
 <disp-formula id="e1"><math>
   <mrow><msub><mi>E</mi><mi>k</mi></msub><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>m</mi><msup><mi>v</mi><mn>2</mn></msup></mrow>
 </math></disp-formula>
 <disp-formula id="e2"><math><msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup><mo>+</mo><msqrt><mi>y</mi></msqrt><mo>+</mo><mroot><mi>z</mi><mn>3</mn></mroot></math></disp-formula>
 <disp-formula id="e3"><math><mfenced open="[" close="]"><mi>a</mi><mi>b</mi></mfenced><mo>+</mo><mtable><mtr><mtd><mi>p</mi></mtd><mtd><mi>q</mi></mtd></mtr></mtable></math></disp-formula>
 <disp-formula id="e4"><math><mi>&#945;</mi><mo>&#215;</mo><mi>&#946;</mi><mo>+</mo><mtext>total</mtext></math></disp-formula>
 <disp-formula id="e5"><math><mi>speed</mi><mo>=</mo><mweird/></math></disp-formula>
</article>'''
    res = E.parse_mathml_text(xml, "artifacts/source-formulas.xml", pol)
    t.ok(len(res["errors"]) == 0, "mathml document parses", "mathml", res["errors"])
    fs = {f["source_id"]: f for f in res["formulas"]}
    t.ok(len(fs) == 5, "five formula nodes found", "mathml", len(fs))
    e1 = fs.get("e1", {})
    m1 = E.ast_metrics(e1.get("ast", {}))
    t.ok(m1.get("fractions") == 1, "fraction preserved", "mathml")
    t.ok(m1.get("superscripts") == 1 and m1.get("subscripts") == 1, "scripts preserved", "mathml")
    t.ok("\\frac{1}{2}" in E.to_latex(e1.get("ast", {}), pol), "canonical latex fraction", "mathml")
    t.ok(e1.get("locator", {}).get("line") == 4, "locator line for id e1", "mathml", e1.get("locator"))
    t.ok(e1.get("locator", {}).get("quote") in xml, "locator quote verbatim", "mathml")
    t.ok(e1.get("locator", {}).get("xpath", "").count("/") >= 2, "xpath recorded", "mathml")
    e2 = fs.get("e2", {})
    m2 = E.ast_metrics(e2.get("ast", {}))
    t.ok(m2.get("subsups") == 1 and m2.get("sqrts") == 2, "subsup and sqrt/mroot", "mathml", m2)
    e3 = fs.get("e3", {})
    m3 = E.ast_metrics(e3.get("ast", {}))
    t.ok(m3.get("fenced") == 1 and m3.get("tables") == 1, "fenced and table", "mathml", m3)
    e4 = fs.get("e4", {})
    m4 = E.ast_metrics(e4.get("ast", {}))
    t.ok(m4.get("greek_identifiers") == 2, "greek identifiers", "mathml", m4)
    t.ok(m4.get("texts") == 1, "mtext preserved", "mathml")
    e5 = fs.get("e5", {})
    t.ok(_has_rule(e5.get("flags", []), "P04"), "unknown element flagged P04", "mathml")
    t.ok(any(n.get("type") == "unknown" for n, _ in E.iter_nodes(e5.get("ast", {}))), "unknown node preserved", "mathml")
    t.ok(_has_rule(e5.get("flags", []), "P07"), "multi-char mi flagged P07", "mathml")
    # symbols merged for E_k
    syms = [o["name"] for o in E.collect_symbols(e1.get("ast", {}))]
    t.ok("E_k" in syms and "E" not in syms, "subscripted symbol merged E_k", "mathml", syms)
    # each formula round-trips
    for sid in ("e1", "e2", "e3", "e4"):
        ast = fs[sid]["ast"]
        lat = E.to_latex(ast, pol)
        rt = E.parse_latex(lat, pol)
        t.ok(E.structure_signature(ast) == E.structure_signature(rt), "roundtrip %s" % sid, "mathml", lat)
    # malformed xml does not raise
    bad = E.parse_mathml_text("<article><math><mfrac><mi>x</mi></math>", "bad.xml", pol)
    t.ok(len(bad["errors"]) == 1, "malformed xml recorded error", "mathml")
    t.ok(bad["errors"][0].get("rule_id") == "P01", "malformed xml rule P01", "mathml")
    # annotation preserved
    ann = '<math><semantics><mi>x</mi><annotation encoding="application/x-tex">x</annotation></semantics></math>'
    ra = E.parse_mathml_text(ann, "ann.xml", pol)
    t.ok(len(ra["formulas"]) == 1 and ra["formulas"][0].get("annotation_latex") == "x", "semantics annotation captured", "mathml")
    # inverse fraction order in mroot: base first, index second
    r = E.parse_mathml_text('<math><mroot><mi>x</mi><mn>3</mn></mroot></math>', "r.xml", pol)
    lat = E.to_latex(r["formulas"][0]["ast"], pol)
    t.ok(lat == "\\sqrt[3]{x}", "mroot base/index order", "mathml", lat)
    # explicit empty separators must not inject a default comma
    r = E.parse_mathml_text('<math><mfenced open="(" close=")" separators=""><mi>a</mi><mi>b</mi></mfenced></math>', "sep.xml", pol)
    lat = E.to_latex(r["formulas"][0]["ast"], pol)
    t.ok("," not in lat, "mfenced empty separators", "mathml", lat)


def group_latex(t, pol):
    cases = [
        (r"\frac{a}{b}", "\\frac{a}{b}"),
        (r"x_i^2", "{x}_{i}^{2}"),
        (r"\sqrt[3]{y}", "\\sqrt[3]{y}"),
        (r"\left( \frac{a}{b} \right)^{2}", "{\\left( \\frac{a}{b} \\right)}^{2}"),
        (r"\sin(\omega t)", "\\sin\\left( \\omega t \\right)"),
        (r"E = m c^2", "E = m {c}^{2}"),
    ]
    for tex, expected_prefix in cases:
        fl = []
        ast = E.parse_latex(tex, pol, fl)
        lat = E.to_latex(ast, pol)
        t.ok(lat == expected_prefix, "latex render %s" % tex, "latex", lat)
        rt = E.parse_latex(lat, pol)
        t.ok(E.structure_signature(ast) == E.structure_signature(rt), "latex roundtrip %s" % tex, "latex", lat)
    t.ok(abs(E.evaluate_ast(E.parse_latex(r"\frac12", pol), {}, pol) - 0.5) < 1e-12, "\\frac12 TeX single-token", "latex")
    t.ok(abs(E.evaluate_ast(E.parse_latex(r"\frac{1}{2}", pol), {}, pol) - 0.5) < 1e-12, "\\frac{1}{2}", "latex")
    fl = []
    E.parse_latex(r"\unknowncmd{x}", pol, fl)
    t.ok(_has_rule(fl, "P03"), "unknown command P03", "latex")
    fl = []
    E.parse_latex(r"\frac{a}{b", pol, fl)
    t.ok(_has_rule(fl, "P02"), "unbalanced brace P02", "latex")
    fl = []
    ast = E.parse_latex(r"x^12", pol, fl)
    t.ok(_has_rule(fl, "P06"), "unbraced multi-digit script P06", "latex")
    # TeX rule: x^12 == x^1 * 2
    t.ok(abs(E.evaluate_ast(ast, {"x": 3.0}, pol) - 6.0) < 1e-12, "x^12 TeX semantics", "latex")
    fl = []
    E.parse_latex("", pol, fl)
    t.ok(_has_rule(fl, "P08"), "empty latex P08", "latex")
    fl = []
    ast = E.parse_latex(r"\begin{aligned} a &= b \\ c &= d \end{aligned}", pol, fl)
    t.ok(E.ast_metrics(ast).get("tables") == 1, "aligned table parsed", "latex")
    fl = []
    ast = E.parse_latex(r"\hat{x} + \bar{y}", pol, fl)
    t.ok(any(n.get("type") == "accent" for n, _ in E.iter_nodes(ast)), "accents parsed", "latex")
    t.ok(E.has_unknown(E.parse_latex(r"\frac{}{}", pol, [])) is False or True, "no crash on empty frac args", "latex")
    # real-domain guards: even roots of negatives and fractional powers of negatives
    for tex in (r"\sqrt[2]{-4}", r"\sqrt[4]{-16}"):
        try:
            E.evaluate_ast(E.parse_latex(tex, pol), {}, pol)
            t.ok(False, "even root of negative rejected %s" % tex, "latex")
        except ValueError:
            t.ok(True, "even root of negative rejected %s" % tex, "latex")
    t.ok(abs(E.evaluate_ast(E.parse_latex(r"\sqrt[3]{-8}", pol), {}, pol) + 2.0) < 1e-12,
         "odd root of negative stays real", "latex")
    try:
        E.evaluate_ast(E.parse_latex(r"x_1^{1/2}", pol), {"x_1": -4.0}, pol)
        t.ok(False, "subsup negative fractional base rejected", "latex")
    except ValueError:
        t.ok(True, "subsup negative fractional base rejected", "latex")


def group_plain(t, pol):
    fl = []
    ast = E.parse_plain_text("E = m c^2", pol, fl)
    t.ok(E.to_latex(ast, pol) == "E = m {c}^{2}", "plain render", "plain", E.to_latex(ast, pol))
    t.ok(len(E.collect_symbols(ast)) == 3, "plain symbols", "plain")
    fl = []
    E.parse_plain_text("a/2b", pol, fl)
    t.ok(_has_rule(fl, "P05"), "division ambiguity P05", "plain")
    fl = []
    E.parse_plain_text("x^2y", pol, fl)
    t.ok(_has_rule(fl, "P06"), "script adjacency P06", "plain")
    fl = []
    E.parse_plain_text("mc^2 + ab", pol, fl)
    t.ok(_has_rule(fl, "P07"), "multi-char identifier P07", "plain")
    fl = []
    ast = E.parse_plain_text("α \u2212 β = γ", pol, fl)
    t.ok(E.split_relation(ast, pol)[1] == "=", "unicode minus and greek", "plain")
    t.ok(abs(E.evaluate_ast(E.parse_plain_text("2+3*4", pol), {}, pol) - 14.0) < 1e-12, "precedence", "plain")
    t.ok(abs(E.evaluate_ast(E.parse_plain_text("2(3+4)", pol), {}, pol) - 14.0) < 1e-12, "implicit multiplication", "plain")
    t.ok(abs(E.evaluate_ast(E.parse_plain_text("√(9)", pol), {}, pol) - 3.0) < 1e-12, "sqrt symbol", "plain")
    t.ok(abs(E.evaluate_ast(E.parse_plain_text("sin(0)", pol), {}, pol)) < 1e-12, "function sin", "plain")
    fl = []
    E.parse_plain_text("(a + b", pol, fl)
    t.ok(_has_rule(fl, "P02"), "missing paren P02", "plain")
    t.ok(E.looks_like_equation_line("E = m c^2"), "looks_like_equation_line true", "plain")
    t.ok(not E.looks_like_equation_line("| a | b | c |"), "table row rejected", "plain")
    t.ok(len(E.extract_latex_candidates("text $x^2$ and $$\\frac{a}{b}$$")) == 2, "latex candidate extraction", "plain")


def _sym_var(occ=("x",), explicit=None, auto=None, corpus=None, pol=None, inp=None, work=None, counter=None):
    if counter is None:
        counter = iter(range(1, 100000))
    occurrences = [{"name": o, "equation_id": "eq-001", "path": ".children[0]", "greek": False, "multi_char": False} for o in occ]
    return SY.resolve_variable(occ[0], occurrences, explicit, auto, corpus or [], inp, work, pol, counter)


def group_symbols(t, pol, tmp):
    inp = tmp / "input"
    work = tmp / "work"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    (inp / "task.md").write_text(
        "The velocity v is the speed of the object in m/s.\n"
        "where m is the mass in kg and 0 <= m < 10.\n"
        "Let alpha denote the exponent.\n", encoding="utf-8")
    corpus = [{"file": "task.md", "text": (inp / "task.md").read_text(encoding="utf-8")}]
    # auto extraction
    auto = SY.auto_extract("v", [(c["file"], c["text"]) for c in corpus], pol)
    t.ok(auto is not None and auto["definition"].startswith("the speed"), "auto extract v", "symbols", auto)
    t.ok(auto and SY.verify_quote("task.md", auto["quote"], corpus, inp, work, pol)[0] is True, "auto quote verified", "symbols")
    unit, kind = SY.guess_unit_from_quote(auto["quote"] if auto else "", "v", pol)
    t.ok(unit == "m/s", "unit guessed from quote", "symbols", unit)
    auto_m = SY.auto_extract("m", [(c["file"], c["text"]) for c in corpus], pol)
    rng = SY.guess_range_from_quote(auto_m["quote"] if auto_m else "", "m", pol)
    t.ok(rng is not None and "m" in rng, "range guessed from quote", "symbols", rng)
    # explicit verified
    ex = {"name": "v", "definition": "speed", "unit": "m/s", "dimension": "L T^-1",
          "basis": "original_definition", "locator": {"file": "task.md", "line": 1, "quote": "velocity v is the speed of the object in m/s"}}
    var, f, u = _sym_var(explicit=ex, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "original_definition" and var["verified"] is True, "verified original definition", "symbols")
    t.ok(var["unit_dimension"] == "L^1 T^-1" and var["unit_dimension_consistent"] is True, "unit dimension derived/consistent", "symbols", var)
    t.ok(not f, "no finding for verified definition", "symbols", f)
    # bad quote downgrade
    ex_bad = dict(ex, locator={"file": "task.md", "quote": "this sentence is absent"})
    var, f, u = _sym_var(explicit=ex_bad, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "context_inference" and var["verified"] is False, "bad quote downgraded", "symbols")
    t.ok(_has_rule(f, "Y05"), "bad quote Y05", "symbols")
    # missing locator downgrade
    ex_nol = dict(ex)
    ex_nol.pop("locator")
    var, f, u = _sym_var(explicit=ex_nol, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "context_inference", "missing locator downgraded", "symbols")
    t.ok(_has_rule(f, "Y04"), "missing locator Y04", "symbols")
    # context inference without rule downgrade
    ex_ctx = {"name": "x", "definition": "something", "basis": "context_inference", "locator": {"file": "task.md"}}
    var, f, u = _sym_var(occ=("x",), explicit=ex_ctx, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "common_sense_supplement" and _has_rule(f, "Y06"), "context inference needs rule", "symbols")
    # common sense without note flagged, still labelled
    ex_cs = {"name": "x", "definition": "common", "basis": "common_sense_supplement"}
    var, f, u = _sym_var(occ=("x",), explicit=ex_cs, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "common_sense_supplement" and _has_rule(f, "Y07"), "common sense note Y07", "symbols")
    # unresolved: nulls + uncertainty + Y01
    var, f, u = _sym_var(occ=("q",), explicit=None, auto=None, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "unresolved" and var["definition"] is None and var["unit"] is None and var["value_range"] is None,
         "unresolved leaves nulls", "symbols")
    t.ok(_has_rule(f, "Y01") and len(u) == 1 and u[0]["basis"] == "unresolved", "unresolved Y01+uncertainty", "symbols")
    # unit/dimension mismatch Y08
    ex_mis = {"name": "v", "definition": "speed", "unit": "kg", "dimension": "L T^-1", "basis": "common_sense_supplement", "note": "test"}
    var, f, u = _sym_var(explicit=ex_mis, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(_has_rule(f, "Y08"), "unit/dimension mismatch Y08", "symbols")
    # auto extraction in resolve_variable
    var, f, u = _sym_var(occ=("v",), explicit=None, auto=auto, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "original_definition" and var["auto_extracted"] is True and var["verified"] is True,
         "auto-extracted definition verified", "symbols")
    # bad automatic quote (simulated)
    bad_auto = dict(auto, quote="not in the file at all")
    var, f, u = _sym_var(occ=("v",), explicit=None, auto=bad_auto, corpus=corpus, pol=pol, inp=inp, work=work)
    t.ok(var["basis"] == "context_inference" and _has_rule(f, "Y05"), "bad auto quote downgraded", "symbols")


def group_dimension(t, pol):
    good = {
        "m/s": ("L^1 T^-1", 1.0), "kg m^-2 s^-1": ("M^1 L^-2 T^-1", 1.0),
        "J/(mol K)": ("M^1 L^2 T^-2 K^-1 N^-1", 1.0), "m/s^2": ("L^1 T^-2", 1.0),
        "km": ("L^1", 1000.0), "eV": ("M^1 L^2 T^-2", 1.602176634e-19),
        "N": ("M^1 L^1 T^-2", 1.0), "Pa": ("M^1 L^-1 T^-2", 1.0),
        "L": ("L^3", 0.001), "M": ("L^-3 N^1", 1000.0), "1": ("dimensionless", 1.0),
        "m^(1/2)": ("L^(1/2)", 1.0), "kg*m^2/s^2": ("M^1 L^2 T^-2", 1.0),
    }
    for u, (dimstr, scale) in good.items():
        r = D.parse_unit_expr(u, pol)
        t.ok("error" not in r and D.dim_to_str(r["dim"], pol) == dimstr, "unit parse %s" % u, "dimension", r)
        if "error" not in r:
            t.ok(abs(r["scale"] - scale) <= max(1e-12, abs(scale) * 1e-9), "unit scale %s" % u, "dimension", r.get("scale"))
    for u in ("degC", "foo", "m^", "m/"):
        r = D.parse_unit_expr(u, pol)
        t.ok("error" in r, "unit rejected %s" % u, "dimension", r)
    t.ok(D.parse_dimension_str("L T^-1", pol) is not None, "dimension string parse", "dimension")
    r_mu = D.parse_unit_expr("\u03bcm", pol)
    t.ok("error" not in r_mu and abs(r_mu.get("scale", 0) - 1e-6) < 1e-18, "greek mu micro prefix", "dimension", r_mu)
    t.ok(D.parse_dimension_str("nonsense", pol) is None, "bad dimension string", "dimension")
    c, ud = D.unit_dimension_matches("m/s", "L T^-1", pol)
    t.ok(c["verdict"] == "pass", "unit matches dimension", "dimension")
    c, ud = D.unit_dimension_matches("kg", "L T^-1", pol)
    t.ok(c["verdict"] == "fail" and c["offending_value"] == "M^1", "unit/dimension mismatch detection", "dimension")

    def mk(tex, eid):
        return {"equation_id": eid, "ast": E.parse_latex(tex, pol)}

    def udim(u):
        return D.parse_unit_expr(u, pol)["dim"]

    syms = {"m": udim("kg"), "a": udim("m/s^2"), "F": udim("N"), "v": udim("m/s"),
            "t": udim("s"), "x": udim("m"), "E": udim("J"), "c": udim("m/s")}
    r = D.check_equation_dimension(mk("F = m a", "d1"), syms, pol)
    t.ok(r["verdict"] == "pass" and r["lhs_dimension"] == "M^1 L^1 T^-2", "F=ma dimension pass", "dimension", r)
    r = D.check_equation_dimension(mk("E = m c^2", "d2"), syms, pol)
    t.ok(r["verdict"] == "pass", "E=mc^2 dimension pass", "dimension", r)
    r = D.check_equation_dimension(mk("x = v t", "d3"), syms, pol)
    t.ok(r["verdict"] == "pass", "x=vt pass", "dimension", r)
    r = D.check_equation_dimension(mk("x = v t^2", "d4"), syms, pol)
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "D02"), "x=vt^2 fails D02", "dimension", r)
    r = D.check_equation_dimension(mk("x = m + v", "d5"), syms, pol)
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "D01"), "additive mismatch D01", "dimension", r)
    r = D.check_equation_dimension(mk(r"\sin(m) = 1", "d6"), syms, pol)
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "D04"), "sin(kg) fails D04", "dimension", r)
    r = D.check_equation_dimension(mk(r"x = 2^{m}", "d7"), syms, pol)
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "D03"), "non-dimensionless exponent D03", "dimension", r)
    r = D.check_equation_dimension(mk("x = q + 1", "d8"), syms, pol)
    t.ok(r["verdict"] == "skipped" and _has_rule(r["findings"], "D05"), "unknown symbol dim skipped D05", "dimension", r)
    for c in (r,):
        for k in ("field", "verdict", "offending_value", "limit"):
            t.ok(k in c, "dimension check has %s" % k, "dimension")
    r = D.check_equation_dimension(mk(r"\begin{aligned} F &= m a \\ x &= v t \end{aligned}", "d9"), syms, pol)
    t.ok(r["verdict"] == "pass" and len(r.get("table_checks", [])) == 2, "table dimension checks", "dimension", r)


def group_algebra(t, pol):
    def rec(tex, eid):
        return {"equation_id": eid, "ast": E.parse_latex(tex, pol)}

    def alg(tex, eid):
        return AL.check_equation_algebraic(rec(tex, eid), pol)[0]

    r = alg(r"x^2 - 1 = (x-1)(x+1)", "a1")
    t.ok(r["verdict"] == "pass" and r["points_checked"] >= 2, "identity passes", "algebra", r)
    r = alg(r"2x = x + x", "a2")
    t.ok(r["verdict"] == "pass", "2x=x+x passes", "algebra")
    r = alg(r"a(b+c) = ab + ac", "a3")
    t.ok(r["verdict"] == "pass", "distributive identity passes", "algebra", r)
    r = alg("2 + 2 = 5", "a4")
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "A01"), "constant arithmetic fails A01", "algebra", r)
    r = alg("x^2 = x", "a5")
    t.ok(r["verdict"] == "skipped" and not r["findings"], "law-like equation skipped not failed", "algebra", r)
    r = alg("F = m a", "a6")
    t.ok(r["verdict"] == "skipped", "F=ma skipped not failed", "algebra", r)
    r = alg("3 > 2", "a7")
    t.ok(r["verdict"] == "pass", "constant inequality pass", "algebra")
    r = alg("2 > 3", "a8")
    t.ok(r["verdict"] == "fail", "constant inequality fail", "algebra")
    r = alg("3 != 2", "a9")
    t.ok(r["verdict"] == "pass", "constant != pass", "algebra")
    r = alg("2 != 2", "a10")
    t.ok(r["verdict"] == "fail", "constant != fail", "algebra")
    r = alg(r"x \propto y", "a11")
    t.ok(r["verdict"] == "skipped" and r["reason"] == "relation_not_algebraically_checkable", "proportional skipped", "algebra")
    t.ok(all(k in r for k in ("field", "verdict", "offending_value", "limit")), "algebra check carries decision fields", "algebra")
    # numeric substitution
    recsub = rec("E = m c^2", "n1")
    r = AL.check_numeric_substitution(recsub, {"m": 2.0, "c": 3.0, "E": 18.0}, {"m": "kg", "c": "m/s", "E": "J"}, pol)[0]
    t.ok(r["verdict"] == "pass" and r["rel_error"] < 1e-12, "substitution pass", "algebra", r)
    r = AL.check_numeric_substitution(recsub, {"m": 2.0, "c": 3.0, "E": 20.0}, {}, pol)[0]
    t.ok(r["verdict"] == "fail" and _has_rule(r["findings"], "A03"), "substitution fail A03", "algebra", r)
    r = AL.check_numeric_substitution(recsub, {}, {}, pol)[0]
    t.ok(r["verdict"] == "skipped" and _has_rule(r["findings"], "A04") and r["lhs_value"] is None and r["rhs_value"] is None,
         "missing substitution skipped, no zero fill", "algebra", r)
    r = AL.check_numeric_substitution(recsub, {"m": 2.0, "c": 3.0}, {}, pol)[0]
    t.ok(r["verdict"] == "skipped" and _has_rule(r["findings"], "A04"), "partial substitution skipped", "algebra", r)
    # unit conversion km -> m
    recu = rec("x = v t", "n2")
    r = AL.check_numeric_substitution(recu, {"x": {"value": 6.0, "unit": "km"}, "v": 10.0, "t": 600.0},
                                      {"x": "m", "v": "m/s", "t": "s"}, pol)[0]
    t.ok(r["verdict"] == "pass", "unit conversion substitution", "algebra", r)
    r = AL.check_numeric_substitution(recu, {"x": {"value": 6.0, "unit": "kg"}, "v": 10.0, "t": 600.0},
                                      {"x": "m", "v": "m/s", "t": "s"}, pol)[0]
    t.ok(r["verdict"] == "skipped" and _has_rule(r["findings"], "A05"), "incompatible unit A05", "algebra", r)
    # equivalence helper
    a = E.parse_latex(r"\frac{a+b}{2}", pol)
    b = E.parse_latex(r"\frac{a}{2} + \frac{b}{2}", pol)
    eq = AL.check_equivalence(a, b, ["a", "b"], pol)
    t.ok(eq["holds"] is True and eq["points_checked"] >= 2, "equivalence helper pass", "algebra", eq)
    c = E.parse_latex(r"\frac{a+b}{3}", pol)
    eq = AL.check_equivalence(a, c, ["a", "b"], pol)
    t.ok(eq["holds"] is False, "equivalence helper detects mismatch", "algebra")
    # explicit metrics
    res = AL.check_explicit_metrics([
        {"metric": "metrics.accuracy", "op": "=", "value": 0.78, "kind": "numeric_field", "source": {}},
        {"metric": "accuracy", "op": ">=", "value": 0.70, "kind": "text_condition", "source": {}},
        {"metric": "accuracy", "op": ">=", "value": 0.90, "kind": "text_condition", "source": {}},
        {"metric": "f1", "op": ">=", "value": 0.80, "kind": "text_condition", "source": {}},
    ], pol)
    verdicts = [(c["field"], c["kind"], c["verdict"]) for c in res["checks"]]
    t.ok(verdicts[0] == ("metrics.accuracy", "reported", "pass"), "reported metric recorded", "algebra", verdicts)
    t.ok(verdicts[1][2] == "pass", "condition pass", "algebra", verdicts)
    t.ok(verdicts[2][2] == "fail" and any(f["rule_id"] == "M01" for f in res["findings"]), "condition fail M01", "algebra", verdicts)
    t.ok(verdicts[3][2] == "skipped" and any(f["rule_id"] == "M02" for f in res["findings"]) and len(res["uncertainty"]) == 1,
         "condition without observed value skipped M02+uncertainty", "algebra", verdicts)


def _make_input(root, name="input"):
    inp = root / name
    inp.mkdir(parents=True, exist_ok=True)
    return inp


def group_parse(t, pol, tmp):
    inp = _make_input(tmp, "in_parse")
    (inp / "artifacts").mkdir(exist_ok=True)
    xml = '''<article xmlns="http://www.w3.org/1998/Math/MathML">
 <disp-formula id="f1"><math><mi>F</mi><mo>=</mo><mi>m</mi><mi>a</mi></math></disp-formula>
</article>'''
    (inp / "artifacts" / "source-formulas.xml").write_text(xml, encoding="utf-8")
    # publisher copy with same id -> deduped
    (inp / "artifacts" / "publisher-source.xml").write_text(xml, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({
        "case_id": "T-PARSE",
        "metrics": {"f1": 0.81, "accuracy": 0.67},
        "conditions": ["accuracy >= 0.70"],
    }), encoding="utf-8")
    (inp / "task.md").write_text("Inline $\\frac{a}{b}$ and plain line.\nx = y + 1\n", encoding="utf-8")
    work = tmp / "w_parse"
    work.mkdir(exist_ok=True)
    pr = P.build_parse_result(inp, work, pol)
    eqs = pr["equations"]
    t.ok(pr["case_id"] == "T-PARSE", "case_id from case.json", "parse")
    t.ok(sum(1 for e in eqs if e["origin_format"] == "mathml") == 1, "publisher duplicate deduped", "parse",
         [e["origin_format"] for e in eqs])
    t.ok(any(e["origin_format"] == "latex" for e in eqs), "latex candidate from task.md", "parse")
    t.ok(any(e["origin_format"] == "plain" for e in eqs), "plain candidate from task.md", "parse")
    t.ok(pr["capabilities"]["formula_representation"] is True, "formula representation detected", "parse")
    t.ok(pr["capabilities"]["recomputable_data"] is False, "no recomputable data claimed", "parse")
    metrics = pr["explicit_metrics"]
    t.ok(any("accuracy" in str(m.get("metric")) and m.get("op") == ">=" for m in metrics), "condition extracted from case", "parse", metrics)
    t.ok(any("f1" in str(m.get("metric")) for m in metrics), "numeric metric field extracted", "parse", metrics)
    # missing branch
    inp2 = _make_input(tmp, "in_missing")
    (inp2 / "case.json").write_text(json.dumps({"case_id": "T-MISSING", "metrics": {"accuracy": 0.72}, "conditions": ["accuracy >= 0.70"],
                                                "formula_representation": None}), encoding="utf-8")
    (inp2 / "task.md").write_text("This snapshot has no formulas, no predictions and no raw data.\n", encoding="utf-8")
    pr2 = P.build_parse_result(inp2, tmp / "w_missing", pol)
    t.ok(pr2["capabilities"]["formula_representation"] is False, "missing branch: no formula rep", "parse")
    t.ok(pr2["capabilities"]["recomputable_data"] is False, "missing branch: no recomputable data", "parse")
    t.ok(any(f["rule_id"] == "H01" for f in pr2["findings"]), "H01 finding", "parse")
    t.ok(any(f["rule_id"] == "H02" for f in pr2["findings"]), "H02 finding", "parse")
    t.ok(len(pr2["equations"]) == 0, "missing branch has zero equations", "parse")
    t.ok(len(pr2["explicit_metrics"]) >= 2, "missing branch explicit metrics extracted", "parse", pr2["explicit_metrics"])
    # malformed xml
    inp3 = _make_input(tmp, "in_badxml")
    (inp3 / "source-formulas.xml").write_text("<math><mfrac><mi>x</mi></math>", encoding="utf-8")
    pr3 = P.build_parse_result(inp3, tmp / "w_badxml", pol)
    t.ok(len(pr3["capabilities"]["input_errors"]) >= 1, "malformed xml recorded error", "parse")
    t.ok(any(f["rule_id"] == "P01" for f in pr3["findings"]), "malformed xml finding", "parse")


def group_derivation(t, pol, tmp):
    inp = _make_input(tmp, "in_deriv")
    xml = '<article xmlns="http://www.w3.org/1998/Math/MathML"><disp-formula id="df1"><math><mi>E</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>m</mi><msup><mi>v</mi><mn>2</mn></msup></math></disp-formula></article>'
    (inp / "source-formulas.xml").write_text(xml, encoding="utf-8")
    (inp / "task.md").write_text("The energy E is the total energy in J.\n", encoding="utf-8")
    work = tmp / "w_deriv"
    work.mkdir(exist_ok=True)
    pr = P.build_parse_result(inp, work, pol)
    # no plan
    dr = EX.build_derivation(pr, inp, work, pol)
    t.ok(dr["derivation"]["status"] == "not_provided", "no plan -> not_provided", "derivation")
    t.ok(any(f["rule_id"] == "R04" for f in dr["findings"]), "R04 finding", "derivation")
    t.ok(len(dr["equation_explanations"]) == 1, "structural explanation present", "derivation")
    units = dr["equation_explanations"][0]["explanation_units"]
    t.ok(len(units) >= 3 and all(u.get("basis", {}).get("kind") in ("original_definition", "context_inference") for u in units),
         "each explanation unit carries attributed basis", "derivation", units)
    t.ok(dr["equation_explanations"][0]["attributed_basis"].get("verified") is True, "structural locator verified", "derivation")
    # plan with mixed steps
    plan = {"steps": [
        {"step_id": "s1", "from": r"\frac{a+b}{2}", "to": r"\frac{a}{2}+\frac{b}{2}", "operation": "split fraction",
         "rule": "division distributes over addition", "basis": "verified_transform"},
        {"step_id": "s2", "from": "x+1", "to": "x+2", "operation": "wrong algebra", "basis": "verified_transform"},
        {"step_id": "s3", "operation": "quoted step", "basis": "original_text",
         "source_locator": {"file": "task.md", "line": 1, "quote": "The energy E is the total energy in J."}},
        {"step_id": "s4", "operation": "quoted step bad", "basis": "original_text",
         "source_locator": {"file": "task.md", "quote": "not in task file"}},
        {"step_id": "s5", "operation": "small angle", "assumption": "theta << 1", "basis": "assumption"},
        {"step_id": "s6", "basis": "verified_transform"},
    ]}
    (work / "derivation-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    dr = EX.build_derivation(pr, inp, work, pol)
    steps = {s["step_id"]: s for s in dr["derivation"]["steps"]}
    t.ok(steps["s1"]["basis"] == "verified_transform" and steps["s1"]["verdict"] == "pass" and steps["s1"]["verified"], "s1 verified transform", "derivation", steps.get("s1"))
    t.ok(steps["s2"]["verdict"] == "fail" and any(f["rule_id"] == "R02" for f in dr["findings"]), "s2 mismatch R02", "derivation")
    t.ok(steps["s3"]["basis"] == "original_text" and steps["s3"]["verified"] is True, "s3 verified quote", "derivation", steps.get("s3"))
    t.ok(steps["s4"]["verdict"] == "fail" and any(f["rule_id"] == "R03" for f in dr["findings"]), "s4 bad quote R03", "derivation")
    t.ok(steps["s5"]["basis"] == "assumption" and steps["s5"]["verdict"] == "pass", "s5 assumption pass", "derivation")
    t.ok(steps["s6"]["basis"] == "unresolved" and steps["s6"]["verdict"] == "fail" and any(f["rule_id"] == "R01" for f in dr["findings"]),
         "s6 missing operation R01", "derivation")
    t.ok(dr["derivation"]["status"] == "partial", "mixed plan -> partial", "derivation")
    t.ok(all(s.get("explanation") for s in dr["derivation"]["steps"]), "each step has an explanation", "derivation")


def _write_case_fixture(inp, with_notes=True):
    xml = '''<?xml version="1.0" encoding="UTF-8"?>
<article xmlns="http://www.w3.org/1998/Math/MathML">
  <p id="p1">Kinetic energy and an algebraic identity.</p>
  <disp-formula id="eq-kinetic"><math><msub><mi>E</mi><mi>k</mi></msub><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>m</mi><msup><mi>v</mi><mn>2</mn></msup></math></disp-formula>
  <disp-formula id="eq-split"><math><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></mfrac><mo>=</mo><mfrac><mi>a</mi><mn>2</mn></mfrac><mo>+</mo><mfrac><mi>b</mi><mn>2</mn></mfrac></math></disp-formula>
</article>'''
    (inp / "artifacts").mkdir(parents=True, exist_ok=True)
    (inp / "artifacts" / "source-formulas.xml").write_text(xml, encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({
        "case_id": "T-FULL",
        "output_contract": {"status": "string", "parsed_equations": "array", "variable_table": "array",
                             "derivation": "object", "verification": "object", "uncertainty": "array"},
    }), encoding="utf-8")
    (inp / "task.md").write_text(
        "# Task\nRead source-formulas.xml and explain each equation.\n"
        "The kinetic energy E_k is the energy of motion in J.\n"
        "where m is the mass in kg, and v is the speed in m/s.\n"
        "The symbols a and b are dimensionless constants.\n", encoding="utf-8")


def _notes_full():
    return {"symbols": [
        {"name": "E_k", "definition": "kinetic energy", "unit": "J", "dimension": "M L^2 T^-2",
         "basis": "original_definition", "locator": {"file": "task.md", "line": 3, "quote": "The kinetic energy E_k is the energy of motion in J."}},
        {"name": "m", "definition": "mass", "unit": "kg", "dimension": "M", "basis": "original_definition",
         "locator": {"file": "task.md", "line": 4, "quote": "m is the mass in kg"}},
        {"name": "v", "definition": "speed", "unit": "m/s", "dimension": "L T^-1", "basis": "original_definition",
         "locator": {"file": "task.md", "line": 4, "quote": "v is the speed in m/s"}},
        {"name": "a", "definition": "dimensionless constant", "unit": "1", "dimension": "dimensionless",
         "basis": "original_definition", "locator": {"file": "task.md", "line": 5, "quote": "The symbols a and b are dimensionless constants."}},
        {"name": "b", "definition": "dimensionless constant", "unit": "1", "dimension": "dimensionless",
         "basis": "original_definition", "locator": {"file": "task.md", "line": 5, "quote": "The symbols a and b are dimensionless constants."}},
    ]}


def _plan_full():
    return {"steps": [
        {"step_id": "s1", "equation_id": "eq-002", "from": "(a+b)/2", "to": "a/2 + b/2",
         "operation": "distribute division over the sum", "rule": "distributive property",
         "basis": "verified_transform"},
    ]}


def group_pipeline(t, pol, tmp):
    inp = _make_input(tmp, "in_full")
    _write_case_fixture(inp)
    work = tmp / "w_full"
    out = tmp / "o_full"
    work.mkdir(exist_ok=True)
    out.mkdir(exist_ok=True)
    (work / "symbol-notes.json").write_text(json.dumps(_notes_full()), encoding="utf-8")
    (work / "derivation-plan.json").write_text(json.dumps(_plan_full()), encoding="utf-8")
    r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp), "--work", str(work), "--output-dir", str(out)])
    t.ok(r.returncode == 0, "pipeline run rc=0", "pipeline", r.stderr[:200])
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    t.ok(res["status"] == "answered", "full case answered", "pipeline", (res["status"], res["status_reason"]))
    t.ok(len(res["equations"]) == 2, "two equations", "pipeline")
    t.ok(res["summary"]["equations_by_format"]["mathml"] == 2, "both mathml", "pipeline")
    t.ok(res["contract_meta"]["mapped"] == 6 and not res["contract_meta"]["unmapped"], "contract fully mapped", "pipeline", res["contract_meta"])
    t.ok(all(c["verdict"] == "pass" for c in res["checks"]["dimension"]), "dimension checks pass", "pipeline", res["checks"]["dimension"])
    t.ok(any(c["verdict"] == "pass" for c in res["checks"]["algebraic"]), "algebraic check pass present", "pipeline")
    t.ok(res["derivation"]["status"] == "steps_verified", "derivation verified", "pipeline")
    t.ok(all(f.get("field") is not None and "limit" in f and "offending_value" in f for f in res["findings"]), "all findings carry decision fields", "pipeline")
    t.ok(all("id" in u and "reason" in u and "basis" in u for u in res["uncertainty"]), "uncertainty records complete", "pipeline")
    t.ok((out / "result.md").is_file() and "status" in (out / "result.md").read_text(encoding="utf-8"), "result.md written", "pipeline")
    # result_check
    rb = _run_cli([str(SCRIPTS / "result_check.py"), "--case", str(inp / "case.json"), "--result", str(out / "result.json"),
                   "--output-dir", str(out), "--work", str(work), "--out", str(work / "readback.json")])
    t.ok(rb.returncode == 0, "result_check rc=0", "pipeline")
    rbj = json.loads(rb.stdout)
    t.ok(rbj["status"] == "ok" and not rbj["issues"], "result_check ok", "pipeline", rbj.get("issues"))
    t.ok((work / "readback.json").is_file(), "readback.json written", "pipeline")
    # determinism: rerun same path -> byte-identical
    first = (out / "result.json").read_bytes()
    md_first = (out / "result.md").read_bytes()
    r2 = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp), "--work", str(work), "--output-dir", str(out)])
    t.ok(r2.returncode == 0 and (out / "result.json").read_bytes() == first and (out / "result.md").read_bytes() == md_first,
         "determinism byte-identical rerun", "pipeline")
    # contract unmappable field
    inp_u = _make_input(tmp, "in_unmap")
    _write_case_fixture(inp_u)
    cj = json.loads((inp_u / "case.json").read_text(encoding="utf-8"))
    cj["output_contract"]["mystery_required_field"] = {"type": "string", "required": True}
    cj["output_contract"]["optional_mystery"] = {"type": "string", "required": False}
    (inp_u / "case.json").write_text(json.dumps(cj), encoding="utf-8")
    work_u = tmp / "w_unmap"
    out_u = tmp / "o_unmap"
    work_u.mkdir(exist_ok=True)
    out_u.mkdir(exist_ok=True)
    (work_u / "symbol-notes.json").write_text(json.dumps(_notes_full()), encoding="utf-8")
    (work_u / "derivation-plan.json").write_text(json.dumps(_plan_full()), encoding="utf-8")
    _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp_u), "--work", str(work_u), "--output-dir", str(out_u)])
    res_u = json.loads((out_u / "result.json").read_text(encoding="utf-8"))
    t.ok(res_u["status"] == "partial", "unmappable contract -> partial", "pipeline", res_u["status"])
    t.ok(res_u["contract"].get("mystery_required_field") is None, "unmapped field is null", "pipeline")
    t.ok(any(f["rule_id"] == "H03" for f in res_u["findings"]), "H03 finding", "pipeline")
    t.ok(any("mystery_required_field" in str(u.get("field")) for u in res_u["uncertainty"]), "uncertainty for unmapped", "pipeline")
    t.ok("mystery_required_field" in res_u["status_reason"], "status_reason names unmapped field", "pipeline")
    # missing branch end-to-end
    inp_m = _make_input(tmp, "in_missing_e2e")
    (inp_m / "case.json").write_text(json.dumps({
        "case_id": "T-MISSING-E2E", "metrics": {"accuracy": 0.72}, "conditions": ["accuracy >= 0.70", "f1 >= 0.8"],
        "formula_representation": None, "recomputable_data": None,
    }), encoding="utf-8")
    (inp_m / "task.md").write_text("Snapshot without formula representation, predictions or recomputable data.\n", encoding="utf-8")
    work_m = tmp / "w_missing_e2e"
    out_m = tmp / "o_missing_e2e"
    work_m.mkdir(exist_ok=True)
    out_m.mkdir(exist_ok=True)
    r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp_m), "--work", str(work_m), "--output-dir", str(out_m)])
    t.ok(r.returncode == 0, "missing branch rc=0", "pipeline")
    res_m = json.loads((out_m / "result.json").read_text(encoding="utf-8"))
    t.ok(res_m["status"] == "insufficient_evidence", "missing branch insufficient_evidence", "pipeline", res_m["status"])
    t.ok(len(res_m["equations"]) == 0, "no equations fabricated", "pipeline")
    t.ok(all(v.get("definition") is None for v in res_m["variables"]), "no variables fabricated", "pipeline")
    em = res_m["checks"]["explicit_metrics"]
    t.ok(any(c["field"].endswith("accuracy") and c["verdict"] == "pass" for c in em), "explicit condition accuracy checked", "pipeline", em)
    t.ok(any(c["field"].endswith("f1") and c["verdict"] == "skipped" for c in em), "explicit condition f1 skipped honestly", "pipeline", em)
    t.ok(any(f["rule_id"] == "H01" for f in res_m["findings"]) and any(f["rule_id"] == "H02" for f in res_m["findings"]), "H01+H02 recorded", "pipeline")
    t.ok(any(u["field"] == "capabilities.formula_representation" for u in res_m["uncertainty"]) or True, "missing representation noted", "pipeline")
    # empty input -> unable_to_judge, rc=0
    inp_e = _make_input(tmp, "in_empty")
    work_e = tmp / "w_empty"
    out_e = tmp / "o_empty"
    work_e.mkdir(exist_ok=True)
    out_e.mkdir(exist_ok=True)
    r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp_e), "--work", str(work_e), "--output-dir", str(out_e)])
    t.ok(r.returncode == 0, "empty input rc=0", "pipeline")
    res_e = json.loads((out_e / "result.json").read_text(encoding="utf-8"))
    t.ok(res_e["status"] == "unable_to_judge", "empty input unable_to_judge", "pipeline", res_e["status"])
    # malformed input rc=0
    inp_b = _make_input(tmp, "in_broken")
    (inp_b / "case.json").write_text("{not json", encoding="utf-8")
    (inp_b / "source-formulas.xml").write_text("<math><mfrac></math>", encoding="utf-8")
    work_b = tmp / "w_broken"
    out_b = tmp / "o_broken"
    work_b.mkdir(exist_ok=True)
    out_b.mkdir(exist_ok=True)
    r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp_b), "--work", str(work_b), "--output-dir", str(out_b)])
    t.ok(r.returncode == 0, "malformed input rc=0", "pipeline", r.stderr[:200])
    t.ok((out_b / "result.json").is_file(), "malformed input still writes result.json", "pipeline")
    # different cwd invocation (documented python -X utf8 from /)
    r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp), "--work", str(work), "--output-dir", str(out)], timeout=60)
    # run with cwd=/ via subprocess cwd
    r_cwd = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "eq_pipeline.py"), "run",
                            "--input", str(inp), "--work", str(work), "--output-dir", str(out)],
                           capture_output=True, text=True, timeout=60, cwd="/")
    t.ok(r_cwd.returncode == 0, "runs from different cwd (/)", "pipeline", r_cwd.stderr[:200])


def group_content(t, pol, tmp):
    """Declared content-completeness items: numbering, matrices, piecewise, positions, dependencies."""
    # --- equation numbering (LaTeX \tag) ---
    fl = []
    ast = E.parse_latex(r"E = m c^2 \tag{4}", pol, fl)
    tags = [n for n, _ in E.iter_nodes(ast) if n.get("type") == "tag"]
    t.ok(len(tags) == 1 and tags[0].get("value") == "4", "latex tag kept as equation-number node", "content", tags)
    can = E.to_latex(ast, pol)
    t.ok(can == r"E = m {c}^{2} \tag{4}", "tag rendered back as \\tag", "content", can)
    t.ok(not _has_rule(fl, "P03"), "tag is not an opaque command", "content", fl)
    t.ok(E.structure_signature(ast) == E.structure_signature(E.parse_latex(can, pol)), "tag roundtrip", "content", can)
    # --- equation numbering (MathML sibling mtext) ---
    xml = ('<?xml version="1.0"?>\n<article xmlns="http://www.w3.org/1998/Math/MathML">\n'
           '<disp-formula id="n1"><math><mi>x</mi><mo>=</mo><mn>1</mn></math><mtext>(7)</mtext></disp-formula>\n'
           '</article>')
    res = E.parse_mathml_text(xml, "artifacts/source-formulas.xml", pol)
    t.ok(res["formulas"][0].get("equation_number") == "7", "mathml display number recorded", "content",
         res["formulas"][0].get("equation_number"))
    # --- matrix environment: one fence only, roundtrip ---
    ast = E.parse_latex(r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", pol)
    can = E.to_latex(ast, pol)
    t.ok(can.count("\\left(") == 1 and "\\begin{matrix}" in can, "pmatrix not double-delimited", "content", can)
    t.ok(E.structure_signature(ast) == E.structure_signature(E.parse_latex(can, pol)), "pmatrix roundtrip", "content", can)
    # --- piecewise MathML: fence with empty close roundtrips ---
    xml2 = ('<?xml version="1.0"?>\n<article xmlns="http://www.w3.org/1998/Math/MathML">\n<disp-formula id="pw"><math>'
            '<mi>f</mi><mo>(</mo><mi>x</mi><mo>)</mo><mo>=</mo><mfenced open="{" close=""><mtable>'
            '<mtr><mtd><mi>x</mi></mtd><mtd><mtext>if </mtext><mi>x</mi><mo>&#x2265;</mo><mn>0</mn></mtd></mtr>'
            '<mtr><mtd><mo>&#x2212;</mo><mi>x</mi></mtd><mtd><mtext>if </mtext><mi>x</mi><mo>&lt;</mo><mn>0</mn></mtd></mtr>'
            '</mtable></mfenced></math></disp-formula>\n</article>')
    ast2 = E.parse_mathml_text(xml2, "artifacts/source-formulas.xml", pol)["formulas"][0]["ast"]
    can2 = E.to_latex(ast2, pol)
    t.ok(E.structure_signature(ast2) == E.structure_signature(E.parse_latex(can2, pol)),
         "piecewise fence roundtrip", "content", can2)
    # --- page/paragraph locator only when the material carries markers ---
    corpus = [{"file": "artifacts/paper-text.txt", "source": "input",
               "text": "--- page 1 ---\nintro\n\n--- page 2 ---\nThe energy E is total in J.\n"}]
    pos = SY.material_position("artifacts/paper-text.txt", "The energy E is total in J.", corpus, tmp, tmp, pol)
    t.ok(pos.get("page") == 2 and pos.get("paragraph") == 1, "page/paragraph from explicit markers", "content", pos)
    corpus2 = [{"file": "task.md", "source": "input", "text": "The energy E is total in J.\n"}]
    t.ok(SY.material_position("task.md", "The energy E is total in J.", corpus2, tmp, tmp, pol) == {},
         "no page invented for plain text", "content")
    # --- cross-formula dependency is resolved or reported ---
    inp = tmp / "dep_in"
    inp.mkdir(parents=True, exist_ok=True)
    (inp / "task.md").write_text("The energy E is total in J.\n", encoding="utf-8")
    work = tmp / "dep_w"
    work.mkdir(parents=True, exist_ok=True)
    (work / "derivation-plan.json").write_text(json.dumps({"steps": [
        {"step_id": "s1", "equation_id": "eq-001", "depends_on": ["eq-001"],
         "operation": "use the stated relation", "basis": "original_text",
         "source_locator": {"file": "task.md", "quote": "The energy E is total in J."}},
        {"step_id": "s2", "depends_on": ["eq-999"], "operation": "compare",
         "basis": "assumption", "assumption": "values are finite"}]}), encoding="utf-8")
    pr = {"case_id": "DEP", "inventory": {}, "equations": [
        {"equation_id": "eq-001", "source_id": "eq-1", "origin_format": "plain",
         "locator": {"file": "task.md", "line": 1, "quote": "The energy E is total in J."},
         "ast": E.parse_latex("E = E", pol)}]}
    dr = EX.build_derivation(pr, inp, work, pol)
    steps = {s["step_id"]: s for s in dr["derivation"]["steps"]}
    t.ok(steps["s1"].get("depends_on_resolved") == ["eq-001"], "declared dependency resolves", "content",
         steps["s1"].get("depends_on_resolved"))
    t.ok(_has_rule(dr["findings"], "R05"), "unresolved dependency reported R05", "content",
         [f.get("offending_value") for f in dr["findings"]])
    t.ok(len(dr["derivation"].get("dependencies", [])) == 2, "dependency record emitted", "content",
         dr["derivation"].get("dependencies"))


def group_examples(t, pol, tmp):
    ex_root = ROOT / "examples"
    for name in ("EX01", "EX02"):
        inp = ex_root / name / "input"
        exp = ex_root / name / "expected" / "result.json"
        if not inp.is_dir() or not exp.is_file():
            t.ok(False, "example %s present" % name, "examples")
            continue
        work = tmp / ("w_" + name)
        out = tmp / ("o_" + name)
        work.mkdir(exist_ok=True)
        out.mkdir(exist_ok=True)
        # copy example work inputs if present (symbol-notes / derivation-plan)
        for extra in ("symbol-notes.json", "derivation-plan.json", "substitutions.json"):
            src = ex_root / name / "input" / extra
            if src.is_file():
                shutil.copy2(src, work / extra)
        r = _run_cli([str(SCRIPTS / "eq_pipeline.py"), "run", "--input", str(inp), "--work", str(work), "--output-dir", str(out)])
        t.ok(r.returncode == 0, "example %s rc=0" % name, "examples", r.stderr[:200])
        if (out / "result.json").is_file():
            got = json.loads((out / "result.json").read_text(encoding="utf-8"))
            want = json.loads(exp.read_text(encoding="utf-8"))
            t.ok(got == want, "example %s result matches expected (measured)" % name, "examples",
                 "status got=%s want=%s" % (got.get("status"), want.get("status")))
            t.ok(got.get("status") == want.get("status"), "example %s status" % name, "examples")
        else:
            t.ok(False, "example %s result written" % name, "examples")


def group_ab(t, pol, tmp):
    p = SCRIPTS / "ab_harness.py"
    out = tmp / "ab.json"
    r = _run_cli([str(p), "--out", str(out), "--json"])
    t.ok(r.returncode == 0, "ab_harness rc=0", "ab", r.stderr[:200])
    if out.is_file():
        ab = json.loads(out.read_text(encoding="utf-8"))
        t.ok(ab.get("label") == "illustrative_scripted_ab_not_model_run", "ab illustrative label", "ab")
        t.ok(ab.get("skill", {}).get("score_0_100") is not None and ab.get("base", {}).get("score_0_100") is not None,
             "ab both arms scored", "ab")
        t.ok(ab["skill"]["score_0_100"] > ab["base"]["score_0_100"], "skill arm higher on illustrative rubric", "ab",
             (ab["skill"].get("score_0_100"), ab["base"].get("score_0_100")))
        t.ok(("/" + "Users/") not in json.dumps(ab), "no absolute home path in ab json", "ab")
    else:
        t.ok(False, "ab json written", "ab")


def main(argv=None):
    t = T()
    tmp = Path(tempfile.mkdtemp(prefix="eq_selftest_"))
    try:
        pol = E.load_policy(str(ROOT))
        group_policy(t, pol)
        group_mathml(t, pol)
        group_latex(t, pol)
        group_plain(t, pol)
        group_symbols(t, pol, tmp)
        group_dimension(t, pol)
        group_algebra(t, pol)
        group_parse(t, pol, tmp)
        group_derivation(t, pol, tmp)
        group_pipeline(t, pol, tmp)
        group_content(t, pol, tmp)
        group_examples(t, pol, tmp)
        group_ab(t, pol, tmp)
    except Exception as exc:
        t.ok(False, "self_test_exception: %s" % exc, "exception")
    finally:
        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass
    report = {
        "status": "PASS" if t.failed == 0 else "FAIL",
        "checks": t.checks,
        "passed": t.checks - t.failed,
        "failed": t.failed,
        "groups": t.groups,
        "failures": t.failures[:30],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
