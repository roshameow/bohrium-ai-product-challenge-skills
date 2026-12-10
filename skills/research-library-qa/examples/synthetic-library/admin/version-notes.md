# Synthetic administrative version notes

Fixture-only administrative statements. They are the authoritative source for the
version and alias relations used by the tests. They are not organizer material.

- papers/preprint-v1.md is superseded by papers/article-v2.md
- papers/article-v2.md is the current version of papers/preprint-v1.md
- papers/article-v2.md: status = current
- papers/preprint-v1.md: status = superseded
- papers/preprint-v1.md: version_kind = preprint
- papers/article-v2.md: version_kind = version_of_record
- notes/lab-notes-2024-11.md: status = historical
- Alias: ester-hydrogenation -> papers/article-v2.md
- Alias: catalyst-x-preprint -> papers/preprint-v1.md
- Alias: old-protocol -> protocols/missing-protocol.md
