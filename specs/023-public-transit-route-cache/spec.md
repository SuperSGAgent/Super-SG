# SPEC-023 — Public-transit routes and private cache

## Goal

Provide auditable public-transit evidence for ranked rental candidates without leaking a user's destination, mixing time semantics, or manufacturing a route when the provider is unavailable.

## Frozen contracts

- Destinations belong to one authenticated user task. The original text, normalized address, coordinates, provider evidence, preference revision, expiry, and purge deadline are stored together.
- Multiple address candidates remain ambiguous until the user selects one. A selection must reference a returned candidate; arbitrary coordinates are rejected.
- Route inputs explicitly include `depart_at` or `arrive_by`, an aware date/time, `Asia/Singapore`, maximum walking distance, maximum transfers, origin/destination geo revisions, mode, and provider version.
- OneMap routing v1 is the first provider. Its published contract supports departure-time requests; `arrive_by` remains a separate domain value and cache dimension but returns `ROUTE.TIME_SEMANTICS_UNSUPPORTED` until a provider documents that capability.
- A normalized itinerary stores total duration/distance, transfer count, walking duration/distance, ordered legs, service/route names, query time, provider evidence, and cache expiry.
- Cache keys include tenant task, listing, preference revision, origin/destination coordinates and revisions, travel date/time semantics, timezone, walking/transfer preferences, mode, and provider version.
- Successful and explicit no-route answers may be cached for 15 minutes. Provider/configuration failures never create a route or a no-route fact.
- Candidate calculations are submitted in ranked batches of at most 20 with a provider-call budget of at most 10. The UI defaults to batches of five and never describes them as a global optimum.
- `routes.calculate_commutes` is consumed only by the dedicated route-worker queue. Lease, timeout, retry, stale-result, terminal-failure, and circuit-breaker behaviour reuse the M04 runtime.
- A changed preference revision or Property geo revision makes old route evidence stale and prevents it from appearing as current.

## Security and privacy

- Destination and route APIs require task ownership; cross-tenant reads behave as not found.
- The model cannot supply a provider URL, token, coordinate override, call budget above the schema limit, or unsupported time semantics.
- Provider endpoints are constants; the OneMap token is server-only and is never returned or logged.
- Private route evidence expires after 30 days. Purge removes expired destinations and caches without touching public listing facts.

## Out of scope

- Self-hosted OpenTripPlanner.
- Reverse-calculating an arrival-time itinerary from a departure-time API.
- OTP or arbitrary provider registration in the first version.
- Claiming a route is live when the deployment has no OneMap routing token.
