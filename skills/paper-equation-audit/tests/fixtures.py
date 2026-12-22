#!/usr/bin/env python3
"""fixtures.py - synthetic input builders for the case-shape matrix.

All inputs created here are author-made synthetic shapes; they are NOT
organiser cases.  Pure standard library.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

MATHML_NS = "http://www.w3.org/1998/Math/MathML"

SIMPLE_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<article xmlns="http://www.w3.org/1998/Math/MathML">
  <p id="p1">Synthetic formulas.</p>
  <disp-formula id="eq-kinetic"><math><msub><mi>E</mi><mi>k</mi></msub><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>m</mi><msup><mi>v</mi><mn>2</mn></msup></math></disp-formula>
  <disp-formula id="eq-split"><math><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></mfrac><mo>=</mo><mfrac><mi>a</mi><mn>2</mn></mfrac><mo>+</mo><mfrac><mi>b</mi><mn>2</mn></mfrac></math></disp-formula>
</article>
'''

COMPLEX_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<article xmlns="http://www.w3.org/1998/Math/MathML">
  <disp-formula id="eq-complex"><math>
    <msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup><mo>+</mo>
    <msqrt><mrow><mi>&#945;</mi><mo>+</mo><mi>&#946;</mi></mrow></msqrt><mo>+</mo>
    <mfenced open="(" close=")"><mi>p</mi><mi>q</mi></mfenced><mo>+</mo>
    <mtable><mtr><mtd><mi>r</mi></mtd><mtd><mi>s</mi></mtd></mtr></mtable>
    <mtext> total</mtext>
  </math></disp-formula>
</article>
'''

FULL_NOTES = {"symbols": [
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

FULL_TASK = """# Synthetic task (artist-made fixture, not an organiser case)

