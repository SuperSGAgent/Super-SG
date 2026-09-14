# M07 provider register

| Provider | Capability used | Time semantics | Cache / retention | Operational state |
|---|---|---|---|---|
| OneMap Route API v1 | Public-transit and walking itineraries, duration, distance, legs, walking limit | `depart_at` only; `arrive_by` is rejected as unsupported | Application cache 15 minutes; private evidence purge after 30 days | Fixed server endpoint and server-only token. The local deployment has no route token, so live calculation is intentionally disabled and fails with `ROUTE.PROVIDER_NOT_CONFIGURED`. |

The adapter does not accept an arbitrary endpoint. Before production enablement, an operator must confirm current OneMap credentials, quota, acceptable-use terms, cache/retention requirements, and service-level expectations through the supported secret/configuration process.

References checked during M07:

- OneMap routing documentation: <https://www.onemap.gov.sg/apidocs/routing>
- OneMap API documentation: <https://www.onemap.gov.sg/apidocs/>
- OneMap authentication: <https://www.onemap.gov.sg/apidocs/authentication>
