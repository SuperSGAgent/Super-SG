# SPEC-030 — RentInSingapore local acquisition

## Goal

Add a second real, review-gated rental source for local learning without
bypassing access controls or turning public contact data into an internal
contact database.

## Source contract

- Origin: `https://rentinsingapore.com.sg` only.
- Discovery: `/properties-for-rent`, `/rooms-for-rent`, and their forward
  `/page-N` pagination.
- Details: `/ID<digits>` only.
- Media: same-origin `/uploads/picture/file/` objects referenced by a detail.
- Never access `/api`, `/admin`, login/account/user pages,
  `/rooms/<id>/show_number`, premium content, or another host.
- Network collection is hard-disabled outside local/development/test.
- Requests have a server-enforced minimum 2-second interval. The registered
  source defaults to 3 seconds, 20 items, 2 pages, with scheduling disabled.

## Data and privacy contract

- Preserve title, address, rent, publication time, listing category, bedrooms,
  bathrooms/area when stated, furnishing, availability, occupancy, MRT,
  postal code, source tags, amenity/tenant codes, source coordinates as
  unverified evidence, full non-contact description, and filtered images.
- Phone/WhatsApp/contact lines and promotional external URLs are excluded from
  the parsed description. Structured contact fields remain empty.
- Source coordinates never become authoritative geo facts without the M06
  review/enrichment path.
- Raw evidence remains in protected acquisition storage; every item stays in
  Review until an administrator explicitly approves it.

## Failure semantics

- Selector drift, wrong versions, forbidden paths, production use, too-fast
  requests, and cross-source snapshot mismatches fail closed with stable codes.
- A safety-limited run is partial coverage and cannot mark absent inventory
  unavailable.
