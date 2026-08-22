# ADR-0001: Application schema migration ownership

- Status: Accepted
- Date: 2026-08-22

## Decision

- SQLAlchemy is the application ORM and model-mapping layer.
- Alembic is the sole source of truth for application schema migrations.
- Supabase Local provides the PostgreSQL, Auth, and Storage runtime used by the application.
- The same application schema change must not be managed by both Alembic and Supabase migrations.

Any future Supabase-specific row-level security policy, database function, or policy-management requirement must be evaluated and recorded in a separate ADR before it is introduced.

## Consequence

Application tables, columns, constraints, indexes, and related schema evolution are authored and applied through Alembic. Supabase migrations must not duplicate those changes.
