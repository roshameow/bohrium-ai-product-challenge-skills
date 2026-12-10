# Scientific Writing Context Judge

A text-only Harbor Skill for deciding whether each script-flagged AI-like expression is a genuine editing problem or a necessary scientific form. It returns evidence-backed `应修改` / `应保留` decisions and narrow handling boundaries; it never rewrites the manuscript.

Package version: attempt-1 candidate. The extractor and validator require only the Python 3 standard library; no network access or third-party package is needed.

Provenance: the DOCX extraction structure and protection-ledger ideas are adapted from the provided `reference-faithful-rewrite` package; this package changes the action to binary context diagnosis and adds candidate-group, review-state, and no-rewrite validation.

## Package map

- `SKILL.md` — evaluator entry point and runtime workflow.
- `resources/protocol.md` — contextual decision matrix, protection ledger, counterchecks, and status rules.
- `resources/result-schema.json` — machine-readable result contract.
- `scripts/extract_docx.py` — standard-library DOCX extractor for paragraphs, tables, run highlights, comments, labels, stable locators, and organizer candidate groups (including `label_on` and highlight-completeness diagnostics).
- `scripts/validate_result.py` — candidate coverage/order, binary verdict mapping, exact locator/excerpt, review separation, source-hash, scope, status, and no-rewrite validator.
- `tests/selftest.py` — temporary synthetic DOCX end-to-end test.
- `tests/validate_package.py` — Harbor limits, UTF-8/text-only, JSON, frontmatter, symlink, credential, and personal-path checks.
- `examples/synthetic_result.json` — format example, explicitly not an official case answer.
- `M02_SYNTHETIC_RUN.md` — executed local development record.
- `CASE_MATERIAL_STATUS.md` — exact boundary on unavailable organizer manuscripts.
- `SUBMISSION.md` — required challenge explanation.
- `GITHUB_URL.txt` — exact public Skill directory; verify anonymously before contest submission.

## Runtime

At evaluation this package's `SKILL.md` is the `/app/submission/SKILL.md` entry, and the package directory is mounted at `/skills/weekly-skill`.

```bash
python /skills/weekly-skill/scripts/extract_docx.py /input/materials/input.docx \
  --case-json /input/case.json \
  --json /app/work/extraction.json \
  --markdown /app/work/extraction.md

python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json \
  --case-json /input/case.json \
  --extraction /app/work/extraction.json \
  --expected-ids 'C01-1,C01-2,...' \
  --report /app/output/validation.json --strict
```

Use actual paths and candidate IDs. The agent must first read full context and author restrictions as directed by `SKILL.md`. The extractor's `candidate_index` is the authoritative inventory; `--expected-ids` is only a cross-check when the declared IDs are supplied separately. For a grouped ordinal candidate, all declared members map to one row; a `first_member` highlight is enough only when every member is present, and completeness is recorded as `partial` rather than turned into extra rows.

## Local verification

```bash
python3 tests/selftest.py
python3 tests/validate_package.py
python3 -m py_compile scripts/*.py tests/*.py
```

The self-test creates a DOCX only in a temporary directory and checks a declared hash, a grouped ordinal candidate, a first-member/partial-highlight group, anchor fallback, a missing group member, a harmful empty emphasis candidate, a protected evidence hedge, table extraction, native comments, footnote text, tracked-insertion text, candidate coverage/order, binary-verdict mapping, review-state rules, and rejection of rewrite fields. It also validates `examples/synthetic_result.json`; the example is a shape check only and is not an official case answer.

## Limits

- Deterministic tools verify structure and traceability, not the semantic correctness of a revise/keep judgment.
- Unusual Word objects such as drawings, text boxes, or complex tracked changes may require direct OOXML/render inspection.
- `needs_review` is a separate `review_items` classification for missing/conflicting evidence, never a third candidate verdict; it makes outer status `partial`.
- If an extraction contains no declared candidate IDs and no supplied list is available, the validator reports `no_candidate_inventory` instead of accepting unresolvable coverage; use `--expected-ids` only for a declared list, never for invented IDs.
- The GitHub URL points to this published package and must be anonymously checked before contest submission.
