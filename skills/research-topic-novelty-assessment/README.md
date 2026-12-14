# research-topic-novelty-assessment

A standard-library-only Skill that assesses a research idea against a supplied
corpus: testable question, prior-art comparison, claim-by-claim novelty verdict
with exact locators, conflict registration, feasibility premises with sourced
statuses, and honest refusal when the corpus cannot decide.

- **Offline and deterministic** — no network, no third-party packages, identical
  input yields byte-identical `result.json`.
- **Auditable** — every judgement points at a quote with a char offset and a
  line number; `validate` re-reads the source and fails on a fabricated quote.
- **Bounded** — never claims global novelty, never turns "not found" into "no
  one has", never accepts a feasibility premise without evidence or an explicit
  assumption label.
- **Contract-preserving** — keeps the case's own `output_contract` fields and
  `case_id`, adapting seven declaration shapes and bilingual field names.
- **Input-complete** — reads the case's own search/screening protocol, its
  declared evidence records and its grouped constraints, and reports what it
  applied (`search_plan.declared`/`coverage`, `declared_records`, typed premises).
- **Self-reporting** — `completeness` maps the result onto the six required
  content classes and four required deliverables; `epistemic_status` separates
  material fact, reasonable inference and cannot-determine.
- **Recomputable review blocks** — `novelty_threats` ranks the nearest work per
  claim with a reason, `search_trace` gives every query its provenance,
  `decision_thresholds` publishes every threshold and the rule table,
  `counterfactuals` states the negative result and its flip condition,
  `coverage_accounting` reports every ratio with its denominator, and
  `proposal_evaluation` maps the brief's scoring criteria onto locators.

## Install

The evaluator installs the Skill under `/skills/weekly-skill`. To try it
locally, nothing needs installing:

```bash
export PYTHONPATH="$PWD/scripts"          # optional; the CLI self-resolves
python3 scripts/assess.py inspect  --input examples/synthetic-topic
python3 scripts/assess.py prepare  --input examples/synthetic-topic \
      --work /tmp/work --output /tmp/out
python3 scripts/assess.py assess   --input examples/synthetic-topic \
      --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input examples/synthetic-topic \
      --work /tmp/work --output /tmp/out --check-determinism
```

Requires Python 3.9+ (tested on 3.9–3.13). No installation step, no config
file, no environment variable, no API key.

## Layout

```
SKILL.md                 trigger, runtime contract, protocol, rules
README.md                this file
METHOD.md                thresholds and verdict rules
OUTPUT_CONTRACT.md       spec.json schema, result.json schema, contract mapping
VALIDATION.md            how to reproduce the tests and what they cover
SUBMISSION.md            task / work / effect statement
GITHUB_URL.txt           public location of this Skill
MANIFEST.txt             sha256 of every packaged file
scripts/
  assess.py              CLI: inspect / prepare / assess / validate / replay
  textutil.py            normalisation, sentences, bilingual tokens, BM25
  lexicon.py             bilingual cue lexicon (novelty, method/data/eval, premises)
  sources.py             corpus loader + md/html/csv/tsv/json/docx/pdf readers
  decompose.py           question decomposition (declarative + interrogative),
                         claims, premises, declared search protocol
  novelty.py             retrieval, coverage, verdicts, conflicts, gaps
  review.py              threat ranking, search trace, thresholds,
                         counterfactuals, coverage accounting, scoring map
  feasibility.py         premise resolution and conditional feasibility
  contract.py            output_contract discovery, normalisation, mapping
references/
  novelty-rubric.md      the incremental/substantive rubric in full
  evidence-locators.md   locator format, quote rule, validation
  refusal-policy.md      every refusal and partial status
  feasibility-premises.md premise categories and statuses
  conflict-and-gaps.md   counter-evidence and gap policy
  case-shape-matrix.md   the 22 synthetic shapes the matrix runs
  review-blocks.md       reusing the review blocks and the scoring anchors
tests/
  run_tests.py           397-check behaviour suite
  adversarial_cases.py   29 attack-shape checks
  case_shape_matrix.py   22-shape matrix (215 checks)
  validate_package.py    platform resource rules, stdlib/offline audit
  resource_guard.py      peak RSS and wall-time budget check
examples/
  minimal-example.md     a runnable call and a labelled output excerpt
  synthetic-topic/       synthetic fixture (proposal + 7 sources + contract)
  synthetic-topic-EXAMPLE.md   observed outcome of the shipped engine
  declared-shape-example.md    9 sources / 10 records / declared protocol,
                               reproducible via `tests/run_tests.py --dump-fixture`
  worked-example.md     the declared-shape case end to end, with the real
                        numbers from every review block
```

## Runtime

| Command | Output |
|---|---|
| `inspect` | JSON summary of the corpus, contract and derived idea (stdout or `--out`) |
| `prepare` | `work/inspection.json` + scaffolded `work/spec.json` |
| `assess` | `output/result.json`, `evidence_matrix.json`, `assessment_log.json`, `REPORT.md`, `novelty_threats.csv`, `coverage_accounting.csv` |
| `validate` | contract compliance, locator integrity, optional determinism check |
| `replay` | recomputes the assessment and diffs it leaf-by-leaf against the stored result (writes nothing; exit 0 identical, 1 drifted) |

Default paths are `/input`, `/app/work`, `/app/output`; all three accept
overrides, which is what makes local testing and the test suite possible.

## Maintenance

- The lexicon (`scripts/lexicon.py`) is the only place domain words live; add
  cues there, never inside the verdict logic.
- Thresholds live in `novelty.DEFAULT_CRITERIA` and are documented in METHOD.md;
  change them there and re-run the suite and matrix.
- Every claim in this repository must remain reproducible:
  `tests/run_tests.py`, `tests/case_shape_matrix.py`,
  `tests/validate_package.py`, `tests/resource_guard.py`.

## Limits

Offline retrieval recall, the impossibility of proving global firstness, and
publication bias are structural; they are reported in `uncertainty` rather than
papered over. See `SKILL.md` and `METHOD.md`.
