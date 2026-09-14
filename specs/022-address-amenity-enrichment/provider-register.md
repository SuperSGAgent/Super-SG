# M06 provider register

| Provider | Purpose | Update / freshness | Coverage semantics | Storage boundary |
|---|---|---|---|---|
| OneMap common address search | Address candidates and coordinates | Resolved facts expire after 30 days; manual corrections expire after 10 years | Multiple candidates remain ambiguous; zero results remain unresolved | Store bounded candidates and normalized response fields, not the raw HTTP body |
| data.gov.sg registered snapshots | Hawker centres, food courts, supermarkets | Every import has provider version, source timestamp, fetch timestamp and expiry | Each dataset declares one category; missing category snapshot is unknown | Store normalized place records, bounded source attributes, checksum and fixed licence URL |
| LTA DataMall registered snapshots | MRT entrances and bus stops | Same snapshot contract; live credentialed ingestion is operational configuration, not an LLM tool | Partial/failed snapshots never deactivate missing records | Store normalized records and snapshot evidence under the fixed provider/dataset registry |

The platform does not claim that a provider is free, complete, or suitable for production merely because a test endpoint is reachable. Production operators must confirm current credentials, quotas, dataset update cadence, licence, and retention conditions before importing a new version.

References checked during M06:

- OneMap API documentation: <https://www.onemap.gov.sg/apidocs/>
- data.gov.sg API overview: <https://guide.data.gov.sg/developer-guide/api-overview>
- data.gov.sg dataset APIs: <https://guide.data.gov.sg/developer-guide/dataset-apis>
- data.gov.sg rate limits: <https://guide.data.gov.sg/developer-guide/api-overview/api-rate-limits>
- LTA DataMall terms: <https://datamall.lta.gov.sg/content/datamall/en/terms-and-conditions.html>
