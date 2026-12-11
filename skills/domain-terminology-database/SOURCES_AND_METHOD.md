# Sources and method

The library uses bounded excerpts from two Chinese/English scholarly articles and the 2015 IUPAC Technical Report. Every evidence row stores the canonical source, original source entry, work ID, excerpt ID, exact quote, locator and a SHA-256 over quote plus locator. The audit compares these values to the frozen source record; full papers and images are not redistributed.

Collection-time network access was used only to check public bibliographic pages/PDFs and extract short quotations. Each case run is offline and reads the frozen source records. `SRC-CN-JIA-2019` is deliberately marked `access_failed` and supports no accepted term. The alternate IUPAC URL shares the same `work_id`; alternate excerpts can be retained under the canonical work while preserving `origin_source_id`, but the URL is never counted as independent corroboration.

Concept boundaries are first-class: pore-class limits are approximate and use pore width; pore volume differs from porosity; general and BET-specific surface area are not silently interchanged; hysteresis shapes are clues rather than unique pore-geometry labels.
