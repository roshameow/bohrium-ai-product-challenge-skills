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
python3 -m unittest discover -s tests -v
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py --check
```

Verified attempt-2 counts remain identical to the 87-point baseline:

| case | collected | pending terms | source gaps | evidence | changes |
|---|---:|---:|---:|---:|---:|
| C01 | 6 | 1 | 1 | 16 | 7 |
| C02 | 6 | 0 | 1 | 15 | 0 |
| C03 | 7 | 1 | 1 | 19 | 10 |

The package uses only the Python standard library. The package audit verifies exact evidence quote/locator/digest equality, readable-source status, bilingual definitions, deterministic shared run IDs, version/redirect provenance, source-work deduplication, request coverage, declared counts, scientific boundaries, fixture disclosure, text-only file types, credential patterns and manifest integrity.

The **19 tests** include fixed-case regeneration and adversarial checks for: non-empty fabricated evidence, evidence ownership, blank definitions/boundaries, unknown build topics, unmatched legacy rows, domain mismatch, deterministic run IDs, evidence-aware lookup, and a separate gene-editing domain whose required excerpt exists only on a same-work alternate source.

These checks establish reproducibility and evidence integrity; they do not constitute independent scholarly peer review or a same-budget baseline comparison.
