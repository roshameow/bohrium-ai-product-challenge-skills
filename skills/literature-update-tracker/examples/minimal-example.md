# Minimal call example (synthetic, illustrative)

This walkthrough uses `examples/synthetic-two-windows/`. Everything in it is
fictional: the case id, the authors, the journal, the DOI prefix `10.9998` and
the arXiv id `2605.91001`. It is **not** an official case, not real literature
and not a benchmark result. The output below is illustrative and was produced by
running the packaged code on this fixture; your ids will match only if you use
the same `--run-at`.

## Input

`examples/synthetic-two-windows/case.json` declares two adjacent half-open
windows and a `fields`-style output contract:

```json
{
  "case_id": "synthetic-two-window-example-001",
  "subscription": {
    "topic": "Synthetic tracking of placental MRI markers for preterm birth",
    "display_timezone": "Asia/Shanghai",
    "requested_sources": ["arxiv", "crossref"],
    "policy": {"min_severity": "normal", "alert_mode": "digest", "cooldown_hours": 24},
    "windows": [
      {"start": "2026-05-04T00:00:00Z", "end": "2026-05-11T00:00:00Z"},
      {"start": "2026-05-11T00:00:00Z", "end": "2026-05-18T00:00:00Z"}
    ]
  },
  "output_contract": {
    "fields": {"case_id": "string", "status": "string", "changes": "array",
               "evidence": "array", "uncertainty": "object"},
    "required": ["case_id", "status", "changes"],
    "additionalProperties": false
  }
}
```

Materials:

- `materials/day-01/arxiv.json` — one preprint row indexed `2026-05-06T06:00:00Z`.
- `materials/day-02/crossref.json` — a two-item Crossref response declaring
  window `2026-05-11 → 2026-05-18`: the journal version of that same work and an
  unrelated new article.

The arXiv file declares no window, so its row is placed by its own
`indexed_at`. The Crossref file declares its window, so its rows are placed
against that range and then split into member / lookback / outside rows by their
own index instants.

## Call

```bash
python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /skills/weekly-skill/examples/synthetic-two-windows \
  --work-dir /tmp/lut-demo/work \
  --out-dir /tmp/lut-demo/out \
  --run-at 2026-05-18T01:00:00Z
```

Command stdout (one line of JSON):

```json
{"status": "complete",
 "windows": ["w_20260504T000000Z_20260511T000000Z",
             "w_20260511T000000Z_20260518T000000Z"],
 "events": 3, "alerts": 3, "deliveries": 2, "validation": true,
 "out_dir": "/tmp/lut-demo/out"}
```

## Illustrative output (abridged, synthetic)

`out/result.json` — contract-shaped, exact `case_id`, `additionalProperties`
respected:

```json
{
  "case_id": "synthetic-two-window-example-001",
  "status": "complete",
  "changes": [
    {"event_id": "ev_…", "event_type": "new_work", "severity": "normal",
     "window_id": "w_20260504T000000Z_20260511T000000Z",
     "identity": {"title": "Synthetic placental MRI markers for preterm birth: a pilot cohort",
                  "arxiv": {"id": "2605.91001", "base": "2605.91001", "version": 1}},
     "work_status": "preprint_only", "newly_published_claim": false},
    {"event_id": "ev_…", "event_type": "preprint_to_published", "severity": "high",
     "window_id": "w_20260511T000000Z_20260518T000000Z",
     "identity": {"doi": "10.9998/example.2026.1001",
                  "identity_basis": "doi:10.9998/example.2026.1001"},
     "work_status": "published", "prior_work_status": "preprint_only",
     "newly_published_claim": true},
    {"event_id": "ev_…", "event_type": "new_work", "severity": "normal",
     "identity": {"doi": "10.9998/example.2026.1002"}}
  ],
  "evidence": [{"ledger_row_id": "lr_…", "window_id": "w_…",
                "rank": 1, "disposition": "new_work",
                "selection_basis": "reported as change event(s): new_work",
                "title": "Synthetic placental MRI markers for preterm birth: a pilot cohort",
                "authors": [{"family": "Nakamura", "given": "R."}],
                "venue": "Synthetic Journal of Perinatal Imaging",
                "doi": "10.9998/example.2026.1001",
                "version_label": "published",
                "dedup_key": "doi:10.9998/example.2026.1001",
                "dedup_key_kind": "doi", "dedup_role": "primary",
                "relevance": {"matched_terms": ["preterm birth", "placental MRI"],
                              "score": 1.0,
                              "basis": "declared_terms_vs_normalized_title_tokens"},
                "query_plan_id": "qp_b2ebee4298c3",
                "query_plan_pointer": "query_plans.json#qp_b2ebee4298c3",
                "material": "materials/day-02/crossref.json",
                "locator": "materials/day-02/crossref.json#item1",
                "event_ids": ["ev_…"], "alert": ["alert"],
                "pointer": "evidence_ledger.jsonl#lr_…"}],
  "uncertainty": {
    "scope_limits": ["only organizer-supplied local snapshots and materials were read; no live database or publisher request was made", "…"],
    "omissions": {"totals": {"supplied_records": 3, "reported_changes": 3,
                             "not_reported": 0},
                  "windows": ["…"]},
    "relevance_basis": {"method": "lexical overlap with declared terms",
                        "declared_terms": ["preterm birth", "placental MRI"]},
    "deliverable_accounting": {
      "dedup": {"totals": {"record_rows": 3, "distinct_dedup_keys": 3,
                            "duplicate_rows": 0, "cross_source_duplicate_groups": 0}},
      "normalization": {"totals": {"record_rows": 3, "identifier_coercions": 3,
                                    "identifier_rejections": 0,
                                    "title_key_collisions": 0, "missing_fields": 9}},
      "coverage": {"continuity": {"windows": 2, "contiguous": true, "gaps": []},
                   "recall_caveat": "recall cannot be measured from a supplied snapshot alone"},
      "notices": {"notices": 0, "retractions": 0, "corrections": 0},
      "window_diffs": [{"window_id": "w_20260504T000000Z_20260511T000000Z",
                         "works_added": 1, "works_updated": 0,
                         "new_dedup_keys": ["arxiv:2605.91001"]},
                        {"window_id": "w_20260511T000000Z_20260518T000000Z",
                         "works_added": 1, "works_updated": 1,
                         "status_transitions": [{"from": "preprint_only", "to": "published"}]}]
    }
  }
}
```

