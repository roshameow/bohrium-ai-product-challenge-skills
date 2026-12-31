---
name: traceable-bilingual-porous-material-terminology
version: 2.0.0
license: MIT
compatibility: Python 3.9+ standard library; offline case runs supported.
description: Build, audit and maintain an evidence-linked Chinese-English terminology library for porous-material gas adsorption and pore characterization, preserving stable IDs, aliases, concept boundaries, short quotations, locators, source-work deduplication and honest pending states.
---

# Traceable bilingual terminology library

## Reference results

Read `reference-results.json` or use `python3 scripts/reference_results.py /tmp/example-results` with an unused destination to recover the 42 original text files. The audit and tests unpack those files in temporary storage automatically. No private inputs are required.

## Multiple copies of one work

Count a work only once. Retain unique excerpts from alternate copies and resolve local excerpt-ID collisions by preserving the original source and ID. Reopen each emitted source/excerpt pair and compare both the exact quote and the locator, not just the work identifier. A second repository record is not an independent citation.

## Scope

Use this Skill for the declared domain **porous-material gas adsorption and pore characterization** (多孔材料的气体吸附与孔结构表征), covering:

- pore-scale classes and pore-size distribution;
- pore volume and surface area;
- adsorption-characterization curves.

Do **not** use it as a general translator, as a substitute for reading a full paper, to infer a definition from a keyword hit alone, or to promote a term from an inaccessible source. The domain is deliberately narrow; a different domain needs its own frozen catalog and sources.

## Input contract

A case is a directory containing `input.json` plus the files it references. The usual fields are `case_id`, `mode` (`audit`, `build` or `maintain`), `domain`, `subfield`, `scope`, `target_term_count`, `source_index`, `output_directory`, `existing_library`, `evidence_file`, `change_requests` and, for build cases, a brief or `concept_topics`.

A source record has a stable `source_id` and `work_id`, bibliographic metadata, an `access_status`, an honest `read_scope`, and bounded `excerpts`. Each excerpt has an `excerpt_id`, a short `quote` and a specific `locator`. Alternate URLs for one work are aliases, not independent corroboration.

## Output contract

Write these files under the case output directory:

| file | content |
|---|---|
| `terms.json` | `library_version` and `terms`; each term has `term_id`, `zh`, `en`, `subfield`, `definition`, `usage_boundary`, `aliases`, `evidence_ids`, `status`, `status_reason` |
| `pending.json` | `terms` with `status=pending` and a reason; `source_gaps` for declared access failures |
| `sources.json` | canonical sources, `source_aliases` and a `works` index |
| `evidence.json` | `evidence_id`, `term_id`, `source_id`, `excerpt_id`, `quote`, `locator`, `support_type`, `concept_note` |
| `changes.json` | add/modify/merge/to-pending/source-merge/access-limit changes, full before/after states, reasons and evidence; build cases may be empty |
| `run-log.json` | model, harness, tools, mode, network use, timestamps, inputs read, counts, findings and limitations |
| `summary.md` | completion, counts, key revisions, pending items, source gaps and limitations |

Keep an untouched automatic copy in `raw/` before any human revision. `status=collected` means the curator accepted the entry; it is not a third-party review result.

## Runtime protocol

1. Read `input.json`, every referenced local file and the output contract before deciding anything. If a referenced file is absent, stop with a clear message. Do not silently substitute a different file.
2. Deduplicate sources by `work_id` first. Choose a readable copy as canonical; keep every alternate `source_id` in `source_aliases`. Count independent works, not URLs.
3. Build the candidate set from the requested scope or brief. For each candidate, check Chinese usage, English usage, definition or boundary support, aliases and locator separately.
4. Resolve legacy rows by matching both language fields where possible. Preserve legacy `term_id` values. Merge only word-form duplicates of the same concept and record the losing ID, destination and evidence.
5. Accept a term only when every `evidence_id` resolves to a real short quote and locator in the supplied records. Otherwise write a term-shaped pending record stating exactly what is missing or conflicting.
6. Record changes with full `before` and `after` states, not just IDs. For maintenance cases, add `request_ids` and a `request_coverage` block so every public request is traceable.
7. Keep `raw/` and the current outputs identical unless a human revision is separately documented with `actor=human`.
8. Run the package audit and tests before delivery. Structural validation is not scholarly peer review.

## Scientific boundary rules

- **Pore classes.** The IUPAC limits are approximate and stated in pore width: micropore ≲2 nm, mesopore ≈2–50 nm, macropore ≳50 nm. A Chinese source may write `<2 nm` or `孔径`; do not turn a convention into a sharp instrumental cut-off. Keep 中孔 and 宏孔 only as justified Chinese word-form aliases.
- **Pore volume vs porosity.** Pore volume is a volume quantity (often cm3/g); porosity is the dimensionless ratio of total pore volume to particle or agglomerate volume. They are never aliases.
- **Surface area.** Specific surface area is the general quantity per unit mass. BET surface area is one model-specific reported value and is narrower. Do not silently interchange BET, external, micropore and geometric areas.
- **Isotherms.** Adsorption isotherm is the general relation at constant temperature and may describe the adsorption branch alone. Adsorption-desorption isotherm explicitly includes both branches. Do not list the general term as an alias of the paired term.
- **Hysteresis.** A hysteresis loop can be associated with capillary condensation and pore-network effects, but its shape is not a unique pore-geometry, pore-size or connectivity diagnostic. Low-pressure hysteresis may have other causes.
- **Evidence.** A keyword hit is not a definition. An abstract, table heading or method sentence can support term usage or a narrow operational statement, but the `concept_note` must say what it does and does not establish.

## Commands

Run from the package root:

```bash
python3 scripts/audit_case.py       # C01 audit fixture
python3 scripts/build_case.py       # C02 build fixture
python3 scripts/maintain_case.py    # C03 maintenance fixture
rm -rf scripts/__pycache__ tests/__pycache__
python3 scripts/update_manifest.py  # refresh after generated outputs change
python3 scripts/audit_package.py    # includes manifest/contract audit
python3 -m unittest discover -s tests -v
```

Run an arbitrary case with the same structure:

```bash
python3 scripts/terminology_pipeline.py path/to/input.json --out path/to/output
```

## Error handling

- Missing input, source index, legacy library, evidence file, brief or change-request file is a hard error with the path in the message.
- An unresolved excerpt reference is a hard error; do not fall back to a similar quote.
- A source with `access_status=access_failed` produces a `source_gap`, not a quote. The pipeline never invents text for it.
- An unmatched legacy row becomes a pending record with a reason, not a guessed canonical ID.
- An unsupported or uncovered maintenance request fails the run and is reported in `request_coverage`.

## Reuse

Copy the package, replace `config/term-catalog.json` with a catalog for the new declared domain, freeze new source records and case inputs, then run the same pipeline. Keep the output contract and the same evidence discipline. Do not reuse this domain's terms for an undeclared domain.
