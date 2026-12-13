# Storage/encoding fault catalogue

Faults the organiser injects into aggregate-table transcriptions, and exactly how
the engine handles each. Every repair is recorded in `faults`/`notes` with a
`fault`, optional `detail`, and `repair`.

| Fault | Detection | Repair | If it cannot be proven |
|---|---|---|---|
| UTF-8 BOM | bytes `EF BB BF` | strip, decode UTF-8 | — |
| UTF-16/32 BOM | `FF FE`, `FE FF`, … | strip, decode the indicated encoding | — |
| UTF-8 decode error | `UnicodeDecodeError` | try declared encoding, then CP1252 | keep decoded Latin-1 text, add `non_utf8_bytes` |
| Mojibake | `Ã`, `Â`, `â€`, `ï»¿` markers | Latin-1 → UTF-8 round-trip, accepted only if it strictly reduces markers | keep original, no repair note |
| Unicode spaces | NBSP, thin/ideographic/zero-width spaces | replace with a space / drop zero-width | — |
| Control characters | `U+0000`–`U+001F` except `\n\t` | strip | — |
| Mixed line endings | `\r\n` or lone `\r` | normalise to `\n` | — |
| Delimiter confusion | `;`, tab or `|` dominates the first non-empty lines | switch delimiter | default `,` with an `empty_text` note |
| Unbalanced quotes | quote opened and never closed | parse to the end, set `unbalanced_quotes` | tail kept as one field; no silent truncation |
| Doubled quotes | `""` inside a quoted field | collapse to `"` | — |
| Full-width characters | NFKC changes the token | NFKC fold | recorded as `compat_unicode` |

## Why round-trip mojibake repair is safe

`repair_mojibake` accepts a candidate only when
`mojibake_score(candidate) < mojibake_score(original)`, where the score counts
the marker substrings plus `U+FFFD`. A string with no markers is never changed,
and a repair that does not reduce the marker count is discarded. This makes the
repair idempotent and auditable: `clean_cell` applies it to every token and the
conversion is recorded.

## Bounded behaviour

- A file is read once; decoding produces a single text buffer plus a parsed row
  list, so memory scales with one table, not the whole corpus.
- An unreadable file (permissions, I/O error) is reported (`file_unreadable`)
  and skipped; the run continues with the remaining tables.
- A referenced-but-absent file is reported (`referenced_file_missing`).
- A malformed material JSON is reported (`material_json_invalid`) and skipped.

## Reproducing a fault

`examples/synthetic-cleaning/data/station_nutrients.csv` carries a UTF-8 BOM,
CRLF line endings, mojibake (`Âµg/mL`), a blank cell, `ND`, `<0.01`, `-999`,
`>50`, `1.2E2`, a comma decimal and two duplicate rows. Running `inspect` and
`prepare` on that directory shows each fault in `discovery.json` /
`cleaning_log.json`.
