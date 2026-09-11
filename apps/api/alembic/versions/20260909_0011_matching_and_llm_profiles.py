"""Correct room classification and add administrator-managed LLM profiles."""

from alembic import op

revision = "20260909_0011"
down_revision = "20260909_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE llm_provider_configs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          name text NOT NULL UNIQUE,
          provider_type text NOT NULL,
          base_url text NOT NULL,
          model text NOT NULL,
          api_key_env text,
          enabled boolean NOT NULL DEFAULT true,
          is_active boolean NOT NULL DEFAULT false,
          created_by text NOT NULL,
          updated_by text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT llm_provider_type_allowed CHECK (
            provider_type IN ('openai', 'grok', 'openai_compatible', 'local')
          ),
          CONSTRAINT llm_api_key_env_safe CHECK (
            api_key_env IS NULL OR api_key_env ~ '^[A-Z][A-Z0-9_]{1,79}$'
          )
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_llm_provider_one_active
        ON llm_provider_configs (is_active) WHERE is_active
    """)
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            REVOKE ALL ON TABLE llm_provider_configs FROM anon;
          END IF;
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            REVOKE ALL ON TABLE llm_provider_configs FROM authenticated;
          END IF;
        END $$
    """)
    op.execute("""
        UPDATE listings AS listing
        SET listing_type = 'room', updated_at = now()
        FROM listing_sources AS source
        WHERE listing.source_id = source.id
          AND source.source_type = 'property_portal'
          AND listing.listing_type = 'whole_unit'
          AND EXISTS (
            SELECT 1 FROM listing_observations AS observation
            WHERE observation.listing_id = listing.id
              AND concat_ws(' ', observation.title, observation.description)
                  ~* '(单间|普通房|主人房|床位|搭房|合租|common[[:space:]]+room|master[[:space:]]+room|room[[:space:]]+for[[:space:]]+rent)'
              AND concat_ws(' ', observation.title, observation.description)
                  !~* '(整套|整租|whole[[:space:]]+unit|entire[[:space:]]+unit)'
          )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE llm_provider_configs")
