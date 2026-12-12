# Validation

Run from the package root:

```bash
python3 scripts/audit_case.py
python3 scripts/build_case.py
python3 scripts/maintain_case.py
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py
python3 scripts/audit_package.py
python3 -m unittest discover -s tests -v
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py --check
```

The manifest must be refreshed **after** regenerating case results because each run writes fresh timestamps to `run-log.json`. The unit tests regenerate cases only in temporary directories, so they do not change committed results.

Verified first-version counts:

| case | collected | pending terms | source gaps | evidence | changes |
|---|---:|---:|---:|---:|---:|
| C01 | 6 | 1 | 1 | 16 | 7 |
| C02 | 6 | 0 | 1 | 15 | 0 |
| C03 | 7 | 1 | 1 | 19 | 10 |

The package uses only the Python standard library at case runtime. `audit_package.py` checks required files and fields, evidence-to-term ownership, source/excerpt resolution, unique `work_id` values after deduplication, request coverage, declared counts, scientific boundary distinctions, fixture disclosure, text-only file types, obvious credential patterns, and manifest integrity.

These checks establish structural consistency and reproducibility of the frozen fixtures; they do not constitute independent scholarly peer review or a same-budget baseline comparison.
