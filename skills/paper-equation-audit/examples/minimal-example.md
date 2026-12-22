# Minimal illustrative example

> **ILLUSTRATIVE ONLY.** The input, note and output below are author-made synthetic, not an organiser
> case and not an official answer. It exists to show the interface and the full workflow.

## Input (`EX01/input`, synthetic)

`artifacts/source-formulas.xml` (excerpt — MathML with source id):

```xml
<disp-formula id="eq-kinetic"><math>
  <msub><mi>E</mi><mi>k</mi></msub><mo>=</mo>
  <mfrac><mn>1</mn><mn>2</mn></mfrac><mi>m</mi><msup><mi>v</mi><mn>2</mn></msup>
</math></disp-formula>
```

`task.md` (excerpt):

```text
The kinetic energy E_k is the energy of motion in J.
where m is the mass in kg, and v is the speed in m/s.
```

`symbol-notes.json` (excerpt, Agent-authored with a verbatim quote locator):

```json
{"symbols": [
  {"name": "E_k", "definition": "kinetic energy", "unit": "J", "dimension": "M L^2 T^-2",
   "basis": "original_definition",
   "locator": {"file": "task.md", "line": 4,
               "quote": "The kinetic energy E_k is the energy of motion in J."}}
]}
```

## Invocation

```bash
mkdir -p /app/work /app/output
cp sample/symbol-notes.json /app/work/symbol-notes.json
cp sample/derivation-plan.json /app/work/derivation-plan.json
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py run \
  --input /input --work /app/work --output-dir /app/output
python3 -X utf8 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json
```

## Illustrative output (measured from `examples/EX01/expected/result.json`)

```json
{
  "schema": "paper-equation-audit/result-v1",
  "case_id": "EX01-ILLUSTRATIVE",
  "status": "answered",
  "summary": {
    "equations_parsed": 2,
    "equations_by_format": {"mathml": 2, "latex": 0, "plain": 0},
    "parse_failures": 0,
    "symbols_total": 5,
    "unresolved_symbols": 0,
    "dimension_checks": {"pass": 2, "fail": 0, "skipped": 0},
    "algebraic_checks": {"pass": 1, "fail": 0, "skipped": 1},
    "derivation_status": "steps_verified"
  },
  "equations": [
    {"equation_id": "eq-001", "source_id": "eq-kinetic", "origin_format": "mathml",
     "locator": {"file": "artifacts/source-formulas.xml", "line": 4, "xpath": "...", "quote": "<disp-formula id=\"eq-kinetic\">"},
     "canonical_latex": "{E}_{k} = \\frac{1}{2} m {v}^{2}",
     "checks": {"roundtrip": {"verdict": "pass", "offending_value": null, "limit": "roundtrip_structural_identity"}}}
  ],
  "variables": [
    {"name": "E_k", "definition": "kinetic energy", "unit": "J", "dimension": "M L^2 T^-2",
     "basis": "original_definition", "verified": true,
     "locator": {"file": "task.md", "line": 4, "quote": "The kinetic energy E_k is the energy of motion in J.", "verified": true}}
  ],
  "derivation": {"status": "steps_verified",
                 "steps": [{"step_id": "s1", "basis": "verified_transform", "verdict": "pass",
                            "from_latex": "(a+b)/2", "to_latex": "a/2 + b/2"}]},
  "contract": {"status": "answered", "parsed_equations": [...], "variable_table": [...],
               "derivation": {...}, "verification": {...}, "uncertainty": [...], "case_id": "EX01-ILLUSTRATIVE"}
}
```

Field notes: `status` is one of the four declared statuses; `contract` carries every field declared
in `case.json#output_contract` (unmappable required fields would be `null` + `H03` + uncertainty);
every finding/check has `{field, offending_value, limit}`; unresolved symbols keep `null` fields and
an uncertainty entry. The full measured output (including all checks and findings) is in
`EX01/expected/result.json`.
