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

## Where premises come from

1. `spec.premises` when the Agent supplies them (verbatim, with the declared
   status).
2. Otherwise the case's own capability fields: strings under a premise key
   (`premises`, `constraints`, `resources`, `conditions`, `requirements`,
   `feasibility`, `assumptions`) or under a key whose name names one of them
   (`constraint`, `resource`, `condition`, `requirement`, `feasib`, `budget`,
   `timeline`, `schedule`, `team`, `compute`).
3. A sentence with no recognised cue still becomes a premise when the case
   groups its constraints by name: the case's own key supplies the category
   (`data`, `compute`, `experimental_conditions` → `instrument`, `time_window` →
   `time`, `personnel`, `assumptions` → `assumption`, and the Chinese keys `数据`
   / `算力` / `实验条件` / `时间` / `人员` / `假设`). The `source_pointer` keeps the
   attribution, so a declared precondition is checked instead of dropped.

The case's **question, proposal and claims are never premises**: "… and under
which docking, data and compute conditions?" names the conditions to check, it
does not state one, and a question sentence is skipped for that reason. A short
Chinese precondition (≥ 6 CJK characters) is kept; the Latin 25-character floor
does not apply to CJK text.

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
