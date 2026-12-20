# VALIDATION — checks actually run, with the raw numbers

Everything below was executed in this workspace on 2026-12-20 (+08:00) on macOS with Python
3.12, standard library only (no python-pptx/lxml/reportlab used by the package). Re-run any
line; the receipts live in the work directory's `evidence/` (not shipped in `outputs/`).

## 1. Install self-check (in-package, < 1 s)

```bash
python3 outputs/scripts/precheck.py --json
```

- Result: **PASS**, **13 checks**, `elapsed_ms ≈ 62` (budget `precheck_time_budget_ms` = 1000).
- Covers: SKILL.md frontmatter (name/description, and name == policy `skill_name`);
  required files present; policy loads and is the single constant source; **every enforced
  threshold / slide type / six-element key / abstention grade / evidence kind / verification
  state / figure kind / rule id / deck grade is published in SKILL.md**; **no script can exit
  nonzero and none declares `--strict`** (AST audit of every CLI); every CLI has a `__main__`
  guard and a documented zero-exit path; package hygiene (≤ 50 UTF-8 text files, ≤ 500 KB per
  file, ≤ 2 MB total, no symlink, no `.jsonl`/`.ndjson`/`.sha256`, no `__pycache__`, no home
  paths); MANIFEST SHA-256 all hit; example outputs labelled illustrative/synthetic.

## 2. Behaviour self-test suite

```bash
python3 outputs/scripts/self_test.py
```

- Result: **142/142 PASS** in ≈ 0.7 s. Groups:

| group | assertions | what it pins |
|---|---|---|
| policy | 12 | single constant source, 18 rules, 6 elements, 7 slide types, abstention is an output, published thresholds |
| frontmatter | 2 | SKILL.md name/description |
| evidence | 7 | verified / verified_moved / not_found / unverifiable / not_checked; credit table; attributed basis |
| numbers | 5 | number+unit extraction, normalisation, object-id normalisation (`Fig. 3a` → `Figure 3a`) |
| figures-region | 5 | caption-box band above/below the caption; absent caption is not extractable |
| ingest-plan | 56 | 9-page constraint, required roles, one claim + one source per page, title/bullet budgets, one migration record per object, schematic never quantitative, gold standard per page, notes sidecar structure |
| template-build | 9 | real supplied template used, preserved parts byte-identical, every slide on a real layout, compiled deck re-reads, notes master kept |
| render-result | 13 | backend recorded, slide count = PDF pages = PNG previews, contract field set respected with `additionalProperties=false`, honest status, non-empty uncertainties/changes, readback clean |
| determinism | 3 | plan rerun byte-identical; evidence map rerun byte-identical; fresh process with a different `PYTHONHASHSEED` byte-identical |
| boundary | 4 | empty material → graded abstention (no invention); no template → `generated_template=true`; coverage reflects unusable material |
| contract | 4 | `additionalProperties=false` respected; `status` enum alias mapping; required fields mapped |
| advisory-layer | 12 | no nonzero return / no `--strict`; every CLI guarded |
| package | 3 | hygiene limits, ≤ 50 files, ≤ 2 MB |
| cli-safety | 7 | every CLI exits 0 on an unusable path |

## 3. Package tests and audit

```bash
python3 outputs/tests/run_tests.py        # 36/36 PASS — full call flow, artifact existence, parity, six elements, readback, reproducibility
python3 outputs/tests/validate_package.py # package_valid: PASS — 48 files, ≈681 KB, largest resources/generated-template.json
python3 outputs/tests/gap_matrix.py       # candidate 33/33 rows closed, 0 open; base (published same-family work) 2/33
python3 <boer-repo>/scripts/boer_preflight.py outputs   # PASS precheck simulation
```

- `boer_preflight.py outputs`: **PASS precheck simulation** (`files=48 bytes≈681 KB`).
- Gap matrix rows cover the statement's 提交材料 (M1–M4), 输出要求 (O1–O3), 提交说明 (S1–S3),
  GitHub link (G1), the five 评分维度 (D1–D5), the "Concrete editable presentation task"
  paragraph (C1–C3) and the Harbor contract (T1–T14).

## 4. Same-input A/B (illustrative values, not platform scores)

```bash
python3 outputs/scripts/ab_harness.py --a examples/example-case/EX0N/illustrative/result-baseline.json \
                                      --b examples/example-case/EX0N/illustrative/result-skill.json
```

