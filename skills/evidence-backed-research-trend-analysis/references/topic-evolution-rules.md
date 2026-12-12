# Topic-evolution rules

## Labels

Normalise topic labels to lower case, keep them stable across the corpus, and
record the same label only when the meaning is the same. Two different meanings
under one label are a `term_drift` observation, not a merge.

## Derived (no authored claim needed)

- **appearance**: the first year a topic reaches the appearance threshold
  (default 2 records).
- **decline**: no supplied record for the topic in the final 3+ years.

Both are labelled `calculation` and cite the contributing records.

## Authored (evidence required)

`merge`, `split` and `term_drift` are accepted only when the relation has a
valid type **and** at least one evidence entry that resolves to an exact source
excerpt. They are labelled `bounded_inference`. An unevidenced relation is
listed under `rejected_or_incomplete_relations`; it is never silently promoted.

Guidance:

- **merge**: two topics increasingly co-reported, with a passage that names the
  coupling.
- **split**: a parent topic's records partition into children across phases,
  with a passage that distinguishes them.
- **term drift**: the same label used in different senses across phases, with
  the two contrasting passages.

## Phases

Prefer derived phases (between detected changepoints). Declare phases explicitly
only when you can state a boundary `basis` and cite evidence. Every phase names
its boundary basis. A phase with no records is dropped. Avoid more than the
configured maximum (`max_phase_count`, default 6) so "phases" do not become an
arbitrary partition.
