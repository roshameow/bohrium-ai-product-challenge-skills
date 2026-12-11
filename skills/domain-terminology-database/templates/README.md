# Reuse contract

For another declared domain, provide a domain configuration, term catalog and case input with matching `domain`, `subfield` and `scope` values. A case may set relative `domain_config` and `catalog` paths; otherwise the package defaults are used.

Each catalog term must include a stable ID, topic, Chinese and English preferred expressions, bilingual definitions (`definition_zh`, `definition_en`), usage boundary, aliases, concept relations, evidence references and a status reason. Each evidence reference must resolve to an exact quote and locator in a source whose `access_status` is `read`.

The runner rejects domain/scope mismatches, retains unknown requested topics as pending, inventories legacy evidence, records ID redirects and writes one deterministic `run_id` across the database files.
