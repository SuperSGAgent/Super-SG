from typing import Literal

from pydantic import Field, field_validator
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
    ADMIN_DATA_PERMISSION: str = "admin:data"
    ADMIN_MODEL_PERMISSION: str = "admin:model"
    ADMIN_RELEASE_PERMISSION: str = "admin:release"
    ADMIN_AUDIT_PERMISSION: str = "admin:audit"
    ACQUISITION_STORAGE_URL: str = ""
    ACQUISITION_STORAGE_SERVICE_KEY: str = ""
    ACQUISITION_STAGING_BUCKET: str = "acquisition-staging"
    LISTING_MEDIA_BUCKET: str = "listing-media"
    ACQUISITION_WORKER_ID: str = "local-acquisition-worker"
    ACQUISITION_LEASE_SECONDS: int = 60
    ACQUISITION_POLL_SECONDS: float = 2.0
    WORKFLOW_WORKER_ID: str = "local-workflow-worker"
    WORKFLOW_LEASE_SECONDS: int = 45
    WORKFLOW_TIME_BUDGET_MS: int = 30_000
    # Retired compatibility setting: never selects or disables a chat controller.
    RENTAL_CONVERSATION_AGENT_ENABLED: bool = False
    RENTAL_AGENT_NATIVE_TOOLS_ENABLED: bool = False
    RENTAL_AGENT_NATIVE_QUALIFIED_ENDPOINTS: str = ""
    RENTAL_AGENT_DIRECT_ANSWER_QUALIFIED_ENDPOINTS: str = ""
    RENTAL_AGENT_MAX_MODEL_CALLS: int = 4
    RENTAL_AGENT_MAX_TOTAL_TOKENS: int = 40000
    ADVISOR_EXCLUDED_SOURCE_IDS: str = ""
    CONVERSATIONAL_INTAKE_SOURCE_ID: str = ""
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = "gpt-6.1-sol"
    LLM_API_BASE_URL: str = "https://api.openai.com/v1"
    LLM_API_KEY_ENV: str = "OPENAI_API_KEY"
    LLM_ALLOWED_HOSTS: str = (
        "api.openai.com,api.x.ai,dashscope.aliyuncs.com,dashscope-intl.aliyuncs.com"
    )
    DASHSCOPE_API_KEY: str = ""
    LLM_TIMEOUT_SECONDS: float = 20.0
    LLM_MAX_OUTPUT_TOKENS: int = 800
    LLM_MODEL_POLICY: Literal["configured", "gpt_only"] = "configured"
    CHATGPT_PLAN_LOCAL_SCOPE: Literal["task_allowlist", "owner_account"] = (
        "task_allowlist"
    )
    CHATGPT_PLAN_LOCAL_ENABLED: bool = False
    CHATGPT_PLAN_CREDENTIALS_FILE: str = ""
    CHATGPT_PLAN_TEST_USER_ID: str = ""
    CHATGPT_PLAN_TEST_TASK_IDS: str = ""
    CHATGPT_PLAN_TEST_RELEASE_ID: str = ""
    CONVERSATION_DRAFT_SIGNING_KEY: str = ""
    MEDIA_READ_URL_TTL_SECONDS: int = 300
    MEDIA_ROOT: str = ".media/listing-uploads"
    MEDIA_MAX_BYTES: int = 50 * 1024 * 1024
    MEDIA_ANALYSIS_MAX_BYTES: int = 7 * 1024 * 1024
    LLM_VISION_MODEL: str = ""
    SPEECH_API_BASE_URL: str = ""
    SPEECH_API_KEY_ENV: str = ""
    SPEECH_MODEL: str = ""
    SPEECH_TIMEOUT_SECONDS: int = 30
    SPEECH_MAX_BYTES: int = 10 * 1024 * 1024
    ONEMAP_SEARCH_TOKEN: str = ""
    ONEMAP_ROUTE_TOKEN: str = ""
    ONEMAP_ROUTE_TIMEOUT_SECONDS: float = 8.0
    ROUTE_CACHE_TTL_SECONDS: int = 900
    ROUTE_WORKER_ID: str = "route-worker-local"
    ROUTE_PROVIDER_ENABLED: bool = True
    # Cumulative quotas: explicit null disables only that quota, not execution limits.
    ROUTE_TASK_CALL_BUDGET: int | None = Field(default=20, ge=0)
    ROUTE_DAY_CALL_BUDGET: int | None = Field(default=100, ge=0)
    ROUTE_MONTH_CALL_BUDGET: int | None = Field(default=1000, ge=0)
    ROUTE_MAX_CONCURRENT_CALLS: int = 2
    PUBLIC_ENRICHMENT_ENABLED: bool = False
    ENRICHMENT_WORKER_ID: str = "public-enrichment-worker-local"
    ENRICHMENT_DAY_CALL_BUDGET: int | None = Field(default=100, ge=0)
    ENRICHMENT_MONTH_CALL_BUDGET: int | None = Field(default=1000, ge=0)
    AUTH_CAPTCHA_CONFIGURED: bool = False
    AUTH_EMAIL_DELIVERY_CONFIGURED: bool = False

    @field_validator(
        "ROUTE_TASK_CALL_BUDGET",
        "ROUTE_DAY_CALL_BUDGET",
        "ROUTE_MONTH_CALL_BUDGET",
        "ENRICHMENT_DAY_CALL_BUDGET",
        "ENRICHMENT_MONTH_CALL_BUDGET",
        mode="before",
    )
    @classmethod
    def explicit_unlimited_quota(cls, value):
        # Pydantic settings otherwise leaves nullable integer env values as strings.
        return (
            None
            if isinstance(value, str) and value.strip().lower() == "null"
            else value
        )

    @property
    def route_provider_ready(self) -> bool:
        return self.ROUTE_PROVIDER_ENABLED and bool(self.ONEMAP_ROUTE_TOKEN.strip())

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
