---
name: curve-image-digitizer
description: Recover visible line/bar chart data from PNG/JPG inputs and redraw editable SVG, with Harbor input discovery, exact case/result contract preservation, and safe failure artifacts.
---

# Curve image digitizer — mandatory Harbor workflow

Use this Skill for the supplied two-dimensional line-chart or vertical-bar-chart case. Values are estimates from visible pixels, not recovered original measurements.

## Do this, not just describe it

The evaluator installs this directory at `/skills/weekly-skill`. **You must execute the runner once before answering.** Do not stop after reading files or giving advice. Do not run `pip install` and do not assume the current directory is the Skill directory.

```sh
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/runtime_probe.py run /input /app/work /app/output
```

The runner reads `/input/case.json` when present, searches all of `/input` for referenced/actual PNG/JPG and metadata JSON files, unwraps common `input`/`materials`/`payload`/`metadata`/`chart_metadata` shapes, writes `/app/work/effective_meta.json`, creates safe failure artifacts first, and then invokes the required runtime script with **exactly three positional arguments**:

```sh
python3 /skills/weekly-skill/digitize.py <actual-image> /app/work/effective_meta.json /app/output
```

It records the exact argv and selected files in `/app/work/runtime_probe.json`. Final files must remain at these exact paths:

- `/app/output/data.csv` — exact header `series,x,y`;
- `/app/output/figure.svg` — editable text and real vector objects, never an embedded raster;
- `/app/output/result.json` — exact `case_id`, all declared `output_contract` fields, honest status/evidence/uncertainty.

After the runner, inspect rather than replace its artifacts:

```sh
cat /app/work/runtime_probe.json
cat /app/output/result.json
python3 /skills/weekly-skill/validate_outputs.py /app/output --meta /app/work/effective_meta.json
```

A validation error means report `partial`/`failed`; do not invent data. Even when image, metadata, decoder, or extraction is unavailable, keep the three generated files. `data.csv` must then be header-only and `figure.svg` must explain the failure with editable text.

## Discovery and selection rules

1. Treat `/input/case.json`, its exact `case_id`, `output_contract`, referenced files, and actual files as authoritative.
2. Prefer an explicitly referenced image (`image`, `chart_image`, `figure`, `raster`, or material path). Otherwise choose the chart-like PNG/JPG, not a logo/icon/thumbnail.
3. Prefer explicitly referenced metadata/config/spec JSON. Otherwise choose the JSON containing series plus plot/axis calibration. Metadata may be nested under wrappers such as `input`, `payload`, `metadata`, `meta`, `chart_metadata`, `configuration`, or `materials`.
4. Keep case-level contract fields while merging chart calibration from a separate metadata file. Never use an example JSON as the official case.
5. Work only under `/app/work` and `/app/output`; never write into `/input` or the mounted Skill.

## Decoder behavior

No install step is required. The runtime tries, in order:

1. already-installed Pillow;
2. the bundled standard-library decoder for 8-bit non-interlaced PNG;
3. already-installed ImageMagick or ffmpeg as a JPEG/PNG-to-PPM fallback.

If none can decode the actual file, the run still emits contract-complete failed artifacts. Do not spend the case budget installing packages or using network services.

## Extraction boundaries

- Supported: linear x; linear/log/normalized y; colored line series; filled vertical bars; declared or inferred plot bounds; declared series colors and optional bar baselines.
- Colors are separated with antialias/JPEG-aware distance. Near-identical colors, neutral/black traces, overlap, long gaps, heavy compression, and uncertain frame inference lower status.
- Long gaps stay split; positive/negative bars use the visible endpoint farther from the baseline.
- SVG may contain `<text>`, `<polyline>`, `<circle>`, `<rect>`, `<line>`, or `<path>`, but never `<image>`, data URLs, base64, scripts, or `foreignObject`.

## Runtime probe

For a fast package-level diagnostic (not an official-case answer):

```sh
python3 /skills/weekly-skill/runtime_probe.py self-test
```

This generates a temporary PNG using only the standard library and verifies discovery, the exact three-argument digitizer call, contract fields, and the required artifacts without Pillow.
