# Porous-material Chinese-English terminology Skill

A text-only, offline-runnable Skill package for the declared domain **多孔材料的气体吸附与孔结构表征 / porous-material gas adsorption and pore characterization**. It contains a reusable Skill, a ten-concept evidence-linked catalog, deterministic audit/build/maintain scripts, disclosed public fixtures, generated C01-C03 results, package tests and a SHA-256 manifest.

## Example directory layout

The example outputs (including the raw snapshots) are distributed as UTF-8 text in `reference-results.json`. References below to `results/` are to the expanded tree. Materialize them in a **new** directory with `python3 scripts/reference_results.py /tmp/demo-results` (choose a fresh path). Package tests and audit expand in temporary storage automatically. Do not unpack into the installed skill or overwrite your own outputs.

## Important fixture disclosure

The official downloaded `public-manifest.json` lists only the three `input.json` files and the three common instruction files. Those inputs reference `materials/` files, but **those files are absent from the manifest and were absent from a fresh authenticated download**. This package therefore does **not** pretend to reconstruct the omitted organizer files.

`public-cases/` contains **disclosed submission-authored frozen fixtures**. They preserve the C01 audit, C02 build and C03 maintenance business structure and use real publications only through bounded short quotations and locators. They are not organizer material and are not a prior contestant's result. In an evaluator environment, point the same pipeline at the actually supplied case materials.

## Package layout

| path | purpose |
|---|---|
| `SKILL.md` | agent-facing entry point: scope, input/output contract, protocol, boundary rules, commands, error handling |
| `SUBMISSION.md` | required three-part submission note (好任务 / 好作品 / 好效果) |
| `config/domain.json` | declared domain, scope, case targets and boundary rules |
| `config/term-catalog.json` | ten canonical concepts with stable IDs, aliases, relations, evidence references and review notes |
| `scripts/terminology_pipeline.py` | single deterministic offline engine for audit/build/maintain |
| `scripts/audit_case.py`, `build_case.py`, `maintain_case.py` | convenience entry points for C01-C03 |
| `scripts/audit_package.py` | strict package/contract audit |
| `scripts/update_manifest.py` | deterministic manifest writer/checker |
| `public-cases/C01-C03/` | frozen fixture inputs, sources, legacy tables, provenance and change requests |
| `results/C01-C03/` | generated outputs and untouched `raw/` copies |
| `tests/test_pipeline.py` | regeneration, boundary, deduplication, request-coverage, tamper and manifest tests |
| `REVIEW.md` | evaluator-style review findings and resolutions |
| `SOURCES_AND_METHOD.md` | source inventory, access states, quotation and network policy |
| `VALIDATION.md` | exact commands, expected counts and limits |
| `templates/README.md` | field-level output contract for reuse |

## Result snapshot

| case | collected | pending terms | source gaps | changes |
|---|---:|---:|---:|---:|
| C01 audit | 6 | 1 (`PENDING-HYST-001`) | 1 (`SRC-CN-JIA-2019`) | 7 |
| C02 build | 6 | 0 | 1 (`SRC-CN-JIA-2019`) | 0 |
| C03 maintain | 7 | 1 (`PENDING-BJH-PSD-001`) | 1 (`SRC-CN-JIA-2019`) | 10 |

Key corrections:

- C01: the legacy `孔容 → porosity` mismatch is corrected to `孔容 → pore volume`; `porosity` is kept separate as `PM-GAS-008`.
- C01/C03: approximate IUPAC pore-width boundaries are restored; `中孔` and `宏孔` remain justified Chinese aliases.
- C01/C03: BET surface area (`PM-GAS-005`) is kept distinct from general specific surface area (`PM-GAS-010`).
- C01/C03: adsorption-desorption isotherm (`PM-GAS-006`) is kept distinct from general adsorption isotherm (`PM-GAS-009`); the general term is no longer listed as an alias.
- C03: hysteresis loop (`PM-GAS-007`) is added as the seventh term, with a boundary saying loop shape is not a unique pore-geometry diagnosis.
- C03: the alternate IUPAC entry is merged by `work_id`; the inaccessible 2019 source is recorded as a source gap with no invented quote.
- C02: builds the six requested concepts, deliberately using the general specific-surface-area and general adsorption-isotherm concepts while keeping the narrower paired concepts in the catalog.

## Quick start

```bash
cd outputs
python3 scripts/audit_case.py
python3 scripts/build_case.py
python3 scripts/maintain_case.py
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py
python3 scripts/audit_package.py
python3 -m unittest discover -s tests -v
```

The scripts import only the Python standard library, make no network calls, and write deterministic result files. `run-log.json` timestamps vary between runs; the other result files are reproducible.

## Honest limits

- The organizer materials were not downloadable; the fixtures are disclosed substitutes, not recovered originals.
- The package uses short quotations only. Full papers, figures and paywalled attachments are not redistributed.
- `SRC-CN-JIA-2019` was not readable; it supports no accepted term.
- `SRC-EN-IUPAC-2015-ALT` is an alternate entry for the same `work_id`, not independent corroboration.
- The C02 build run does not claim external literature search or comprehensive coverage.
- Structural audit and tests do not constitute independent scholarly peer review.
- No benchmark baseline was run, so no quality or efficiency gain percentage is claimed.

## License

MIT for the submission-authored code and documentation. Quoted bibliographic material remains attributable to its cited rights holders; see `public-cases/LICENSES.md`.
