"""Loading and validating YAML rule packs."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError

from . import checks as _checks  # noqa: F401  (importing registers the check functions)
from .models import RulePack
from .registry import known_checks

DEFAULT_PACK_ID = "la_city_residential_zoning"
ENV_RULES_DIR = "LAPC_RULES_DIR"

_PACKAGE_RULES_DIR = Path(__file__).resolve().parents[1] / "la_city"


class RulePackError(ValueError):
    """Raised when a rule pack fails schema or cross-reference validation."""


def rules_dir() -> Path:
    """Return the rule-pack directory: ``$LAPC_RULES_DIR`` or ``packages/rules/la_city``.

    A relative ``LAPC_RULES_DIR`` is resolved against the repository root (three levels above this
    package) when that exists, else against the current working directory.
    """
    env = os.environ.get(ENV_RULES_DIR)
    if not env:
        return _PACKAGE_RULES_DIR
    path = Path(env)
    if path.is_absolute():
        return path
    repo_root = Path(__file__).resolve().parents[3]
    candidate = repo_root / path
    return candidate if candidate.exists() else Path.cwd() / path


def load_pack(path: str | Path) -> RulePack:
    """Load and validate a single rule pack from a YAML file.

    Raises :class:`RulePackError` when the file is malformed, a rule lacks a citation, names an
    unregistered check, references a zone missing from the zone table, or rule ids collide.
    """
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RulePackError(f"cannot read rule pack {file}: {exc}") from exc
    if not isinstance(data, dict):
        raise RulePackError(f"rule pack {file} must be a YAML mapping at the top level")
    try:
        pack = RulePack.model_validate(data)
    except ValidationError as exc:
        raise RulePackError(f"rule pack {file} failed schema validation:\n{exc}") from exc
    validate_pack(pack)
    return pack


def validate_pack(pack: RulePack) -> None:
    """Cross-reference validation of an already-parsed pack (raises :class:`RulePackError`)."""
    problems: list[str] = []
    codes = pack.zone_codes()
    if len(codes) != len(pack.zones):
        problems.append("duplicate zone codes in zone table")
    for name, members in pack.zone_groups.items():
        unknown = sorted(set(members) - codes)
        if unknown:
            problems.append(f"zone_group {name!r} references unknown zones {unknown}")
    checks = set(known_checks())
    seen: set[str] = set()
    for rule in pack.rules:
        if rule.id in seen:
            problems.append(f"duplicate rule id {rule.id!r}")
        seen.add(rule.id)
        if rule.check not in checks:
            problems.append(f"rule {rule.id!r} uses unknown check {rule.check!r}")
        unknown = sorted(set(rule.applies_to.zones) - codes)
        if unknown:
            problems.append(f"rule {rule.id!r} applies to unknown zones {unknown}")
        if rule.effective_date < pack.effective_date:
            problems.append(
                f"rule {rule.id!r} effective_date {rule.effective_date} precedes the pack's "
                f"effective_date {pack.effective_date}"
            )
    if problems:
        raise RulePackError(f"rule pack {pack.pack_id!r} is invalid:\n- " + "\n- ".join(problems))


def load_packs(directory: str | Path | None = None) -> dict[str, RulePack]:
    """Load every ``*.yaml`` / ``*.yml`` pack in ``directory`` (default :func:`rules_dir`)."""
    base = Path(directory) if directory is not None else rules_dir()
    if not base.is_dir():
        raise RulePackError(f"rules directory {base} does not exist")
    packs: dict[str, RulePack] = {}
    for file in sorted([*base.glob("*.yaml"), *base.glob("*.yml")]):
        pack = load_pack(file)
        if pack.pack_id in packs:
            raise RulePackError(f"duplicate pack_id {pack.pack_id!r} in {base}")
        packs[pack.pack_id] = pack
    if not packs:
        raise RulePackError(f"no rule packs found in {base}")
    return packs


@lru_cache(maxsize=8)
def _cached_pack(directory: str, pack_id: str) -> RulePack:
    packs = load_packs(directory)
    if pack_id in packs:
        return packs[pack_id]
    if len(packs) == 1:
        return next(iter(packs.values()))
    raise RulePackError(f"pack {pack_id!r} not found in {directory}; available: {sorted(packs)}")


def default_pack(pack_id: str = DEFAULT_PACK_ID) -> RulePack:
    """Return the default pack from ``$LAPC_RULES_DIR`` (or ``packages/rules/la_city``), cached."""
    return _cached_pack(str(rules_dir()), pack_id)


def clear_cache() -> None:
    """Forget cached packs (used by tests that switch ``LAPC_RULES_DIR``)."""
    _cached_pack.cache_clear()
