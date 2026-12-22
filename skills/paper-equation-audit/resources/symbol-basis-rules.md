# symbol-basis-rules.md — attributed definitions and downgrade ladder

Every symbol in the variable table has an effective `basis` from the declared taxonomy:

| basis | meaning | requirement | verification |
|---|---|---|---|
| `original_definition` | the paper/material states the definition | definition text + locator `{file, quote}` (+ `line`) | quote must appear **verbatim** in the source file |
| `context_inference` | inferred from surrounding context | definition + locator `file` + `inference_rule` | not a verbatim definition; must name the rule |
| `common_sense_supplement` | domain knowledge not in the material | definition + labelled `note` | explicitly labelled; never presented as paper-defined |
| `unresolved` | no traceable definition | — | fields stay `null`; uncertainty entry `basis=unresolved` |

## Verification (`eq_symbols.verify_quote`)

1. Resolve `locator.file` against the input corpus (exact relative path, unique basename, or
   input/work-relative path). `work:` prefix reads from the work directory (Agent-extracted context).
2. Read text (UTF-8 with latin-1 fallback, size-capped by `limits.max_input_file_bytes`).
3. `quote.strip() in text` → verified. Otherwise a whitespace-normalized comparison is tried and
   reported as `quote_found_after_whitespace_normalisation`. Otherwise `quote_not_found`.
4. Empty quote or unreadable file → `None` (not verified).

## Downgrade ladder (effective basis)

- claimed `original_definition`:
  - definition + file + quote and quote verified → **original_definition** (`verified=true`)
  - quote provided but not found → **context_inference** + finding `Y05`
  - missing definition or missing locator → **context_inference** (if definition exists) or
    **unresolved** + finding `Y04`
- claimed `context_inference`:
  - `inference_rule` + locator file → **context_inference**
  - missing rule/file → **common_sense_supplement** + finding `Y06`
- claimed `common_sense_supplement`:
  - `note` present → **common_sense_supplement** (labelled)
  - no note → **common_sense_supplement** + finding `Y07`
- missing / unknown / `unresolved` → **unresolved** + finding `Y01` + uncertainty entry

An `unresolved` entry must keep `definition = unit = value_range = null` (checked by
`result_check.py`). Any downgrade forces `status=partial` with the count in `status_reason`.

## Deterministic auto-extraction (when no explicit note exists)

Patterns searched in `.md/.txt/.tex/.rst/.json` and stripped `.xml` corpus text:
English `X is/denotes/represents/stands for/is defined as/equals/means ...`;
Chinese `X 为/是/表示/定义为/即 ...`. The matched line is the locator quote (verified verbatim).
Unit guesses come only from a parenthetical / `unit:` / `in <unit>` token that parses as a valid
unit in the policy table; range guesses come only from an inequality around the symbol or an
explicit `range/范围` label. Auto-extracted entries are marked `auto_extracted=true`.

## Explicit note template (`/app/work/symbol-notes.json`)

```json
{"symbols": [
  {"name": "x", "definition": "...", "unit": "...", "dimension": "M L^2 T^-2",
   "value_range": "...", "basis": "original_definition",
   "locator": {"file": "task.md", "line": 12, "quote": "verbatim text from the material"}},
  {"name": "y", "definition": "...", "basis": "context_inference",
   "inference_rule": "...", "locator": {"file": "artifacts/publisher-source.xml", "line": 88}},
  {"name": "z", "definition": "...", "basis": "common_sense_supplement",
   "note": "domain knowledge, not stated in the supplied material"}
]}
```

`case.json#symbol_definitions` / `symbolDefinitions` / `symbol_notes` / `variables` are accepted
as an alternative source with the same fields. `dimension` uses the policy dimension letters
(`M L T I K N J` with optional `^n`); `unit` uses the policy unit grammar (`m/s`, `J/(mol K)`,
`kg m^-2 s^-1`, `m^(1/2)`, `eV`, ...). A unit dimension that disagrees with the declared dimension
raises `Y08`.
