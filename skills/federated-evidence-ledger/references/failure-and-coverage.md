# Failure and bounded coverage

## Source states

- `ok`: supplied response was processable, including an explicit empty result.
- `partial`: supplied response indicates incomplete pagination/import or another limitation.
- `failed`: timeout, permission, rate, schema, unreadable or other supplied failure.
- `unknown`: no reliable execution state was supplied; do not relabel it successful.

A failed or partial requested source makes the run partial. Records from successful sources remain deliverable.

## Coverage report

Coverage is computed only over supplied local snapshots and canonical clusters. Report:

- requested, supplied and failed source IDs;
- source rows, active rows and malformed rows;
- canonical clusters and unique-to-source clusters;
- pairwise source overlap by canonical cluster;
- critical-field state counts and present rate;
- observed pages, cursors, query iterations and import batches when supplied;
- bounded gaps and manual actions.

Do not label these values recall, sensitivity, exhaustive coverage, newest coverage, or evidence that no other literature exists.

## Required gaps

| Condition | Gap/action |
|---|---|
| requested source absent | identify source; request retained response or mark outside supplied scope |
| source failed | state error/impact; retry authorized query or supply response |
| partial pages/imports | identify last observed page/batch; resume from supplied state |
| zero records | report zero in snapshot; broaden/refine only if the case authorizes it |
| planned-only query / not executed | label `planned_not_executed`; do not report it as an executed search; execute in an authorized workflow or mark the snapshot partial |
| missing critical field | name source/field/state; inspect source semantics or original response |
| malformed record | retain pointer/snippet; repair parser/export, never drop silently |
| manual duplicate | keep separate clusters until evidence-based adjudication |
| contract mapping gap | preserve substantive artifact and map exact field manually |

## No live repair claim

A query plan or suggested retry does not mean a request was executed. If the case provides organizer-authorized repaired responses, treat those files as supplied evidence and record their import/iteration provenance.
