# Material reading, page anchors and declared provenance

This reference covers the two things a case can declare about its materials that
have to survive into the delivered result: **where in the material a conclusion
comes from** (page, paragraph, field or formula) and **which concrete version,
licence, repository or dependency a material is** (the statement's 找得齐:
"the code, data, parameters, dependencies and licences the paper declares are
located to a concrete version").

## 1. Reading a supplied material, not just hashing it

A material is read by `scripts/numerics.py` in one of three ways:

| Material | How it is read | Evidence level |
|---|---|---|
| UTF-8 text / markdown / JSON / CSV / Python / LaTeX | `read_text_lenient` | `exact` when the excerpt is present |
| PDF | bounded page extractor (below) | `exact` when the excerpt is present **on a page**, with that page number |
| encrypted / undecodable PDF, other binary | checksum + locator only | `locator_only` (verified locator, excerpt not machine-verified) |

The extractor handles the PDF structures that carry text:

- content streams referenced by a page dictionary (`/Contents N 0 R` or an
  array), reached through the `/Pages` → `/Kids` tree so the page order is the
  document order;
- object streams (`/Type /ObjStm`), so page dictionaries kept inside a
  compressed cross-reference stream are found too;
- `FlateDecode` (and uncompressed) streams, with a raw-deflate retry;
  `ASCIIHexDecode`;
- literal `(...)` strings with escaped parentheses/backslashes/octal, and
  hexadecimal `<...>` strings;
- text-showing operators `Tj`, `TJ`, `'`, `"` and positioning operators
  `Td`, `TD`, `T*`, `ET`; a large negative TJ kern inserts a space.

Budgets (deterministic, never raise): 32 MB per file, 400 pages, 8 MB per
stream, 40 000 characters per page, 600 000 characters total. An encrypted or
undecodable PDF keeps the previous `locator_only` behaviour, and the reading
error is reported on the material rather than invented away.

**What is still not guaranteed:** a PDF that renders its text from a CID font,
from a scanned image, or from an unsupported filter may extract to an empty or
low-quality page. `quality: low` and `text_extractable: false` are reported so a
reader can tell the difference between "the paper does not say this" and "this
reader could not read that page". The material is never declared `missing` and
a conclusion is never invented from unread text.

## 2. Page-anchored evidence

`evidence_matrix` rows keep the authored `{path|pointer, locator, excerpt}` and
gain a verdict:

```jsonc
{"verified": true, "exact": true, "level": "exact",
 "where": "materials/paper.pdf (page 1)", "page": 1, "pages": 3,
 "extractor": "pdf_text", "locator": "page 1"}
```

- the excerpt is found in the *extracted text of a real page* → `exact`, and the
  page number is recorded (this is the 页码 requirement);
- the PDF was read but the excerpt is not in the extracted text → the locator is
  retained (`locator_only`) with the reason, never a fabricated failure and never
  a false "verified";
- the PDF could not be read at all → the previous locator-only behaviour, with
  the reading error appended.

Because a missing page match never flips `verified` to `false`, adding reading
cannot introduce a new evidence failure on a case whose material only a human
can read.

## 3. Declared material provenance

Both `case.json` and the authored `spec.json` may declare, per material:

| key | meaning |
|---|---|
| `version` | the concrete version or release the case located |
| `license` | the licence the paper/repository states |
| `url` / `source_url` | the repository, release or dataset URL |
| `commit` | the concrete commit/tag, when the case gives one |
| `sha256` | a declared checksum, compared with the observed file hash |
| `requires_application` | the data is only available on request (缺失项显式登记) |
| `status` | `located` / `missing` / `unclear` / `not_required` |

These are carried through to `result.json` in three places:

- `materials` (the `materials_checklist` rows) — the case's own declaration wins
  only when the spec does not restate it; when a checksum is declared, the row
  also carries `observed_sha256` and `sha256_match`;
- `sources` — each located file gains `version`, `license`, `url`, `commit`,
  `pages`, `text_extractable` (PDF) and `declared_sha256`/`sha256_match`
  (checksum) when those exist;
- the `material_provenance.json` artifact and the `material_provenance`
  substantive field — one row per material with observed facts (`format`,
  `sha256`, `bytes`, `pages`, `page_text_chars`, `page_heads`, `imports`) merged
  with the declared metadata above.

Nothing in this table is guessed. A material with no declared version stays
without one, exactly as a parameter with no source stays `missing`.

## 4. Declared dependencies against the observed environment

A case may declare its dependencies:

```jsonc
"dependencies": [
  {"name": "python", "constraint": ">=3.9", "kind": "runtime"},
  {"name": "numpy", "constraint": "optional", "kind": "optional"}
]
```

`result.json` then carries a `dependencies` list (field synonyms:
`dependencies`, `deps`, `requirements`, `packages`). Each entry records the
declared constraint, the observed value from the environment snapshot, the
observation source, and `satisfied` — computed only for a leading-operator
numeric constraint (`>=3.9`, `==1.26.4`, …), and `null` when the snapshot does
not record that package. Candidate modules are parsed with `ast`; an import that
is neither declared nor part of the standard library is listed as an
`observed_import` with its classification, so "the code needs something the case
never declared" is visible instead of silently dropped.

## 5. Authoring checklist

1. Fill `materials_checklist` one row per material the paper declares, with its
   `status` and, when the case states them, `version` / `license` / `url` /
   `commit` / `requires_application`; do not invent a version.
2. Give every parameter, claimed value, tolerance, environment claim and
   attribution an evidence entry with a `locator`; for a PDF use `page N` and
   copy the excerpt exactly from the page you actually read.
3. Read the case's `dependencies` block (if any) against the observed environment;
   never add a package that neither the case declares nor a candidate imports, and
   never claim a constraint is satisfied when the environment snapshot does not
   record the package.
4. Run `inspect` first: it reports `pages`, `page_text_chars` and
   `text_extractable` per PDF, so you can see whether a page-anchored pointer is
   possible before you write one.
