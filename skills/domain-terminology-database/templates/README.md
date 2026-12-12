# Reuse contract

For another declared domain, provide a domain configuration, term catalog and case input with matching `domain`, `subfield` and `scope` values. A case may set relative `domain_config` and `catalog` paths; otherwise the package defaults are used.

Each catalog term must include a stable ID, topic, Chinese and English preferred expressions, bilingual definitions (`definition_zh`, `definition_en`), usage boundary, aliases, concept relations, evidence references and a status reason. Each evidence reference must resolve to an exact quote and locator in a source whose `access_status` is `read`.

Every source must carry a non-empty `version`, `retrieved_at` and `domain`; same-work aliases must agree on them. Every locator must resolve to a page, section, table, figure, abstract, paragraph, sentence or caption anchor. The catalog should also declare `ambiguity_guards`: confusable concept pairs with a distinguishing criterion, a safe test and an evidence reference.

The runner rejects domain/scope mismatches, generic locators and inconsistent source fidelity, retains unknown requested topics as pending, inventories legacy evidence, records ID redirects and deprecations with `superseded_by`, emits the ambiguity guards and a deterministic `index.json`, and writes one deterministic `run_id` across the database files.
