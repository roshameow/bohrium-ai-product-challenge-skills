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

The 36-test synthetic suite adds targeted multi-panel/nested-SVG cases, CSS
variables and `unset`, safe local stylesheet `url(...)` raster copying/rewriting,
embedded-raster provenance, internal `<use>` role propagation, reference-led
font selection and absolute-unit normalization, declared figure order/coverage,
asset-stage verification, repeated-object construction checks, contract `minItems`,
and decoded PNG visual-content QA. It retains the original coverage for semantic
colours, frozen fingerprints, required assets, unsafe SVG/CSS rejection, recursive
contracts, status aliases, deterministic output and package legality.

## Limits

- The CSS engine supports simple selectors, `:root` custom properties, `var(...)`,
  inheritance and safe ledgered local `url(...)` resources, but not arbitrary
  pseudo-classes, sibling selectors, animation or every shorthand.
- `foreignObject` and raster/PDF artwork are preserved/copied with hashes and
  reference provenance but cannot be editably restyled.
- Layout reflow, node insertion/deletion and scientific redrawing are out of scope.
- No network, credentials or competition APIs are used.
