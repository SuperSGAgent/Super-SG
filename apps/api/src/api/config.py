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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
