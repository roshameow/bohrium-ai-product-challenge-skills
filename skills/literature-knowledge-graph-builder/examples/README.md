# Examples (所有输入与输出均为示意；不是官方案例或官方答案)

Everything in this directory is an **author-written synthetic fixture**. The two
"papers" (DOIs `10.0000/illustrative.*`) do not exist; their text was written
only to exercise the skill. Expected outputs were produced by running the
shipped pipeline on those inputs and are labelled **illustrative / 示例** — they
are not official cases, official answers or official scores.

## Layout

```
examples/
  README.md                     this file
  minimal-example.md            one input + one command + indicative output (示意)
  example-case/EX01/input/      synthetic two-paper case (8 files)
  example-case/EX01/expected/   result.json + summary.md produced by the shipped pipeline
  example-case/EX02/input/      synthetic incremental case (paper C only, 4 files)
  example-case/EX02/expected/   result.json + summary.md after --prior-graph (EX01 graph)
  illustrative/ab.json          illustrative same-input A/B (scripted, not a model run)
```

## EX01 — two-paper build (illustrative)

Input files:
`case.json` (declares `output_contract`), `corpus-manifest.json` (DOI, authors,
license, hash, file), `material.json` (paragraph index), `primary-material.json`,
`secondary-material.json`, `primary-publisher.xml`, `secondary-publisher.xml`
(JATS `<p id>`), `task.md`.

Reproduce from the package root (deterministic; run in a clean directory so the
relative paths in `result.json` are `input` / `work` / `out`):

```bash
mkdir -p /tmp/kg-ex01 && cd /tmp/kg-ex01
cp -r <skill-root>/examples/example-case/EX01/input ./input
python3 <skill-root>/scripts/kg_pipeline.py --input input --work work --output out --json
diff out/result.json <skill-root>/examples/example-case/EX01/expected/result.json
diff out/summary.md  <skill-root>/examples/example-case/EX01/expected/summary.md
```

Measured expected output (from `EX01/expected/result.json`):

| measure | value |
|-|-|
| sources | 2 (`10.0000/illustrative.a`, `10.0000/illustrative.b`) |
| paragraphs (after dedup of index + per-paper + XML copies) | 12 |
| nodes / edges | 11 / 6 (4 direct, 2 cited-other indirect) |
| abstentions | 18 (cooccurrence-only, unresolved cue, not reported) |
| alignment candidates | 1 (`Temperature-Programmed Reduction`, candidate only) |
| non-merge records / conflicts | 3 / 3 (different conditions/values) |
| queries | 5 executed, all `answered` (entity, relation, neighbourhood, alignment, undetermined) |
| status | `answered` |
| readback | `pass`, all quotes re-verified, 0 failures |

The two `Cobalt-Alumina Catalyst` nodes stay separate (250 °C vs 300 °C / 1 MPa
vs 2 MPa / 78.5 % vs 64.0 %); the shared method term is a merge candidate only;
`not reported` and co-occurrence sentences become abstentions.

## EX02 — incremental update (illustrative)

Input: synthetic paper C only (`case.json`, `corpus-manifest.json`,
`primary-material.json`, `task.md`). The prior graph is the `graph` object of
`EX01/expected/result.json`:

```bash
mkdir -p /tmp/kg-ex02 && cd /tmp/kg-ex02
cp -r <skill-root>/examples/example-case/EX02/input ./input
python3 -c "import json;d=json.load(open('<skill-root>/examples/example-case/EX01/expected/result.json'));json.dump(d['graph'],open('prior-graph.json','w'),ensure_ascii=False,indent=2)"
python3 <skill-root>/scripts/kg_pipeline.py --input input --work work --output out \
  --prior-graph prior-graph.json --json
```

Measured expected output (`EX02/expected/result.json`): sources 3, paragraphs 3,
nodes 14 (11 retained from prior + 3 new), edges 7 (6 retained + 1 new),
`change_records` contain `node_retained_from_prior` / `node_created`; readback
`pass` (prior-graph quotes skipped and counted because the prior material is not
in this input directory).

## Illustrative A/B (`illustrative/ab.json`)

```bash
python3 scripts/ab_harness.py --input examples/example-case/EX01/input \
  --out examples/illustrative/ab.json --json
```

- Arm A: naive scripted base-agent-style proxy written in `ab_harness.py`
  (no quote verification, blind cross-paper same-name merge, co-occurrence as
  relation, no abstentions, one unevidenced query).
- Arm B: the shipped pipeline on the identical input.
- Both arms are scored by the same measuring function over their artefacts with
  weights from `kg-policy.json -> ab_rubric`.
- Measured on this fixture: arm A = 4.0 / 100, arm B = 100.0 / 100, delta = 96.0.
- **This is a deterministic scripted comparison, NOT a run of any language
  model, and NOT an official score.** The real platform A/B (base agent vs
  Skill agent, 3 cases x 3 repetitions) is run by the evaluator.
