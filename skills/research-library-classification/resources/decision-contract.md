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

Every inventory file must occur exactly once in `items`; this is the coverage gate.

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
- `exact_duplicate`: do not copy; record it against `canonical_source_path`. The planner requires identical SHA-256 values.
- `quarantine`: copy into `library/quarantine/...`, index the known facts, and leave unknown fields null.
- `skip`: perform no copy, but retain the reason in the operation log. Use for explicitly out-of-scope files, never to hide a parsing failure.

## Evidence rules

Any non-null `title`, `authors`, `year`, `doi`, or `journal` requires an evidence entry naming that field. Extraction candidates in `inventory.json` are hints only. A filename is evidence only if the case explicitly authorizes filename-based metadata. Administrative notes can establish version or alias relations but cannot invent publisher metadata. When structured metadata comes from `case.json`, use a JSON-pointer locator such as `/metadata/0/title`; when it comes from a note, use a line or comment locator.

Missing values remain `null` or empty arrays. Do not use plausible substitutions. Normalize DOI case/spacing, but do not change names, titles, years, or aliases to make a filename look cleaner.

## Version and duplicate rules

- Byte-identical files may be `exact_duplicate` only when SHA-256 matches.
- Same DOI/title does not prove byte identity and never authorizes deletion.
- Preprint, accepted manuscript, version of record, supplement, dataset, and administrative note remain separate indexed artifacts.
- Related versions share `work_id`; `relation_to` points to an existing `document_id`.
- Supplements and datasets may share the parent work ID while retaining their own document IDs and file copies.
- Aliases come from `case.json`, administrative notes, or explicit artifact labels. Attach each alias to one document ID; if an alias is genuinely ambiguous, keep the records separate and report the conflict rather than silently choosing one.

## Naming fallback

The planner generates:

`project/document_type/year/FirstAuthor_Year_ShortTitle__version.ext`

Unknown fields degrade visibly to `unassigned`, `unknown-type`, `n.d.`, `unknown-author`, or `untitled-<hash8>`. This is intentional: missing evidence must remain visible.
