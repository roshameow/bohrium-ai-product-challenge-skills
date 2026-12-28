"""Exact, version-scoped quotation lookup; not an entailment test."""
def bind(documents, reference):
    """Return a unique Unicode [start,end) interval only on unambiguous matches."""
    quote = reference.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return {"status": "empty_quote"}
    keys = ("source_id", "version")
    if any(not isinstance(reference.get(k), str) or not reference[k].strip() for k in keys):
        return {"status": "source_missing"}
    sources = [d for d in documents if all(d.get(k) == reference[k] for k in keys)]
    if not sources:
        return {"status": "source_missing"}
    if len(sources) != 1:
        return {"status": "ambiguous"}
    hit = None
    for block in sources[0]["blocks"]:
        loc = block.get("locator")
        if not isinstance(loc, str) or not loc.strip():
            continue
        if "locator" in reference and loc != reference["locator"]:
            continue
        text = block["text"]
        start = text.find(quote)
        if start < 0:
            continue
        if hit is not None or text.find(quote, start + 1) >= 0:
            return {"status": "ambiguous"}
        hit = dict(reference, status="located", locator=loc,
                   start=start, end=start + len(quote))
    return hit or {"status": "quote_missing"}
