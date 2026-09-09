from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_ENV: str
    DATABASE_URL: str
    FRONTEND_ORIGIN: str
    OPENAI_API_KEY: str = ""
    JWT_TRUSTED_ISSUER: str = ""
    JWT_TRUSTED_AUDIENCE: str = ""
    JWT_SIGNATURE_ALGORITHM: str = ""
    JWT_VERIFICATION_KEY: str = ""
    LISTING_INTAKE_PERMISSION: str = "listing:intake"
    LISTING_SCREENING_PERMISSION: str = "listing:screening"
    LISTING_SEARCH_PERMISSION: str = "listing:search"
    SHORTLIST_PERMISSION: str = "shortlist:write"
    LISTING_ACQUIRE_PERMISSION: str = "listing:acquire"
    LISTING_REVIEW_PERMISSION: str = "listing:review"
    ACQUISITION_STORAGE_URL: str = ""
    ACQUISITION_STORAGE_SERVICE_KEY: str = ""
    ACQUISITION_STAGING_BUCKET: str = "acquisition-staging"
    LISTING_MEDIA_BUCKET: str = "listing-media"
    ACQUISITION_WORKER_ID: str = "local-acquisition-worker"
    ACQUISITION_LEASE_SECONDS: int = 60
    CONVERSATIONAL_INTAKE_SOURCE_ID: str = ""
    LLM_PROVIDER: str = "openai_compatible"
    LLM_MODEL: str = ""
    LLM_API_BASE_URL: str = ""
    LLM_API_KEY_ENV: str = "OPENAI_API_KEY"
    LLM_TIMEOUT_SECONDS: float = 20.0
    LLM_MAX_OUTPUT_TOKENS: int = 800
    CONVERSATION_DRAFT_SIGNING_KEY: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