`out/candidates.json` (abridged) — the same supplied rows as a screening table:

```json
{"candidates": [
  {"window_id": "w_20260504T000000Z_20260511T000000Z", "rank": 1,
   "title": "Synthetic placental MRI markers for preterm birth: a pilot cohort",
   "authors": [{"family": "Nakamura", "given": "R."}, {"family": "Okafor", "given": "D."}],
   "disposition": "new_work", "selection_basis": "reported as change event(s): new_work",
   "relevance": {"matched_terms": ["preterm birth", "placental MRI"], "score": 1.0},
   "query_plan_id": "qp_98eb4338389e",
   "dedup_key": "arxiv:2605.91001", "dedup_key_kind": "arxiv",
   "dedup_role": "primary", "version_label": "preprint_v1",
   "normalization": {"doi": null, "arxiv": {"base": "2605.91001", "version": 1},
                     "author_keys": ["nakamura", "okafor"],
                     "identifier_rules": {}, "field_states": {}},
   "evidence_pointer": "evidence_ledger.jsonl#lr_…"}
 ],
 "omissions": {"policy": "not_reported means no change event, not irrelevance",
               "totals": {"supplied_records": 3, "reported_changes": 3, "not_reported": 0}}}
```

`out/alert_digest.md` — what a reader would actually receive:

```text
# Literature update digest

- Subscription: `sub_example_placental_mri`
- Display timezone: Asia/Shanghai (windows are defined on UTC instants)
- Window semantics: half-open `[start, end)`; lookback 0 h; minimum severity `normal`

## Digest — w_20260504T000000Z_20260511T000000Z
1. **normal** — Synthetic placental MRI markers for preterm birth: a pilot cohort
   - arXiv {'id': '2605.91001', 'base': '2605.91001', 'version': 1} · published 2026-05-06T00:00:00Z
   - change: `new_work` · status `preprint_only` · newly published claim: no

## Digest — w_20260511T000000Z_20260518T000000Z
1. **high** — Synthetic placental MRI markers for preterm birth: a pilot cohort
   - DOI 10.9998/example.2026.1001 · published 2026-05-13T00:00:00Z (day)
   - change: `preprint_to_published` · status `published` · newly published claim: yes
   - version chain: published
2. **normal** — Synthetic umbilical Doppler indices and neonatal outcome
   - change: `new_work` · status `published` · newly published claim: yes
```

## What to notice

1. **One work, two windows.** Both placental rows carry the same `work_uid`; the
   second event is `preprint_to_published`, not a second `new_work`.
2. **Metadata is delivered, including authors.** The digest and the evidence row
   carry the supplied author list, venue, DOI/arXiv id and dates.
3. **The preprint is not a publication.** The first event has
   `newly_published_claim: false` and status `preprint_only`.
4. **The chain keeps history.** The `preprint_to_published` event's
   `version_chain.nodes` contains the earlier preprint node and the published
   node, joined by a `published_as` edge.
5. **Evidence is addressable.** Every event lists `ledger_row_ids`; each row
   gives the material path, SHA-256, `relpath#locator` and the `query_plan_id`
   of the plan that covers it, so the claim can be checked against the supplied
   bytes and the recorded query.
6. **Candidates and omissions are explicit.** `candidates.json` lists every
   supplied row with its disposition and rank, and `uncertainty.omissions`
   accounts for the rows that did not become a change.
7. **Dedup, normalization, coverage and diffs are delivered.** Each candidate
   carries a stable `dedup_key`/role and normalization detail; `dedup_report.json`,
   `normalization_report.json`, `coverage_matrix.json` and `diffs.json` give the
   per-window groups, identifier accounting, window × source continuity and the
   machine-readable work delta; `notices.json` lists retraction/erratum notices.
8. **No live claim.** `query_plans.json` reports `executed_requests: 0` and
   `uncertainty.scope_limits` repeats that only local snapshots were read.

## Verify and replay

```bash
python3 /skills/weekly-skill/scripts/tracker.py validate \
  --result /tmp/lut-demo/out/result.json \
  --input-dir /skills/weekly-skill/examples/synthetic-two-windows

python3 /skills/weekly-skill/scripts/tracker.py replay \
  --out-dir /tmp/lut-demo/out

# read back one increment (no recomputation, no status change)
python3 /skills/weekly-skill/scripts/tracker.py diff \
  --out-dir /tmp/lut-demo/out --window-id w_20260511T000000Z_20260518T000000Z
```

Expected: `"valid": true` from validate, and
`{"ok": true, "windows": 2, "replayable": true, "differences": []}` from replay.

A second `run` with the same directories is a no-op: every window is already
committed, nothing is delivered again, and `state_version` does not move.
