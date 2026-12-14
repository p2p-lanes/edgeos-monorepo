from enum import StrEnum
from typing import Literal, Self
from urllib.parse import quote

from dotenv import load_dotenv
from pydantic import (
    AliasChoices,
    EmailStr,
    Field,
    HttpUrl,
    PostgresDsn,
    computed_field,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()


class Environment(StrEnum):
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = Field(...)
    # 60 minutes * 24 hours * 8 days = 8 days
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    SSO_CODE_EXPIRE_SECONDS: int = Field(default=60, ge=10, le=300)
    # SSO and third-party OTP share the same short access-token policy.
    # Accept the old deployment variable during rollout.
    THIRD_PARTY_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=15,
        ge=1,
        le=60,
        validation_alias=AliasChoices(
            "THIRD_PARTY_ACCESS_TOKEN_EXPIRE_MINUTES", "SSO_ACCESS_TOKEN_EXPIRE_MINUTES"
        ),
    )
    THIRD_PARTY_REFRESH_TOKEN_IDLE_DAYS: int = Field(default=8, ge=1, le=30)
    THIRD_PARTY_GRANT_EXPIRE_DAYS: int = Field(default=30, ge=1, le=90)
    BACKOFFICE_URL: str = "http://localhost:5173"
    ENVIRONMENT: Environment = Environment.DEV
    # Minimum level emitted by the loguru stdout sink. Set to DEBUG for verbose
    # local debugging; INFO keeps production logs to signal + request lines.
    LOG_LEVEL: str = "INFO"

    PROJECT_NAME: str = Field(...)
    SENTRY_DSN: HttpUrl | None = None
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    POSTGRES_SERVER: str = Field(...)
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = Field(...)
    POSTGRES_PASSWORD: str = Field(...)
    POSTGRES_DB: str = ""
    POSTGRES_SSL_MODE: str = "require"
    # Concurrency budget, per uvicorn worker. Every limit derives from
    # MAX_CONCURRENT_REQUESTS, the requests admitted at once (the rest queue
    # before routing, holding nothing; see app.core.request_limit).
    # - A request uses one thread at a time, so THREADPOOL_MAX_WORKERS needs
    #   the limit plus room for the exempt health check.
    # - A request can hold two connections on the same engine (its dependency
    #   session plus a nested Session(engine) in some handlers, API-key lookups
    #   and email logging), so each pool must reach 2 x limit, plus room for
    #   the health check and fire-and-forget webhook bookkeeping.
    # _check_concurrency_budget enforces both, so the pools cannot run dry.
    # The default is 1: in a CPU-limited container (docker `cpus`), threads
    # that run Python on more than one core contend for the GIL and burn the
    # CPU quota. Measured on a 1-CPU container, limits of 2 and 3 cut the
    # throughput of query-heavy endpoints by 40-45% and of a mixed load by
    # about 45%, while 1 matched or beat the previous behaviour with no pool
    # timeouts. Scale with uvicorn workers (processes) instead, and raise the
    # limit only where measurements on that host show a gain, e.g. when
    # requests mostly wait on the network rather than run Python.
    MAX_CONCURRENT_REQUESTS: int = Field(default=1, ge=1)
    THREADPOOL_MAX_WORKERS: int = Field(default=8, ge=1)
    DB_POOL_SIZE: int = Field(default=5, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=5, ge=0)
    # One pool per tenant and credential type.
    TENANT_DB_POOL_SIZE: int = Field(default=5, ge=1)
    TENANT_DB_MAX_OVERFLOW: int = Field(default=5, ge=0)
    DB_POOL_TIMEOUT_SECONDS: int = Field(default=30, ge=1)
    # Advertised to tenant clients only; never used by internal connections.
    TENANT_DB_PUBLIC_HOST: str | None = Field(
        default=None,
        max_length=253,
        pattern=(
            r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
            r"[a-zA-Z](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$"
        ),
    )

    @computed_field
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> PostgresDsn:
        return PostgresDsn.build(
            scheme="postgresql+psycopg",
            username=self.POSTGRES_USER,
            password=quote(self.POSTGRES_PASSWORD, safe=""),
            host=self.POSTGRES_SERVER,
            port=self.POSTGRES_PORT,
            path=self.POSTGRES_DB,
            query=f"sslmode={self.POSTGRES_SSL_MODE}",
        )

    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SENDER_EMAIL: EmailStr | None = None
    SENDER_NAME: str | None = None

    @model_validator(mode="after")
    def _check_concurrency_budget(self) -> Self:
        limit = self.MAX_CONCURRENT_REQUESTS
        if self.THREADPOOL_MAX_WORKERS < limit + 2:
            raise ValueError(
                "THREADPOOL_MAX_WORKERS must be at least MAX_CONCURRENT_REQUESTS + 2"
            )
        connections = 2 * limit + 2
        pools = {
            "DB": self.DB_POOL_SIZE + self.DB_MAX_OVERFLOW,
            "TENANT_DB": self.TENANT_DB_POOL_SIZE + self.TENANT_DB_MAX_OVERFLOW,
        }
        for name, size in pools.items():
            if size < connections:
                raise ValueError(
                    f"{name}_POOL_SIZE + {name}_MAX_OVERFLOW must be at least "
                    f"2 x MAX_CONCURRENT_REQUESTS + 2 ({connections})"
                )
        return self

    @model_validator(mode="after")
    def _set_default_sender_name(self) -> Self:
        if not self.SENDER_NAME:
            self.SENDER_NAME = self.PROJECT_NAME
        return self

    EMAIL_RESET_TOKEN_EXPIRE_HOURS: int = 48

    @computed_field
    @property
    def emails_enabled(self) -> bool:
        return bool(self.SMTP_HOST and self.SENDER_EMAIL)

    EMAIL_TEST_USER: EmailStr = "test@example.com"

    SUPERADMIN: EmailStr = Field(...)

    # Storage configuration (S3-compatible)
    STORAGE_ENDPOINT_URL: str | None = None  # None = AWS S3
    STORAGE_ACCESS_KEY: str = ""
    STORAGE_SECRET_KEY: str = ""
    STORAGE_BUCKET: str = "uploads"
    STORAGE_REGION: str = "us-east-2"
    STORAGE_PUBLIC_URL: str | None = None  # Optional CDN/public URL prefix

    @computed_field
    @property
    def storage_enabled(self) -> bool:
        return bool(self.STORAGE_ACCESS_KEY and self.STORAGE_SECRET_KEY)

    REDIS_URL: str | None = None
    OUTBOUND_WEBHOOKS_ALLOW_PRIVATE: bool = False

    # AI Translation (Gemini)
    GEMINI_API_KEY: str | None = None

    # Google Fonts Developer API — powers the font picker in the backoffice
    # theme editor. Optional: without it the catalog endpoint serves a small
    # curated fallback list instead of failing.
    GOOGLE_FONTS_API_KEY: str | None = None

    # SimpleFI payment provider
    BACKEND_URL: str = "http://localhost:8000"
    PORTAL_URL: str = "http://localhost:3000"

    @computed_field
    @property
    def PORTAL_DOMAIN(self) -> str:
        from urllib.parse import urlparse

        return urlparse(self.PORTAL_URL).hostname or ""

    # Optional SIMPLEFI_API_URL env var, for pointing a local stack at another
    # SimpleFI instance. Unset, the URL follows ENVIRONMENT.
    SIMPLEFI_API_URL_OVERRIDE: str | None = Field(
        default=None, validation_alias="SIMPLEFI_API_URL"
    )

    @computed_field
    @property
    def SIMPLEFI_API_URL(self) -> str:
        if self.SIMPLEFI_API_URL_OVERRIDE:
            return self.SIMPLEFI_API_URL_OVERRIDE.rstrip("/")
        if self.ENVIRONMENT == Environment.PRODUCTION:
            return "https://api.simplefi.tech"
        return "https://apidev.simplefi.tech"

    # What the SimpleFI webhook does with the X-SimpleFi-Signature header:
    # "off" ignores it, "log" checks it and only logs the result, "enforce"
    # rejects notifications that are not validly signed (v2, Ed25519) with
    # the public key of the account that created the payment. Notifications are always
    # confirmed against the SimpleFI API as well, whatever the mode.
    SIMPLEFI_WEBHOOK_SIGNATURE: Literal["off", "log", "enforce"] = "log"

    # SimpleFi installment plans accept max_installments in [2, 12].
    # This is a global safety net; per-popup `installments_max` may set a lower cap.
    MAX_ALLOWED_INSTALLMENTS: int = 12

    # Seconds a computed portal attendees-directory page is reused for later
    # callers of the same tenant. 0 disables the cache.
    DIRECTORY_CACHE_TTL_SECONDS: int = Field(default=30, ge=0, le=300)

    # ---------------------------------------------------------------------------
    # Pending payment sweeper + supersede (ADR-5; global, not per-popup)
    # These are provider-level operational constants, not per-tenant product flags.
    # ---------------------------------------------------------------------------

    # Master kill-switch for the sweeper job. Set to false to disable globally.
    PENDING_SWEEP_ENABLED: bool = True

    # When true, the sweeper job only logs what it would do (no writes). Same
    # effect as passing --dry-run to the job; runs even if the sweep is disabled.
    PENDING_SWEEP_DRY_RUN: bool = False

    # Age threshold (minutes) beyond which a PENDING SimpleFi payment is a
    # candidate for status reconciliation. Default matches SimpleFi's ~15-min
    # provider-side expiry with a safety margin.
    PENDING_SWEEP_STALE_MINUTES: int = 20

    # Maximum number of stale payments processed per sweeper run. Keeps each
    # run bounded and predictable.
    PENDING_SWEEP_BATCH_SIZE: int = 200

    # When true, supersede_pending_payments runs at the start of create_payment
    # and create_open_ticketing_payment to cancel the buyer's prior PENDING
    # payment before creating a new one.
    SUPERSEDE_PENDING_ENABLED: bool = True

    # Self-serve trial signup (POST /trials, POST /trials/verify). Off by
    # default: when false both endpoints answer 404 before touching storage,
    # sending email or provisioning anything. Existing trial tenants keep
    # working (expiration, suspension, reminders) regardless of this flag.
    TRIAL_SIGNUP_ENABLED: bool = False


settings = Settings()
