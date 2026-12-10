# M02 synthetic development run — attempt 2

> Synthetic validation only. This is not organizer P01 and not a C01-C03 answer. Synthetic IDs use P99/A1-A16 so they cannot be mistaken for formal cases.

## Evidence boundary

The public snapshot includes common instructions and C01-C03 input descriptors, but not the referenced Word manuscripts. No official binary verdict, benchmark, or score is claimed, and the package contains no prepared hidden-case answer.

## Reviewer strategy

The scored baseline was produced from an OpenCode `opencode-go/deepseek-v4.1-flash` candidate plus Pi mechanical review. Attempt 2 deliberately changed strategy: Pi rewrote the semantic policy around false-positive control, then two isolated read-only worker reviews independently audited (1) likely semantic gaps and (2) near-minimal adversarial cases. Their shared high-priority findings were incorporated: positive defect burden, rare objective-only review state, group-level decisions, full-context lookup, citation/status/strength separation, and narrow edit scope. An AGY second-opinion request timed out and was not treated as evidence or agreement.

## Executed synthetic checks

`tests/selftest.py` creates temporary OOXML Word fixtures for:

- empty emphasis versus protected result/scope content;
- grouped method ordinals;
- table-based hedge with association/confounding and citation;
- `label_on=first_member` Chinese ordinal group;
- native comment, footnote, tracked insertion, hash match/mismatch, mapping and no-rewrite checks.

`tests/test_adversarial_policy.py` verifies 16 semantic controls:

- 7 near-minimal KEEP/EDIT pairs covering grouping, citation, study status, claim strength, prescription, comparison baseline, and repetition;
- 1 objective non-unique mapping → `needs_review` / partial;
- 1 whole-source provenance failure → `unable_to_determine`;
- policy text explicitly prevents low confidence, formal-match uncertainty, or partial group highlighting from making a complete case partial.

## Commands

```bash
python3 tests/selftest.py
python3 tests/test_adversarial_policy.py
python3 tests/validate_package.py
python3 -m py_compile scripts/*.py tests/*.py
```

## Observed results

- original synthetic DOCX extraction/result regression: passed;
- candidate source order and grouped mapping: passed;
- `first_member` group with partial yellow coverage remains one mapped candidate: passed;
- exact hash verification and deliberate mismatch detection: passed;
- structural result validation: passed;
- semantic policy controls: 16/16 present, with expected mix 7 KEEP, 7 EDIT, 1 NEEDS_REVIEW, 1 unable-to-determine;
- seven near-minimal pairs have opposite expected decisions;
- package/privacy validation and Python compilation: passed;
- no persistent DOCX/binary, credential, or personal path is included.

Run status: `success` for these synthetic checks only. Hidden-case semantic improvement is a reasoned candidate hypothesis, not a claimed platform score.
