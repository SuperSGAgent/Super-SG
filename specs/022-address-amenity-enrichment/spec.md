# SPEC-022 — Address and amenity enrichment

## Goal

Add auditable Singapore address facts and nearby-place evidence without turning an area label into false precision or letting an LLM access arbitrary network locations.

## Frozen contracts

- OneMap is accessed only through a fixed, controlled address-provider endpoint.
- A unique postal/building result may publish coordinates. Multiple results are stored as candidates and remain ambiguous.
- An administrator may correct coordinates only with a reason. Corrections append a geo revision; they do not overwrite earlier facts.
- Place data enters through server-registered, versioned data.gov.sg/LTA provider snapshots. Provider names, dataset keys, category mapping, and licence URLs cannot be supplied arbitrarily. Supported categories are exactly hawker centre, food court, supermarket, MRT entrance, and bus stop.
- A complete snapshot may deactivate missing provider records. A partial or failed snapshot may not infer deletion.
- Duplicate provider records are counted once using category, normalized name, and rounded coordinates.
- No dataset coverage means `unknown`, never a count of zero.
- Straight-line metres use PostGIS geography and are labelled as such. Walking time/distance is not calculated by M06.
- A changed property geo revision or complete place snapshot makes previous summaries stale.
- Provider failure preserves the previous summary, its evidence, expiry, and a failure code.
- Workflow enrichment is asynchronous, permission-gated, bounded by radius/time/retries, and accepts no URL parameter.

## Security and privacy

- Admin write routes require the existing acquisition permission.
- Provider endpoints are constants in server code; secrets and arbitrary URLs never enter tool input.
- Raw provider attributes are bounded and are not exposed to renter search.
- Manual actor and reason are retained on the geo fact.

## Out of scope

- Walking routes and commuting time (M07).
- Using an area centroid as a property coordinate.
- Live web scraping by the model.
- Automatically resolving the current coarse historical addresses.
