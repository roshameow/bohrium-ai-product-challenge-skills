# Validation

All receipts are in `evidence/` (outside the 50-file Skill package). Every
number below is measured from a real run of the shipped commands; exact byte
counts and timings are in the cited receipt files.

## Gates

| gate | command | result | receipt |
|-|-|-|-|
| fast pre-check (<1 s budget) | `python3 outputs/scripts/precheck.py --skill-root outputs --json` | PASS 23/23 (wall time within 1000 ms budget; measured ms in receipt), 49 files | `evidence/precheck.json` |
| deterministic self-test | `python3 outputs/scripts/self_test.py --json` | PASS 135/135 | `evidence/self_test.json` |
| CLI integration suite | `python3 outputs/tests/run_tests.py --json` | PASS 34/34 | `evidence/run_tests.json` |
| 15-shape input matrix | `python3 outputs/tests/case_shape_matrix.py --json` | PASS 235/235 over 15 shapes | `evidence/case_shape_matrix.json` |
| ~3x resource guard | `python3 outputs/scripts/resource_guard.py --json` | PASS: 37 units (target >= 27), wall and peak RSS within published 60 s / 512 MiB limits (measured values in receipt) | `evidence/resource_guard.json` |
| package audit + MANIFEST | `python3 outputs/scripts/validate_package.py --skill-root outputs --json` | PASS: 49 files, 48 manifest entries (bytes in receipt) | `evidence/validate_package.json` |
| platform preflight simulation | `python3 ../../scripts/boer_preflight.py outputs` | PASS precheck simulation | `evidence/preflight.txt` |
| statement gap matrix | `python3 outputs/tests/gap_matrix.py --json --markdown evidence/GAP_TABLE.md` | 22/30 rows closed, 103/103 machine checks pass; open A1,A2,U1,U2,U3,R2,R3,E3 | `evidence/gap_matrix.json`, `evidence/GAP_TABLE.md` |
| illustrative same-input A/B | `python3 outputs/scripts/ab_harness.py --out evidence/ab.json --json` | 19.0 -> 96.66 (delta 77.66, scripted illustrative) | `evidence/ab.json` |
| trace validation | `playground trace validate --trace trace/trace.jsonl` | see receipt | `evidence/trace-validate.json` |
| submission dry-run | `playground submit --challenge-id product-arena-07-865de7e4 --outputs outputs --trace trace/trace.jsonl --bundle-out ... --dry-run` | see receipt | `evidence/dry-run.stdout.txt`, `evidence/dry-run-receipt.json` |

## Measured example results

| example | status | checks | provenance | compile | read-back |
|-|-|-|-|-|-|
| EX01 synthetic valid | `verified_static` | 17/17 pass, 8/8 task requirements met, 1 repair (`define_keywords_command`) | 9/9 units, coverage 1.0, material coverage 1.0 | `toolchain_unavailable`, no PDF claimed | pass 23/23 |
| EX02 synthetic defective | `insufficient_evidence` | 7 pass / 10 review (unclosed itemize auto-closed, repair recorded) | 6/6 units, material coverage 0.6667, unsupported numbers `77.7`, `1` | `toolchain_unavailable`, no PDF claimed | pass 23/23 |

## What was actually exercised

- 135 deterministic unit/integration checks: comment stripping, nested braces,
  BibTeX nested/quoted/bare fields, command parsing, environment/brace/math
  balance, valid/defective/missing/material-only pipelines, provenance auto
  binding, explicit `@source` markers (good and rejected), claims ledger
  (verified and rejected), edit preservation + `--refresh-manuscript`,
  template mismatch and auto-selection (plus `--no-repair`), `\keywords`
  command definition repair, deterministic
  completion of missing abstract/keywords/Conclusion from supplied material
  with idempotent rerun, table structure (row wider than column spec, fixed
  width overflow, `\resizebox` flag), math labels (multiple labels, starred
  env label), task-requirement checklist (unmet -> completed), PDF material
  extraction (text layer and text-less PDF), compile honesty under no
  toolchain, simulated success toolchain (compiled + PDF magic) and simulated
  failure toolchain (primary error class), read-back tamper detection,
  determinism, empty/missing input.
- 15 input shapes (valid, defective, missing-required, JSON materials,
  markdown materials, tex-only, empty dir, missing dir, malformed JSON +
  binary, bad claims, bad marker, long paragraph, template auto-repair, no
  `case.json`, PDF material).
- CLI entry points from a different cwd with `python3 -X utf8 -B`
  (`tests/run_tests.py`).

## Not measured / limits

- No TeX distribution is installed in this workspace: real `pdflatex/xelatex/
  lualatex/latexmk/tectonic` compilation, real package/font error logs and
  cross-distribution reproducibility are unmeasured; engine branches are
  exercised with a synthetic test-double toolchain only.
- No official fixed cases, whiteboards or official scores are present here;
  official-case accuracy and model A/B comparisons are platform-provided.
- PDF extraction was exercised on a synthetic text-layer PDF and a real
  documentation PDF; scanned PDFs and unusual font encodings are reported as
  not-extracted rather than tested for OCR (no OCR exists).
- Efficiency gain on real tasks is not measured and not claimed.
- The A/B in `evidence/ab.json` is a deterministic scripted comparison on
  synthetic fixtures, not a language-model run and not an official score.
