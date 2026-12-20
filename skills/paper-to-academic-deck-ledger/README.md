# paper-to-academic-deck-ledger — install, usage, limits, self-check

One line: turn **one paper + one template** into a **reviewable academic presentation** —
a page-level plan whose every claim is locatable, a figure/table migration record, speaker
notes separate from the page text, an editable template-native deck, and real rendered
previews; what the paper does *not* support becomes a graded abstention, not an invented bullet.

## 1. Environment and installation

| item | value |
|---|---|
| dependencies | Python 3.9+, **standard library only** (no python-pptx / lxml / reportlab / numpy) |
| optional host tools | poppler `pdftotext` + `pdftoppm` (figure regions, text extraction), LibreOffice/`soffice` or Keynote (fidelity render), Pillow (preview raster + blankness check) |
| install | copy the whole package to `/skills/weekly-skill/` (the platform mounts it there); no pip, no build |
| entry | `/skills/weekly-skill/SKILL.md` (also `/app/submission/SKILL.md` in the submission pack) |
| determinism | the same input yields byte-identical `slide-plan.json`, `evidence-map.json` and `result.json` |
| budget | 64 model requests / 900 s / 16384 response tokens per case; this package's scripts together run in ≪ 1 s |
| runtime artifacts | binary outputs (PPTX/PDF/PNG) live under `/app/output`, are retained independently of the final JSON, and are never shipped in the text-only pack |

Install self-check (fast, diagnostic, never refuses):

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json
```

## 2. Minimal call flow

```bash
export PATH=/opt/homebrew/bin:$PATH
mkdir -p /app/work /app/output
S=/skills/weekly-skill/scripts

python3 $S/ingest.py   --input /input --work /app/work --output /app/output   # + early partial result.json
python3 $S/plan.py     --work /app/work --output /app/output                  # page-level plan
python3 $S/figures.py  --work /app/work --output /app/output                  # figure/table regions
python3 $S/check.py    --work /app/work --output /app/output --stage plan
python3 $S/build.py    --work /app/work --output /app/output                  # editable PPTX
python3 $S/render.py   --work /app/work --output /app/output                  # PDF + PNG per slide
python3 $S/check.py    --work /app/work --output /app/output --stage bundle
python3 $S/result.py finalize --work /app/work --output /app/output --case /input/case.json
python3 $S/result.py readback  --work /app/work --output /app/output --case /input/case.json
```

Each CLI has `-h`. Pass `--plan <file>` to `plan.py` to normalise an agent-authored plan.

## 3. Inputs / outputs

**Inputs**: `/input/case.json` (contains `case_id`, the materials, the constraints and
optionally `output_contract`), `/input/task.md`, and every file they name — a paper PDF or
markdown/text, a master/layout `.pptx` template, optionally a starting deck.

**Outputs** (`/app/output/`): `result.json` (contract-shaped), `presentation.pptx`,
`presentation.pdf`, `previews/slide-XX.png`, `slide-plan.json`, `evidence-map.json`,
`page-gold-standard.json`, `figure-migration.json`, `speaker-notes.json`,
`fidelity-audit.json`, `source-index.json`, `deck-inventory.json`, `paper-index.json`,
`case-profile.json`, `validation-report.json`, `render-manifest.json`, `deck-build.json`,
`figure-assets.json`, `contract-status.json`.

Full field semantics: `SKILL.md` §3. Decision protocol: `resources/deck-protocol.md`.
Taxonomy: `resources/slide-type-taxonomy.md`. Figures: `resources/figure-migration-guide.md`.

## 4. Key methods

1. **Inventory first.** Every input is hashed with its role; a PDF without a text layer is
   marked `requires_ocr`, an encrypted PDF `pdf_encrypted`; nothing is inferred from a name.
2. **Plan before delivery.** One claim per page, bullets shortened at clause boundaries, a
   locator + verbatim slice per claim, notes split into explain / transition / caveat.
3. **Independent slice re-verification.** `check.py` re-opens the source and relocates each
   slice inside the cited scope; moved/missing slices cap the row at review.
4. **Numeric and figure fidelity.** Numbers must live in the cited slice or the extracted
   index; schematics can never carry a quantitative claim.
5. **Template-native compilation.** Real masters/layouts/themes/notes-master kept byte-identical;
   every page created from a real layout; explicit theme fonts and sizes.
6. **Render record.** Backend + commands + hashes + parity + declared limits.
7. **Graded abstention.** Absence is recorded with the probes searched, never filled in.

## 5. Limits (honest)

- Keyword/regex probes are CJK/English oriented; unusual wording abstains instead of guessing.
- Figure regions need poppler; without it the run records `not_extractable` and abstains.
- The overflow estimator is deterministic arithmetic — risk flagging, not a text-shaping engine.
- Technical self-check does not certify science; `page-gold-standard.json` + `evidence-map.json`
  are the review surface.
- The built-in preview is a plan-model render, not a fidelity render; the office renderer is
  used whenever available.
- Package limits: ≤ 50 UTF-8 text files, ≤ 2 000 000 bytes total, ≤ 500 000 bytes per file, no
  symlinks, no `.jsonl` / `.ndjson` / `.sha256`.

## 6. Failure handling (recorded, never refused)

| condition | handling |
|---|---|
| no text layer / encrypted PDF | `requires_ocr` / `pdf_encrypted`; page index empty; abstention rows |
| material declared but absent | path recorded; rows `not_checked`; run `partial` |
| figure region not extractable | `not_extractable` + abstention; id and locator stay, no substitute image |
| template missing/corrupt | generated 16:9 template; `template_constraint=not_applicable` with the reason |
| layout/placeholder shortage | closest real layout; native text boxes in the safe area; decision logged |
| overflow | `overflow_ratio` advisory with basis; shorten/relayout/add page, never shrink below 14 pt |
| renderer missing | built-in preview or declared limitation; PPTX retained; `partial` recorded |
| contract field unmapped | listed in `contract-status.json.missing_required`; run `partial`, nothing invented |

## 7. Reuse

- `resources/deck-policy.json` is the single constant source — fork it to change any threshold.
- `resources/slide-type-taxonomy.md` + `generated-template.json` are directly reusable for
  another paper-to-deck task; `resources/figure-migration-guide.md` documents the object-kind
  discipline for any figure-heavy deck.
- `examples/example-case/EX01…EX03/` are **synthetic**, labelled illustrative fixtures — never
  official cases and never official answers. They show the input shape, the call sequence, a
  golden plan and two arms (baseline vs skill) for the same-input A/B.
- `scripts/ab_harness.py` re-computes the A/B totals from the stored arms using the statement's
  published sub-weights.

## 8. Self-check commands

```bash
python3 scripts/precheck.py                 # install diagnostics, < 1 s, exit 0
python3 scripts/self_test.py                # deterministic behaviour suite
python3 scripts/resource_guard.py           # ~3x example resource guard
python3 scripts/ab_harness.py --a <A.json> --b <B.json>
python3 tests/run_tests.py                  # package behaviour tests
python3 tests/gap_matrix.py                 # statement row → closure matrix
python3 tests/validate_package.py           # package audit + MANIFEST hashes
```

All of them exit 0. `FAIL`/`review` is a diagnosis for the operator, never a refusal of a valid
input, and never a substitute for a scientific judgement.
