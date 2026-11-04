"""Runtime settings (pydantic-settings) for the API.

Environment variables are those of ``docs/dev/PHASE1_CONTRACTS.md``. Relative paths
(``LAPC_FIXTURES_DIR``, ``LAPC_RULES_DIR``) resolve against the repository root so the API
behaves the same whichever directory ``uvicorn`` or the CLI is started from.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DataMode = Literal["auto", "postgis", "fixtures"]
GeocoderName = Literal["census", "nominatim", "fixture"]

DEFAULT_SUMMARY_MODEL = "claude-opus-5-5"
DEFAULT_DATABASE_URL = "postgresql://lapc:lapc@localhost:5432/lapc"
DEFAULT_FIXTURES_DIR = "packages/geo/fixtures"
DEFAULT_RULES_DIR = "packages/rules/la_city"

_PACKAGE_DIR = Path(__file__).resolve().parent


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

    @field_validator("data_mode", "geocoder", mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("anthropic_api_key", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value: object) -> object:
        """``ANTHROPIC_API_KEY=`` in ``.env`` means "no key"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("fixtures_dir", "rules_dir", mode="after")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return resolve_repo_path(value)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @property
    def summary_backend(self) -> Literal["claude_agent_sdk", "template"]:
        """Which summary writer the API uses (``GET /health`` reports this)."""
        return "claude_agent_sdk" if self.anthropic_api_key else "template"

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
