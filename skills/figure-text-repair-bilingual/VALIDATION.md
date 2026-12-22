# VALIDATION — what was actually run on this packaged build

Every number below was measured from the files on disk in this workspace on
2026-12-22 (macOS, Python 3.12.7, Pillow 12.3.0, fontTools 4.63.0). Nothing here is a
platform score: the package has **not** been submitted and never ran on the hidden
official cases.

## Package facts (measured)

| item | measured | limit |
|---|---|---|
| files | 23 (22 hashed in `MANIFEST.txt`, which is not self-listed) | 50 |
| total bytes | 387,676 | 2,000,000 |
| largest file | `scripts/label_relayout.py`, 147,940 B | 500,000 |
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
| fast install pre-check | `python3 outputs/scripts/precheck.py outputs` | **clear**, 10/10 groups, **33.8 ms** (budget 1000 ms) |
| examples vs hand-written expectations | `python3 outputs/examples/run_examples.py --pkg outputs` | **6/6**, 0 mismatches |
| deterministic self-test | `python3 outputs/scripts/self_test.py outputs` | **126/126**, 0 failed, 10.902 s |
| case-shape matrix | `python3 outputs/tests/case_shape_matrix.py outputs` | **30 shapes / 90 assertions**, 0 status mismatches, 0 exceptions |
| independent re-measurement | `python3 outputs/scripts/verify_labels.py --outputs … --original …` | boxes=1, **changed pixels outside target boxes = 0**, required paths all exist |
| resource guard (~3×) | `python3 outputs/scripts/resource_guard.py outputs` | **clear**: 0.58 s wall, **281.4 MiB** peak RSS, 9 targets, 3.02× example pixels, 0 changed pixels outside targets (budget 120 s / 512 MiB) |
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
