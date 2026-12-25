# examples — synthetic illustrative fixtures (NOT organizer cases)

Everything under `examples/` is **author-authored synthetic** material used to demonstrate
the interface and to run the end-to-end pipeline. It is **not** an organizer fixed case, not
a published paper's real figure, and **not** an official answer. The three official cases are
supplied by the platform at evaluation time (`/input/...`).

## Why the raster fixture is generated instead of shipped

The submission package accepts UTF-8 text resources only (no `.png`/binary files), so
`EX01-fig1.png` is generated deterministically by `examples/make_example.py` with a stdlib
PNG encoder (`zlib` + `struct`). The generated image is a 400×300 linear-axis bar chart with
axis pixels at x=51 / y=251, y ticks every 50 px (250→0, 50→100) and three bars whose tops
sit at y=150 / 110 / 90 → calibrated values 50 / 70 / 80 (MPa), each with ±0.5 px →
±0.25 MPa quantisation error.

## Files

| File | Role |
|---|---|
| `EX01/input.json` | synthetic `case.json` with `organizer_supplied_scope` (required image + table id) |
| `EX01/materials/material.json` | synthetic paragraphs + a markdown pipe table (`EX01-P003`) |
| `EX01/readings.json` | illustrative agent readings (fields to fill; labelled synthetic) |
| `EX01/illustrative/result.json` | output of the shipped pipeline on the generated fixture |
| `EX01/illustrative/readback.json` | `result_check.py` audit of that result |
| `make_example.py` | generates the PNG into a work dir and runs probe → assemble → result_check |

## Run it

```bash
python3 examples/make_example.py --out /tmp/figread-example
# prints: [make_example] status=answered ... readback=PASS 16/16
# outputs: /tmp/figread-example/{input,work,output}/...
```

`--update-example` copies the regenerated `result.json` / `readback.json` back into
`EX01/illustrative/` (only needed when the pipeline or example changes).

## Honest limits

- Values 50/70/80 MPa are **synthetic fixture geometry**, not real scientific data.
- The illustrative readings and result demonstrate the schema and the tool's real output on
  the generated PNG; they must not be cited as a benchmark of the official cases.
- Re-generating on a different zlib version may change the PNG bytes (and therefore the
  `sha256` recorded in `input.json` at generation time); the parsed numeric readings do not
  change.
