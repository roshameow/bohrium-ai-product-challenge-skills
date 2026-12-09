# Evidence-first Literature Screening

A text-only, standard-library Skill package for screening and ranking a finite supplied candidate set. It combines semantic Agent judgment with executable safeguards: criterion semantics, exact evidence checks, all-record coverage, conservative duplicate families, deterministic ranking, contract validation, and explicit uncertainty.

## Quick start in the evaluation runtime

```bash
mkdir -p /app/work /app/output
python /skills/weekly-skill/scripts/case_tool.py inspect \
  --case /input/case.json --out /app/work/case_inspection.json

python /skills/weekly-skill/scripts/screening_pipeline.py init \
  --case /input/case.json \
  --records-pointer '/replace/with/actual/array' \
  --out-dir /app/work/screening
```

Fill `/app/work/screening/criteria.json` and `workbook.json` from actual supplied evidence, then:

```bash
python /skills/weekly-skill/scripts/screening_pipeline.py run \
  --case /input/case.json \
  --criteria /app/work/screening/criteria.json \
  --workbook /app/work/screening/workbook.json \
  --out-dir /app/output

python /skills/weekly-skill/scripts/case_tool.py validate \
  --case /input/case.json --result /app/output/result.json
```

See `SKILL.md` for the complete workflow and edge-case policy.

## Package map

- `SKILL.md` — trigger, workflow, invocation, decision rules, edge cases, and output requirements.
- `scripts/screening_pipeline.py` — executable evidence-ledger validation, gate derivation, deduplication, ranking, and result generation.
- `scripts/case_tool.py` — structure inspection, metadata/provenance inventory, fail-closed supported JSON-Schema validation, and coverage checking.
- `references/workbook-schema.md` — exact executable input format.
- `references/decision-rules.md` — compact evidence, criterion, duplicate, role, and ranking rules.
- `references/result-checklist.md` — final audit checklist.
- `examples/synthetic-*.json` — runnable synthetic fixture, not a formal answer.
- `examples/minimal-example.md` — commands and expected demonstrative behavior.
- `tests/self_test.py` — positive workflow plus negative/edge checks.
- `tests/validate_package.py` — text-only, size, frontmatter, resource, and executable validation.
- `VALIDATION.md` — reproducible validation record and limitations.

## Design boundary

The Agent performs question-specific semantic reading. The script does not pretend that keyword rules can decide scientific relevance. Instead, it verifies complete criterion judgments, criterion-permitted scalar evidence, evidence-backed version preferences, and final contract validity; derives hard-gate outcomes; and prevents missing-record loss, malformed-record inclusion, unsupported exclusions, malformed-ID merges, duplicate erasure, unstable ties, or invented contract fields.

The package does not claim global literature recall, completed human review, official-case performance, or efficiency gains. No formal fixed-case materials were present locally, so only the clearly labelled synthetic workflow was executed.
