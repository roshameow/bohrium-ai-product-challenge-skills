# Example cases

Four synthetic cases that exercise the Skill end to end. Each case directory
contains:

* `requirements.json` — a real technical requirement file in one of the accepted
  shapes (flat, nested wrapper, alternate spellings);
* `figure.py` — a real `make_figure()` implementation returning a matplotlib
  Figure (no clock, no random state, so runs are reproducible);
* `expected/expectations.json` — the **hand-written** expectation recorded before
  the first run, plus a labelled `illustrative_notice`.

They are examples, not answers: no artwork is shipped (the package is text-only)
and the platform's hidden cases are never contained here.

| case | shape exercised | requirements | expected outcome |
|---|---|---|---|
| `case-EX01-tiff` | flat requirements | 180×120 mm, 300 dpi, RGB, LZW, min line width 0.5 pt, 4 px content margin, 8 MB cap | `success`, all 13 metrics pass |
| `case-EX02-pdf-wrapper` | wrapper (`technical_requirements`), inherited `case_id`, sibling import (`style_helper.py`), relative read (`label.txt`), one unrecognised publisher field | 90×60 mm vector PDF, 144 dpi, embedded fonts, min line width 0.5 pt, 2 px margin, 4 MB cap | `success`; the unrecognised field is retained in `uncertainties` |
| `case-EX03-eps-alpha` | alternate dimension keys (`width_mm`/`height_mm`), transparency `preserve` | 120×80 mm EPS, 200 dpi, embedded fonts, vectors retained | `partial`: only `transparency` fails — PostScript cannot carry live alpha |
| `case-EX04-rgba-tiff` | `size_mm` list, `resolution` object, lowercase `deflate`, RGBA | 80×60 mm transparent RGBA TIFF, 150 dpi | `success`: RGBA implies preserve-transparency and is measured on the real alpha band |
| `case-EX05-cmyk-pdf` | flat requirements, `color_mode: CMYK` | 90×60 mm vector PDF, 144 dpi, embedded fonts, vectors retained, 2 px margin | `success`: DeviceCMYK operators in the written file — `ghostscript-verified` when Ghostscript is present and verifies, otherwise `python-operator-rewrite`; must pass with Ghostscript absent |
| `case-EX06-gray-eps` | `width_mm`/`height_mm`, `color_mode: GRAY` | 120×80 mm EPS, 200 dpi, embedded fonts, vectors retained | `success`: DeviceGray operators, RGB and CMYK absent; converted by the pure-Python rewrite (Ghostscript's EPS output does not verify), and must pass with Ghostscript absent |

How to reproduce one case:

```bash
python3 scripts/export_artwork.py examples/case-EX01-tiff/requirements.json \
        examples/case-EX01-tiff/figure.py /tmp/ex01
python3 scripts/validate_outputs.py examples/case-EX01-tiff/requirements.json /tmp/ex01
cat /tmp/ex01/preflight.json
```

`scripts/self_test.py` runs all four cases automatically and compares the
result with `expected/expectations.json`.

`illustrative-results.json` holds the **illustrative** same-input A/B output for
EX01 (skill arm vs an author-written naive single-`savefig` arm). It is a local
demonstration, not a platform baseline and not a contest score; the file carries
its own `_illustrative_notice`.

`case-EX05-cmyk-pdf` and `case-EX06-gray-eps` are the CMYK/GRAY probes: both must
reach `all_pass` **without Ghostscript**. Reproduce with a PATH that cannot see
`gs`:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" python3 scripts/export_artwork.py \
    examples/case-EX05-cmyk-pdf/requirements.json examples/case-EX05-cmyk-pdf/figure.py /tmp/ex05
python3 tests/ghostscript_free_demo.py .   # runs both cases in three arms and prints the evidence
```
