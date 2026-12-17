# Versioned Experimental Feasibility Review Skill

Version: 1.1.0  
Skill name (`SKILL.md` frontmatter): `versioned-feasibility-review`  
Runtime install path expected by the platform: `/skills/weekly-skill`

This text-only Skill package implements a source-grounded, version-aware review workflow for experimental plans under scientific, resource, scheduling, budget, parameter, risk, ethics, and safety constraints.

It is designed for the fixed-case runtime described by the challenge:

- original inputs at `/input/case.json`, `/input/task.md`, and referenced files;
- Skill installed at `/skills/weekly-skill`;
- work under `/app/work`;
- final output at `/app/output/result.json`;
- no prepared fixed-case answers.

## Package contents

- `SKILL.md` — Agent entry point and complete review procedure.
- `resources/checklist.md` — 16 checks spanning the seven required review areas (generic coverage map, version 1.0.0).
- `resources/domain-model.md` — finite-domain model format and arithmetic rules (version 1.0.0).
- `resources/result-template.json` — generic output skeleton, not a formal-case answer.
- `scripts/finite_domain_solver.py` — dependency-free, safe Decimal enumerator (`finite-domain-decimal-v1`).
- `scripts/validate_result.py` — output/evidence/hard-gate structural validator (contract lint v1).
- `examples/synthetic-case.json` — explicitly fictional minimal input (solver interface only).
- `examples/synthetic-domain-model.json` — fictional finite-domain model.
- `examples/synthetic-domain-result.json` — generated solver trace.
- `examples/synthetic-result.json` — fictional final review example.
- `examples/versioned-case-synthetic.json` — fictional input shaped like the declared organizer case: one scientific source, prospective resource/price/booking/validation contracts, three versioned candidate plans, a finite parameter domain, 16 public rubrics, and a required validation run.
- `examples/versioned-domain-model.json` — finite-domain model transcribed from that fictional case.
- `examples/versioned-domain-result.json` — generated solver trace for it (6 combinations, 3 hard-feasible).
- `examples/versioned-result-synthetic.json` — fictional output showing the complete declared flow, including ordered protocol steps and confirmation items.
- `MANIFEST.txt` — SHA-256 checksums for the package files.

## Installation

No package manager, build step, or network access is required. Copy this directory so that `SKILL.md` lands at `/skills/weekly-skill/SKILL.md` and the sibling `resources/`, `scripts/`, and `examples/` directories land beside it; that is the path `SKILL.md` uses in every runtime command. Install from the reviewed Git tree or archive, then verify the copy with the checks in the Revalidation section below. Do not install by editing files in place: the `MANIFEST.txt` hashes describe exactly these bytes.

## Provenance and sources

Every artifact is authored for this Skill; the package declares no copied third-party content.

- `resources/checklist.md` F01–F16 is a generic coverage map **derived from** the seven review areas the task declares plus the resource/booking/validation/risk/ethics distinctions it names. It is not a transcription of any organizer rubric, and `SKILL.md` requires the case's own 16 public rubrics to replace it whenever they exist.
- `resources/domain-model.md` and `scripts/finite_domain_solver.py` are derived from the same declared requirements (finite parameter domains, exact arithmetic, explicit units and inequalities).
- `scripts/validate_result.py` checks only the outer contract, evidence linkage, seven-area keys, and two decision contradictions; it is a lint, not a scientific oracle.
- All `examples/` files are fictional and say so in their own `notice` fields. They are never organizer cases and never prepared answers.

## Usage conditions

This Skill applies only when the case supplies (a) versioned candidate plans, (b) evidence that can be located in actual files, and (c) a decision that can be expressed as feasible / conditionally feasible / infeasible / indeterminate. It does not apply to experiment execution, data analysis, literature review, or paper writing. Prospective organizer terms must stay labelled prospective; a catalogue entry, model name, or nominal inventory is never treated as a held booking or an approval.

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

Full-flow invocation example (three versioned plans, case rubrics, required validation):

```bash
python scripts/finite_domain_solver.py \
  --model examples/versioned-domain-model.json \
  --output examples/versioned-domain-result.json

python scripts/validate_result.py \
  --result examples/versioned-result-synthetic.json \
  --case examples/versioned-case-synthetic.json
```

Expected: solver `3/6 hard-feasible`; validator `valid: true`, zero errors, zero warnings. The output is an illustration of the interface and the complete flow — it is fictional and must not be reused as an organizer answer.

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
python scripts/finite_domain_solver.py --model examples/versioned-domain-model.json --output examples/versioned-domain-result.json
python scripts/validate_result.py --result examples/versioned-result-synthetic.json --case examples/versioned-case-synthetic.json
```

Re-running either solver command must reproduce the committed trace byte for byte; if it does not, the model or the solver has changed and the review evidence is stale.
