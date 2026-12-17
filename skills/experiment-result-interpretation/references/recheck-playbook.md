# Re-check playbook (how a step becomes executable) and next-round experiments

The task calls out the failure mode directly: a re-check step that says "check the
data quality" cannot be executed by a second person. This Skill therefore builds
every step from a template, and a template only emits a step when it can name a
target. Steps that cannot be built are not silently dropped: they are listed in
`recheck_steps.skipped_templates` with the reason.

## Step contract

Every emitted step contains all of:

| field | requirement |
|---|---|
| `template` | one of the ids below + the doc anchor |
| `action` | imperative sentence naming the object (group keys) and the rule that flagged it |
| `target.pointers` | ≥1 pointer with `file`, `sheet`, `rows` (1-based), `column` |
| `target.fields` | the columns to read |
| `how.command` / `how.manual` | a runnable command or a concrete lookup |
| `accept_criterion` | a numeric or categorical pass condition |
| `on_fail` | what a failing outcome means for the ranking |
| `est_minutes` | bounded time estimate (from `recheck.est_minutes_*`) |
| `linked_hypotheses` | the candidate causes this step discriminates |

`validate` re-checks `target.pointers` and `accept_criterion` for every step.

## Templates

| template | emitted when | produced step |
|---|---|---|
| `C-source` | any major/critical finding with a file pointer | re-read the cited rows and compare with the raw acquisition export of the same run (±1 in the last recorded digit); a mismatch means the delivered table is not the record and the pipeline cause (H06) moves up |
| `C-metadata` | a major finding whose object has group keys | pull instrument/channel/session/operator/tare/calibration for that object; a wandering tare moves H03/H09 up and H01 down |
| `C-control` | the top two candidates | execute the candidate's own discriminating measurement, with its supported/refuted outcomes |
| `C-replicate` | an R13 finding | add at least `anomaly.min_replicates` independent replicates per cell so a within-cell sd exists |
| `C-declare` | the channel range or the physical bounds were not declared | record the declaration in the case metadata; until then the dependent claims stay in cannot-determine |
| `C-export` | a file could not be read | re-export it as UTF-8 CSV/TSV with a header row; its content stays uninterpreted until then |

`recheck.min_steps_per_major` sets how many steps the playbook tries to build per
major finding; the total is bounded so the list stays actionable.

## Next-round experiments

`next_experiments` is generated from the *evidence gaps*, not from a generic wish
list. Each entry carries `change`, `rationale`, `variables`
(independent/dependent/controlled), `controls`, `n`, `expected_outcome_discriminates`,
`accept_criterion`, `cost.minutes`, `risk` and `linked_hypotheses`.

| trigger | experiment |
|---|---|
| R09 / R10 / R12 present | repeat the flagged objects with two unflagged cohort members in one session, including one re-mount of the same specimen |
| R06 present | re-run one saturated sweep at reduced load/range/gain |
| R04 or R14 present | recompute the cross-source ratio per entity and split one sample under both unit conventions, with a certified reference |
| R02 / R05 / R15 present | re-export the delivered table and the raw acquisition file with timestamps and full precision, then diff |
| R13 present | raise replication to n ≥ 3 per cell and recount the gap against the new within-cell sd |
| a drift or environment candidate is in the ranking | bracket every future session with a control specimen and log temperature/humidity with the run |
| nothing fired | repeat one condition to obtain a reproducibility check (absence of a detected anomaly is not evidence of normality) |

Every experiment states which candidate causes it discriminates and what outcome
would put a cause back in play, so the next round is a test rather than a hunt.