| example | baseline | skill | Δ | correctness Δ | manual-lookup pages baseline → skill |
|---|---|---|---|---|---|
| EX01 (paper + template, 9 pages) | 8.50 | **93.67** | +85.17 | +0.60 | 7 → 0 |
| EX02 (abstract only, Chinese, 6 pages) | 8.50 | **86.67** | +78.17 | +0.60 | 1 → 0 |
| EX03 (agent plan + starting deck, 8 pages) | 8.50 | **94.92** | +86.42 | +0.60 | 6 → 0 |

Both arms are stored next to each example under one `input_signature` and both carry
`_illustrative_notice` + `synthetic_notice`. The baseline arm is a deterministic reproduction
of paragraph-to-slide dumping (no locators, no notes discipline, no migration record, no
render). Scoring is mechanical and uses the statement's published sub-weights (40/25/15/10/10);
it measures page structure, re-locatable evidence and six-element coverage — **not** depth of
science, and not an official score.

### Model-level same-input check (author-side, raw output not shipped)

A single-turn, tool-free run on the same EX01 paper with the same local subscription model and
the same ≤ 6-page cap, differing only in whether the operative Skill contract was attached:
arm A produced 6 pages with **0** slide types named, **0** locators, **0** verbatim quotes and
**0** note sections; arm B produced 6 pages with slide types **6/6**, locators **6/6**, verbatim
quotes **9/9** (all found verbatim in the paper), speaker-note sections **3/3** on every page and
abstention rows on **5/6** pages. Raw outputs and the method live in the work directory's
`evidence/ab/` and are deliberately **not** shipped in `outputs/` (collaboration-model raw output
must not be published). This is a prompt-level check, not a platform score.

## 5. Resource guard (~3× the shipped example)

```bash
python3 outputs/scripts/resource_guard.py
```

- Input: ≈ 3× the EX01 paper. Result: total **0.14 s** (limit 60 s), max single call **0.07 s**
  (limit 10 s), peak child RSS **26.8 MiB** (limit 512 MiB), all three calls `rc=0`.
  (macOS reports `ru_maxrss` in bytes; the guard divides by the platform unit.)

## 6. Package audit and hashes

- `outputs/`: **48 files**, ≈ **681 KB** (< 2 MB), largest `resources/generated-template.json`
  (~108 KB, a text JSON that materialises the generated 16:9 template), 0 symlinks, all UTF-8,
  no `.jsonl`/`.ndjson`/`.sha256`.
- `MANIFEST.txt` lists every file except itself with its SHA-256; `validate_package.py` confirms
  every hash hits.
- `GITHUB_URL.txt` names the directory the main Pi publishes
  (`…/tree/main/skills/paper-to-academic-deck-ledger`).

## 7. Real trace and dry-run

```bash
python3 <boer-repo>/scripts/pi_session_to_playground_trace.py <this session> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
playground submit --challenge-id ppt-c7b80f0d --outputs outputs --trace trace/trace.jsonl \
  --bundle-out playground-arm.zip --dry-run
```

- `trace validate`: **valid** (event count grows with the live session; see `evidence/trace-validate.txt`).
- `--dry-run`: exit 0, stderr 0 bytes, 48 artifacts, bundle SHA-256 recomputed to match
  (`evidence/dry-run-receipt.json`; the bundle embeds the exported trace, so its hash changes whenever
  the trace is re-exported — the main Pi must re-export and re-run the dry-run before submitting).
- This worker did **not** publish to GitHub and did **not** formally submit — the main Pi owns
  both actions per the workspace rules.

## 8. Known limits and not-covered items (honest list)

| item | why not done here | who |
|---|---|---|
| the organizer's 3 fixed cases and their official scores | the statement says the platform runs them; no prepared answers, no self-generated results | platform (Harbor / DeepSeek Harness) |
| organizer whiteboard values | fixed by the organizers; contestants do not provide them | platform |
| figure-region extraction on a real PDF | this machine has no poppler; the code path is unit-tested on synthetic bounding boxes, and the tool-absent path records `not_extractable` | platform host (`pdf-render-tool` / poppler) |
| fidelity render (LibreOffice/Keynote) | locally only the built-in plan-model preview was exercised; the office backend is used when present and its limits recorded | platform host (`office-renderer`) |
| an unknown `output_contract` shape | handled by mapping known fields and listing the rest in `contract-status.json.missing_required`; exercised by the contract shape tests | platform case |
| scanner OCR of a no-text-layer PDF | the run records `requires_ocr` and abstains; OCR is a host tool | platform host (`ocr-tool`) |
| GitHub anonymous reachability | not published this round | main Pi |
