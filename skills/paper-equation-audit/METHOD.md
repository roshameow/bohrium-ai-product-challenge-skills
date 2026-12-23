# METHOD — how paper-equation-audit decides things

## 1. Structure first, text second

`scripts/eqcore.py` converts MathML nodes and LaTeX/plain equations into a declared IR
(`equation-ir`: `row`, `number`, `identifier`, `operator`, `fraction`, `superscript`, `subscript`,
`subsup`, `sqrt`, `fenced`, `table`, `function`, `accent`, `text`, `unknown`). Canonical LaTeX is
rendered from the IR and re-parsed; `structure_signature(canonical_latex) == structure_signature(original_ast)`
is a measured round-trip check (`S01`). Fractions, scripts, bracket levels, Greek letters, matrices and
multi-line aligned tables are preserved rather than flattened.

Source provenance: every formula records `source_id` (XML id or ancestor id), `xpath`, `line`,
`quote` and, when present, the MathML `annotation` is kept for cross-checking only — the annotation
is never treated as the answer. Display numbers are kept separately: a MathML sibling
`<mtext>(n)</mtext>` and a LaTeX `\tag{n}` become `equation_number` (the tag is an IR node rendered
back as `\tag{n}`, not an opaque command). Locator position fields (`page`, `paragraph`, `figure`,
`table`) are added only when the source text carries explicit page markers or captions (e.g.
platform-extracted PDF text); plain markdown gets no invented page number.

## 2. Attributed symbol basis (no guessed definitions)

Each symbol occurrence is collected (subscripted identifiers such as `E_k` are merged, not split).
Definitions come from two places:

1. `work/symbol-notes.json` (Agent-authored from reading the material) and optional
   `case.json#symbol_definitions`;
2. deterministic pattern extraction from the material corpus (`where x is ...`, `x denotes ...`,
   `x 为/表示 ...`).

A claimed `original_definition` is accepted only if the declared locator quote is found **verbatim**
in the source file. Otherwise it is downgraded (`context_inference` or `unresolved`) and a
`{field, offending_value, limit}` finding (`Y04`/`Y05`) is recorded. `context_inference` requires a
locator and an inference rule (`Y06`); `common_sense_supplement` requires a note (`Y07`);
`unresolved` leaves definition/unit/range `null` and adds an uncertainty entry (`Y01`).
Units are parsed into dimension vectors, and a declared unit/dimension conflict is `Y08`.

## 3. Dimensional consistency

Dimensions are 7-tuples of `Fraction` (M, L, T, I, K, N, J). Unit expressions such as `m/s`, `J/(mol K)`,
`kg m^-2 s^-1`, `m^(1/2)`, `eV` are parsed with a small unit grammar over the policy unit table.
Rules: additive operands must share a dimension (`D01`); equality/relational sides must match
(`D02`/`D06`); exponents must be dimensionless (`D03`); transcendental function arguments must be
dimensionless (`D04`); `sqrt` halves dimension exponents. Unknown symbol dimensions produce a
`skipped` verdict with `D05` rather than a false failure. Affine units (e.g. °C) are reported as
unsupported and skipped.

## 4. Algebraic and numeric verification (three-valued)

`scripts/eq_algebra.py` evaluates both sides on a deterministic sample grid (seed/value grid from the
policy single source) with relative tolerance. Semantics are deliberately three-valued:

- `pass`: holds within tolerance on the grid;
- `fail`: **only** when a claim is actually refuted — constant arithmetic contradictions, a claimed
  derivation transform that is not equivalent (`R02`), a numeric substitution that violates the
  relation (`A03`), or an explicit metric condition that does not hold (`M01`);
- `skipped`: with free symbols, a law/definitional equation such as `F = m a` is **not** called an
  identity failure; it carries a reason and waits for a derivation plan or substitutions.

When a substitution evaluates, the check also records `intermediate` (deterministic post-order
trace of every numerically evaluable subexpression: path, canonical LaTeX, value) and
`validity_range` (the declared value ranges of the symbols used, when the variable table has them).

Explicit reported metric values are recorded as reported (not recomputed); conditions are checked
against a matching reported value when one exists, otherwise skipped with `M02` + uncertainty.
Missing substitution values are `A04` skipped with `left/right = null` (never zero-filled); unit
conversions are dimension-checked (`A05`).

## 5. Derivation validation

`work/derivation-plan.json` steps must carry an operation and an attributable basis:

| claimed basis | requirement | rule on failure |
|---|---|---|
| `verified_transform` | parseable `from`/`to` expressions numerically equivalent on the grid | `R02` |
| `original_text` | `source_locator` file+quote found verbatim | `R03` |
| `assumption` | at least one of assumption/approximation/boundary_condition | `R01` |
| missing/`unresolved` | inferred from available evidence; otherwise unresolved | `R01` |

Cross-formula dependencies declared by a step (`depends_on` / `depends` / `references`) are resolved
against the parsed equation ids, source ids and step ids. Resolved edges are recorded per step
(`depends_on_resolved`) and in `derivation.dependencies`; an unresolved id is `R05`, not silently
dropped.

Structural explanations (equation → relation/expression → canonical form) are always produced and
each unit carries the equation's verified original locator as its basis.

## 6. Contract and honest status

`finalize` maps every declared `output_contract` field through `resources/equation-policy.json`
`contract_field_map`; an unmappable required field stays `null` with `H03` + uncertainty and flips
`status` to `partial`. Status is derived from measured facts: no formula representation + no
recomputable data → `insufficient_evidence`; parse failures, unresolved symbols, downgraded
attributions, unverified derivations, unmappable contract fields → `partial`; unreadable input →
`unable_to_judge`; everything resolved and checked → `answered`.

## 7. Determinism and safety

No timestamps anywhere in `result.json`. Sample values are deterministic functions of sorted symbol
names. Arrays are ordered deterministically. Repeated runs on the same paths are byte-identical
(asserted in `self_test`). Every script exits 0: no blocking gate, no refusal path; abstention is a
status with a reason.
