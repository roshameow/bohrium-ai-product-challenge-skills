# Scientific figure series consistency

A text-only, self-contained Skill for Bohrium challenge `challenge-c6011c12`
(“scientific figure series asset and style consistency”). It normalizes a series
of editable scientific SVG figures to one frozen semantic style while preserving
scientific geometry, structure, text and asset correspondence.

The package does not bundle official assets, generated images or the audited
reference implementations. All tests use synthetic fixtures created in a
temporary directory.

## What it produces at runtime

- normalized editable SVGs for every supplied series figure;
- normalized supplied SVG assets and an explicit `asset_map.json`;
- a versioned, reusable `style_spec.json` with provenance and per-figure records;
- PNG previews when a declared renderer is available;
- `evidence/inventory.json`, `evidence/change_log.json`,
  `evidence/normalization_report.json`, `evidence/asset_resolution.json`,
  `evidence/rendering_report.json`, `evidence/validation_report.json`;
- a contract-complete `/app/output/result.json` with honest status and limits.

## Run

```bash
# full, contract-aware workflow
python3 scripts/series.py run \
  --input-dir /input --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output

# individual stages
python3 scripts/series.py inventory --input-dir /input --output /app/work/inventory.json
python3 scripts/series.py freeze    --input-dir /input --output /app/work/style_spec.frozen.json
python3 scripts/series.py normalize --input-dir /input --style-spec /app/work/style_spec.frozen.json \
  --work /app/work --output /app/output
python3 scripts/series.py validate  --input-dir /input --output /app/output
```

Useful options: `--renderer none` to exercise honest partial status,
`--renderer-cmd '<template with {input} {output} {width} {height}>'` for a
harness-provided renderer, and `--no-preview` only when the case explicitly does
not require a preview.

## Design

- **Standard library only** for parsing, inference, rewriting, hashing and PNG
  header measurement. External renderers are capability-detected tools.
- **Freeze before normalize**: inference is written to a versioned style spec with
  `frozen_spec_sha256`; normalization consumes that spec.
- **Role-based colour**: no global color replacement. Fills and strokes are
  normalized through semantic roles; ambiguous/shared mappings are preserved for
  manual review.
- **Frozen geometry**: element count/order, `viewBox`, transforms, path data,
  points, positions and non-panel text are hashed before/after and must match.
- **Asset integrity**: organiser mappings and exact SVG references are
  authoritative; missing required assets fail honestly; no visual substitution.
- **No fake images**: missing renderer -> `partial`, never a placeholder PNG.

See `docs/METHOD.md` for inference rules and `docs/CONTRACT.md` for runtime and
`result.json` behavior.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_package.py --root .
```

The 26-test synthetic suite covers two-figure unification, distinct semantic
colours, contrast-label preservation (including SVG `currentColor`), inherited/style-attribute normalization,
frozen fingerprints, panel labels, required-asset usage and missing assets, DTD/malformed/external/CSS-URL
rejection, deterministic output, exact falsy/top-level/wrapped `case_id`, recursive
JSON-Schema and table-style contracts, contradictory wrapped metadata, explicit
basename figure declarations, status-alias consistency, raster-reference rewriting,
renderer-unavailable partial status, and the text-only package validator.

## Limits

- The CSS engine supports simple selectors and common inherited/presentation
  properties, not arbitrary CSS cascade or animations.
- `foreignObject` and raster/PDF artwork are preserved/copied honestly but cannot
  be editably restyled.
- Layout reflow, node insertion/deletion and scientific redrawing are out of scope.
- No network, credentials or competition APIs are used.
