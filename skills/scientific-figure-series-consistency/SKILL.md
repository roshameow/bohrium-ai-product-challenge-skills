---
name: scientific-figure-series-consistency
description: Normalize a supplied series of editable scientific SVG figures to one frozen, reusable semantic style while preserving geometry, node count, text meaning, units and asset-object correspondence, and emit a contract-complete result.json plus honest evidence. Use when multiple related figures need consistent typography, role-based colors, strokes, panel labels and reusable asset/style configuration.
---

# Scientific figure series consistency

Use this Skill to turn a supplied series of editable scientific SVGs (plus
optional assets, style rules, terms and environment files) into a style-unified
series and a reusable `style_spec.json` + `asset_map.json`, without redrawing or
regenerating scientific content.

## Runtime paths

- Read `/input/case.json`, `/input/task.md`, every supplied figure/asset/style/
  terminology/environment file, and `/input/environment/resources.yaml` if present.
- Work in `/app/work`.
- Write all deliverables to `/app/output`.
- Helper CLI: `/skills/weekly-skill/scripts/series.py` (fallback: `scripts/series.py`
  beside this file).
- Package validator: `/skills/weekly-skill/scripts/validate_package.py`.

## Required workflow

### 1. Read the complete contract first

Read the whole task, case and `output_contract`. Record `case_id`, every contract
field and type, requested previews/dimensions, reference figure, organiser style
rules and asset mappings. Do not infer scientific facts from filenames.

### 2. Inventory before transforming

```bash
python3 /skills/weekly-skill/scripts/series.py inventory \
  --input-dir /input --output /app/work/inventory.json
```

Inventory every file with size and SHA-256 and classify figure, asset, style,
terms, manifest, environment, raster or other. Parse SVGs safely and record
panels, text, colors, strokes, fonts, dimensions, viewBox, IDs/classes, markers,
asset references and structural fingerprints. Do not modify inputs.

### 3. Freeze a reusable style before normalization

```bash
python3 /skills/weekly-skill/scripts/series.py freeze \
  --input-dir /input --output /app/work/style_spec.frozen.json
```

The candidate style is inferred from the series/reference plus organiser rules:
semantic roles, typography, stroke tokens, dash rules, marker/icon policy, panel
label format and export/preview settings. The frozen spec records provenance and
`frozen_spec_sha256`; normalize only with a frozen spec.

### 4. Normalize and export editable SVGs + previews

```bash
python3 /skills/weekly-skill/scripts/series.py run \
  --input-dir /input --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output
```

`run` performs inventory -> freeze -> normalize -> render -> validate. It writes
normalized SVGs, PNG previews when a renderer is available, `style_spec.json`,
`asset_map.json`, evidence/change logs and `result.json`.

### 5. Validate and report honestly

```bash
python3 /skills/weekly-skill/scripts/series.py validate \
  --input-dir /input --output /app/output
```

Re-parse every output SVG, compare protected fingerprints before/after, verify
role colors and typography, resolve every href, measure every preview, and check
all `output_contract` fields. Read `result.json`; never upgrade `partial`/`failed`
merely because a command exited zero.

## Preservation-first rules (non-negotiable by default)

Do not change unless the case explicitly authorizes it and the change is logged:

- element count, element order, parent/child topology, IDs/classes;
- `viewBox`, width/height, transforms, path `d`, points, x/y/cx/cy/r/rx/ry and
  every data coordinate;
- arrow direction, panel order/orientation, node count and layout geometry;
- text meaning, units, sample labels, numbers, chemical names and annotations;
- asset-object correspondence or the target of a `<use>`/`<image>` reference.

Style-only changes are allowed: semantic paint, font family/size/weight/style,
letter spacing, stroke width/dash/join, panel-label formatting, marker paint and
root `data-style-*` metadata attributes (no new nodes).

Default `layout.mode = frozen`. Repositioning/resizing is not performed. If a case
demands layout surgery, refuse that part or return `partial`; do not silently
reflow scientific artwork.

## Semantic colour rules

