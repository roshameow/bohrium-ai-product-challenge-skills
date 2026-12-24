# latex-authoring-compiler

A deterministic, offline Skill package for LaTeX authoring and compilation
work: edit/assemble an editable `.tex` manuscript with source provenance,
check structural requirements, record changes, and report compilation honestly.

- **Skill entry point**: `SKILL.md` (YAML frontmatter + workflow + published
  constants + limitations).
- **Runtime**: Python 3.8+ **standard library only**; no pip install, no
  network, no model calls. 50 text files max, 500 KB per file, 2 MB total, no
  symlinks, no `.jsonl/.ndjson/.sha256/.xml`.
- **One-command use**: `python3 scripts/latex_pipeline.py --input /input
  --work /app/work --output /app/output --json` (always exits 0).

## What it does

1. **Inventory** `/input`: `case.json`, `task.md`, `.tex`, `.bib`, `.cls/.sty`,
   material JSON/markdown/text and graphics.
2. **Build/preserve** `/app/output/manuscript/`: copies input `.tex` text files
   verbatim, or assembles `main.tex` from material with
   `% @source <locator> :: <verbatim quote>` markers. Existing output edits are
   preserved between runs (`--refresh-manuscript` resets from input).
3. **Structural checks** (16 checks, all with attributed bases):
   document structure, environments, braces/math delimiters, section hierarchy
   and required sections, front-matter fields, unique labels, resolved refs,
   resolved citations, bibliography validity, float captions/labels/graphics,
   includes, template class compliance, placeholders, provenance coverage, and
   compile honesty.
4. **Provenance**: binds every manuscript unit to a source locator with a
   verified verbatim quote (explicit `@source` marker, auto verbatim span, or
   Agent claims ledger). Flags numbers not present in material/bib sources.
5. **Honest compilation**: discovers `pdflatex`/`xelatex`/`lualatex`/`latexmk`/
   `tectonic`; if none exists, reports `toolchain_unavailable` /
   `static_structural_only` and never claims a PDF. If present, runs bounded
   passes, parses the real log, classifies errors, marks the first error
   primary and later errors cascade, and verifies `%PDF-` magic before saying
   `compiled`.
6. **Change records & read-back**: line-level diff against input; advisory
   `result_check.py` re-verifies schema, bases, measured counts, artifact
   hashes, quote provenance and compile honesty.

## Quick start

```bash
python3 scripts/latex_pipeline.py --input /input --work /app/work --output /app/output --json
cat /app/output/summary.md
python3 scripts/result_check.py --input /input --work /app/work --output /app/output --json
python3 scripts/precheck.py --json        # fast package/constant check (< 1 s)
python3 scripts/self_test.py --json       # deterministic test suite
```

All entry points exit 0 (advisory). Read `status`, `status_reason`,
`compile.status` and `failed` instead of exit codes.

## Package layout

| path | role |
|-|-|
| `SKILL.md` | Skill definition, quick start, workflow, constants, exception table, limits |
| `METHOD.md` | detailed method and output contract |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 |
| `VALIDATION.md` | validation gates and measured receipts |
| `resources/latex-policy.json` | single constant source (limits, checks, mappings, error rules, A/B rubric) |
| `resources/protocol.md` | step-by-step protocol (markers, claims, number grounding, compile) |
| `resources/structural-checks.md` | C01–C14, P01, K01 definitions |
| `resources/failure-policy.md` | status ladder, failure table, error classes |
| `scripts/` | `texcore`, `tex_analyze`, `tex_provenance`, `tex_build`, `tex_compile`, `latex_pipeline`, `result_check`, `precheck`, `self_test`, `resource_guard`, `ab_harness`, `validate_package` |
| `tests/` | synthetic fixtures, CLI integration suite, 14-shape matrix, statement gap matrix |
| `examples/` | illustrative synthetic EX01/EX02 inputs + expected captures, minimal example, illustrative A/B |
| `GITHUB_URL.txt` | public repository directory for this Skill |
| `MANIFEST.txt` | sha256 + bytes of every package file (regenerated last) |

## Entry points

| command | purpose | exit |
|-|-|-|
| `python3 scripts/latex_pipeline.py --input /input --work /app/work --output /app/output [--claims FILE] [--refresh-manuscript] [--json]` | full pipeline, writes all outputs | 0 |
| `python3 scripts/result_check.py --input /input --work /app/work --output /app/output [--json]` | advisory read-back | 0 |
| `python3 scripts/precheck.py [--skill-root DIR] [--json]` | fast install/constants/hygiene check | 0 |
| `python3 scripts/self_test.py [--json]` | deterministic unit + integration tests | 0 |
| `python3 scripts/resource_guard.py [--json]` | ~3x shipped-example workload guard | 0 |
| `python3 scripts/ab_harness.py [--out FILE] [--json]` | illustrative same-input A/B | 0 |
| `python3 scripts/validate_package.py [--write-manifest] [--json]` | package audit / regenerate MANIFEST | 0 |

## Limits

See `SKILL.md §9`: lightweight TeX structural analyzer (not a full macro
expander), static verification when no TeX engine exists, no PDF page numbers,
automatic provenance requires verbatim spans >= 12 chars (8 CJK), official
cases/whiteboards/scores are platform-provided and not fabricated, and the A/B
in `examples/illustrative/ab.json` is a scripted synthetic comparison, not a
model run or official score.
