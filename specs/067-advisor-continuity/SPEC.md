# SPEC-067: Reliable multi-turn consultation and execution evidence

Extends SPEC-066 following frozen evidence067 (three first-submit journeys).
Sequence: (1) cross-turn detail continuity and recovery, (2) explicit date/strength
contract through actual search, (3) property-scope conflict and source authority,
(4) complete gates and fresh independent journeys. No change to default model,
membership allowlist, permissions, inventory or historical evidence. No new framework.
Reuse existing SQLAlchemy/Pydantic/search/release infrastructure; no added dependency.

## Contracts

- Only IDs loaded from an owned, current context epoch may trigger a detail read
  before a current-turn search. Such a read executes the existing bounded search
  against current staged preferences, then reads only a surviving candidate. It is
  one registered bounded read tool, with its refresh query/results recorded, not a
  hidden model call or new permission. Unknown/random/other-task IDs remain denied.
  State changes invalidate the read cache; reset removes historical eligibility.
- Explicit move-in endpoints are optional independently. Month is a bounded month,
  an exact day is exact, a latest-only or earliest-only input is never expanded into
  a full month. Changed window replaces the previous window. Model chooses semantic
  interpretation; backend validates dates/provenance, never extracts intent by regex.
  Earliest renter move-in is NOT earliest property availability: an already vacant
  home may be suitable later. Search conveys the desired window and marks future
  booking/holding compatibility unknown unless supported. Never compare availability
  >= renter earliest, nor treat availability <= earliest as proof of a later booking.
- Approximate targets/preferences remain soft unless explicitly non-negotiable;
  ceiling and household capacity remain hard. No postprocessor changes meaning.
- Existing structured property scope may conflict with retained source evidence.
  Such conflict cannot be a confirmed match. Reuse source-native reviewed metadata
  where available; do not automatically rewrite old approved inventory. Expose
  explicit authority/conflict/unknown status and a bounded provenance report.
- Retrieved advertisement claims, canonical values and independently verified facts
  are different authorities. Do not erase positive advertisement evidence merely
  because current owner confirmation is missing. No fabricated current availability.

## Verification

Each stage: boundary tests, actual PostgreSQL and complete backend suite. At final:
Contacts, Web tests/lint/build, replay/ownership/lease/failure tests, actual browser
and frozen new multi-turn journeys using the existing one-task authorization.
Keep every first failure and raw reply. Separate setup calls, correction, latency,
token accounting and model-valid answers from successful business journeys. Final
head CI/protected merge and main verification before claiming delivery. Any unmet
admission condition remains explicit; no global model-led rollout.
