# Feasibility premises

A feasibility conclusion is only as good as its preconditions. The engine treats
each declared precondition as a premise and resolves it against the corpus.

## Categories

| Category | Covers | Blocking |
|---|---|---|
| `data` | datasets, corpora, cohorts, samples, annotations, records | yes |
| `access` | permission, licence, ethics/IRB, consent, NDA, proprietary access | yes |
| `instrument` | instrument, apparatus, sequencer, microscope, reagent, lab | yes |
| `compute` | GPU/CPU, cluster, memory, FLOPS, parameters | no |
| `time` | months/weeks, deadline, timeline, semester | no |
| `personnel` | team, staff, annotators, expertise, collaborators | no |
| `other` | anything else with a resource cue | no |

## Statuses

| Status | Meaning |
|---|---|
| `supported` | a supplied source reports the condition as available |
| `qualified` | a supplied source reports availability *and* a restriction in the same sentence |
| `confirmed_limitation` | the premise itself asserts an unmet condition, and a source confirms the restriction |
| `declared_not_evidenced` | only the proposal asserts availability; no source confirms it |
| `assumed` | the assessment spec explicitly marks it as an assumption |
| `contradicted` | a source reports the condition missing/restricted (premise asserts presence), or reports it available (premise asserts absence) |
| `unverifiable` | the corpus is silent |

## Verdict

| Condition | Verdict |
|---|---|
| a blocking premise is `contradicted` | `not_feasible_as_stated` |
| a blocking premise is `confirmed_limitation`, or any premise is qualified/unverified/assumed/declared | `feasible_with_conditions` |
| all premises `supported` | `feasible_as_stated` |
| no declared premise | `undetermined` (with a risk note that the critical assumption is implicit) |

Each premise also carries a `verify_before` hint (what to check and how) and a
`mitigation` for the associated risk. `blocking_premises` lists the ids that gate
the verdict, so a reader can see which single fact would change the decision.
