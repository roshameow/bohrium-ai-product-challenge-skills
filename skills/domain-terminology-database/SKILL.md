---
name: traceable-bilingual-porous-material-terminology
version: 2.2.0
license: MIT
compatibility: Python 3.9+ standard library; offline case runs supported.
description: Build, audit and maintain an evidence-linked Chinese-English terminology library for porous-material gas adsorption and pore characterization, preserving stable IDs, aliases, concept boundaries, source version/domain fidelity, short quotations with specific anchors, deprecation/supersession records, ambiguity guards, source-work deduplication and honest pending states.
---

# Traceable bilingual terminology library

## Scope

Use this Skill for the declared domain **porous-material gas adsorption and pore characterization** (多孔材料的气体吸附与孔结构表征), covering:

- pore-scale classes and pore-size distribution;
- pore volume and surface area;
- adsorption-characterization curves.

Do **not** use it as a general translator, as a substitute for reading a full paper, to infer a definition from a keyword hit alone, or to promote a term from an inaccessible source. The bundled catalog is deliberately narrow. A different domain must provide its own matching domain configuration, catalog and sources through the case fields `domain_config` and `catalog`; a mismatched case is rejected.

## Input contract

A case is a directory containing `input.json` plus the files it references. The usual fields are `case_id`, `mode` (`audit`, `build` or `maintain`), `domain`, `subfield`, `scope`, `target_term_count`, `source_index`, `output_directory`, `existing_library`, `evidence_file`, `change_requests` and, for build cases, a brief or `concept_topics`.

A source record has a stable `source_id` and `work_id`, bibliographic metadata, a non-empty `version`, `retrieved_at` and `domain`, an `access_status`, an honest `read_scope`, and bounded `excerpts`. Each excerpt has an `excerpt_id`, a short `quote` and a specific `locator` (page, section, table, figure, abstract, paragraph, sentence or caption). Alternate URLs for one work are aliases, not independent corroboration, and same-work entries must agree on version, retrieval date and domain.

## Output contract

Write these files under the case output directory:

| file | content |
|---|---|
| `terms.json` | deterministic `run_id`, version lineage, ID redirects, deprecations, ambiguity guards and terms; each collected term includes `definition_zh`, `definition_en`, boundary, aliases, relations, ambiguity-guard IDs and evidence IDs |
| `pending.json` | requested or legacy terms that cannot be confirmed, plus declared source gaps; unknown topics are retained instead of silently dropped |
| `sources.json` | canonical sources with version/retrieval/domain, same-work aliases, merged excerpts with `origin_source_id`, and a works index |
| `evidence.json` | exact quote and specific locator, canonical/origin source IDs, work ID, source version/retrieval/domain, `locator_kind` and `excerpt_sha256`; values must equal the frozen source excerpt |
| `changes.json` | add/modify/merge/to-pending/source-merge/access-limit changes, full before/after states, request links and ID redirects |
| `run-log.json` | deterministic run ID, catalog/input hashes, legacy-evidence disposition, runtime conditions, counts and limitations |
| `index.json` | deterministic lookup index (ID, Chinese, English, aliases, topic, evidence-by-term, deprecation and ambiguity maps) |
| `summary.md` | completion, counts, key revisions, deprecations, ambiguity coverage, pending items, source gaps and limitations |

Keep an untouched automatic copy in `raw/` before any human revision. `status=collected` means the curator accepted the entry; it is not a third-party review result.

## Runtime protocol

1. Read `input.json`, every referenced local file and the output contract before deciding anything. If a referenced file is absent, stop with a clear message. Do not silently substitute a different file.
2. Verify that case domain, subfield and scope match the selected frozen configuration; never reuse this catalog under a relabeled domain.
3. Deduplicate sources by `work_id` first. Choose a readable copy as canonical, preserve alternate metadata, and merge non-conflicting excerpts with their original source IDs. Count independent works, not URLs.
4. Build the candidate set from the requested scope or brief. Every requested topic must become collected or pending; unknown topics may not disappear.
5. Resolve legacy rows by stable ID first, then by compatible bilingual expressions. Preserve conflicts as pending, inventory the incoming evidence file, and record redirects for merged or canonicalized IDs.
6. Accept a term only when every evidence quote and locator exactly match a supplied excerpt from a readable source and the locator resolves to a specific anchor. Otherwise fail or retain the term as pending.
7. Record changes with full `before` and `after` states, not just IDs. A retired bilingual mapping or an unattested legacy alias becomes a deprecation record with a `superseded_by` redirect, never a silent deletion. Derive `request_ids` from request action and target, then emit `request_coverage` for every maintenance request.
8. Emit the ambiguity guards that touch each collected concept, with the confusable counterparts, a distinguishing criterion and a safe test; every guard must resolve to a real excerpt.
9. Build the deterministic `index.json` from the emitted records so lookups are reproducible.
10. Keep `raw/` and the current outputs identical unless a human revision is separately documented with `actor=human`.
11. Run the package audit, adversarial tests and retrieval check before delivery. Structural validation is not scholarly peer review.

## Scientific boundary rules

- **Pore classes.** The IUPAC limits are approximate and stated in pore width: micropore ≲2 nm, mesopore ≈2–50 nm, macropore ≳50 nm. A Chinese source may write `<2 nm` or `孔径`; do not turn a convention into a sharp instrumental cut-off. Do not promote unsupported regional variants merely because they are plausible.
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
python3 scripts/audit_package.py    # includes exact evidence/manifest audit
python3 scripts/query_terms.py 滞后环 --exact --evidence
python3 scripts/query_terms.py 孔容 --confusables
python3 scripts/query_terms.py porosity --deprecated
python3 scripts/query_terms.py --result results/C03 --check-index
python3 scripts/quality_report.py --package .
python3 -m unittest discover -s tests -v
```

Run an arbitrary case with the same structure:

```bash
python3 scripts/terminology_pipeline.py path/to/input.json --out path/to/output
```

## Error handling

- Missing input, source index, legacy library, evidence file, brief or change-request file is a hard error with the path in the message.
- A domain, subfield or scope mismatch is a hard error; a case cannot relabel the bundled catalog.
- An unresolved excerpt, altered quote/locator, same-work excerpt collision or non-readable evidence source is a hard error.
- A source missing `version`, `retrieved_at` or `domain`, or same-work entries that disagree on them, is a hard error.
- A generic locator with no page, section, table, figure, abstract, paragraph, sentence or caption anchor is a hard error.
- A source with `access_status=access_failed` produces a `source_gap`, not a quote. The pipeline never invents text for it.
- An unmatched legacy row or unknown build topic becomes pending with a reason, not a guessed term or silent omission.
- An unsupported or uncovered maintenance request fails the run and is reported in `request_coverage`.
- A deprecation whose `superseded_by` is not a known concept, or whose retired form is an accepted expression of the same term, fails the package audit.

## Reuse

For a new declared domain, freeze a matching domain config, catalog, source index and case input, then set relative `domain_config` and `catalog` paths in that input. Keep the v4 output contract and evidence discipline, including source version/domain fidelity and ambiguity guards. `templates/README.md` gives the minimum fields; the test suite includes a molecular-biology simulation and an electrochemistry simulation (with a homonym guard) proving that a separate catalog works while relabeling this catalog fails.
