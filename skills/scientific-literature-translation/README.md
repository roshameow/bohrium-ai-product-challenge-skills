# Evidence-Locked Scientific Translation

Text-only Harbor Skill submission for `product-arena-01-5a9928c1`.

## Files

- `SKILL.md` — agent entry point and end-to-end workflow.
- `resources/translation-protocol.md` — detailed relation, terminology, continuity, uncertainty, and completion rules.
- `resources/result-schema.json` — extensible runtime output contract.
- `scripts/translation_guard.py` — standard-library placeholder protection, restoration, and audit tool.
- `EXAMPLE.md` — synthetic minimum invocation example.
- `tests/test_translation_guard.py` — standard-library synthetic regression tests.
- `M02_VALIDATION.md` — executed local validation record and limits.
- `SUBMISSION.md` — required reviewer-facing 好任务 / 好作品 / 好效果 description.
- `GITHUB_URL.txt` — direct link to this public Skill directory.

## Installation and dependencies

The evaluator installs this directory at `/skills/weekly-skill`. Python 3 standard library is the only script dependency. PDF extraction, rendering, and OCR are used only through tools actually provided by the evaluation environment.

## Helper workflow

```bash
python3 scripts/translation_guard.py protect source_segments.json protected.json
python3 scripts/translation_guard.py restore protected.json draft.json restored.json
python3 scripts/translation_guard.py audit protected.json result.json validation.json
python3 -B -m unittest discover -s tests -v
```

`protect` freezes literal invariants with unique placeholders: numbers and common SI/compound units, statistic values/ranges/units, equations/LaTeX, inline/fenced code, numeric citation contents, citation years, cross-reference identifiers (including plural and Chinese labels), equation numbers, and URLs/DOIs. A statistic's symbol and operator remain translatable (`p = 0.03` → `P值 = 0.03`). Sentence punctuation is trimmed from URL/DOI spans, a `doi:` label remains translatable, citation brackets may be localized/regrouped, and an author-year citation protects its year rather than forcing `et al.` to remain English.

`restore` requires every placeholder exactly once, rejects malformed placeholders and cross-segment moves, and restores the frozen literal. `audit` checks ordered segment coverage, source locators/text, protected token survival, glossary occurrences, five check categories, coverage counts, evidence fields, and status consistency. Literal comparison tolerates only conservative Unicode/whitespace variants: full-width forms, dash/minus variants, range separators (`1–3`/`1至3`/`1~3`), superscript/subscript versus caret notation, thousands separators, and insignificant spacing. Code and URL/DOI tokens are compared exactly.

The helper deliberately does not score fluency or semantic equivalence. The agent must compare source and target propositions, relations, reference attachment, and rendered reading order.

## Source manifest

The agent creates an actual-source manifest with one stable ID per title, heading, paragraph, caption, table unit, equation, footnote, or reference in scope. Each segment stores exact source text, locator, kind, extraction method, and reading-order evidence. Completion is measured against this frozen manifest.

## Runtime output

`/app/output/result.json` preserves any case-specific `output_contract` fields and includes:

- `case_id`
- bilingual ordered segments and coverage counts
- glossary decisions with occurrence IDs
- five per-segment fidelity checks
- input/extraction/validation evidence
- honest status and structured uncertainties

## Limits

- Regex protection is a safety net, not a formula, unit, or citation parser; the unit list is finite and the agent must inspect and extend protected spans when needed.
- Author-year citations protect the year only; names, `et al.`/`等`, and punctuation remain translatable. Numeric citation contents are protected, while bracket style and adjacent grouping may be localized.
- Literal equivalence checks formatting, not meaning or attachment; a surviving number does not prove it modifies the same claim.
- Scanned, multi-column, formula-heavy, or image-only material requires real rendering/OCR evidence. Unreadable content is never guessed.
- Source text containing the reserved placeholder delimiters `⟦`/`⟧` is rejected so that placeholders cannot be forged or confused with source symbols.
- No official cases were supplied in this repository directory, so no prepared answers or benchmark claims are included.
- `GITHUB_URL.txt` points to this published directory; verify it without GitHub authentication before using it in a contest submission.
