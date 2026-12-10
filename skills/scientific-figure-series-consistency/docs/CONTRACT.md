# Runtime and result contract

## Fixed runtime layout

| Purpose | Path |
| --- | --- |
| Skill mount | `/skills/weekly-skill` |
| Case | `/input/case.json` |
| Task | `/input/task.md` |
| Work directory | `/app/work` |
| Output directory | `/app/output` |
| Result metadata | `/app/output/result.json` |

The Skill never writes outside `/app/work` and `/app/output` (or the explicit
directories passed to the CLI). It does not require network access, credentials,
environment secrets or a competition API.

## CLI modes

```bash
python3 /skills/weekly-skill/scripts/series.py inventory --input-dir /input --output /app/work/inventory.json
python3 /skills/weekly-skill/scripts/series.py freeze    --input-dir /input --output /app/work/style_spec.frozen.json
python3 /skills/weekly-skill/scripts/series.py normalize --input-dir /input --style-spec /app/work/style_spec.frozen.json --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/series.py validate  --input-dir /input --output /app/output
python3 /skills/weekly-skill/scripts/series.py run       --input-dir /input --work /app/work --output /app/output
```

`run` is the usual entry point. `normalize` refuses a style spec that is not
marked frozen.

Useful options:

- `--renderer auto|none|<name>` — capability detection or an explicit tool.
- `--renderer-cmd '<argv template>'` — harness-supplied renderer; placeholders
  `{input}`, `{output}`, `{width}`, `{height}`.
- `--no-preview` — only when the case does not require a preview.

## result.json

Core fields always written:

| Field | Meaning |
| --- | --- |
| `case_id` | Exact case value; directory fallback only if the case omits it |
| `status` | `success`, `partial` or `failed` |
| `summary` | Short truthful description |
| `figures` | Output SVG relative paths |
| `previews` | Existing PNG relative paths (empty if not produced) |
| `style_spec` | `style_spec.json` |
| `asset_map` | `asset_map.json` |
| `artifacts` | Real files with bytes, SHA-256 and media type |
| `evidence` | Inventory/change/normalization/asset/style/render/validation paths |
| `change_log` | `evidence/change_log.json` |
| `validation` | `evidence/validation_report.json` |
| `render_report` | `evidence/rendering_report.json` |
| `limitations`, `uncertainties`, `warnings` | Honest constraints |
| `manual_review` | Ambiguities where source values were preserved |
| `run_id` | Deterministic hash of inputs, case/task and tool version |
| `tool_version`, `schema_version` | Provenance |
| `contract_adapter` | Declared/mapped/unmapped contract fields and type notes |

### Contract adaptation

`scripts/result_adapter.py` accepts:

- a list of field names;
- a JSON-Schema-like object with recursive `properties` and `required`;
- a table-like object or list of field -> type/spec;
- a case object containing `output_contract`, including common wrapper layers.

It maps common aliases explicitly (`figures`, `previews`, `style_spec`,
`asset_map`, `artifacts`, `evidence`, `change_log`, `validation`, `limitations`,
`status`, `run_id`, …), recursively fills nested objects, keeps declared JSON types,
and reports unmapped required fields. Validation also enforces required fields,
types, enum, string pattern/minLength and array minItems/maxItems. Unmapped fields
are present with a truthful `null`/empty fallback and the run becomes `partial`;
scientific values are never invented. `case_id` is always preserved exactly, including valid falsy values such
as numeric `0`. Contract aliases are refreshed after validation so no nested status
can contradict the top-level status.

## Status policy

- **success** — every requested SVG, style/asset config and required preview was
  produced, protected fingerprints match, contract fields/types are present.
- **partial** — editable SVGs/config exist but a declared figure is missing, a
  required preview is absent/blank/invalid, raster/PDF internals could only be
  copied, an asset stage is unverified, repeated object constructions differ,
  unsupported style ambiguity remains, or a contract constraint is unmet.
- **failed** — no safe, complete series could be produced: malformed/DTD/script/
  external SVG, missing required asset, contradictory organiser style mapping,
  path escape, no editable figures, or a protected fingerprint changed.

Exit codes: `0` for success/partial, `1` for failed, `2` for a validation re-check
that did not pass.

## Preview rendering

Detection order:

- macOS: `sips`, then `rsvg-convert`, `cairosvg`, `inkscape`, `magick`, `convert`;
- Linux: `rsvg-convert`, `cairosvg`, `inkscape`, `magick`, `convert`.

Each render logs the resolved executable, version, argv, return code, stderr tail,
measured PNG width/height and SHA-256. The PNG is accepted only if it has a valid
signature, expected dimensions/aspect ratio and decoded non-uniform visual content.
The report records non-transparent fraction, luminance range and content bounds.
No renderer -> no PNG and `partial`; CLI cannot disable a contract-required preview.

## Failure evidence

On a fatal input error the CLI writes `evidence/error.json` and a `result.json`
with `status: failed`, empty figure/preview claims and the real error message. It
does not leave a prior successful result in place when a later run fails.

## Security checks

- inputs and outputs reject symlinks;
- output names are basenames with duplicate-name detection;
- output paths must remain inside the requested output directory;
- SVG DTDs/entities, scripts, event handlers, `@import` and external HTTP/file
  references are rejected;
- XML is parsed with Python's standard parser after a DTD pre-check;
- no credentials or private host paths are written to the package;
- package files are UTF-8 text only, at most 50 files, 500 KB each, 2 MB total.
