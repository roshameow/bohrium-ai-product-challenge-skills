# Curve image digitizer — attempt 3

This candidate deliberately changes the evaluator interaction model.

Attempts 1 and 2 centered a packaged generic extractor and then a large automatic Harbor bootstrap. Both received final score 0 despite valid traces, tests, dry-runs, and complete Harbor replay. This package instead makes the evaluator agent read and execute the actual case.

## Runtime approach

The evaluator must:

1. read `case.json`, the real metadata, and the real PNG/JPG;
2. inspect the source image and record observed axes/series/chart structure;
3. create partial required artifacts immediately with `artifact_guard.py`;
4. probe installed image libraries and command-line tools;
5. create `/app/work/digitize.py` by adapting `reference_digitizer.py` or replacing it for the observed case;
6. run the exact contract:

```bash
python3 /app/work/digitize.py <actual-image> /app/work/effective_meta.json /app/output
```

7. inspect actual CSV values and the rendered/editable SVG against the source image, repair, and rerun.

The package does not contain a top-level discovery runner and does not hide case selection behind automatic wrapper logic.

## Files

- `SKILL.md` — imperative agent execution workflow.
- `reference_digitizer.py` — compact, readable starting point for declared-color line and filled vertical-bar charts. It supports Pillow when installed and common 8-bit non-interlaced PNG without third-party packages.
- `artifact_guard.py` — small helper that creates early partial artifacts and validates final structure/contract presence. It does not choose inputs or run extraction.
- `tests/` — synthetic line/bar, contract, and failure checks.
- `SUBMISSION.md` — required entry summary.
- `GITHUB_URL.txt` — preserved public link; this candidate does not publish or alter it.

## Boundaries

The reference implementation expects explicit plot pixel bounds, numeric axis domains, declared series colors, linear x, linear/log/normalized y, and colored lines or filled vertical bars. The Skill explicitly requires case-specific adaptation when the real input differs.

Recovered values are visual estimates, not original measurements. The final SVG must use editable text and vector objects and must never embed the source raster.

## Local checks

```bash
python3 -m py_compile artifact_guard.py reference_digitizer.py tests/test_v3.py
python3 -m unittest discover -s tests -v
```
