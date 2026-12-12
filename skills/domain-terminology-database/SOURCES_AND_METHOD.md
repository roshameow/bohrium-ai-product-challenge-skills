# Sources and method

The library uses bounded excerpts from two Chinese/English scholarly articles and the 2015 IUPAC Technical Report. Every quote is stored once under a source `excerpt_id`; `evidence.json` links terms to those records. Full papers and images are not redistributed.

Collection-time network access was used only to check public bibliographic pages/PDFs and extract short quotations. Each case run is offline and reads the frozen source records. `SRC-CN-JIA-2019` is deliberately marked `access_failed` and supports no accepted term. The alternate IUPAC URL shares the same `work_id`, demonstrating same-work deduplication.

Concept boundaries are first-class: pore-class limits are approximate and use pore width; pore volume differs from porosity; general and BET-specific surface area are not silently interchanged; hysteresis shapes are clues rather than unique pore-geometry labels.
