---
name: curve-image-digitizer
version: 3.0.0
description: Execute a supplied PNG/JPG line or vertical-bar chart case by reading the real case, metadata, and image; building a case-specific three-argument digitizer; and inspecting editable CSV/SVG outputs.
---

# Execute the real chart case

Do not answer with advice or only run a package self-test. Finish the real files in `/app/output`.

## 1. Read before coding

```bash
mkdir -p /app/work /app/output
find /input -maxdepth 3 -type f -print | sort
```

Read complete `case.json` (if present), task text, and every referenced JSON. Open the actual PNG/JPG with the harness image viewer or another available image-inspection tool. Do not select by filename alone.

Write `/app/work/observations.md` with real paths for `CASE`, `IMAGE`, and `META`; exact `case_id` and `output_contract`; image format/dimensions; plot bounds; axis ranges/scales/labels; series names/colors/types; legend and bar baseline; visible shape, overlap, compression, grid, and ambiguity. Record missing facts instead of inventing them.

## 2. Save partial artifacts now

Use the real case path; if there is no separate case file, use the metadata JSON.

```bash
python3 /skills/weekly-skill/artifact_guard.py init --case "$CASE" --output /app/output
```

Never leave `/app/output` empty if later work fails.

## 3. Probe what is actually installed

```bash
python3 - <<'PY'
import importlib.util
for n in ('PIL','cv2','numpy','imageio','matplotlib'):
    print(n, bool(importlib.util.find_spec(n)))
PY
for x in python3 magick convert identify ffmpeg; do command -v "$x" || true; done
file "$IMAGE"
```

Use installed tools only; do not install packages or use the network. Confirm the chosen decoder opens this image.

## 4. Create `/app/work/digitize.py`

Read `/skills/weekly-skill/reference_digitizer.py`. Copy it to `/app/work/digitize.py` only if its assumptions fit the observed case: declared colors, explicit plot bounds, linear x, linear/log/normalized y, and colored lines or filled vertical bars. Adapt it for the actual metadata shape, decoder, legend/grid, color tolerance, and chart type. If the assumptions fail, write a smaller case-specific replacement.

Create `/app/work/effective_meta.json` from the actual metadata, preserving exact `case_id` and `output_contract`; normalize only fields the runtime needs. Never use bundled examples as case data.

The runtime must accept exactly:

```text
digitize.py <image> <meta.json> <output_dir>
```

Calibrate pixels from supplied bounds/anchors. For y pixel `p`, visible height fraction is `(bottom-p)/(bottom-top)`; apply the declared linear, log-space, or normalized mapping. Separate declared colors with antialias/JPEG tolerance, preserve real gaps, and recover bar centers/endpoints relative to the declared or observed baseline.

SVG text must be `<text>` and data must be real `<polyline>`, `<path>`, `<circle>`, `<line>`, or `<rect>` objects. Never embed the source bitmap, base64, `foreignObject`, or scripts.

## 5. Execute exactly three arguments

```bash
python3 /app/work/digitize.py "$IMAGE" /app/work/effective_meta.json /app/output
```

Required finals:

- `data.csv`, exact header `series,x,y`;
- `figure.svg`, editable text and vector data;
- `result.json`, exact case/contract fields plus honest status, evidence, warnings, and uncertainty.

## 6. Inspect meaning, not just exit code

```bash
wc -l /app/output/data.csv
head -n 12 /app/output/data.csv
cat /app/output/result.json
python3 /skills/weekly-skill/artifact_guard.py validate --case "$CASE" --output /app/output
```

Then:

1. Compare each series' CSV count, x/y range, turning points, gaps, or bar heights with the actual image and metadata.
2. Parse and render/open the SVG; compare axes, labels, colors, legend, and curve/bar shapes with the source. Confirm editable vectors and no raster.
3. Check at least three recovered values per nonempty series by converting their source pixels through the calibration.
4. Repair `digitize.py` or `effective_meta.json`, rerun the exact command, and re-inspect when wrong.

Use `success` only for useful data and a matching editable redraw; `partial` for meaningful incomplete recovery; `failed` when no defensible data can be recovered. Always retain the three artifacts and exact reason.
