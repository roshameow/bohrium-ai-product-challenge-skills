# protocol.md — parsing, discovery and checking protocol

This file describes the deterministic rules implemented by the scripts. Thresholds and tables live
only in `resources/equation-policy.json` (the single constant source); this document references
them without duplicating values.

## 1. Input discovery (`eq_parse.discover_inventory`)

- Scans `--input` (default `/input`) recursively in sorted order, skipping `__pycache__`, `.git`,
  `.venv`, `venv`, `node_modules`. File count/bytes caps come from `limits.*`.
- `case.json` is the case file (fallback `*case*.json`); `task.md` is the task file (fallback
  `instruction.md`, then a root `*.md`). `environment/resources.yaml` is recorded if present.
- `collect_corpus` also reads `--work` context files (`.md/.txt/.tex/.rst/.xml/.json` not named as
  work artefacts), so Agent-extracted PDF/image text under `/app/work/context/` is searchable for
  definitions, quotes and condition strings. Scripts themselves never OCR or parse PDF.
- Input files larger than `limits.max_input_file_bytes` are not read (recorded as an input error).

## 2. Formula discovery (`build_parse_result`)

1. **MathML**: every XML file is parsed with ElementTree. `math` elements (and standalone MathML
   formula elements without a `math` wrapper) become formula candidates. Files with `formula` in the
   name are parsed first; candidates with the same `(source_id, structure_signature)` are deduplicated
   so a `publisher-source.xml` copy does not double-count `source-formulas.xml` nodes.
   Locator: own `id` → nearest ancestor `id` → `<stem>-formula-NNN`; `xpath` from the element tree;
   `line` from the raw text position of the id/opening tag; `quote` is the verbatim opening tag /
   id-bearing tag. `annotation` with a TeX encoding is captured for cross-check only. A sibling
   `<mtext>(n)</mtext>` after `<math>` is recorded as `equation_number`.
2. **LaTeX candidates**: `$...$`, `$$...$$`, `\(...\)`, `\[...\]`, and ```` ```latex ```` blocks
   from `.md/.txt/.tex/.rst` and string values inside JSON files (task / case text).
3. **Plain-text candidates**: lines that look like equations (must contain `=` or a `\frac`-like
   command, a maths operator, no markdown table/code fences, no Chinese prose, no `>=`/`<=`/`≥`/`≤`/`≠`,
   no `:`, at most one multi-letter word outside a known maths token set, not starting with prose
   words). Conservative by design: a false negative is preferable to a fabricated equation.
4. **Explicit missing branch**: if `case.json` declares `formula_representation`/`formulas`/
   `equation_representation`/`has_formulas` as `null`/`false`/`[]` and no MathML exists, the
   heuristic LaTeX/plain candidates are moved to `capabilities.heuristic_candidates_not_counted`
   and `equations` stays empty. This preserves the real missing branch instead of inventing formulas.
5. **Explicit metrics and conditions**: numeric fields under `metrics`/`values`/`results`-like keys
   (or keys matching accuracy/f1/rmse/etc.), numeric strings, condition strings in `conditions` and
   condition lines in prose (e.g. `accuracy >= 0.70`) are extracted with source locators.
6. **Recomputable data**: positive signals are non-empty `values/data/table/measurements/...` fields
   in `case.json`, `.csv/.tsv` files, or other JSON files that actually contain numeric data.
   Work-input JSON files (`symbol-notes.json`, `derivation-plan.json`, `substitutions.json`) do not count.

## 3. Parsing and structural round-trip

- MathML subset: `mrow mi mn mo mfrac msup msub msubsup msqrt mroot mfenced mtable mtr mtd mtext
  semantics annotation mstyle mpadded mphantom menclose merror mmultiscripts`. Unknown elements
  become `unknown` nodes with rule `P04`.
- LaTeX subset: groups, `^ _`, `\frac`, `\sqrt[n]{}`, `\left...\right`, `\begin{aligned}...\end`,
  functions (`\sin` etc.), Greek commands, operator commands, accents, `\text`, `\mathrm`.
  TeX single-token rules apply to unbraced script/command arguments (`x^12` = `x^1 * 2`, `\frac12`
  = 1/2); multi-digit unbraced scripts raise `P06`. Unknown commands raise `P03` and keep an opaque node.
- Plain-text subset: numbers, identifiers (single letters, Greek; multi-letter runs flagged `P07`),
  `+ - * / ^ _ = < > ≤ ≥ ≈ ≠`, parentheses/brackets/braces, `√`, `sin/cos/...`. `a/2b`-style
  compound denominators raise `P05`; adjacency after scripts raises `P06`.
- Canonical LaTeX is rendered from the IR (braces around fractions, scripts, `\left...\right` fences,
  `\mathrm{}` for multi-char identifiers). If no opaque node exists, canonical LaTeX is re-parsed and
  compared by normalized structure signature (`S01`). AST metrics count nodes, depth, fractions,
  scripts, roots, fences, tables, functions, Greek and multi-char identifiers.

## 4. Symbol attribution

See `symbol-basis-rules.md`. Symbol occurrences are collected with subscript merging (`E_k`, `x_1`)
and paths; definitions come from explicit notes or deterministic pattern extraction; every claimed
`original_definition` quote is verified verbatim against the source text before acceptance.

## 5. Checks

- **Structure**: round-trip check per equation (`S01`), node-count limit (`S02`).
- **Dimension**: unit expressions parsed against the policy `units` table; affine units are skipped;
  rules `D01` additive mismatch, `D02` equality mismatch, `D06` relational mismatch, `D03` exponent
  not dimensionless, `D04` transcendental argument not dimensionless, `D05` skipped due to unknown
  dimension. Table rows are merged per row before checking.
- **Algebraic**: deterministic sample grid (`sample_grid.*`), relative tolerance
  (`tolerances.numeric_rel_tol`). Three-valued verdicts: `pass` / `fail` / `skipped`. With free
  symbols a non-identity equation is `skipped` (definitional/law), not failed; constant-only
  contradictions fail `A01`. Table rows merged per row.
- **Numeric substitution**: `work/substitutions.json` values (optionally with units) are converted
  when dimensions match (`A05` otherwise). Missing values → `A04` skipped with null lhs/rhs.
  Failures → `A03`. No zero-filling ever. Evaluated checks also carry an `intermediate` trace of
  subexpression values and, when the variable table declares ranges, `validity_range`.
- **Explicit metrics**: reported numeric fields are recorded as reported (not recomputed); condition
  entries compare against a matching reported value (`M01` on fail); a condition without a matching
  value is skipped with `M02` + uncertainty.

## 6. Derivation validation

See `METHOD.md §5`. Steps are validated for operation presence (`R01`), quote verification (`R03`),
numeric equivalence for `verified_transform` (`R02`), labelled assumptions, and declared
cross-formula dependencies (`depends_on`, unresolved → `R05`). `derivation.status`
is `steps_verified`, `partial`, or `not_provided` (with `R04`). Structural explanations are always
built and carry the equation's verified original locator.

## 7. Output and determinism

`finalize` assembles `result.json` with stable key order, no timestamps and no absolute paths;
`result.md` is rendered from the same data. Status derivation is described in `failure-policy.md`.
`result_check.py` re-reads the output and enforces decision fields, uncertainty shape, count
consistency and honest-null rules. Repeated runs on the same paths are byte-identical.
