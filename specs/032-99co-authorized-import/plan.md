# Plan

1. Remove the PropertyGuru RSS endpoint, parser, Admin controls, fixtures, and direct-import snapshot scripts.
2. Register a local-only `99co_authorized` source while retiring historical PropertyGuru source rows without deleting evidence.
3. Implement strict CSV/JSON parsing, privacy filtering, source validation, deduplication, sanitized evidence, and Review staging.
4. Add Admin upload, authorization attestation, source status, and tests.
5. Prove migration round-trip, real database transaction behavior, Chrome desktop/mobile behavior, and all repository gates.
6. Deliver through a protected PR and re-prove formal `main`.
