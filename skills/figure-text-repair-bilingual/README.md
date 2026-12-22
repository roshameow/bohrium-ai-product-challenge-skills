# figure-text-repair-bilingual — install, invocation and reuse

A Skill for correcting text labels in scientific figures and laying them out in
Chinese, English or bilingual form, without touching anything else in the figure.

## Install

Copy the package directory to `/skills/weekly-skill` (the platform mount point) or
anywhere else; nothing outside the package is needed. Runtime dependencies:

| dependency | role | when missing |
|---|---|---|
| Python 3 (tested 3.12) | runtime | — |
| Pillow | reading the figure, drawing, measuring | the run reports `partial` with the real reason and still writes `labels_check.json` / `result.json` |
| `fontTools` (optional) | exact cmap coverage per font file | the engine falls back to rendering a probe glyph and comparing it to the replacement glyph |
| any `.ttf/.otf/.ttc` on the host | real glyphs | every codepoint is reported `glyph_missing`; nothing is faked |

No network access, no credentials, no paid model, no image-generation service.

## Invocation

```bash
# documented runtime path, absolute, independent of the current directory
python3 /skills/weekly-skill/scripts/label_relayout.py \
    --case /input/case.json --input-dir /input --output-dir /app/output

# identical, through the package-root forwarder
python3 /skills/weekly-skill/relayout.py --case /input/case.json --input-dir /input --output-dir /app/output

# UTF-8 forced, from an arbitrary working directory
cd /app/work && python3 -X utf8 /skills/weekly-skill/relayout.py --case /input/case.json
```

`--targets <file>` points at an agent-declared targets file, `--policy <file>`
overrides the policy (used by the shipped examples), `--exit-code-on-diagnostics`
is the only opt-in non-zero exit code.

## Inputs

`/input/case.json` (required), `/input/task.md`, `/input/capability_scope.json`,
`/input/font_rules.json`, `/input/terms.json` (all optional but read when present),
`/input/original.png`, and an optional `targets.json` written from the published
schema. A numeric `font_size` / `font_size_px` in `font_rules.json` is honoured as
the starting size of the replacement label; when the required language is bilingual
and the supplied text carries only one side, the confirmed term list supplies the
other side; a relative anchor (`右下角`) is tightened to the original label's own ink
row when the original text is supplied. Every accepted field alias, value alias and
box shape is published in `resources/typography-policy.json` and explained in
`resources/labels-check-schema.md`.

## Outputs

`figure.png` (or the name in the case contract), `labels_check.json`,
`result.json`, and `diagnostics/` with the editable SVG overlay, the mapping, a
human-readable report and per-label before/after crops.

## Self-check (in this order, each under one second unless noted)

```bash
python3 scripts/precheck.py .              # install pre-check + policy mirror drift
python3 examples/run_examples.py --pkg .   # six example cases vs hand-written expectations
python3 scripts/self_test.py .             # deterministic behavioural self-test (~11 s)
python3 tests/case_shape_matrix.py .       # 30 input shapes, 90 assertions
python3 scripts/verify_labels.py --outputs <out> --original <original.png>
python3 scripts/resource_guard.py .        # ~3x example: wall time and peak RSS
python3 scripts/ab_harness.py . --case EX02   # illustrative same-input A/B
python3 tests/gap_matrix.py . --out-dir evidence --base ../base
python3 tests/validate_package.py .        # MANIFEST hashes and package hygiene
python3 tests/run_tests.py .               # all of the above, evidence to JSON
```

## Reuse on a new case

1. Read `task.md` and look at `original.png` yourself.
2. If the label positions are only described in prose, run
   `scripts/locate_text.py --image <png> --targets-out /app/work/candidates.json`
   and pick the real boxes.
3. Write `/app/work/targets.json` (`resources/labels-check-schema.md` §1).
4. Run the engine. Read `labels_check.json`: each row says required, measured,
   method and basis.
5. If a row failed, the `uncertainties` list says what to fix (a missing box, a
   missing font family, a label that cannot fit).

## Limits

English/Chinese scientific labels only; the Skill never decides a scientific
translation (it uses the confirmed glossary), never shortens a label by deleting a
scientific qualifier, and never switches the language version because the request
was written in another language. Editable-text preservation is provided as an SVG
overlay plus a mapping, not as a reconstructed vector figure. The original figure
is treated as a raster: colour, strokes and structure are preserved by pixel
identity, not redrawn.
