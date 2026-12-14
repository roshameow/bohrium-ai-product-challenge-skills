# Versions, duplicates and aliases

Reading annotations get scattered when the same work is downloaded twice or
revisioned. This Skill separates three different things that are easy to mix.

## 1. Byte identity (machine fact)

Files with the same SHA-256 are grouped as exact duplicates by the inventory.
The canonical path is the lexicographically first; the others get
`version_kind = duplicate` and `duplicate_of = <canonical>` automatically.
Byte identity is never inferred from a filename, a title or a DOI.

## 2. Version relations (author + evidence)

Related-but-different files (preprint, accepted manuscript, version of record,
supplement, dataset, administrative note) are grouped by the author in
`identity.json`:

```json
{"works": [{"work_id": "W1", "title": "...", "aliases": ["..."],
  "documents": [{"source_path": "papers/v1.pdf", "version_kind": "preprint",
                 "relation_to": null,
                 "evidence": [{"source_path": "admin/version-notes.md",
                               "locator": "line 3",
                               "quote": "v1 is the preprint export"}]}]}]}
```

A `version_kind` other than `unknown`/`duplicate` requires at least one evidence
entry; a missing one is a warning in `identity_warnings`, and an unknown
`source_path` is a conflict. Annotations from two versions stay **separate
anchors**; they are never silently merged. A cross-version "same passage" claim
must be an explicit `relations` entry with evidence.

## 2b. Cross-version associations (candidate, not merge)

`evidence/relation_candidates.json` lists note pairs that share **at least two
independent facets** (topic, tag, entity, source file, anchor) with the shared
values as the `basis`. A pair that shares a single term is counted in
`suppressed_single_facet` instead of being emitted, which is the mechanical
control on over-connection. A candidate is never auto-materialised as a
`relations` entry: promoting one requires the author's own `basis`, and an
already-authored relation is excluded from the candidate list.

## 3. Aliases (author + evidence)

An alias points to a stable `work_id`; it is not a renamed file and never
replaces the canonical record. Aliases come from the case, an administrative
note, or an explicit artifact label. An ambiguous alias must keep the records
separate and be reported, not silently resolved.

## Evidence precedence

1. case-provided structured metadata or explicit administrative note
   (cite the JSON pointer or note line);
2. metadata inside the artifact;
3. a clearly labelled title/author/year in the text;
4. a filename, only when the case authorises filename-based metadata.

`source_path` and `sha256` are always facts, never precedence questions.
