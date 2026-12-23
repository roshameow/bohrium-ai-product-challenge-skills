# Examples (author-made synthetic — ILLUSTRATIVE ONLY)

Every example in this directory is **author-made synthetic** (`illustrative`), written to show the
interface and the complete workflow. **They are NOT organiser cases, NOT official answers and NOT
formal test results.** The organiser's three fixed cases are provided by the platform at run time
under `/input`; nothing here pretends to be one of them.

| Path | What it shows |
|---|---|
| `minimal-example.md` | one input, one invocation, one illustrative output with field-by-field explanation |
| `EX01/input/` | synthetic MathML case: `artifacts/source-formulas.txt` (+ `publisher-source.txt` copy), `case.json` with `output_contract`, `task.md` with symbol sentences, sample Agent-authored `symbol-notes.json` and `derivation-plan.json` |
| `EX01/expected/result.json` | **measured** output of `eq_pipeline.py run` on `EX01/input` (`status=answered`) |
| `EX01/illustrative/ab.json` | **illustrative scripted** same-input A/B (naive baseline vs Skill pipeline), measured from both artifacts — not a model run, not an official score |
| `EX02/input/` | synthetic **missing branch**: no formula representation, no recomputable data, only explicit metrics and conditions |
| `EX02/expected/result.json` | **measured** output on `EX02/input` (`status=insufficient_evidence`, 0 equations, conditions checked, unknown not filled with 0) |

`EX01/input/symbol-notes.json` and `EX01/input/derivation-plan.json` are sample Agent-authored
declarations (in a real run the Agent writes them to `/app/work/` after reading `/input`). They are
kept under `input/` here so the example is self-contained; `scripts/ab_harness.py` copies them into
a temporary work directory before running.

Reproduce an example (from any cwd):

```bash
work=$(mktemp -d)
cp examples/EX01/input/symbol-notes.json examples/EX01/input/derivation-plan.json "$work"/
python3 -X utf8 scripts/eq_pipeline.py run \
  --input examples/EX01/input --work "$work" --output-dir "$work/out"
# "$work/out/result.json" matches examples/EX01/expected/result.json
```

Re-run the illustrative A/B:

```bash
python3 -X utf8 scripts/ab_harness.py
```
