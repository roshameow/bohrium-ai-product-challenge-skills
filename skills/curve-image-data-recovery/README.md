# Curve image digitizer — attempt-2 runtime repair

This text-only Skill converts a supplied PNG/JPG line or vertical-bar chart plus chart metadata into:

- `data.csv` with exact header `series,x,y`;
- `figure.svg` with editable SVG text and vector primitives;
- `result.json` with exact `case_id`, declared output-contract fields, status, calibration evidence, warnings, and uncertainty.

Recovered numbers are visual estimates, not original measurements. The source bitmap is never embedded in the SVG.

## Harbor invocation

The Skill is mounted at `/skills/weekly-skill`; official inputs are under `/input`; final artifacts belong in `/app/output`.

```sh
python3 /skills/weekly-skill/runtime_probe.py run /input /app/work /app/output
```

`runtime_probe.py` discovers `case.json`, referenced or actual chart image and metadata files, unwraps common wrapper shapes, merges case-level `case_id`/`output_contract` into `/app/work/effective_meta.json`, creates safe failure artifacts first, and invokes:

```sh
python3 /skills/weekly-skill/digitize.py <image> <meta.json> <output_dir>
```

The digitizer therefore always receives exactly three positional arguments. The exact selected paths/argv and decoder probe are saved in `/app/work/runtime_probe.json`.

Validate with:

```sh
python3 /skills/weekly-skill/validate_outputs.py /app/output --meta /app/work/effective_meta.json
```

## Install-free decoding

There is no mandatory third-party dependency:

1. Pillow is used if already installed.
2. PNG has a bundled Python standard library decoder (8-bit, non-interlaced grayscale/RGB/palette/RGBA variants).
3. Existing ImageMagick or ffmpeg may decode JPEG/other supported PNG variants through PPM.
4. If no backend can decode the input, all three final files still exist with an honest failed result.

Do not install packages or use network services during evaluation. `requirements.txt` documents Pillow only as optional.

## Input discovery

Selection priority is deterministic:

1. `/input/case.json` (or a recursively discovered case JSON);
2. explicitly referenced PNG/JPG and metadata/config/spec JSON paths;
3. otherwise chart-like image names (`chart`, `curve`, `plot`, `figure`) ahead of logos/icons;
4. otherwise the JSON with direct series plus plot/axis calibration.

Metadata fragments can be nested under `input`, `inputs`, `payload`, `materials`, `metadata`, `meta`, `chart_metadata`, `configuration`, `config`, `annotations`, or similar wrappers. Case-level contract fields are retained when calibration is in a separate file.

## Metadata aliases

The digitizer accepts:

- `plot`/`chart`/`figure`, `pixel_bounds`/`plot_bounds`/`bounds`;
- `x`/`x_axis`, `y`/`y_axis`, nested `domain`, pixel/value anchors/ticks;
- `series`/`datasets`/`curves`/`lines`;
- `name`/`label`, `color`/`colour`/`hex`, `type`/`chart_type`/`kind`;
- direct/list/JSON-Schema-like `output_contract` forms.

Schema placeholders are materialized with real artifact/status values where known; the actual case ID is never overwritten by a placeholder contract value.

## Failure contract

`runtime_probe.py` bootstraps `/app/output/data.csv`, `figure.svg`, and `result.json` before running extraction. Missing files, malformed wrappers, absent metadata, decoder failure, subprocess failure, or internal exceptions therefore remain gradable and explicit:

- `data.csv`: header only;
- `figure.svg`: editable explanatory text and axes;
- `result.json`: `status: failed`, exact case ID, declared contract fields, warnings and uncertainty.

## Algorithm scope

- linear x; linear/logarithmic/normalized y;
- multiple colored line series and filled vertical bars;
- explicit bounds/anchors or conservative frame inference;
- antialias/JPEG-aware color matching;
- long-gap splitting and nonzero/positive/negative bar baselines;
- editable vector-only SVG.

Unsupported or weak cases include arbitrary photos, 3-D plots, OCR-only axes, overlapping/near-identical traces, dark dense grids, unfilled bar outlines, and severe occlusion/compression.

## Package checks

```sh
python3 runtime_probe.py self-test
python3 -m py_compile digitize.py runtime_probe.py validate_outputs.py validate_package.py tests/test_digitize.py tests/test_runtime.py
python3 -m unittest discover -s tests -v
python3 validate_package.py
```

The runtime tests exercise external/nested metadata wrappers, explicit image aliases, multiple image candidates, schema/list contracts, missing inputs, safe failure output, and standard-library PNG decoding with Pillow disabled.

## Public link

`GITHUB_URL.txt` is preserved unchanged from attempt 1. This candidate does not publish or push anything.
