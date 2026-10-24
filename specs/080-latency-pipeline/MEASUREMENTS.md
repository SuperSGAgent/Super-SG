# Measured evidence (not a latency SLA)

The frozen initial four-turn model baseline completed2/4. Both rental failures
lacked route presentation metadata and exhausted review budget; they are retained
and cannot be counted as fast successful responses. Independent journey and empty
private secondhand catalog completed. Comparisons must report completion/correction
separately and use the same accepted state/history, not just the same final text.

The source parsing projection is separate from canonical observations. Payloads
retain excluded diagnostic fields (privacy conflict, multiple addresses, source
scope, per-offer pricing) as private data; public DTO shapes remain unchanged.
Full input fingerprints fence raw source, lease, property address/type and parser
changes. Parser version includes parser/reference source hashes and station data.
Retrieval never writes a missing/corrupt/stale projection, including READ ONLY
transactions. Ingestion writes the rebuildable cache in its existing transaction.
Existing numeric/spatial indexes are reused: this comparison did not establish a
need for another index, so none was added speculatively.

An early diagnostic mistakenly parsed all origin references on a cache miss and
exposed repeated regex compilation. It was explicitly interrupted and retained,
not scored. Literal station patterns are now compiled once without changing their
matching rules. Cold search falls back to the existing facts parser; only selected
routes resolve an uncached origin. Ingestion/backfill computes origins once.

Complete-inventory read-only, full-cursor comparison (3 cold / 3 warm):91 unique
candidates, all returned facts/order identical;915 projection rows built. Cold
195.930/150.232/164.898ms, warm135.272/132.563/128.895ms. Warm199/199 projection
reads hit (repeated pages included), no parser invocation. This is search-only,
not an end-to-end or pure SQL timing comparison, and is not compared causally with
a different earlier2.6s tool trace.