Read artifacts/source-formulas.xml and explain each equation.
The kinetic energy E_k is the energy of motion in J.
where m is the mass in kg, and v is the speed in m/s.
The symbols a and b are dimensionless constants.
"""

FULL_PLAN = {"steps": [
    {"step_id": "s1", "equation_id": "eq-split", "from": "(a+b)/2", "to": "a/2 + b/2",
     "operation": "distribute division over the sum", "rule": "distributive property",
     "basis": "verified_transform"}
]}


def _dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_full_case(root, case_id="SHAPE-FULL", contract=None):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    (inp / "artifacts").mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "artifacts" / "source-formulas.xml").write_text(SIMPLE_XML, encoding="utf-8")
    (inp / "artifacts" / "publisher-source.xml").write_text(SIMPLE_XML, encoding="utf-8")
    (inp / "task.md").write_text(FULL_TASK, encoding="utf-8")
    c = {"case_id": case_id,
         "output_contract": contract if contract is not None else {
             "status": {"type": "string", "required": True},
             "parsed_equations": {"type": "array", "required": True},
             "variable_table": {"type": "array", "required": True},
             "derivation": {"type": "object", "required": True},
             "verification": {"type": "object", "required": True},
             "uncertainty": {"type": "array", "required": True},
         }}
    _dump(inp / "case.json", c)
    _dump(work / "symbol-notes.json", FULL_NOTES)
    _dump(work / "derivation-plan.json", FULL_PLAN)
    return inp, work, out


def write_missing_case(root, with_metrics=True):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    c = {"case_id": "SHAPE-MISSING", "formula_representation": None, "recomputable_data": None}
    if with_metrics:
        c["metrics"] = {"accuracy": 0.72, "macro_f1": 0.61}
        c["conditions"] = ["accuracy >= 0.70", "macro_f1 >= 0.68"]
    _dump(inp / "case.json", c)
    task_text = ("This synthetic snapshot has no formula representation, no per-item predictions and no recomputable raw data.\n")
    if with_metrics:
        task_text += "Reported condition: accuracy >= 0.70 and macro_f1 >= 0.68.\n"
    (inp / "task.md").write_text(task_text, encoding="utf-8")
    return inp, work, out


def write_complex_mathml_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "source-formulas.xml").write_text(COMPLEX_XML, encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-COMPLEX"})
    (inp / "task.md").write_text("Complex synthetic formula.\n", encoding="utf-8")
    return inp, work, out


def write_latex_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "task.md").write_text(
        "Inline $E = m c^2$ and display $$\\frac{a+b}{2} = \\frac{a}{2} + \\frac{b}{2}$$ formulas.\n",
        encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-LATEX"})
    return inp, work, out


def write_plain_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "task.md").write_text("E = m c^2\nF = m a\nx = v t\n", encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-PLAIN"})
    return inp, work, out


def write_unicode_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "task.md").write_text("\u03b1 \u2212 \u03b2 = \u03b3\nx^2 + y^2 = r^2\n", encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-UNICODE"})
    return inp, work, out


def write_malformed_xml_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "source-formulas.xml").write_text("<math><mfrac><mi>x</mi></math>", encoding="utf-8")
    (inp / "task.md").write_text("Fallback inline formula $a = b + c$ survives malformed XML.\n", encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-MALFORMED"})
    return inp, work, out


def write_empty_case(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    return inp, work, out


def write_missing_case_json(root):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (inp / "source-formulas.xml").write_text(SIMPLE_XML, encoding="utf-8")
    (inp / "task.md").write_text("No case.json was supplied.\n", encoding="utf-8")
    return inp, work, out


def write_bad_quote_notes_case(root):
    inp, work, out = write_full_case(root, case_id="SHAPE-BADNOTES")
    notes = json.loads(json.dumps(FULL_NOTES))
    notes["symbols"][0]["locator"]["quote"] = "this quote is not present in task.md"
    _dump(work / "symbol-notes.json", notes)
    return inp, work, out


def write_bad_derivation_case(root):
    inp, work, out = write_full_case(root, case_id="SHAPE-BADDERIV")
    plan = {"steps": [
        {"step_id": "s1", "from": "x + 1", "to": "x + 2", "operation": "wrong algebra", "basis": "verified_transform"},
        {"step_id": "s2", "operation": "quoted step", "basis": "original_text",
         "source_locator": {"file": "task.md", "quote": "not present in task"}},
        {"step_id": "s3", "operation": "small angle", "assumption": "theta << 1", "basis": "assumption"},
    ]}
    _dump(work / "derivation-plan.json", plan)
    return inp, work, out


def write_substitution_case(root, values=None):
    inp, work, out = write_full_case(root, case_id="SHAPE-SUBST")
    # kinetic equation only; symbol units are in notes
    _dump(work / "substitutions.json", values if values is not None else {"m": 2.0, "v": 3.0, "E_k": 9.0})
    return inp, work, out


def write_many_equations_case(root, count=12):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    inp.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<article xmlns="http://www.w3.org/1998/Math/MathML">']
    notes = []
    for i in range(1, count + 1):
        parts.append('<disp-formula id="eq-%d"><math><msub><mi>x</mi><mn>%d</mn></msub><mo>=</mo><mfrac><mi>a</mi><mn>%d</mn></mfrac><mo>+</mo><msqrt><mi>b</mi></msqrt></math></disp-formula>' % (i, i, i))
        notes.append({"name": "x_%d" % i, "definition": "value %d" % i, "unit": "1", "dimension": "dimensionless",
                      "basis": "common_sense_supplement", "note": "synthetic many-equations fixture"})
    parts.append("</article>")
    (inp / "source-formulas.xml").write_text("\n".join(parts), encoding="utf-8")
    _dump(inp / "case.json", {"case_id": "SHAPE-MANY", "output_contract": {"status": "string", "parsed_equations": "array"}})
    (inp / "task.md").write_text("Many synthetic formulas.\n", encoding="utf-8")
    notes.append({"name": "a", "definition": "constant", "unit": "1", "dimension": "dimensionless",
                  "basis": "common_sense_supplement", "note": "fixture"})
    notes.append({"name": "b", "definition": "scalar", "unit": "1", "dimension": "dimensionless",
                  "basis": "common_sense_supplement", "note": "fixture"})
    _dump(work / "symbol-notes.json", {"symbols": notes})
    return inp, work, out
