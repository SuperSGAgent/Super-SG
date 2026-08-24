## API surface

- `GET /health`
- `POST /api/v1/listings/intake`
- `POST /api/v1/listings/screen`
- `POST /api/v1/listings/search` (requires the `listing:search` permission)

The search endpoint reads active persisted listings, selects the latest observation, and returns normalized listing fields plus deterministic screening results. It does not crawl portals or create listings.
