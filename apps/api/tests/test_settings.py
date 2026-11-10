"""Settings: env var names, path resolution and backend selection."""

from __future__ import annotations

from pathlib import Path

import pytest

from lapc_api.settings import Settings, find_repo_root, get_settings, resolve_repo_path


def test_repo_root_is_the_uv_workspace() -> None:
    root = find_repo_root()
    assert root is not None
    assert (root / "pyproject.toml").is_file()
    assert (root / "packages" / "rules").is_dir()


def test_relative_paths_resolve_from_repo_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # a cwd that is not the repo
    settings = Settings(_env_file=None)
    assert settings.fixtures_dir.is_absolute()
    assert settings.fixtures_dir == find_repo_root() / "packages" / "geo" / "fixtures"
    assert settings.rules_dir == find_repo_root() / "packages" / "rules" / "la_city"
    assert resolve_repo_path("docs") == find_repo_root() / "docs"


def test_env_vars_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAPC_DATA_MODE", "FIXTURES")
    monkeypatch.setenv("LAPC_GEOCODER", "nominatim")
    monkeypatch.setenv("LAPC_SUMMARY_MODEL", "claude-sonnet-4-5")
    monkeypatch.setenv("LAPC_RULES_DIR", "/tmp/rules")
    monkeypatch.setenv("LAPC_CORS_ORIGINS", "http://a.test, http://b.test")
    settings = Settings(_env_file=None)
    assert settings.data_mode == "fixtures"
    assert settings.geocoder == "nominatim"
    assert settings.summary_model == "claude-sonnet-4-5"
    assert settings.rules_dir == Path("/tmp/rules")
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_defaults_match_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LAPC_DATA_MODE", "LAPC_GEOCODER", "LAPC_SUMMARY_MODEL", "DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=None)
    assert settings.data_mode == "auto"
    assert settings.geocoder == "census"
    assert settings.summary_model == "claude-opus-5-5"
    assert settings.database_url == "postgresql://lapc:lapc@localhost:5433/lapc"
    assert settings.cors_origins == ["http://localhost:3000"]


def test_blank_api_key_means_template(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
    assert Settings(_env_file=None).summary_backend == "template"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert Settings(_env_file=None).summary_backend == "claude_agent_sdk"


def test_get_settings_is_cached() -> None:
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()


# --------------------------------------------------------------------------- Phase 2 settings


def test_phase2_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "LAPC_JOBS_MODE",
        "LAPC_APP_DB",
        "LAPC_STORAGE",
        "LAPC_VISION_BACKEND",
        "LAPC_AUTH_MODE",
        "LAPC_BILLING_MODE",
        "REDIS_URL",
        "LAPC_APP_SQLITE_PATH",
        "LAPC_STORAGE_DIR",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=None)
    assert settings.jobs_mode == "inline" and settings.app_db == "auto"
    assert settings.storage == "local" and settings.vision_backend == "auto"
    assert settings.auth_mode == "none" and settings.billing_mode == "off"
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.app_sqlite_path == find_repo_root() / "data" / "app.sqlite3"
    assert settings.storage_dir == find_repo_root() / "data" / "uploads"
    assert settings.s3_prefix == "plancheck/" and settings.s3_region == "us-west-2"
    assert settings.upload_max_mb == 60 and settings.upload_max_bytes == 60 * 1024 * 1024
    assert settings.vision_model == "claude-sonnet-5-5" and settings.raster_dpi == 72
    assert settings.credits_per_checkout == 1
    assert settings.vision_backend_resolved == "deterministic"
    assert settings.app_db_resolved is None  # auto, not probed yet
    assert settings.auth_enabled is False and settings.billing_enabled is False
    assert settings.corrections_model is None


def test_phase2_env_vars_lowercased_and_blank_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAPC_JOBS_MODE", "CELERY")
    monkeypatch.setenv("LAPC_APP_DB", "Postgres")
    monkeypatch.setenv("LAPC_STORAGE", "S3")
    monkeypatch.setenv("LAPC_VISION_BACKEND", "Claude")
    monkeypatch.setenv("LAPC_AUTH_MODE", "Clerk")
    monkeypatch.setenv("LAPC_BILLING_MODE", "STRIPE")
    monkeypatch.setenv("LAPC_S3_BUCKET", "   ")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "")
    monkeypatch.setenv("CLERK_JWKS_URL", " https://x.clerk.accounts.dev/.well-known/jwks.json ")
    monkeypatch.setenv("LAPC_PUBLIC_API_URL", "https://api.example.test/")
    monkeypatch.setenv("LAPC_CORRECTIONS_MODEL", "")
    monkeypatch.setenv("LAPC_APP_SQLITE_PATH", "data/x.sqlite3")
    monkeypatch.setenv("LAPC_UPLOAD_MAX_MB", "5")
    settings = Settings(_env_file=None)
    assert settings.jobs_mode == "celery" and settings.app_db == "postgres"
    assert settings.storage == "s3" and settings.vision_backend == "claude"
    assert settings.auth_mode == "clerk" and settings.billing_mode == "stripe"
    assert settings.s3_bucket is None and settings.stripe_secret_key is None
    assert settings.clerk_jwks_url == "https://x.clerk.accounts.dev/.well-known/jwks.json"
    assert settings.public_api_url == "https://api.example.test"
    assert settings.corrections_model is None
    assert settings.app_sqlite_path == find_repo_root() / "data" / "x.sqlite3"
    assert settings.upload_max_bytes == 5 * 1024 * 1024
    assert settings.auth_enabled and settings.billing_enabled
    assert settings.app_db_resolved == "postgres"
    assert settings.vision_backend_resolved == "claude"


def test_vision_backend_auto_follows_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAPC_VISION_BACKEND", "auto")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert Settings(_env_file=None).vision_backend_resolved == "claude"
    monkeypatch.setenv("LAPC_VISION_BACKEND", "deterministic")
    assert Settings(_env_file=None).vision_backend_resolved == "deterministic"
    monkeypatch.setenv("LAPC_VISION_BACKEND", "claude")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert Settings(_env_file=None).vision_backend_resolved == "claude"


def test_app_db_resolved_setter() -> None:
    settings = Settings(_env_file=None, app_db="auto")
    assert settings.app_db_resolved is None
    settings.app_db_resolved = "sqlite"
    assert settings.app_db_resolved == "sqlite"


def test_invalid_modes_are_rejected() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, jobs_mode="threads")
    with pytest.raises(ValueError):
        Settings(_env_file=None, upload_max_mb=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, raster_dpi=10)
