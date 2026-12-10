# Versioned Experimental Feasibility Review Skill

This text-only Skill package implements a source-grounded, version-aware review workflow for experimental plans under scientific, resource, scheduling, budget, parameter, risk, ethics, and safety constraints.

It is designed for the fixed-case runtime described by the challenge:

- original inputs at `/input/case.json`, `/input/task.md`, and referenced files;
- Skill installed at `/skills/weekly-skill`;
- work under `/app/work`;
- final output at `/app/output/result.json`;
- no prepared fixed-case answers.

## Package contents

- `SKILL.md` — Agent entry point and complete review procedure.
- `resources/checklist.md` — 16 checks spanning the seven required review areas.
- `resources/domain-model.md` — finite-domain model format and arithmetic rules.
- `resources/result-template.json` — generic output skeleton, not a formal-case answer.
- `scripts/finite_domain_solver.py` — dependency-free, safe Decimal enumerator.
- `scripts/validate_result.py` — output/evidence/hard-gate structural validator.
- `examples/synthetic-case.json` — explicitly fictional minimal input.
- `examples/synthetic-domain-model.json` — fictional finite-domain model.
- `examples/synthetic-domain-result.json` — generated solver trace.
- `examples/synthetic-result.json` — fictional final review example.
- `MANIFEST.txt` — SHA-256 checksums for the package files.

## Minimal use

An Agent should read `SKILL.md`; the Skill directs it to inspect the actual case and all referenced source files, construct an evidence ledger and version-isolated matrix, enumerate source-supported finite domains, apply hard gates, and write the case's original output contract.

Manual helper invocation:

```bash
python scripts/finite_domain_solver.py \
  --model examples/synthetic-domain-model.json \
  --output examples/synthetic-domain-result.json

python scripts/validate_result.py \
  --result examples/synthetic-result.json \
  --case examples/synthetic-case.json
```

Expected demonstration results:

- solver: `3/4 hard-feasible`;
- validator: `valid: true`, zero errors, zero warnings.

## Method summary

1. Freeze case ID, source versions, plans, finite domains, output contract, and hashes.
2. Separate scientific evidence, organizer prospective contracts, candidate-plan claims, derived arithmetic, and unresolved expert confirmation.
3. Preserve any case-supplied 16 public rubrics and hard thresholds exactly; use the generic 16-check file only as a coverage map.
4. Normalize units and expose formula, substitutions, unrounded result, threshold, and slack.
5. Exhaustively enumerate finite domains with Decimal arithmetic.
6. Apply hard constraints before preferences; never average away a hard failure.
7. Treat missing or contradictory evidence as unknown rather than satisfied.
8. Return executable conditions, blockers, risk actions, and exact evidence locators.
9. Validate evidence references and decision consistency before completion.

## Dependencies

Python 3.9+ standard library only. The Agent may use runtime-provided PDF/office extraction and rendering tools to inspect actual source documents, as directed in `SKILL.md`.

## Boundaries

- The package does not contain or infer the hidden/fixed test answers.
- Solver feasibility is arithmetic feasibility under encoded prospective constraints, not experimental validation, vendor commitment, equipment availability, or ethics/safety approval.
- The validator cannot infer every bespoke non-JSON-Schema output contract; it warns when manual verification is required.
- `GITHUB_URL.txt` points to this public Skill directory; verify anonymous access before using it in a contest submission.

## Revalidation

From the package root:

```bash
python -m py_compile scripts/*.py
python scripts/finite_domain_solver.py --model examples/synthetic-domain-model.json --output examples/synthetic-domain-result.json
python scripts/validate_result.py --result examples/synthetic-result.json --case examples/synthetic-case.json
```
