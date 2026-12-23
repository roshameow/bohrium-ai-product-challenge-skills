# literature-knowledge-graph-builder

A deterministic, standard-library-only Skill that turns supplied research papers
into an **evidence-bound literature knowledge graph** and a complete
`result.json` (nodes, typed & directed relations, per-item paragraph locator +
verbatim quote, alias merges with recorded basis, cross-paper candidate
alignments / non-merge conflicts, abstentions with reasons, >= 3 executed
queries, uncertainty and change records).

- Skill entry: [`SKILL.md`](SKILL.md) (valid `name`/`description` frontmatter)
- Version: 1.0.0 — policy digest is embedded in every graph
  (`policy_digest` in `result.json` / `graph.json`)
- Runtime: Python 3.8+ standard library only; no network; no pip install; no
  LLM calls inside the scripts
- Package limits: <= 50 UTF-8 text files, <= 500 KB per file, <= 2 MB total, no
  symlinks, no `.jsonl`/`.ndjson`/`.sha256`

## Install / paths

The evaluator installs this directory under `/skills/weekly-skill`. All scripts
resolve `resources/kg-policy.json` relative to their own location, so they work
from any install path:

```bash
python3 /skills/weekly-skill/scripts/kg_pipeline.py --input /input --work /app/work --output /app/output --json
```

## One-command usage

```bash
# build everything from the supplied material
python3 scripts/kg_pipeline.py --input /input --work /app/work --output /app/output --json

# optional: re-run with an Agent claims ledger (template: work/claims-template.json)
python3 scripts/kg_pipeline.py --input /input --work /app/work --output /app/output \
  --claims /app/work/kg-claims.json --json

# optional: incremental update onto a prior graph (node/edge IDs preserved)
python3 scripts/kg_pipeline.py --input /input --work /app/work --output /app/output \
  --prior-graph /app/work/prior-graph.json --json

# ad-hoc queries
python3 scripts/kg_query.py --graph /app/output/graph.json \
  --query entity:CAC --query relation:uses --query "path:CAC|=conversion" --json

# read back the result against the published rules (advisory, exit 0)
python3 scripts/result_check.py --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --input /input --work /app/work --json
```

## Inputs the inventory understands

`/input/case.json` (+ `task.md`) and any mixture of:

- `corpus-manifest.json` — per-paper `source_id`, `doi`, `title`, `authors`,
  `license`, `sha256`, `file` (canonical source identity);
- paragraph JSON: `material.json` index, `primary-material.json`,
  `secondary-material.json`, flat paragraph lists, paragraphs embedded in
  `case.json` (`sources[]`);
- JATS XML (`*.xml` with `<p id="...">`, `article-id pub-id-type="doi"`);
- plain `.txt` / `.md` material (paragraphs derived, documented as derived IDs).

Same-paper copies in several formats are deduplicated under **one** `source_id`;
metadata of one paper is never copied onto another. Locators are organiser
paragraph IDs — there are no PDF page numbers in this package.

## Outputs

`/app/output/`:
`result.json` (all original `output_contract` fields + `case_id`),
`summary.md`, `graph.json`, `inventory.json`, `queries.json`.

`/app/work/`:
`inventory.json`, `extract-report.json`, `build-report.json`,
`auto-candidates.json`, `claims-template.json`, `claims-used.json` (when
`--claims`), `readback.json`.

See [`OUTPUT_CONTRACT.md`](OUTPUT_CONTRACT.md) for field-by-field details and
[`METHOD.md`](METHOD.md) for the method.

## Scripts

| file | role |
|-|-|
| `scripts/kg_pipeline.py` | one-command build: inventory -> extract -> build -> query -> write result + read-back |
| `scripts/kgcore.py` | inventory/paragraph discovery, quote verification, policy loading, shared helpers |
| `scripts/kg_extract.py` | deterministic cue-based extraction + verified claims ingestion |
| `scripts/kg_build.py` | node normalisation/alias merge, cross-paper alignment/conflict, edge assembly, incremental merge |
| `scripts/kg_query.py` | query engine (entity, relation, neighbourhood, alignment/conflict, undetermined, path, source summary) + CLI |
| `scripts/result_check.py` | advisory read-back: contract fields, quote re-verification, status consistency, attributed decisions |
| `scripts/precheck.py` | fast install self-check (< 1 s), constants-drift check, package hygiene |
| `scripts/self_test.py` | deterministic self-test on the synthetic fixture |
| `scripts/resource_guard.py` | ~3x example workload timing/RSS guard |
| `scripts/ab_harness.py` | illustrative same-input A/B (scripted, not a model run) |

All entry points are advisory and **always exit 0**; a failure is reported as
`status`/`verdict`/`failed`/`decisions`, never as a refusal.

## Tests and examples

```bash
python3 tests/run_tests.py --json          # scenario suite on synthetic fixtures
python3 tests/case_shape_matrix.py --json  # 13 input shapes
python3 tests/validate_package.py --json   # package hygiene + MANIFEST audit
python3 tests/gap_matrix.py --json         # statement-row gap matrix
python3 scripts/self_test.py --json
python3 scripts/resource_guard.py --json
python3 scripts/ab_harness.py --json       # illustrative A/B
```

`examples/` contains a synthetic two-paper example (EX01), an incremental
example (EX02), an illustrative A/B and a minimal invocation example. **All
example inputs are author-written synthetic text and all expected outputs are
labelled illustrative — they are not official cases, official answers or
official scores.**

## Policy / configuration

Everything configurable lives in one file: `resources/kg-policy.json`
(thresholds, vocabularies, cue lists, condition patterns, merge policies,
contract field map, rubric weights, published constants). `scripts/precheck.py`
checks that the constants table in `SKILL.md` matches it.

## Limitations

Cue-based extraction only asserts what the text states with a verified quote;
paraphrase/coreference, non-English/Chinese cue vocabularies, non-JATS XML
dialects, PDFs without a text layer, images and supplementary data are out of
scope and are reported as abstentions/limitations instead of guessed. See
`SKILL.md §9` and `resources/failure-policy.md`.
