# Organizer case-material availability

The downloaded Wenyon snapshot was inspected completely.

Available:

- public manifest;
- common task instruction;
- common output requirements;
- C01, C02, and C03 `input.json` descriptors, including their declared material paths/hashes and the C01/C03 candidate-group metadata.

Unavailable in the snapshot:

- `P01_公开开发案例.docx`;
- `C01_固定案例.docx`;
- `C02_固定案例.docx`;
- `C03_固定案例.docx`;
- any public reference verdict file.

Consequences:

- no actual P01 or C01-C03 candidate judgment can be produced safely from the downloaded files;
- C01-8 and C03-12 group metadata show that within-paragraph ordinals are only surface triggers, but they do not provide enough manuscript context to assign a binary verdict;
- the package therefore contains an explicitly synthetic execution record and no prepared formal-test output;
- the synthetic fixture deliberately uses `P99` IDs, not `P01` or `C01-C03`, so it cannot be mistaken for an official case answer.

At evaluation time the Skill resolves and hashes the supplied manuscript, reads complete context, and produces actual candidate decisions. If the platform still omits the manuscript, the correct runtime status is `unable_to_determine`, not a guessed answer.
