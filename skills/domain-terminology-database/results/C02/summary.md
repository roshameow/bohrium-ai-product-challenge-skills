# C02 build summary

- Collected: **6**
- Pending terms: **0**
- Source gaps: **1**
- Changes: **0**
- Deprecations: **0**
- Ambiguity guards: **6**
- Unique works after deduplication: **4**
- Network during case run: **no**

## Key outcomes

The deterministic build run produced 6 collected and 0 pending term records. Every requested topic was either matched to the frozen catalog or retained as pending; no external search or guessed term was claimed.

## Pending and access state

- No pending terms in this case.
- `SRC-CN-JIA-2019`: access_failed; No readable full-text excerpt or locator was obtained from this entry, so it contributes no accepted term and is not counted as independent corroboration.

## Deprecations and ambiguity coverage

- No deprecated or superseded forms in this case.
- `AMB-001` (false_synonym) present ['PM-GAS-004']; absent ['PM-GAS-008']; safe test: Check the reported unit and the volume basis: a volume/mass unit is pore volume, a ratio or percentage is porosity.
- `AMB-002` (hypernym_confusion) present ['PM-GAS-010']; absent ['PM-GAS-005']; safe test: Ask which model and pressure range produced the number; if none is stated, it is not a defined BET value.
- `AMB-003` (hypernym_confusion) present ['PM-GAS-009']; absent ['PM-GAS-006']; safe test: Count the branches in the data: one branch -> general term; two plotted branches -> paired term.
- `AMB-004` (boundary_approximation) present ['PM-GAS-001', 'PM-GAS-002']; absent []; safe test: Report the boundary wording and the pore-width basis instead of a single sharp number.
- `AMB-005` (boundary_approximation) present ['PM-GAS-002', 'PM-GAS-003']; absent []; safe test: State the measurement method and the approximate boundary before assigning the class.
- `AMB-006` (interpretation_limit) present ['PM-GAS-002']; absent ['PM-GAS-007']; safe test: Treat the loop as one piece of evidence alongside isotherm type, pore-size distribution and material context.

## Declared target

- Target term count: **6**
- Actual collected count: **6**

## Limitations

- Downloaded organizer inputs referenced materials/ files that were absent from public-manifest. These frozen submission fixtures use real short published excerpts and do not claim to be the omitted organizer files.
- Only bounded short quotations and declared read scopes were used; no paper full text or figure is redistributed.
- Structure validation does not constitute independent scholarly peer review.
- No external search is claimed for the build case; the run used the frozen excerpts only.
- The access-limited source remains excluded from evidence and is reported as a source gap.
- Structural validation is not independent scholarly peer review.
- The organizer download omitted the referenced materials/ files; this result is from a disclosed submission-authored fixture, not the omitted organizer material.
