# Local validation record

## Evidence boundary

The assigned challenge directory contains only `task.md`, `challenge.json`, and `config.json`; no public paper or fixed-case material is present. Therefore this record does **not** claim an official-case translation, A/B comparison, benchmark score, or hidden-test result. The executed fixture is synthetic and exists only under `/tmp`.

## Environment

- System `python3`
- Standard library only
- Network not used
- No model or external translation service used
- No source document modified

## Synthetic fixture

Two source segments were created:

1. a results paragraph containing association rather than causation, `12.5%`, `p = 0.03`, and citation `[7]`;
2. a synthetic Figure 2 caption containing `20 °C` and `n = 24`.

The result included two bilingual segments, a two-entry glossary, all five checks per segment, coverage counts, evidence fields, success status, and no uncertainties. It is an interface test, not a formal case answer.

## Commands executed

```bash
python3 -m py_compile outputs/scripts/translation_guard.py

python3 outputs/scripts/translation_guard.py protect \
  /tmp/lit-translation-test/source.json \
  /tmp/lit-translation-test/protected.json

python3 outputs/scripts/translation_guard.py restore \
  /tmp/lit-translation-test/protected.json \
  /tmp/lit-translation-test/draft.json \
  /tmp/lit-translation-test/restored.json

python3 outputs/scripts/translation_guard.py audit \
  /tmp/lit-translation-test/protected.json \
  /tmp/lit-translation-test/result.json \
  /tmp/lit-translation-test/audit.json
```

## Positive results

`protect` reported:

```json
{"segments": 2, "protected_tokens": 6}
```

Protected values were `12.5%`, `p = 0.03`, `[7]`, figure identifier `2`, `20 °C`, and `n = 24`. The label “Figure” remained translatable while its identifier was locked.

`restore` reported:

```json
{"segments": 2, "status": "restored"}
```

Final audit:

```json
{
  "all_structural_and_literal_checks_pass": true,
  "errors": [],
  "warnings": [],
  "segments_expected": ["P0001", "CAP0001"],
  "segments_found": ["CAP0001", "P0001"],
  "protected_tokens_checked": 6
}
```

## Negative results

A draft with placeholder `⟦T00001⟧` removed caused `restore` to exit 1:

```text
P0001: placeholder ⟦T00001⟧ occurs 0 times; expected once
```

A result with `12.5%` changed to `13%`, CAP0001 removed, and inconsistent coverage caused `audit` to exit 1:

```text
missing translated segment: CAP0001
P0001: protected number_unit token '12.5%' occurs 0 times; expected once
coverage.completed_segment_count does not match result segments
```

The audit also warned that a glossary occurrence referred to the missing segment.

Two edge cases were additionally executed:

- two identical `5 mg` tokens in one segment received distinct placeholders, restored twice, and passed the duplicate-count logic;
- a placeholder copied into the wrong segment was rejected with `placeholder(s) belong to another segment`.

## Verified claims

- the script compiles;
- source segments are validated and protected with unique placeholders;
- missing placeholders block restoration;
- exact literal values are restored;
- complete synthetic output passes;
- missing segments, altered protected values, and inconsistent coverage fail;
- glossary occurrence mismatches are surfaced;
- duplicate identical literals are counted correctly;
- cross-segment placeholder movement is rejected.

## Not verified

- translation quality on official scientific cases;
- PDF extraction, rendering, OCR, or multi-column ordering in the platform container;
- domain-expert approval;
- semantic equivalence beyond manual inspection of the synthetic example;
- performance gains over the platform baseline.
