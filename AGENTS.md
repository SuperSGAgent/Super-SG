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
