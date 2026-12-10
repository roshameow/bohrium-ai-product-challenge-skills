# Scientific Writing Context Judge — attempt 2

A text-only Harbor Skill for deciding whether each script-flagged AI-like expression is a genuine editing problem or valid academic writing that should be preserved. It returns evidence-backed `应修改` / `应保留` decisions and candidate-local handling boundaries; it never rewrites or expands scope.

Attempt 2 responds to baseline attempt `154237` (64.3333, rank 14/22, top 76.6667). The main change is semantic, not architectural: EDIT now has a four-part positive-defect burden of proof, while valid conventional academic style no longer has to be “indispensable” or add a unique factual proposition to be kept.

The extractor and validator use only the Python 3 standard library. No network or third-party package is required.

## Attempt-2 semantic changes

- EDIT requires a concrete defect, manuscript evidence, candidate-local scope, and an explicit preservation plan.
- KEEP covers accurate, proportionate transitions, calibrated emphasis/hedges, comparisons, attribution, formal navigation, method/ethical order, and functional repetition—even when wording is optional.
- `needs_review` is restricted to objective source, mapping, or instruction failure; hard choices and low confidence remain binary.
- Full-document lookup is mandatory for status, causality, citation, baseline, limitations, prescription, method/ethics order, and conclusion scope.
- Grouped highlights receive one group-level verdict; `first_member`/partial yellow coverage does not make a complete case partial.
- Citation, study status, claim strength, prescription, comparison, and repetition each have explicit near-minimal EDIT/KEEP contrasts.
- Minimal edit scope must identify a separable highlighted device; otherwise the verdict is KEEP rather than broad rewriting.

## Package map

- `SKILL.md` — evaluator entry point and operational decision workflow.
- `resources/protocol.md` — positive-defect and protection matrices, full-context rule, status policy, and near-minimal contrasts.
- `resources/adversarial-cases.json` — 16 synthetic controls: 7 KEEP, 7 EDIT, 1 NEEDS_REVIEW, 1 unable-to-determine.
- `resources/result-schema.json` — machine-readable result contract.
- `scripts/extract_docx.py` — standard-library DOCX extractor for paragraphs, tables, highlights, comments, labels, locators, and candidate groups.
- `scripts/validate_result.py` — structural coverage, mapping, traceability, status, and no-rewrite checks; it is not a semantic judge.
- `tests/selftest.py` — temporary synthetic DOCX extraction/result regression test.
- `tests/test_adversarial_policy.py` — semantic-policy and near-minimal-pair regression test.
- `tests/validate_package.py` — Harbor limits, UTF-8/text-only, JSON, frontmatter, symlink, credential, and personal-path checks.
- `M02_SYNTHETIC_RUN.md` — executed local development record.
- `CASE_MATERIAL_STATUS.md` — exact boundary on unavailable organizer manuscripts.
- `SUBMISSION.md` — required challenge explanation.
- `GITHUB_URL.txt` — preserved exact public Skill directory.

## Runtime

At evaluation this package's `SKILL.md` is `/app/submission/SKILL.md`, mounted at `/skills/weekly-skill`.

```bash
python /skills/weekly-skill/scripts/extract_docx.py /input/materials/input.docx \
  --case-json /input/case.json \
  --json /app/work/extraction.json \
  --markdown /app/work/extraction.md

python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json \
  --case-json /input/case.json \
  --extraction /app/work/extraction.json \
  --report /app/output/validation.json
```

The validator is a structural aid. It must not be used to turn a complete, mapped semantic case into `partial`. With complete official inputs, every candidate/group receives a binary decision.

## Local verification

```bash
python3 tests/selftest.py
python3 tests/test_adversarial_policy.py
python3 tests/validate_package.py
python3 -m py_compile scripts/*.py tests/*.py
```

The adversarial suite covers functional versus false ordinal grouping, valid versus misattached citation, proposed versus invented-completed status, calibrated association versus causal inflation, intervention-backed versus observational prescription, explicit versus undefined comparison baseline, functional versus purposeless repetition, objective mapping failure, and whole-source provenance failure.

## Limits

- Deterministic tests verify package behavior and policy coverage, not hidden-case semantic accuracy.
- Official P01/C01-C03 Word manuscripts were absent from the public snapshot, so no formal-case answers or scores are claimed.
- Unusual Word objects may require direct OOXML/render inspection.
- The preserved GitHub URL currently identifies the public project directory; the attempt-2 directory must be published and anonymously rechecked before formal submission.
