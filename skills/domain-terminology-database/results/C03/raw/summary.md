# C03 maintain summary

- Collected: **7**
- Pending terms: **1**
- Source gaps: **1**
- Changes: **10**
- Deprecations: **3**
- Ambiguity guards: **6**
- Unique works after deduplication: **4**
- Network during case run: **no**

## Key outcomes

Stable IDs were retained and the six canonical concepts were refreshed. Hysteresis loop was added as the seventh term. The pore-volume mapping and approximate pore-width boundaries were corrected, the duplicate term form and alternate IUPAC entry were merged, and the inaccessible 2019 source was recorded as a source gap without invented text.

## Pending and access state

- `PENDING-BJH-PSD-001` (BJH 孔径分布 / BJH pore-size distribution): The method excerpt names BJH and 孔径分布, but no supplied excerpt defines the BJH model assumptions, valid range, or output convention; promotion would require a readable definition-level quotation.
- `SRC-CN-JIA-2019`: access_failed; No readable full-text excerpt or locator was obtained from this entry, so it contributes no accepted term and is not counted as independent corroboration.

## Deprecations and ambiguity coverage

- `DEP-C03-001` (unattested_legacy_alias, zh) '中孔' -> superseded by `PM-GAS-002`; No supplied excerpt uses '中孔' for 介孔; the legacy alias is retained as an unattested deprecation rather than promoted on plausibility.
- `DEP-C03-002` (unattested_legacy_alias, zh) '宏孔' -> superseded by `PM-GAS-003`; No supplied excerpt uses '宏孔' for 大孔; the legacy alias is retained as an unattested deprecation rather than promoted on plausibility.
- `DEP-C03-003` (misassigned_mapping, en) 'porosity' -> superseded by `PM-GAS-008`; The legacy row paired 孔容 with porosity, but porosity is the canonical expression of PM-GAS-008; the corrected mapping is 孔容 -> pore volume.
- `AMB-001` (false_synonym) present ['PM-GAS-004']; absent ['PM-GAS-008']; safe test: Check the reported unit and the volume basis: a volume/mass unit is pore volume, a ratio or percentage is porosity.
- `AMB-002` (hypernym_confusion) present ['PM-GAS-005']; absent ['PM-GAS-010']; safe test: Ask which model and pressure range produced the number; if none is stated, it is not a defined BET value.
- `AMB-003` (hypernym_confusion) present ['PM-GAS-006']; absent ['PM-GAS-009']; safe test: Count the branches in the data: one branch -> general term; two plotted branches -> paired term.
- `AMB-004` (boundary_approximation) present ['PM-GAS-001', 'PM-GAS-002']; absent []; safe test: Report the boundary wording and the pore-width basis instead of a single sharp number.
- `AMB-005` (boundary_approximation) present ['PM-GAS-002', 'PM-GAS-003']; absent []; safe test: State the measurement method and the approximate boundary before assigning the class.
- `AMB-006` (interpretation_limit) present ['PM-GAS-007', 'PM-GAS-002']; absent []; safe test: Treat the loop as one piece of evidence alongside isotherm type, pore-size distribution and material context.

## Declared target

- Target term count: **7**
- Actual collected count: **7**

## Limitations

- Downloaded organizer inputs referenced materials/ files that were absent from public-manifest. These frozen submission fixtures use real short published excerpts and do not claim to be the omitted organizer files.
- Only bounded short quotations and declared read scopes were used; no paper full text or figure is redistributed.
- Structure validation does not constitute independent scholarly peer review.
- No external search is claimed for the build case; the run used the frozen excerpts only.
- The access-limited source remains excluded from evidence and is reported as a source gap.
- Structural validation is not independent scholarly peer review.
- The organizer download omitted the referenced materials/ files; this result is from a disclosed submission-authored fixture, not the omitted organizer material.
