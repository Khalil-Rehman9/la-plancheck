"""Runtime settings (pydantic-settings) for the API.

Environment variables are those of ``docs/dev/PHASE1_CONTRACTS.md`` (site feasibility) and
``docs/dev/PHASE2_CONTRACTS.md`` section 2 (jobs, application database, storage, vision, auth,
billing, observability). Relative paths (``LAPC_FIXTURES_DIR``, ``LAPC_RULES_DIR``,
``LAPC_APP_SQLITE_PATH``, ``LAPC_STORAGE_DIR``) resolve against the repository root so the API
behaves the same whichever directory ``uvicorn``, the Celery worker or the CLI is started from.
Mode strings are lowercased and blank secrets/keys are treated as unset.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, PrivateAttr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DataMode = Literal["auto", "postgis", "fixtures"]
GeocoderName = Literal["census", "nominatim", "fixture"]
JobsMode = Literal["inline", "celery"]
AppDbMode = Literal["auto", "postgres", "sqlite"]
StorageMode = Literal["local", "s3"]
VisionBackendMode = Literal["auto", "deterministic", "claude"]
AuthMode = Literal["none", "clerk"]
BillingMode = Literal["off", "stripe"]

DEFAULT_SUMMARY_MODEL = "claude-opus-5-5"
DEFAULT_VISION_MODEL = "claude-sonnet-5-5"
DEFAULT_DATABASE_URL = "postgresql://lapc:lapc@localhost:5433/lapc"
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_FIXTURES_DIR = "packages/geo/fixtures"
DEFAULT_RULES_DIR = "packages/rules/la_city"
DEFAULT_APP_SQLITE_PATH = "data/app.sqlite3"
DEFAULT_STORAGE_DIR = "data/uploads"

_PACKAGE_DIR = Path(__file__).resolve().parent

_MODE_FIELDS = (
    "data_mode",
    "geocoder",
    "jobs_mode",
    "app_db",
    "storage",
    "vision_backend",
    "auth_mode",
    "billing_mode",
)
_OPTIONAL_STRING_FIELDS = (
    "anthropic_api_key",
    "s3_bucket",
    "s3_endpoint_url",
    "extract_thresholds",
    "clerk_jwks_url",
    "clerk_issuer",
    "clerk_audience",
    "stripe_secret_key",
    "stripe_webhook_secret",
    "stripe_price_id",
    "billing_success_url",
    "billing_cancel_url",
    "sentry_dsn",
    "langfuse_public_key",
    "langfuse_secret_key",
    "langfuse_host",
    "public_api_url",
    "corrections_model",
)


def find_repo_root(start: Path | None = None) -> Path | None:
    """Walk up from ``start`` (default: this package) to the directory holding the uv workspace.

    The repo root is the first ancestor that contains both ``pyproject.toml`` and a ``packages/``
    directory. Returns ``None`` when the package is installed outside a checkout.
    """
    here = (start or _PACKAGE_DIR).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "packages").is_dir():
            return candidate
    return None


def resolve_repo_path(path: str | Path) -> Path:
    """Return ``path`` as an absolute path; relative paths are taken from the repo root (or cwd)."""
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    base = find_repo_root() or Path.cwd()
    return (base / candidate).resolve()


class Settings(BaseSettings):
    """Configuration read from the environment (and ``.env`` when present)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # ------------------------------------------------------------------ Phase 1
    database_url: str = Field(
        DEFAULT_DATABASE_URL, validation_alias=AliasChoices("DATABASE_URL", "database_url")
    )
    data_mode: DataMode = Field(
        "auto", validation_alias=AliasChoices("LAPC_DATA_MODE", "data_mode")
    )
    fixtures_dir: Path = Field(
        Path(DEFAULT_FIXTURES_DIR),
        validation_alias=AliasChoices("LAPC_FIXTURES_DIR", "fixtures_dir"),
    )
    geocoder: GeocoderName = Field(
        "census", validation_alias=AliasChoices("LAPC_GEOCODER", "geocoder")
    )
    nominatim_user_agent: str = Field(
        "la-plancheck-dev",
        validation_alias=AliasChoices("LAPC_NOMINATIM_USER_AGENT", "nominatim_user_agent"),
    )
    anthropic_api_key: str | None = Field(
        None, validation_alias=AliasChoices("ANTHROPIC_API_KEY", "anthropic_api_key")
    )
    summary_model: str = Field(
        DEFAULT_SUMMARY_MODEL,
        validation_alias=AliasChoices("LAPC_SUMMARY_MODEL", "summary_model"),
    )
    rules_dir: Path = Field(
        Path(DEFAULT_RULES_DIR), validation_alias=AliasChoices("LAPC_RULES_DIR", "rules_dir")
    )
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        validation_alias=AliasChoices("LAPC_CORS_ORIGINS", "cors_origins"),
        description="Comma-separated list of allowed browser origins.",
    )
    log_level: str = Field("INFO", validation_alias=AliasChoices("LAPC_LOG_LEVEL", "log_level"))

    # ------------------------------------------------------------------ Phase 2: jobs + app DB
    jobs_mode: JobsMode = Field(
        "inline", validation_alias=AliasChoices("LAPC_JOBS_MODE", "jobs_mode")
    )
    redis_url: str = Field(
        DEFAULT_REDIS_URL, validation_alias=AliasChoices("REDIS_URL", "redis_url")
    )
    app_db: AppDbMode = Field("auto", validation_alias=AliasChoices("LAPC_APP_DB", "app_db"))
    app_sqlite_path: Path = Field(
        Path(DEFAULT_APP_SQLITE_PATH),
        validation_alias=AliasChoices("LAPC_APP_SQLITE_PATH", "app_sqlite_path"),
    )

    # ------------------------------------------------------------------ Phase 2: storage
    storage: StorageMode = Field("local", validation_alias=AliasChoices("LAPC_STORAGE", "storage"))
    storage_dir: Path = Field(
        Path(DEFAULT_STORAGE_DIR),
        validation_alias=AliasChoices("LAPC_STORAGE_DIR", "storage_dir"),
    )
    s3_bucket: str | None = Field(
        None, validation_alias=AliasChoices("LAPC_S3_BUCKET", "s3_bucket")
    )
    s3_prefix: str = Field(
        "plancheck/", validation_alias=AliasChoices("LAPC_S3_PREFIX", "s3_prefix")
    )
    s3_region: str = Field(
        "us-west-2", validation_alias=AliasChoices("LAPC_S3_REGION", "s3_region")
    )
    s3_endpoint_url: str | None = Field(
        None, validation_alias=AliasChoices("LAPC_S3_ENDPOINT_URL", "s3_endpoint_url")
    )
    upload_max_mb: int = Field(
        60, ge=1, validation_alias=AliasChoices("LAPC_UPLOAD_MAX_MB", "upload_max_mb")
    )

    # ------------------------------------------------------------------ Phase 2: extraction
    vision_backend: VisionBackendMode = Field(
        "auto", validation_alias=AliasChoices("LAPC_VISION_BACKEND", "vision_backend")
    )
    vision_model: str = Field(
        DEFAULT_VISION_MODEL,
        validation_alias=AliasChoices("LAPC_VISION_MODEL", "vision_model"),
    )
    extract_thresholds: str | None = Field(
        None,
        validation_alias=AliasChoices("LAPC_EXTRACT_THRESHOLDS", "extract_thresholds"),
        description="Optional JSON object overriding per-fact confidence thresholds.",
    )
    raster_dpi: int = Field(
        72, ge=36, le=300, validation_alias=AliasChoices("LAPC_RASTER_DPI", "raster_dpi")
    )
    corrections_model: str | None = Field(
        None,
        validation_alias=AliasChoices("LAPC_CORRECTIONS_MODEL", "corrections_model"),
        description="Path to a saved lapc_corrections model; unset -> curated table only.",
    )

    # ------------------------------------------------------------------ Phase 2: auth
    auth_mode: AuthMode = Field(
        "none", validation_alias=AliasChoices("LAPC_AUTH_MODE", "auth_mode")
    )
    clerk_jwks_url: str | None = Field(
        None, validation_alias=AliasChoices("CLERK_JWKS_URL", "clerk_jwks_url")
    )
    clerk_issuer: str | None = Field(
        None, validation_alias=AliasChoices("CLERK_ISSUER", "clerk_issuer")
    )
    clerk_audience: str | None = Field(
        None, validation_alias=AliasChoices("CLERK_AUDIENCE", "clerk_audience")
    )

    # ------------------------------------------------------------------ Phase 2: billing
    billing_mode: BillingMode = Field(
        "off", validation_alias=AliasChoices("LAPC_BILLING_MODE", "billing_mode")
    )
    stripe_secret_key: str | None = Field(
        None, validation_alias=AliasChoices("STRIPE_SECRET_KEY", "stripe_secret_key")
    )
    stripe_webhook_secret: str | None = Field(
        None, validation_alias=AliasChoices("STRIPE_WEBHOOK_SECRET", "stripe_webhook_secret")
    )
    stripe_price_id: str | None = Field(
        None, validation_alias=AliasChoices("STRIPE_PRICE_ID", "stripe_price_id")
    )
    billing_success_url: str | None = Field(
        None, validation_alias=AliasChoices("LAPC_BILLING_SUCCESS_URL", "billing_success_url")
    )
    billing_cancel_url: str | None = Field(
        None, validation_alias=AliasChoices("LAPC_BILLING_CANCEL_URL", "billing_cancel_url")
    )
    credits_per_checkout: int = Field(
        1,
        ge=1,
        validation_alias=AliasChoices("LAPC_CREDITS_PER_CHECKOUT", "credits_per_checkout"),
    )

    # ------------------------------------------------------------------ Phase 2: observability
    sentry_dsn: str | None = Field(None, validation_alias=AliasChoices("SENTRY_DSN", "sentry_dsn"))
    langfuse_public_key: str | None = Field(
        None, validation_alias=AliasChoices("LANGFUSE_PUBLIC_KEY", "langfuse_public_key")
    )
    langfuse_secret_key: str | None = Field(
        None, validation_alias=AliasChoices("LANGFUSE_SECRET_KEY", "langfuse_secret_key")
    )
    langfuse_host: str | None = Field(
        None, validation_alias=AliasChoices("LANGFUSE_HOST", "langfuse_host")
    )
    public_api_url: str | None = Field(
        None,
        validation_alias=AliasChoices("LAPC_PUBLIC_API_URL", "public_api_url"),
        description="Absolute base for links in PDFs/JSON; unset -> root-relative paths.",
    )

    #: Filled by :func:`lapc_api.db.connect` after the reachability probe (``auto`` mode).
    _app_db_resolved: Literal["postgres", "sqlite"] | None = PrivateAttr(default=None)

    # ------------------------------------------------------------------ validators

    @field_validator(*_MODE_FIELDS, mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator(*_OPTIONAL_STRING_FIELDS, mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        """``ANTHROPIC_API_KEY=`` (or any blank key/secret/URL) in ``.env`` means "unset"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("fixtures_dir", "rules_dir", "app_sqlite_path", "storage_dir", mode="after")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return resolve_repo_path(value)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("public_api_url", mode="after")
    @classmethod
    def _strip_trailing_slash(cls, value: str | None) -> str | None:
        return value.rstrip("/") if value else value

    # ------------------------------------------------------------------ derived

    @property
    def summary_backend(self) -> Literal["claude_agent_sdk", "template"]:
        """Which summary writer the API uses (``GET /health`` reports this)."""
        return "claude_agent_sdk" if self.anthropic_api_key else "template"

    @property
    def vision_backend_resolved(self) -> Literal["claude", "deterministic"]:
        """``auto`` resolves to ``claude`` when an Anthropic key is set, else ``deterministic``."""
        if self.vision_backend == "auto":
            return "claude" if self.anthropic_api_key else "deterministic"
        return self.vision_backend

    @property
    def app_db_resolved(self) -> Literal["postgres", "sqlite"] | None:
        """The dialect in use: the configured one, or the probe result in ``auto`` mode."""
        if self._app_db_resolved is not None:
            return self._app_db_resolved
        return None if self.app_db == "auto" else self.app_db

    @app_db_resolved.setter
    def app_db_resolved(self, value: Literal["postgres", "sqlite"] | None) -> None:
        self._app_db_resolved = value

    @property
    def auth_enabled(self) -> bool:
        """``True`` in Clerk mode."""
        return self.auth_mode == "clerk"

    @property
    def billing_enabled(self) -> bool:
        """``True`` in Stripe mode."""
        return self.billing_mode == "stripe"

    @property
    def upload_max_bytes(self) -> int:
        """``LAPC_UPLOAD_MAX_MB`` in bytes."""
        return self.upload_max_mb * 1024 * 1024

    @property
    def repo_root(self) -> Path | None:
        """The repository root, when running from a checkout."""
        return find_repo_root()

    def apply_to_environment(self) -> None:
        """Mirror the path settings into the env vars ``lapc_geo`` / ``lapc_rules`` read.

        Those packages resolve ``LAPC_FIXTURES_DIR`` and ``LAPC_RULES_DIR`` themselves when called
        without explicit paths (e.g. ``default_pack()``); exporting the resolved absolute paths
        keeps every entry point consistent.
        """
        os.environ["LAPC_FIXTURES_DIR"] = str(self.fixtures_dir)
        os.environ["LAPC_RULES_DIR"] = str(self.rules_dir)
        os.environ["LAPC_DATA_MODE"] = self.data_mode
        os.environ["LAPC_NOMINATIM_USER_AGENT"] = self.nominatim_user_agent


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, read once (``get_settings.cache_clear()`` in tests)."""
    return Settings()
