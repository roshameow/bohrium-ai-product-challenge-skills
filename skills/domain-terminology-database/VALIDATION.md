# Validation

Run from the package root:

```bash
python3 scripts/audit_case.py
python3 scripts/build_case.py
python3 scripts/maintain_case.py
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py
python3 scripts/audit_package.py
python3 scripts/query_terms.py 滞后环 --exact --evidence
python3 scripts/query_terms.py 孔容 --confusables
python3 scripts/query_terms.py porosity --deprecated
python3 scripts/query_terms.py --result results/C03 --check-index
python3 scripts/quality_report.py --package .
python3 -m unittest discover -s tests -v
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py --check
```

Verified counts remain identical to the 93-point baseline for terms, evidence and changes, and add deprecation and ambiguity coverage:

| case | collected | pending terms | source gaps | evidence | changes | deprecations | ambiguity guards |
|---|---:|---:|---:|---:|---:|---:|---:|
| C01 | 6 | 1 | 1 | 16 | 7 | 3 | 6 |
| C02 | 6 | 0 | 1 | 15 | 0 | 0 | 6 |
| C03 | 7 | 1 | 1 | 19 | 10 | 3 | 6 |

The package uses only the Python standard library. The package audit verifies exact evidence quote/locator/anchor equality, source version/retrieval/domain fidelity, readable-source status, bilingual definitions, deterministic shared run IDs, version/redirect provenance, source-work deduplication, deprecation redirects, ambiguity-guard coverage, index reproducibility, request coverage, declared counts, scientific boundaries, fixture disclosure, text-only file types, credential patterns and manifest integrity.

The **30 tests** include fixed-case regeneration and adversarial checks for: non-empty fabricated evidence, evidence ownership, blank definitions/boundaries, unknown build topics, unmatched legacy rows, domain mismatch, deterministic run IDs, evidence-aware lookup, generic-locator rejection, missing source fidelity fields, same-work version disagreement, deprecation redirect validation, ambiguity-guard partitioning, index determinism, confusable/deprecation retrieval, a separate molecular-biology domain whose required excerpt exists only on a same-work alternate source, and a separate electrochemistry domain with a homonym guard.

## Same-case coverage comparison (package versions, not a model benchmark)

Both versions are run on the identical frozen C01-C03 fixtures; the only variable is the Skill package. Counts are read directly from the emitted records.

| capability | previous package (93.0) | current package |
|---|---:|---:|
| bilingual definitions on collected terms | 21/21 | 21/21 |
| evidence rows with exact quote+locator | 50/50 | 50/50 |
| evidence rows with source version/retrieval/domain | 0/50 | 50/50 |
| evidence rows whose specific anchor is validated by the audit | not enforced | 50/50 enforced |
| recorded deprecations / supersession redirects | 0 | 6 (3 + 3) |
| ambiguity guards emitted with criterion+safe test | 0 | 18 (6 per case) |
| deterministic lookup index artifacts | 0 | 3 cases, reproducible |
| fixed/adversarial tests | 19 | 30 |

This table compares the package's own two versions on the same inputs. It is **not** a same-budget baseline-Agent benchmark and is not used to claim a quality or efficiency percentage.

These checks establish reproducibility, evidence fidelity and coverage; they do not constitute independent scholarly peer review or a same-budget baseline comparison.
