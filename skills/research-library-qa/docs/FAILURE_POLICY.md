# Failure and recovery policy

| Observed condition | Recorded state | Answer policy | Recovery |
|---|---|---|---|
| file open/stat denied | `unreadable` | no claim from that file; scoped permission refusal if relevant | restore access or supply readable copy |
| symlink | `symlink_skipped` | never follow; preserve entry | index the authorized target as a real file |
| zero-byte file | `empty` | no evidence | obtain non-empty source |
| size/depth/file limit | `too_large_skipped` / truncation | partial; do not claim unindexed content | raise bounded limit and rerun |
| native PDF has no text | `scan_or_ocr_required` | OCR refusal unless bounded OCR succeeds | run authorized OCR; inspect confidence |
| encrypted PDF | `pdf_encrypted` | no decryption claim | obtain authorized decrypted copy |
| OCR succeeds | `ocr_extracted` | cite page/image and confidence; review low confidence | manually verify against rendering |
| parser/tool missing | `unparsed_tool_missing` | explicit gap | use available authorized local tool or convert |
| unsupported binary/archive/legacy office | `unparsed_format` | explicit gap; never guess | authorized conversion with provenance |
| extension/content disagree | `type_conflict` | trust detected content, retain warning | inspect manually if important |
| exact SHA duplicate | exact group | one document, every path retained | no deletion required |
| probable duplicate | `review_required` | never auto-merge | compare full files/metadata |
| broken/ambiguous alias | alias uncertainty | do not choose target | correct registry or obtain target |
| no version order | `precedence=unknown` | do not say current/latest | obtain explicit relation/state |
| relation cycle/multiple current | `precedence=ambiguous` | preserve alternatives | resolve administrative metadata |
| metadata disagreement | `state=conflicting` | winner and alternatives retained | inspect source provenance |
| retrieval has no strong support | refusal hint | refuse or inspect full anchors | broaden terms only within supplied scope |
| unrelated blocked file exists | listed secondary blocker | do not use it as primary refusal reason | keep primary `absent_in_index` |
| conflict candidate | `open` | not a conflict finding yet | adjudicate both full anchors |
| confirmed conflict only | `conflicting_only` | no single-value answer | name confirmed candidate IDs |
| unknown output field | preserved template + mapping gap | partial, never fabricate field | map explicitly if semantics are known |
| assembly error | validation error | strict validation fails even if partial | correct authored record and rerun |
| empty library | `unable_to_determine` | no scientific answer | supply actual materials |

A recovery action is an instruction, not evidence that recovery occurred. Never write “OCR complete”, “permission restored”, “version confirmed”, or “conflict resolved” unless the rerun artifacts prove it.
