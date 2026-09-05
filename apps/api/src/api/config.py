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
    LLM_PROVIDER: str = "openai_compatible"
    LLM_MODEL: str = "qwen-plus"
    LLM_API_BASE_URL: str = ""
    LLM_API_KEY_ENV: str = ""
    DASHSCOPE_API_KEY: str = ""
    LLM_TIMEOUT_SECONDS: int = 20
    LLM_MAX_OUTPUT_TOKENS: int = 800
    MEDIA_ROOT: str = ".media/listing-uploads"
    MEDIA_MAX_BYTES: int = 50 * 1024 * 1024
    MEDIA_ANALYSIS_MAX_BYTES: int = 7 * 1024 * 1024
    LLM_VISION_MODEL: str = "qwen-vl-max"
    SPEECH_API_BASE_URL: str = ""
    SPEECH_API_KEY_ENV: str = ""
    SPEECH_MODEL: str = "qwen3-asr-flash"
    SPEECH_TIMEOUT_SECONDS: int = 30
    SPEECH_MAX_BYTES: int = 10 * 1024 * 1024
    CONVERSATIONAL_INTAKE_SOURCE_ID: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
