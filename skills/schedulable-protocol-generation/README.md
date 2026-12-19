# Schedulable Protocol Generation and Revision — Skill Package

Package version: 1.0.0  
Skill name (`SKILL.md` frontmatter): `schedulable-protocol-generation`  
Engine: `source-grounded-protocol-engine` 1.0.0, constants published in `SKILL.md` §10  
Runtime install path expected by the platform: `/skills/weekly-skill`

This text-only Skill package turns a research goal into a plan a bench scientist can
schedule, assesses the supplied versioned candidate plans on the same evidence-linked
model, and revises the plan when the organizer's prospective resource, price, booking or
availability terms change — reporting what each change does to the range of conclusions
the plan may support.

It is designed for the fixed-case runtime described by the challenge:

- original inputs at `/input/case.json`, `/input/task.md` and the files they reference;
- Skill installed at `/skills/weekly-skill`;
- work under `/app/work`;
- final output at `/app/output/result.json`, including `case_id` and every field the
  case's own `output_contract` requires;
- no prepared fixed-case answers and no fabricated benchmark performance.

## Package contents

| Path | Role |
|---|---|
| `SKILL.md` | Agent entry point: applicability, runtime contract, evidence rules, the seven-area workflow, the published constants, failure handling, limits |
| `METHOD.md` | Usage and method document: input list, output structure, key method, scope, limits, failure handling, self-check |
| `README.md` | This file: contents, install, provenance, usage conditions, revalidation |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 |
| `VALIDATION.md` | What was actually run locally and what it does and does not prove |
| `GITHUB_URL.txt` | Public work link (see the note in that file) |
| `MANIFEST.txt` | SHA-256 checksums of every package file |
| `resources/generation-and-revision.md` | Model grammar, expression subset, generation rule, the four revision kinds, worked transcription order |
| `resources/engine-constants.md` | Every enforced constant, threshold and rule, explaining the block in `SKILL.md` §10 |
| `resources/checklist.md` | Generic 16 coverage checks (F01–F16), version 1.0.0, used only when the case supplies no public rubric list |
| `resources/domain-model.md` | Finite-domain model format for the shared Decimal enumerator, version 1.0.0 |
| `resources/result-template.json` | Generic output skeleton, not a fixed-case answer |
| `scripts/generate_protocol.py` | The deterministic generation and revision engine; reads only the protocol model |
| `scripts/build_result.py` | Assembles the declared `result.json` from case + model + trace; idempotent |
| `scripts/precheck.py` | Fast public pre-check, deterministic self-test, constants check, resource guard (advisory) |
| `scripts/validate_result.py` | Outer-contract, evidence-linkage and decision-consistency lint (reused byte-identical from the family reference package) |
| `scripts/finite_domain_solver.py` | Safe exhaustive Decimal enumerator (reused byte-identical from the family reference package) |
| `examples/proposal-case-synthetic.json` | **Fictional** input shaped like the declared `generate_and_revise_plan` case |
| `examples/proposal-model-synthetic.json` | **Fictional** evidence-linked transcription of that input |
| `examples/proposal-trace-synthetic.json` | Generated engine trace for that model (committed, byte-reproducible) |
| `examples/proposal-result-synthetic.json` | Illustrative output for the complete declared flow (fictional) |
| `examples/synthetic-case.json`, `examples/synthetic-domain-model.json`, `examples/synthetic-domain-result.json`, `examples/synthetic-result.json` | The minimal solver-interface example retained from the family reference package |
| `examples/versioned-case-synthetic.json`, `examples/versioned-domain-model.json`, `examples/versioned-domain-result.json`, `examples/versioned-result-synthetic.json` | The fictional versioned-feasibility flow retained from the family reference package |

Every `examples/` file carries its own `notice` field stating that it is fictional. None is
an organizer case and none is a prepared answer.

## Installation

No package manager, build step or network access is required. Copy this directory so that
`SKILL.md` lands at `/skills/weekly-skill/SKILL.md` and the sibling `resources/`,
`scripts/` and `examples/` directories land beside it; that is the path `SKILL.md` uses in
every runtime command. Install from the reviewed Git tree or archive, then verify the copy
with the Revalidation section below. Do not install by editing files in place: the
`MANIFEST.txt` hashes describe exactly these bytes.

## Provenance

Every artifact is authored for this Skill; the package declares no copied third-party
content.

- `scripts/finite_domain_solver.py` and `scripts/validate_result.py` are **reused
  byte-identical** from this family's measured reference package
  (`experimental-protocol-feasibility`, scored 82.0 in the same rubric family). Their
  arithmetic and contract semantics are therefore unchanged by construction.
- `resources/checklist.md` (F01–F16) and `resources/domain-model.md` are likewise the
  reference package's files, version 1.0.0. `checklist.md` is a generic coverage map
  **derived from** the seven review areas the task declares; it is not a transcription of
  any organizer rubric, and `SKILL.md` requires the case's own public rubrics to replace it
  whenever they exist.
