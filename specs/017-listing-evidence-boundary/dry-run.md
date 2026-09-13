# Parser v5 Stored-Evidence Dry Run

## Execution

- Date: 2026-09-13 (Asia/Singapore)
- Database: local UAT `spec014_review_uat`
- Mode: read-only
- Input: latest immutable raw revision per Shichengzufang acquisition item
- Integrity: each downloaded raw object was checked against its stored SHA-256
- External calls: no LLM, geocoder, official lookup, POI, or route provider
- Command: `PYTHONPATH=src .venv/bin/python scripts/audit_shichengzufang_parser_v5.py --summary-only`

## Result

- Scanned: **244**
- Parse/storage failures: **0**
- Any difference: **244** (all include the new structured evidence metadata)
- Business-field difference: **148**
- Existing core listings requiring Review if reparsed: **148**

Business-field change counts are not mutually exclusive:

| Field | Records changed |
|---|---:|
| Furnishing | 106 |
| Availability | 85 |
| Max occupants | 8 |
| Property type | 5 |
| Source details/evidence metadata | 244 |

Most common tags removed from the old page-wide tag set include `限女生` (147), `限男生` (133), `带家具` (130), `可短租` (120), `空调房` (101), `可煮` (89), `马上入住` (88), `可报地址` (73), `无中介费` (72), `近地铁` (57), `包水电` (48), and `可养宠物` (40). A removed tag means it was outside the current listing card; it does not assert the opposite policy.

## Listing 192680

- v4 page-wide tags: 12, including recommendation-only `空调房`, `带家具`, `可养宠物`, and `限男生`.
- v5 own-listing tags: 8.
- Availability remains `Ready to move` because own-listing tag `马上入住` is retained.
- Evidence source is `source_tag`, confidence 0.99, reference basis `source_published_at`, granularity `immediate`.
- Furnishing changes to unknown because `带家具` existed only in recommendations.
- Gender policy becomes `female_only`; the unrelated recommendation tag no longer creates a contradiction.

## Decision

This report does **not** authorize applying 148 corrections. Parser v5 affects new revisions only. Any stored-data repair must create staged revisions and use the `update_pending` Review path. Existing canonical observations and administrator audit history remain unchanged until explicit approval.
