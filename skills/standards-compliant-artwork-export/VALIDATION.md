# VALIDATION — what was actually run on this packaged build

Host: macOS 15.3.1 (arm64), Python 3.12.7, matplotlib 3.9.4, numpy 2.0.2,
Pillow 12.3.0, pypdf 6.16.2, PyMuPDF 2.3, Ghostscript 10.08.1 (installed for this
work, so BOTH colour-conversion paths could be exercised for real).

Every number below comes from a command that was run against this package.
Nothing here is a platform score; the platform's hidden cases were not seen and
no Bohrium evaluation was executed for this build.

## Gate results

| gate | command | result |
|---|---|---|
| install pre-check (fast) | `python3 scripts/precheck.py .` | **PASS 70/70**, 239 ms / 1000 ms budget |
| behavioural self-test | `python3 scripts/self_test.py .` | **PASS 590/590** |
| input-shape matrix | `python3 tests/case_shape_matrix.py .` | **PASS 289/289 checks over 31 shapes**, 0 status mismatches |
| Ghostscript-free conversion proof | `python3 tests/ghostscript_free_demo.py .` | **PASS 38/38** (see below) |
| resource guard (3× example) | `python3 scripts/resource_guard.py .` | **PASS 6/6**: 1.21 s wall, peak child RSS ≈ 431 MiB (budgets 120 s / 512 MiB) |
| statement gap matrix | `python3 tests/gap_matrix.py . --out-dir ../evidence` | **PASS 48/48 rows closed** (base arm 8/48), 3 rows platform-owned |
| same-input A/B (illustrative) | `python3 scripts/ab_harness.py .` | skill **22/22** vs naive baseline **11/22** — labelled illustrative |
| package audit | `python3 tests/validate_package.py .` | **PASS**, MANIFEST verified |
| platform pre-check simulation | `python3 boer_preflight.py outputs` (workspace script) | **PASS precheck simulation**, 42 files / 356,315 B |
| all gates in one call | `python3 tests/run_tests.py .` | **PASS 7/7 steps** |

## Colour conversion — the robustness fix, measured

`resources/export-policy.json` → `vector_color_conversion` publishes the two
paths, the selection rule, the five verification checks and the exact naive
formulae (`K = 1 - max(R,G,B)` with the `K = 1` edge handled, Rec.601 RGB→gray
`0.299/0.587/0.114`, gray→CMYK `0,0,0,1-v`, CMYK→gray `1 - min(1, C+K, M+K, Y+K)`,
clamped to 0..1 and rounded to 6 digits).

`tests/ghostscript_free_demo.py` runs the two new example cases in three arms and
**passed 38/38 checks**:

| case | Ghostscript present | Ghostscript absent (`PATH=/usr/bin:/bin`) | switch `ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT=1` |
|---|---|---|---|
| `case-EX05-cmyk-pdf` | `all_pass`, `ghostscript-verified` | **`all_pass`, `python-operator-rewrite`**, process really saw no `gs` | **`all_pass`, `python-operator-rewrite`** |
| `case-EX06-gray-eps` | **`all_pass`, `python-operator-rewrite`** (gs's EPS output does not verify: its prolog still carries RGB operators) | **`all_pass`, `python-operator-rewrite`** | **`all_pass`, `python-operator-rewrite`** |

Measured operators in the written files (Ghostscript-absent arm): EX05
`CMYK > 0, RGB = 0`; EX06 `GRAY > 0, RGB = 0, CMYK = 0`.

RGB/RGBA is never rewritten (policy `vector_color_conversion.never_for`): EX01
TIFF and EX02 PDF artefacts are **byte-identical** with conversion enabled and
disabled, and their `export.postprocess` is `null` in both arms.

Bug found and fixed while building this (recorded in `VERIFIED_METHODS.md`): the
first rewrite left the *original* operator appended after the replacement
(`rg` → `0 0 0 1 k rg`), so the measured file still showed RGB operators and
verification correctly rejected it. After the fix the PDF content stream is
CMYK-only and its classic `xref`/`startxref` offsets are repaired so strict
readers see no warning.

## Shipped example cases (end-to-end, measured)

| case | requirements shape | outcome | failed metrics | key measurements |
|---|---|---|---|---|
| `case-EX01-tiff` | flat | `success` | – | 2126×1417 px, 300 dpi tags, RGB, `tiff_lzw`, 7.087×4.723 in, margins 41–49 px |
| `case-EX02-pdf-wrapper` | nested `technical_requirements`, inherited `case_id`, sibling import, relative read | `success` | – | page 3.543×2.362 in (90×60 mm), 511×341 px render at 144 dpi (matches expected), fonts embedded, vector content, 9–26 px margins, one unrecognised field retained |
| `case-EX03-eps-alpha` | `width_mm`/`height_mm`, `transparency: preserve` | `partial` | `transparency` | EPS 4.724×3.150 in (120×80 mm), vectors + font programme, Ghostscript render 945×630 px, margins 29–33 px |
| `case-EX04-rgba-tiff` | `size_mm` list, `resolution` object, `deflate`, RGBA | `success` | – | 472×354 px, 150 dpi, real alpha band, `tiff_adobe_deflate`, margins 21–25 px |
| `case-EX05-cmyk-pdf` | flat, `color_mode: CMYK` | `success` | – | DeviceCMYK operators > 0, DeviceRGB = 0, page box unchanged, fonts embedded, vectors retained |
| `case-EX06-gray-eps` | `width_mm`/`height_mm`, `color_mode: GRAY` | `success` | – | DeviceGray > 0, RGB and CMYK = 0, `%%BoundingBox` unchanged, font programme detected, vectors retained |

`validate_outputs.py` re-measures each artefact and recomputes all 13 metrics:
exit 0 for the five `success` cases and exit 1 for the honest `partial` EPS case,
listing only the failed metric.

## Determinism (measured)

* TIFF: two consecutive runs of EX01 are byte-identical (`figure-EX01.tiff`,
  `preflight.json`, `result.json`).
* PDF: two consecutive runs of EX02 are byte-identical.
* EPS: two consecutive runs of EX03 are byte-identical.
* Measured separately that **without** a pinned `SOURCE_DATE_EPOCH` matplotlib's
  PDF and EPS output differ between runs (creation timestamp); the exporter pins
  it and records `source_figure.determinism.applied = true`.

## Honest failure behaviour (measured)

* 7 fatal inputs (missing `file_name`, missing dimensions, unsupported format,
  `dpi: 0`, missing requirements file, malformed JSON, figure script that raises,
  figure script returning a non-Figure): exit code **0**, all **13** metrics
  `false`, `status: failed`, no artwork claimed.
* TIFF asked to retain vectors: `partial`, only `vector_integrity` fails.
* EPS asked to preserve transparency: `partial`, only `transparency` fails.
* A figure whose title genuinely overflows a 40 mm canvas: `content_complete`
  fails with the clipping entry *confirmed by the written file* (0 px margin on
  that edge); a matplotlib tick label that is never painted is reported as a
  dormant extent instead of failing.
* A directory-shaped `file_name` (`../escaped.pdf`) is sanitised to its basename,
  recorded in `decisions`, and nothing is written outside the output directory.

## Illustrative same-input A/B (not a platform baseline)

Same input (EX01 requirements + EX01 `make_figure()`), both arms scored by the
same 22 pure functions over the artefacts and reports actually produced:

| arm | properties satisfied | what it is |
|---|---|---|
| skill arm (`scripts/export_artwork.py`) | **22/22** | the shipped implementation |
| baseline arm (`fig.savefig(file_name)` + a preflight copied from the requirements) | **11/22** | an author-written naive agent, **illustrative only** |

## What could NOT be verified on this host

* The platform's hidden cases, their real requirements and the resulting score or
  ranking — not submitted, not run.
* Running the package inside a Linux/Harbor container (this host is macOS).
* That Bohrium's runtime has no Ghostscript: the `ghostscript-absent` arm proves
  the *package* passes without it (`PATH=/usr/bin:/bin`, `dependencies.ghostscript`
  recorded as `absent`), which is the property the Skill promises; the platform
  environment itself was not inspected.
* Opening the artefacts in a real typesetting or print application: no external
  application compatibility is claimed (`H2`).
* The `pypdf`/PyMuPDF-absent branches were exercised only by construction and by
  the dependency records in the reports, not by uninstalling the tools here.
* The published GitHub directory does not exist yet (the main Pi publishes after
  review); `GITHUB_URL.txt` pins the future link.

## Reproduce

```bash
cd outputs
python3 scripts/precheck.py .
python3 scripts/self_test.py .
python3 tests/ghostscript_free_demo.py .
python3 scripts/resource_guard.py .
python3 scripts/ab_harness.py .
python3 tests/run_tests.py .
```