- `scripts/generate_protocol.py`, `scripts/build_result.py`, `scripts/precheck.py`,
  `resources/generation-and-revision.md`, `resources/engine-constants.md`,
  `resources/result-template.json` and the `proposal-*` examples are authored for this
  package.
- `scripts/validate_result.py` checks only the outer contract, evidence linkage, the
  seven-area keys and two decision contradictions; it is a lint, not a scientific oracle.

## Usage conditions

Applies only when the case supplies (a) versioned candidate plans or a research goal from
which they must be generated, (b) evidence locatable in actual files, and (c) a decision
expressible as feasible / conditionally feasible / infeasible / indeterminate plus a
schedulable step list. It does not apply to experiment execution, raw-data analysis,
literature review, paper writing, continuous unconstrained optimisation, or approving a
safety/ethics question. Prospective organizer terms stay labelled prospective; a catalogue
entry, a model name or a nominal inventory level is never treated as a held booking,
a delivered lot or an approval.

Requirements: Python 3.9+ standard library only. No network, no external package, no GPU.

## Minimal use

```bash
python3 scripts/generate_protocol.py \
  --model examples/proposal-model-synthetic.json \
  --output examples/proposal-trace-synthetic.json
python3 scripts/build_result.py \
  --case examples/proposal-case-synthetic.json \
  --model examples/proposal-model-synthetic.json \
  --trace examples/proposal-trace-synthetic.json \
  --output examples/proposal-result-synthetic.json
python3 scripts/validate_result.py \
  --result examples/proposal-result-synthetic.json \
  --case examples/proposal-case-synthetic.json
```

Illustrative result (*example only, fictional, not a fixed-case answer*): 120 declared
combinations, 12 feasible; generated `GEN-1/g1` = 4 dose levels, top dose 1.0 uM,
4 replicates, both controls → 74 occupied wells, 168.8 currency units against a 200 budget
and an 80-well release, completion 2026-02-03T11:00 against a 2026-02-06 deadline
(2.5417 days slack); supplied `P-ALPHA/v1` infeasible on the missing positive control,
`P-GAMMA/v1` infeasible on the 3.0 uM top dose, `P-BETA/v2` feasible; the price revision
plus the withdrawn four-replicate level narrows the feasible set 12 → 6
(`scope_narrowed`); the Monday-only booking notice then closes it 6 → 0 (`scope_closed`,
`recommendation_after_last_state: none`). The result is `status: "partial"` because two
out-of-domain versions and four open confirmation items are reported rather than hidden.

The shipped example regenerates byte for byte; `scripts/precheck.py --self-test` proves it.

## Method summary

1. Freeze the case, the output contract, the file versions, the declared plans, the finite
   domain, the required validation and the declared revision terms.
2. Separate scientific-source, organizer-prospective-contract, candidate-plan,
   derived-calculation and open-confirmation evidence, each with an exact locator.
3. Transcribe one evidence-linked protocol model; a limit that is not in it is not enforced.
4. Enumerate the declared finite domain with exact Decimal arithmetic; attribute every
   rejection to a named check with the offending value, the limit and the unrounded slack.
5. Require the controls the sources declare, charge the required validation run against
   wells, cost, slots and deadline, and put continuous thresholds where the case puts them
   so the rejection stays visible with its slack.
6. Generate labelled plan versions from the goal by the published selection order; don't
   call any of them experimentally validated.
7. Assess each supplied version on exactly the same model, version-isolated, and never
   borrow a value from another version.
8. Apply each declared term change to a labelled derived state, recompute every affected
   check, and report the effect on the conclusion scope with the reason and evidence id.
9. Apply hard gates before preferences; a hard failure is never averaged away and a near
   miss is never relabelled feasible.
10. Write the case's own output contract; validate the evidence references and the
    decision consistency before finishing.

## Boundaries

- The package contains no hidden or fixed test answers and no invented benchmark scores.
- Engine feasibility is arithmetic feasibility under the encoded prospective constraints —
  not experimental validation, a held booking, a vendor quote, equipment availability, or
  ethics/safety approval.
- A predicted response or interval is disclosure, not measurement.
- `validate_result.py` and `precheck.py` are lints; `precheck.py` exits 0 unless `--strict`
  is passed, so a legitimate "no feasible plan" answer is never rejected.
- `precheck.py` cannot infer every bespoke non-JSON-Schema output contract; it names what
  it could not verify.

## Revalidation

From the package root:

```bash
python3 scripts/precheck.py --check-constants
python3 scripts/precheck.py --self-test
python3 scripts/precheck.py --resource-guard
python3 scripts/precheck.py --result examples/proposal-result-synthetic.json \
        --case examples/proposal-case-synthetic.json
```

Expected: constants agree; self-test PASS in well under a second; resource guard PASS with
peak wall well under the published 20 s bound and peak RSS well under the published
256 MB bound; pre-check PASS.

Re-running the generator on the shipped model must reproduce
`examples/proposal-trace-synthetic.json` byte for byte, and the assembler must reproduce
`examples/proposal-result-synthetic.json` byte for byte; the self-test asserts both. If
either drifts, the model or the engine changed and the review evidence is stale.
