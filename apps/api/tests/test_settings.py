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
    assert settings.database_url == "postgresql://lapc:lapc@localhost:5432/lapc"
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