- Resolve roles from `data-role`/`data-semantic-role`, organiser `role_map`,
  asset-map roles, supplied terms, then class/ID tokens and nearest ancestor role.
  Propagate an explicit `<use>` role to its exact internal fragment; propagate a
  mapped external-asset role to that asset document before normalizing its subtree.
- Change paint only through a role or an explicit organiser rule. Never run a
  global find/replace on every hex value.
- Apply fill canonical values to fills and stroke canonical values to strokes,
  preserving alpha. Leave `url(#gradient)`, `none`, patterns and non-solid paints
  untouched and record them for review.
- Keep two roles distinct even when their source colors differ; if organiser rules
  force one colour onto two roles, report a contradiction instead of collapsing
  categories.
- Near-black stroke/text variants may be consolidated to one neutral token; this
  is logged and never applied to chromatic semantic fills.

## Asset rules

- Validate every organiser asset mapping by path, SHA-256, role, figure/stage and
  required flag. A resolved path is not sufficient: every required asset must be
  referenced by its declared figure, or the run fails rather than claiming use.
  Reject absolute paths, network URLs, symlinks and path escapes.
- Never substitute a visually similar asset for a scientifically different object.
  Only an exact organiser mapping or exact SVG reference is authoritative.
- Normalize mapped SVG assets with the same frozen spec; preserve the referenced
  fragment ID. Resolve both direct hrefs and safe local CSS `url(...)` resources,
  copy them into the output, and log each rewrite with source/output hashes and use sites.
- Raster/PDF assets may be copied byte-identically for rendering, but must be
  reported as not editably restyled (`partial`), never claimed as normalized.

## Rendering rules

- Detect a declared renderer at runtime (`rsvg-convert`, `cairosvg`, `inkscape`,
  ImageMagick, `sips`, or a harness-supplied command). Record command, version,
  return code, measured PNG dimensions and SHA-256; decode common PNG outputs to
  reject fully transparent or visually uniform previews and record content bounds.
- If previews are required and no renderer exists or rendering fails, keep the
  editable SVGs and return `partial`; never write a placeholder or fabricated PNG.
- Generative/image models may inspect the preview for visual QA only. They must
  not regenerate scientific geometry or content. For a raster-only case, either
  reconstruct editable SVG from supplied evidence or return `partial`/`failed`.

## result.json adapter

Use `scripts/result_adapter.py` through the CLI. It preserves top-level or
unambiguously wrapped `case_id` exactly (including `0`), recursively accepts nested
JSON-Schema and table-style contracts, maps known fields, keeps declared JSON types,
reports unmapped/required fields, and never invents scientific values. Conflicting
wrapped metadata is a failure, not a guess. Re-adapt after validation so nested or
aliased status fields cannot contradict the top-level status. Always include status, figures,
previews, style/asset config paths, artifacts, evidence/change logs, limitations,
uncertainties and requested/produced coverage. Enforce practical contract constraints
such as required fields, types, enums, patterns and `minItems`. Use `failed` when
required safe inputs/assets are unusable; use `partial` for missing declared figures,
unverified asset stages, inconsistent repeated-object constructions, missing previews
or unsupported style dimensions while retaining valid editable outputs.

## Safety

Reject DTD/ENTITY declarations, scripts, event handlers, external HTTP/file
references, symlinks in inputs, duplicate output names and output path traversal.
Do not use network access, credentials or competition APIs. Keep the submitted
package text-only; runtime PNG/PDF outputs are produced only in `/app/output`.

## Package map

- `scripts/series.py` - inventory/freeze/normalize/validate/run CLI
- `scripts/svgkit.py` - safe SVG parsing, CSS/inheritance, colours, fingerprints
- `scripts/style_engine.py` - role inference, frozen style, normalization
- `scripts/result_adapter.py` - explicit output_contract mapping
- `scripts/validate_package.py` - text-only/size/frontmatter/secret checks
- `schemas/`, `templates/`, `docs/` - field references and examples
- `tests/run_tests.py` - synthetic end-to-end tests
