# Decision contract

`research_library.py` separates extraction hints from accepted metadata. The Agent must create a decision JSON after reading the actual case, administrative notes, aliases, and file evidence.

## Top level

```json
{
  "case_id": "actual case identifier",
  "settings": {},
  "items": []
}
```

Every inventory file should occur exactly once in `items`. `propose` produces a coverage-complete bootstrap file with `null` metadata and `unknown` version kinds; edit it in place after evidence recovery. If a file is missing from `items`, the planner adds the same bootstrap decision and records that repair in `plan.degradations` instead of refusing the batch.

Optional `settings` keys used by `archive` and naming fallbacks: `retention` (save period) and `permission_scope`.

## Item fields

```json
{
  "source_path": "relative/path/from/inventory.ext",
  "disposition": "organize | exact_duplicate | quarantine | skip",
  "reason": "source-grounded decision",
  "document_id": "stable local ID",
  "canonical_source_path": "required only for exact_duplicate",
  "metadata": {
    "title": "value or null",
    "authors": ["value"],
    "year": 2024,
    "doi": "10.x/... or null",
    "journal": "value or null"
  },
  "classification": {
    "project": "project or unassigned",
    "document_type": "article | preprint | thesis | supplement | dataset | note | ...",
    "topics": ["normalized-tag"]
  },
  "version": {
    "work_id": "same across versions and linked artifacts",
    "kind": "preprint | accepted_manuscript | version_of_record | revised_version | conference_version | thesis | supplement | dataset | administrative | unknown",
    "relation_to": "document_id or null",
    "status_note": "what the supplied evidence actually establishes"
  },
  "aliases": ["authorized aliases"],
  "evidence": [
    {
      "field": "title | authors | year | doi | journal | classification | version | alias",
      "source_path": "actual evidence source",
      "locator": "page/line/JSON pointer/comment locator",
      "quote": "short exact excerpt"
    }
  ]
}
```

## Classification values

`classification.document_type` describes the artifact itself: `preprint`, `article` (accepted manuscript or version of record), `supplement`, `dataset`, `thesis`, `note`, `administrative`, `presentation`, or `unknown`. `version.kind` separately records the version relationship. A preprint stays `preprint` even when its subject matter is a journal article. Use `unassigned` for the project only when supplied evidence does not establish one.

## Dispositions

- `organize`: copy the source into the structured library and index it.
- `exact_duplicate`: do not copy; record it against `canonical_source_path`. The planner accepts the claim only when SHA-256 values are identical; otherwise it records the file as an independent `organize` copy and discloses the repair.
- `quarantine`: copy into `library/quarantine/...`, index the known facts, and leave unknown fields null.
- `skip`: perform no copy, but retain the reason in the operation log. Use for explicitly out-of-scope files, never to hide a parsing failure.

## Evidence rules

Any non-null `title`, `authors`, `year`, `doi`, or `journal` should have an evidence entry naming that field. If it does not, the value is still emitted, flagged in `reconciliation.json` (reason: accepted without a locatable evidence entry) and listed in `plan.degradations`; it is never presented as verified. Extraction candidates in `inventory.json` are hints only. A filename is evidence only if the case explicitly authorizes filename-based metadata. Administrative notes can establish version or alias relations but cannot invent publisher metadata. When structured metadata comes from `case.json`, use a JSON-pointer locator such as `/metadata/0/title`; when it comes from a note, use a line or comment locator.

Missing values remain `null` or empty arrays. Do not use plausible substitutions. Normalize DOI case/spacing, but do not change names, titles, years, or aliases to make a filename look cleaner.

## Version and duplicate rules

- Byte-identical files may be `exact_duplicate` only when SHA-256 matches.
- Same DOI/title does not prove byte identity and never authorizes deletion.
- Preprint, accepted manuscript, version of record, supplement, dataset, and administrative note remain separate indexed artifacts.
- Related versions share `work_id`; `relation_to` points to an existing `document_id`.
- Supplements and datasets may share the parent work ID while retaining their own document IDs and file copies.
- Aliases come from `case.json`, administrative notes, or explicit artifact labels. Attach each alias to one document ID; if an alias is genuinely ambiguous, keep the records separate and report the conflict rather than silently choosing one.

## Reconciliation (metadata vs extraction hints)

Accepting a field should use the item's `evidence` entry for that field; an accepted value without one is emitted and flagged rather than dropped. `apply` writes `reconciliation.json`, one record per document and metadata field, with:

- `hint_values`: values the scanner saw in the extraction (or empty);
- `accepted_value`: the evidence-backed fact or `null`;
- `evidence`: locator(s) justifying the accepted value;
- `status`: `accepted`, `hint_only_rejected`, or `absent`.

A `hint_only_rejected` record is visible proof that a plausible value was seen and deliberately not accepted because it lacked a locatable source. Never promote a filename or regex candidate to a fact without an evidence entry (and, for filenames, explicit case authorization).

The scanner also records file-name candidates under `file_annotations[source_path].filename_candidates` (origin `file_name`, plus tokens/DOIs/years). `result`/`audit` writes `filename_hints.json`, which compares those candidates with the accepted metadata and marks each record `hint_matches_accepted`, `hint_only_rejected` or `absent`. This satisfies the task's "extract fields from the file name" source without weakening the evidence rule: a name alone never becomes a fact.

## Version chains

`apply` writes `version_chains.json`. Each `work_id` becomes a chain ordered by source modification time then SHA-256, with explicit `relation_to` declarations and concrete `consecutive_diffs` (size delta, mtime order, SHA change, version-kind change, whether the declared relation matches the adjacent node). Byte-identical files remain `exact_duplicate` records, not chain nodes. A multi-member work whose members leave `relation_to` null is reported in `unfinished.json` under `unresolved_version_relations` instead of inventing an order.

## Archive package

`archive` writes `archive_manifest.json`, a deterministic `archive.tar`, and `archive_summary.json` (member count, verified member count, archive SHA-256, status). Each manifest member records its source paths, SHA-256, size, retention/save period, permission scope, and origin. The tar is re-read and every member hash is re-verified; a mismatch is a reported failure, not a silent success.

## Content-completeness artifacts

`result` (or standalone `audit`) writes, from real filesystem and inventory data:

- `directory_tree.json` — delivered library tree and source tree with depth, file counts and `empty`/`effectively_empty` flags;
- `permissions.json` — per-document source/destination mode, readability and writability (`stat()`);
- `large_files.json` — files at/above the threshold with extraction status and a bounded-extraction flag;
- `empty_directories.json` — empty/effectively-empty source directories as cleanup candidates (originals are never deleted);
- `archive_members.json` — bounded read-only member inventories for `.zip`/`.tar`/`.tar.*`/`.gz` containers;
- `filename_hints.json` — file-name metadata hints and their match status.

These are additive: they never rewrite `catalog.jsonl`, `provenance.json`, `reconciliation.json`, `version_chains.json` or the frozen plan.

## Naming fallback

The planner generates:

`project/document_type/year/FirstAuthor_Year_ShortTitle__version.ext`

Unknown fields degrade visibly to `unassigned`, `unknown-type`, `n.d.`, `unknown-author`, or `untitled-<hash8>`. This is intentional: missing evidence must remain visible.
