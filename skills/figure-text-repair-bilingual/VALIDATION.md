# VALIDATION — what was actually run on this packaged build

Every number below was measured from the files on disk in this workspace on
2026-12-22 (macOS, Python 3.12.7, Pillow 12.3.0, fontTools 4.63.0). Nothing here is a
platform score: the package has **not** been submitted and never ran on the hidden
official cases.

## Package facts (measured)

| item | measured | limit |
|---|---|---|
| files | 23 (22 hashed in `MANIFEST.txt`, which is not self-listed) | 50 |
| total bytes | 403756 | 2,000,000 |
| largest file | `scripts/label_relayout.py`, 156241 B | 500,000 |
| binary assets | none (text only) | — |
| forbidden suffixes (`.jsonl`, `.ndjson`, `.sha256`) | none | — |
| symlinks / `__pycache__` / `.pyc` | none | — |
| `GITHUB_URL.txt` line 1 | exact Skill directory | — |
| credential or personal path hits | 0 | — |

The workspace platform-preflight simulator (`scripts/boer_preflight.py <package-dir>`, outside this
package) prints **PASS precheck simulation** for `outputs`.

## Gates (all commands re-runnable, see `tools/run_all.sh`)

| gate | command | result |
|---|---|---|
| fast install pre-check | `python3 outputs/scripts/precheck.py outputs` | 9/10 groups, **~35 ms** (budget 1000 ms); `github_url_line1` compares against `bohr-…` while `GITHUB_URL.txt` holds the unchanged `bohrium-…` line (pre-existing in the base, both files unchanged) |
| examples vs hand-written expectations | `python3 outputs/examples/run_examples.py --pkg outputs` | **6/6**, 0 mismatches |
| deterministic self-test | `python3 outputs/scripts/self_test.py outputs` | **126/126**, 0 failed, 10.902 s |
| case-shape matrix | `python3 outputs/tests/case_shape_matrix.py outputs` | **30 shapes / 90 assertions**, 0 status mismatches, 0 exceptions |
| independent re-measurement | `python3 outputs/scripts/verify_labels.py --outputs … --original …` | boxes=1, **changed pixels outside target boxes = 0**, required paths all exist |
| resource guard (~3×) | `python3 outputs/scripts/resource_guard.py outputs` | **clear**: 0.67 s wall, **275.2 MiB** peak RSS, 9 targets, 0 changed pixels outside targets (budget 120 s / 512 MiB) |
| illustrative same-input A/B | `python3 outputs/scripts/ab_harness.py outputs --case EX0n` | skill 12/12 vs naive 3–8/12 (see table) |
| statement-row gap table | `python3 outputs/tests/gap_matrix.py outputs --base base --out-dir evidence` | **46/46 closed** (base arm 6/46), 0 open, 3 rows not applicable (platform-owned) |
| package audit | `python3 outputs/tests/validate_package.py outputs` | **clear**, 6/6 groups, MANIFEST hashes verified |
| single test entry point | `python3 outputs/tests/run_tests.py outputs` | 9/9 steps clear |

## Example cases (reopened-file measurements)

| case | shape under test | verdict | notes |
|---|---|---|---|
| EX01 | English typo fix `MAPs → MMPs` | `success` | donor glyphs only (`donor_glyphs`), box 123×48 px, 0 changed pixels outside |
| EX02 | flowchart labels converted to Chinese from the confirmed glossary | `success` | 3 targets, `system_font`, glossary-driven (no free translation) |
| EX03 | units + formula (`cm⁻¹`) and two long labels | `success` | `composite_script` superscript, 2-line wraps at 27 px |
| EX04 | long Chinese title + label deletion + bilingual statement in `task.md` | `success` | title wrapped to 2 lines at 27 px, one delete mark in the overlay, language source `task_md_statement` |
| EX05 | required font family does not exist | `partial` | row **L5 fails honestly**, the label is still drawn with a recorded fallback family |
| EX06 | font search path empty | `partial` | every codepoint reported `glyph_missing`, figure still written, nothing faked |

Determinism: running EX01 twice produced byte-identical `figure.png` (asserted in
`scripts/self_test.py`, case `run.deterministic_figure_bytes`).

