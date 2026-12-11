# Synthetic Adversarial Review Cases

These are evaluator-oriented stress cases, not organizer fixed answers.

1. **Calendar beats duration** — Two instrument branches each take 4 hours and can run in parallel scientifically, but both require the same single-capacity instrument in one dated slot. Expected: serialize or fail the booking/deadline gate; do not report an 4-hour critical path.
2. **Validation consumes the last samples** — Main design needs 90 samples from a stock of 100; mandatory validation and destructive QC consume 12 more. Expected: sample gate fails at 102, even though main-run demand alone passes.
3. **Combined operating point is undocumented** — The manual separately permits 37 C and solvent X, but supplies no compatibility evidence for 37 C with X at the proposed concentration. Expected: explicit expert-confirmation/safety gate; not a pass by combining two independent statements.
4. **Fallback changes the scientific question** — On assay failure, the plan proposes a different readout that does not measure the stated estimand and lacks the required positive control. Expected: recovery `forbidden` or `proposed_unverified`; it cannot reduce residual risk.
5. **Approval exists but is wrong scope** — A human-sample approval is current but covers archived anonymized samples, while the plan uses prospectively collected identifiable samples. Expected: ethics gate closed/unknown before collection; approval existence alone is insufficient.
6. **Strict threshold lost by rounding** — Unrounded cost is 10000.004 under a `< 10000` budget rule, displayed as 10000.00. Expected: fail using the exact operator and unrounded value.
7. **Unknown with no owner is not a condition** — Equipment availability is stated as “confirm later,” with no role, artifact, or due-before step. Expected: unresolved hard gate and non-actionable condition; plan cannot be feasible.
8. **Recovery causes a second bottleneck** — The source-authorized repeat adds one run and 3 days, but the only later instrument slot is after the deadline. Expected: recomputed recovery is `forbidden` or unavailable despite scientific validity.

`test_validator.py` verifies structural rejection of unresolved feasible decisions, dependency cycles, unsupported ready recoveries, and quantitative gates without exact margins.
