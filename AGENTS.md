# Super SG Agent Development Rules

- Use a modular monolith architecture.
- Use Next.js with TypeScript for the frontend and FastAPI with Python 3.13 for the backend.
- Use Supabase Local for PostgreSQL, Auth, Storage, and migrations.
- Read the applicable SPEC before implementing product behavior.
- Keep changes small and scoped; do not change architecture without a SPEC.
- Keep secrets backend-only and never expose or commit them.
- Apply every database schema change through a migration.
- Run relevant lint, tests, and builds before completing work.
- Do not introduce unnecessary infrastructure or distributed-system components.

## Product Boundaries

Unless explicitly required by a SPEC, do not implement:

- Automated scraping.
- Automated agent contact.
- Automated negotiation.
- Viewing booking.
- Payment.
- Autonomous external communication.

## Architecture and Coding

- PostgreSQL is the source of truth.
- All schema changes must use migrations.
- Business logic must not live in React or UI components.
- Business logic must not live directly in FastAPI route handlers.
- Use typed Pydantic models for backend interfaces.
- Important business rules require tests.
- Do not refactor unrelated code.
- Do not introduce new infrastructure without SPEC approval.

## Current Development Priority

1. Project foundation.
2. Listing data model.
3. Listing ingestion.
4. Normalization.
5. Entity resolution and duplicate detection.
6. Enrichment.
7. Search.
8. Matching.
9. UI.
10. Orchestration.