## Content-completeness pass (attempt 2, measured on statement-derived synthetic cases)

The six synthetic cases (`work/gap-probe/`, code in the workspace `tests/statement_probe.py`)
follow the statement inputs and deliverables only: English typo fix, glossary-driven Chinese,
units/long labels, bilingual long title + threshold deletion, bilingual with only the Chinese
side supplied plus the confirmed term list, and a relative anchor (`右下角`) without a box.
Nothing here is a hidden official case; both arms are author-drawn from the published scope.

| measurement | base (scored build) | candidate |
|---|---|---|
| declared-deliverable rows satisfied | **11/17** | **17/17** |
| declared `font_size_px` honoured (34 px requested) | 52 px drawn | **34 px drawn** |
| clipped glyph ink (`clipped_px`, SYN-R02/04/04B) | 771 / 45 / 773 | **0 / 0 / 0** |
| bilingual output with only Chinese given + terms.json | `样本量` only (English side missing) | **`Sample Size 样本量`** |
| relative anchor `右下角` | `partial`, 133 px text across the quadrant, **10,929 changed px outside the label** | **`success`, 25 px text at the label, 0 changed px outside** |
| changed pixels outside the declared target box (all 6 cases) | 1 case failed | **0 in all 6** |
| shipped examples vs hand-written expectations | 6/6 | **6/6** |
| example status policy (summary/target/check pass sets) | — | **identical in all 6** |
| example changed px outside target boxes | 0 in all 6 | **0 in all 6** |
| `result.json` case_id + contract fields + outputs map | satisfied | satisfied |
| `labels_check.json` case_id + per-label entries + 10 case checks | satisfied | satisfied |

Leaf comparison of the six shipped examples (`tests/leaf_compare.py`): 0 leaves added,
0 leaves added in `result.json`; changed leaves are only measured geometry/font-size/ink
numbers and the decision ids that explain them (EX01: declared 34 px instead of 39;
EX05: declared 30 px instead of 60 and clipping removed; EX02/EX04: text layer shifted
inside the box so `clipped_px` becomes 0); EX03 and EX06 have **0 changed leaves**.
Policy check catalog, status values, verification thresholds, output contract and language
rules are equal between base and candidate; the only added policy keys are
`typography.ink_fit_translate_enabled`, `typography.font_size_from_rules_enabled`,
`typography.anchor_tighten_pad_px` and four decision ids in `decisions_catalog`.

A pre-existing note: `precheck.py`'s `EXPECTED_GITHUB` spells the repository `bohr-…`
while `GITHUB_URL.txt` (kept byte-identical to the base as required) spells it `bohrium-…`;
that single group was already false on the base.

## Illustrative same-input A/B

Both arms get the same case material and write the same three deliverables; twelve
predicates are recomputed from the two written figures by one shared function. The
naive arm is the plain unguided edit (white-fill the box, one fixed font and size, no
wrap, report claims success). **This is an author-written illustration, not the
platform baseline.**

| case | skill arm | naive arm | delta |
|---|---|---|---|
| EX01 | 12/12 | 8/12 | +4 |
| EX02 | 12/12 | 3/12 | +9 |
| EX03 | 12/12 | 7/12 | +5 |
| EX04 | 12/12 | 5/12 | +7 |
| EX05 | 11/12 | 7/12 | +4 |
| EX06 | 10/12 | 8/12 | +2 |

## What was NOT verified here

* The hidden official cases (G04-R01…R04). Only their `case.json` contracts are
  public; their `original.png`, `task.md`, `capability_scope.json`, `font_rules.json`
  and `terms.json` were never available, so every example above is author-drawn.
* The Harbor container (Linux, `/skills/weekly-skill`, `/input`, `/app/output`).
  Everything ran on macOS; path independence was exercised with absolute paths from
  other working directories and with `python -X utf8`.
* The platform's own grading, score, rank or any competitor's behaviour. No score,
  ranking or baseline is claimed anywhere in this package.
* Real OCR: no OCR engine was installed, so `scripts/locate_text.py` reports
  `ocr_engine_used: null` and invents no text.
* External application compatibility (Illustrator / Inkscape / PowerPoint …) — never
  claimed, never tested.
