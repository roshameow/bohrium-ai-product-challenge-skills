# Source-bound Citation & Fact Auditor

A reusable Skill for auditing scientific manuscripts against their cited sources and supplied evidence. It creates atomic claim records, checks semantic citation support, verifies source identity/version/status, audits factual/numerical consistency, methods, statistics, argument chains and applicable research-integrity disclosures, then returns evidence-linked findings with calibrated severity.

## Package contents

- `SKILL.md` — runtime entry point and complete workflow.
- `audit-rules.md` — normative verdict, disposition, severity and evidence rules.
- `output-contract.md` — default runtime artifacts and JSON structure.
- `check_result.py` — standard-library runtime result structural/traceability validator.
- `validate_package.py` — text/size/frontmatter/package validator.
- `MANIFEST.txt` — SHA-256 manifest for every package file except the manifest itself.
- `examples/synthetic_case.json` — deliberately synthetic invocation example.
- `examples/synthetic_result.json` — deliberately synthetic output used only to test the contract.
- `evidence/design-basis.md` — official external references that informed status and statistical-reporting checks.
- `SUBMISSION.md` — competition-facing description.
- `GITHUB_URL.txt` — direct link to this public Skill directory.

No fixed official case answer or hidden-test content is included.

## Installation

Place this directory at `/skills/weekly-skill`, preserving relative files. The evaluator loads `SKILL.md`.

The Skill has no Python package dependency. Runtime document extraction uses tools supplied by the evaluation environment. `check_result.py` requires Python 3 only.

## Invocation

Give the Agent the official case input and ask it to audit the supplied manuscript/materials. The Skill instructs the Agent to read:

- `/input/case.json`;
- `/input/task.md` or `task.md`;
- all local files referenced by the case.

It works under `/app/work` and writes actual results under `/app/output`.

## Runtime result

At minimum:

```text
/app/output/
├── result.json
├── review_report.md
├── change_log.md
└── evidence/
    ├── source_register.json
    ├── claim_ledger.json
    ├── audit_log.jsonl
    └── locator_map.md
```

The case-specific output contract takes precedence over the default contract in this package.

## Validation

```bash
python3 /skills/weekly-skill/check_result.py /app/output/result.json
```

For the bundled synthetic example and whole package:

```bash
python3 check_result.py examples/synthetic_result.json --no-artifact-check
python3 validate_package.py
```

The runtime validator checks structure, controlled labels, finding/claim IDs, evidence fields and status consistency. The package validator checks UTF-8 text-only contents, required files, frontmatter and challenge size limits. It cannot certify quotation fidelity or scientific correctness; those require checking the actual source files.

## Method in brief

1. Freeze the case contract and inventory/hash actual inputs.
2. Extract page/section/line-addressable text, with OCR fallback and quality labels.
3. Build a source register with document role, version and publication status.
4. Split in-scope manuscript statements into atomic claims.
5. Run six facets: factual claims, citation support, method design/reporting, statistics, argument chain, and academic norms.
6. Write one evidence-linked finding per distinct problem; also preserve checked passes and unassessed items.
7. Recommend the smallest defensible repair.
8. Validate machine-readable output and artifact references.

## Safety and limits

- The supplied scientific source is authoritative; filenames and metadata are not.
- Source metadata can establish identity/status but cannot establish semantic support.
- Missing reporting is not proof that a method was not performed.
- A retraction/correction signal is confirmed through an authoritative record before use.
- No defect is forced; a zero-finding audit is valid when coverage and checked passes demonstrate real review.
- No benchmark scores or efficiency claims are made without an actual controlled comparison.
- Unavailable/paywalled sources produce `needs_verification`, not guessed verdicts.

## Maintenance

When revising controlled labels or required fields, update all of:

1. `audit-rules.md`;
2. `output-contract.md`;
3. `check_result.py`;
4. the synthetic example;
5. the version/change note in `SOLUTION.md` outside this package.


### Offline passage replay

`check_result.py` checks structure and required artifact paths. `replay_sources.py` is a separate local provenance check for findings and ledger quotations, not a scientific reviewer. Run `python3 -B selftest.py` from this directory for 25 paired checks, or try the synthetic engineering example in a fresh temporary directory:

```sh
w=$(mktemp -d)
python3 -B -c 'import sys,pathlib,selftest; assert selftest.run(pathlib.Path(sys.argv[1]),"exact")' "$w"
python3 -B replay_sources.py "$w/result.json" --root "$w"
```

The demo is a mechanical fixture, not a complete research audit. In a real audit point `--root` at a trusted directory containing only the intended snapshots. See SKILL.md for the profile. The tool checks a pinned native snapshot (up to 16 MB per file), a single page and inclusive line range, one whitespace-normalized occurrence, explicit manuscript/claim links, and coverage of cited IDs for verified citation findings. Review `issues` on exit 1. `claims_without_finding` may include correctly supported statements. Check passes, unresolved citations, comparisons, source provenance, OCR and semantic support manually. A legitimate alternative quotation range can require review; failure does not assert a contradiction.
