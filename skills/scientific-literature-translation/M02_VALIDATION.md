# Local validation record

## Evidence boundary

The assigned challenge directory contains only `task.md`, `challenge.json`, and `config.json`; no public paper or fixed-case material is present. Therefore this record does **not** claim an official-case translation, A/B comparison, benchmark score, or hidden-test result. All fixtures are synthetic and are created in a temporary directory by `tests/test_translation_guard.py`.

## Environment

- System `python3` (tested with Python 3.9.6)
- Standard library only
- Network not used
- No model or external translation service used
- No source document or `GITHUB_URL.txt` modified
- Test discovery runs with `-B`; compilation bytecode is redirected outside `outputs/`, and package checks confirm no cache files remain

## Synthetic fixture

The test fixture has three source segments:

1. a results paragraph with `20 °C`, `5 cm`, `12.5%`, `p = 0.03`, `[7]`, `1,000-fold`, `Figure 2A`, `5 mg/kg`, `10^6`, and a URL ending in balanced parentheses plus a sentence period;
2. a caption with an author-year citation `(2020)`, numeric citation `[1–3]`, `95%`, and a `1.2–3.4` range;
3. an equation segment with LaTeX `$x = 10^6$` and inline code `` `run(42)` ``.

`protect` produced 17 placeholders. The result included three bilingual segments, a one-entry glossary, all five checks per segment, coverage counts, evidence fields, success status, and no uncertainties. It is an interface test, not a formal case answer.

The readable-renderer fixture has two segments (one translated title, one untranslated caption), a glossary term containing a pipe, a change record, and one structured uncertainty. The rendered Markdown keeps source order, shows the untranslated marker, escapes the table pipe, and lists the uncertainty and change record.

## Commands executed

```bash
PYTHONPYCACHEPREFIX=/tmp/lit-translation-pycache \
  python3 -m py_compile outputs/scripts/translation_guard.py outputs/scripts/render_bilingual.py

cd outputs
python3 -B -m unittest discover -s tests -v
```

## Positive results

- 34 tests passed (30 guard tests plus 4 renderer tests).
- `protect` protected temperatures, lengths, compound concentration units, percentages, statistics, numeric citation contents, author-year years, figure identifiers, scientific notation, LaTeX, code, and URLs/DOIs.
- `restore` restored every placeholder exactly once and accepted adjacent placeholders.
- Final audit passed with no errors and no warnings.
- A formatting-variant result also passed: `２０℃`, `5cm`, `12.5 %`, `０.０３`, `1000`, `10⁶`, `5mg/kg`, and full-width `２０２０` were accepted as conservative equivalents.
- `literal_count` accepted `10⁶` for `10^6`, `R2` for `R²`, `5cm` for `5 cm`, `1000` for `1,000`, `表1至3` for `1–3`, and `［7］` for `[7]`; citation-year tokens accepted `2020年代` for `2020s` and case variation for a letter suffix, while a bare `2020` did not satisfy `2020s`.
- Statistic labels stayed translatable: `p = 0.03` protected only `0.03`, so `P值 = 0.03` passed; `CI = 1.2–3.4` protected the range, so `置信区间为1.2至3.4` passed.
- `literal_count` rejected `7` inside `17` and `7.5`, `12.5%` inside `112.5%`, and `95%` inside `195%`.
- A Pi review regression check confirmed that flexible internal spacing still preserves surrounding prose boundaries: literals in `At 20 °C`, `See Figure 2A`, and `used 5 mg/kg` are found, while embedded substrings such as `At20 °C` and `25 mg/kg` do not satisfy shorter protected tokens.
- Code and URL/DOI comparisons stayed exact (`foo_bar` ≠ `foobar`, `a_b` ≠ `ab`) while a DOI suffix survived rewriting to a `doi.org` URL.
- The renderer emitted case ID, direction, scope, status, coverage, evidence paths, glossary, ordered segments, source/translation pairs, trace notes, change record, and uncertainties.
- The renderer preserved segment order, marked an empty translation as untranslated, escaped a glossary pipe, and wrote both explicit and default output paths.
- A BOM-prefixed JSON source file was accepted and protected.
- Default `restore` rejected a draft subset, while `--allow-partial` restored the supplied segment and its literals.
- `audit` accepted an honest partial result whose untranslated segment used an empty checks array, verified structure/coverage/status, and warned that literal-token checks were skipped for that segment.

## Negative results

The following cases returned a non-zero status as intended:

- a changed protected value: `12.5%` → `13%`;
- a changed unit: `5 cm` → `5 m`;
- a missing translated segment and inconsistent coverage;
- a restore draft missing a frozen segment without `--allow-partial`;
- a malformed placeholder such as `⟦T1⟧`;
- an unknown placeholder number;
- a duplicated placeholder;
- a placeholder moved to another segment;
- a draft `translator_notes` value that is not an array;
- source text containing the reserved `⟦`/`⟧` delimiter;
- a result that is not a JSON object;
- a result whose status, check list, or glossary occurrence IDs have the wrong JSON types;
- a malformed protected manifest, including a duplicate protected placeholder;
- a non-object result passed to the renderer.

## Verified claims

- the script compiles under the tested Python version;
- source segments are validated and protected with unique placeholders;
- missing, duplicated, malformed, unknown, and cross-segment placeholders are rejected;
- exact literals are restored;
- complete synthetic output passes;
- changed numbers/units, missing segments, and inconsistent coverage fail;
- glossary occurrence mismatches are surfaced;
- duplicate identical literals and adjacent placeholders are handled;
- conservative Unicode/whitespace formatting variants are accepted without accepting changed digits;
- malformed JSON shapes produce a structured report or a clean non-zero exit rather than a traceback;
- `result.json` can be rendered to a readable bilingual Markdown view without dropping untranslated segments, glossary entries, changes, or uncertainties;
- untranslated segments may omit inapplicable semantic checks, while translated/partial segments still require all five categories.

## Not verified

- translation quality on official scientific cases;
- PDF extraction, rendering, OCR, or multi-column ordering in the platform container;
- semantic equivalence, citation attachment, or term-choice quality beyond manual inspection of the synthetic example;
- equivalence of translated unit words (for example `cm` → `厘米`) or alternative unit syntax (for example `mg/kg` → `mg kg−1`);
- the renderer's fidelity beyond mirroring `result.json`; it does not translate, repair, or semantically audit content;
- performance gains over the platform baseline.
