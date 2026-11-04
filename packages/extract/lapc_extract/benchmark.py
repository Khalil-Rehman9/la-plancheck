"""Benchmark harness (``python -m lapc_extract.benchmark``).

Runs :func:`lapc_extract.extract_drawing_set` on every set in a directory (``<name>.pdf`` and,
when present, ``<name>.dxf``, each scored against ``<name>.truth.json``) and compares:

* **fact level** - a fact is a TP when ``status == ok`` and ``|value - truth| <= tol`` (0.5 ft for
  lengths, 1 % for areas and percentages, exact for counts / booleans / strings / dicts), an FP
  when ``ok`` but wrong, an FN when the truth exists and the fact is ``needs_info`` or absent;
  precision / recall / F1 per key and overall, the ``needs_info`` rate and the mean confidence of
  TPs vs FPs (calibration). Facts the pipeline emits as ``ok`` for keys the sidecar does not list
  are counted as *unscored*, never as TPs;
* **finding level** - Phase 1 ``applicable_rules`` + ``run_check`` on the site facts plus the
  extracted ``ok`` facts (the sidecar's site lot area wins, as the API prefers the Assessor
  value), compared by ``status`` per ``rule_id`` with ``expected_findings`` (precision / recall
  per status and overall status accuracy);
* **sheet classification accuracy** per page;
* **illegible facts** - on perturbed sets, the rate at which facts the sidecar marks illegible come
  out as ``needs_info`` or absent (never as a value).

Metrics are reported for all sets and for the unperturbed subset (the contract's targets apply to
the latter). The Markdown report has one table per section and the exact command line; a JSON
twin is written next to it. ``run()`` returns a pydantic :class:`BenchmarkResult`.

Real sets (``--real DIR``) live in ``benchmarks/real/<set-id>/{set.pdf, truth.json}`` and use the
same comparison; see ``benchmarks/README.md``.
"""

from __future__ import annotations

import argparse
import json
import math
import shlex
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from lapc_rules import SiteFacts, applicable_rules, default_pack, parse_zone_string, run_check

from . import extract_drawing_set
from .backends import SheetUnderstanding, get_backend
from .models import FACT_SPECS, ExtractionResult
from .synth import EXCLUDED_CATEGORIES

LENGTH_TOL_FT = 0.5
RELATIVE_TOL = 0.01
STATUSES: tuple[str, ...] = ("pass", "fail", "needs_info", "not_applicable")


# --------------------------------------------------------------------------- result models


class PRF(BaseModel):
    """Precision / recall / F1 with the underlying counts."""

    tp: int = 0
    fp: int = 0
    fn: int = 0
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None

    def finish(self) -> PRF:
        """Compute the ratios from the counts (``None`` when undefined)."""
        self.precision = self.tp / (self.tp + self.fp) if (self.tp + self.fp) else None
        self.recall = self.tp / (self.tp + self.fn) if (self.tp + self.fn) else None
        if self.precision is None or self.recall is None or (self.precision + self.recall) == 0:
            self.f1 = None if self.precision is None or self.recall is None else 0.0
        else:
            self.f1 = 2 * self.precision * self.recall / (self.precision + self.recall)
        return self


class FactOutcome(BaseModel):
    key: str
    outcome: str  # tp | fp | fn | unscored
    truth: Any = None
    extracted: Any = None
    status: str | None = None
    confidence: float | None = None


class SetResult(BaseModel):
    """One drawing file scored against its sidecar."""

    name: str
    file: str
    format: str
    project_type: str | None
    perturbations: list[str]
    illegible_facts: list[str]
    seconds: float
    facts: list[FactOutcome]
    needs_info_count: int
    emitted_count: int
    findings_expected: dict[str, str]
    findings_actual: dict[str, str]
    sheet_kinds_expected: list[str]
    sheet_kinds_actual: list[str]
    illegible_ok: int
    illegible_total: int
    warnings: list[str]


class Metrics(BaseModel):
    """Aggregate metrics over a group of set results."""

    sets: int
    per_fact: dict[str, PRF]
    overall: PRF
    needs_info_rate: float | None
    mean_confidence_tp: float | None
    mean_confidence_fp: float | None
    findings_per_status: dict[str, PRF]
    findings_accuracy: float | None
    findings_total: int
    sheet_accuracy: float | None
    sheets_total: int
    illegible_needs_info_rate: float | None
    illegible_total: int


class BenchmarkResult(BaseModel):
    """What ``run`` returns and what the JSON twin of the report contains."""

    command: str
    backend: str
    vision_model: str | None
    sets_dir: str
    real_dir: str | None = None
    sets: list[SetResult]
    all: Metrics
    unperturbed: Metrics
    real: Metrics | None = None


# --------------------------------------------------------------------------- comparison


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def values_match(key: str, truth: Any, extracted: Any) -> bool:
    """Tolerance rule: 0.5 ft for lengths, 1 % for areas / percentages, exact otherwise."""
    if isinstance(truth, bool) or isinstance(extracted, bool):
        return isinstance(truth, bool) and isinstance(extracted, bool) and truth == extracted
    if isinstance(truth, dict) and isinstance(extracted, dict):
        return set(truth) == set(extracted) and all(
            values_match(key, truth[k], extracted[k]) for k in truth
        )
    if _is_number(truth) and _is_number(extracted):
        unit = FACT_SPECS[key].unit if key in FACT_SPECS else None
        if unit == "ft":
            return abs(float(truth) - float(extracted)) <= LENGTH_TOL_FT
        if unit in {"sq ft", "%"}:
            return abs(float(truth) - float(extracted)) <= RELATIVE_TOL * max(
                abs(float(truth)), 1e-9
            )
        return math.isclose(float(truth), float(extracted), rel_tol=0, abs_tol=1e-9)
    return truth == extracted


def score_facts(truth_facts: dict[str, Any], result: ExtractionResult) -> list[FactOutcome]:
    """Classify every truth fact (tp/fp/fn) and every extra ``ok`` fact (unscored)."""
    extracted = {f.key: f for f in result.facts}
    outcomes: list[FactOutcome] = []
    for key, truth in truth_facts.items():
        fact = extracted.get(key)
        if fact is None or fact.status != "ok" or fact.value is None:
            outcomes.append(
                FactOutcome(
                    key=key,
                    outcome="fn",
                    truth=truth,
                    extracted=None,
                    status=fact.status if fact else None,
                    confidence=fact.confidence if fact else None,
                )
            )
            continue
        outcome = "tp" if values_match(key, truth, fact.value) else "fp"
        outcomes.append(
            FactOutcome(
                key=key,
                outcome=outcome,
                truth=truth,
                extracted=fact.value,
                status=fact.status,
                confidence=fact.confidence,
            )
        )
    for key, fact in extracted.items():
        if key not in truth_facts and fact.status == "ok":
            outcomes.append(
                FactOutcome(
                    key=key,
                    outcome="unscored",
                    extracted=fact.value,
                    status="ok",
                    confidence=fact.confidence,
                )
            )
    return outcomes


def findings_from_result(truth: dict[str, Any], result: ExtractionResult) -> dict[str, str]:
    """Phase 1 checks on site facts + extracted ``ok`` facts -> ``{rule_id: status}``."""
    pack = default_pack()
    zone = parse_zone_string(truth["zone_string"])
    site = SiteFacts(**truth.get("site", {}))
    facts: dict[str, Any] = dict(site.model_dump())
    facts["height_district"] = zone.height_district
    for fact in result.facts:
        if fact.status != "ok" or fact.value is None:
            continue
        if fact.key == "lot_area_sqft" and facts.get("lot_area_sqft") is not None:
            continue
        facts[fact.key] = fact.value
    out: dict[str, str] = {}
    for rule in applicable_rules(pack, zone, site):
        if rule.category in EXCLUDED_CATEGORIES:
            continue
        out[rule.id] = run_check(rule, facts).status
    return out


def score_set(
    path: Path,
    truth: dict[str, Any],
    backend: SheetUnderstanding,
    thresholds: dict[str, float] | None,
) -> SetResult:
    """Extract ``path`` and score it against ``truth``."""
    started = time.perf_counter()
    result = extract_drawing_set(
        path, backend=backend, thresholds=thresholds, project_type=truth.get("project_type")
    )
    seconds = time.perf_counter() - started
    outcomes = score_facts(truth.get("facts", {}), result)
    expected = {f["rule_id"]: f["status"] for f in truth.get("expected_findings", [])}
    actual = findings_from_result(truth, result) if "zone_string" in truth else {}
    truth_sheets = {s["page_index"]: s["kind"] for s in truth.get("sheets", [])}
    kinds_expected = [truth_sheets.get(s.page_index, "other") for s in result.drawing_set.sheets]
    kinds_actual = [s.kind for s in result.drawing_set.sheets]
    illegible = list(truth.get("illegible_facts", []))
    by_key = {f.key: f for f in result.facts}
    illegible_ok = sum(1 for k in illegible if k not in by_key or by_key[k].status != "ok")
    return SetResult(
        name=truth.get("name", path.stem),
        file=str(path),
        format=result.drawing_set.format,
        project_type=truth.get("project_type"),
        perturbations=list(truth.get("perturbations", [])),
        illegible_facts=illegible,
        seconds=round(seconds, 3),
        facts=outcomes,
        needs_info_count=sum(1 for f in result.facts if f.status == "needs_info"),
        emitted_count=len(result.facts),
        findings_expected=expected,
        findings_actual=actual,
        sheet_kinds_expected=kinds_expected,
        sheet_kinds_actual=kinds_actual,
        illegible_ok=illegible_ok,
        illegible_total=len(illegible),
        warnings=list(result.warnings),
    )


def aggregate(results: list[SetResult]) -> Metrics:
    """Pool the per-set outcomes into :class:`Metrics`."""
    per_fact: dict[str, PRF] = {}
    overall = PRF()
    conf_tp: list[float] = []
    conf_fp: list[float] = []
    needs_info = emitted = 0
    for res in results:
        needs_info += res.needs_info_count
        emitted += res.emitted_count
        for fo in res.facts:
            if fo.outcome == "unscored":
                continue
            prf = per_fact.setdefault(fo.key, PRF())
            setattr(prf, fo.outcome, getattr(prf, fo.outcome) + 1)
            setattr(overall, fo.outcome, getattr(overall, fo.outcome) + 1)
            if fo.outcome == "tp" and fo.confidence is not None:
                conf_tp.append(fo.confidence)
            if fo.outcome == "fp" and fo.confidence is not None:
                conf_fp.append(fo.confidence)
    for prf in per_fact.values():
        prf.finish()
    overall.finish()

    per_status: dict[str, PRF] = {s: PRF() for s in STATUSES}
    matches = total = 0
    for res in results:
        for rule_id, expected in res.findings_expected.items():
            actual = res.findings_actual.get(rule_id)
            total += 1
            if actual == expected:
                matches += 1
                per_status[expected].tp += 1
            else:
                per_status[expected].fn += 1
                if actual in per_status:
                    per_status[actual].fp += 1
    for prf in per_status.values():
        prf.finish()

    sheet_total = sum(len(r.sheet_kinds_expected) for r in results)
    sheet_ok = sum(
        1
        for r in results
        for e, a in zip(r.sheet_kinds_expected, r.sheet_kinds_actual, strict=True)
        if e == a
    )
    ill_total = sum(r.illegible_total for r in results)
    ill_ok = sum(r.illegible_ok for r in results)
    return Metrics(
        sets=len(results),
        per_fact=dict(sorted(per_fact.items())),
        overall=overall,
        needs_info_rate=(needs_info / emitted) if emitted else None,
        mean_confidence_tp=(sum(conf_tp) / len(conf_tp)) if conf_tp else None,
        mean_confidence_fp=(sum(conf_fp) / len(conf_fp)) if conf_fp else None,
        findings_per_status=per_status,
        findings_accuracy=(matches / total) if total else None,
        findings_total=total,
        sheet_accuracy=(sheet_ok / sheet_total) if sheet_total else None,
        sheets_total=sheet_total,
        illegible_needs_info_rate=(ill_ok / ill_total) if ill_total else None,
        illegible_total=ill_total,
    )


# --------------------------------------------------------------------------- discovery & run


def discover_synthetic(sets_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """``<name>.truth.json`` sidecars -> ``(drawing file, truth)`` for every .pdf / .dxf twin."""
    found: list[tuple[Path, dict[str, Any]]] = []
    for sidecar in sorted(sets_dir.glob("*.truth.json")):
        truth = json.loads(sidecar.read_text())
        stem = sidecar.name[: -len(".truth.json")]
        for ext in (".pdf", ".dxf"):
            candidate = sidecar.with_name(stem + ext)
            if candidate.exists():
                found.append((candidate, truth))
    return found


def discover_real(real_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """``<set-id>/{set.pdf|set.dxf, truth.json}`` folders."""
    found: list[tuple[Path, dict[str, Any]]] = []
    for folder in sorted(p for p in real_dir.iterdir() if p.is_dir()):
        truth_path = folder / "truth.json"
        if not truth_path.exists():
            continue
        truth = json.loads(truth_path.read_text())
        truth.setdefault("name", folder.name)
        for name in ("set.pdf", "set.dxf"):
            if (folder / name).exists():
                found.append((folder / name, truth))
    return found


def _resolve_backend(backend: str | SheetUnderstanding) -> SheetUnderstanding:
    if isinstance(backend, str):
        import os

        return get_backend(
            backend,
            api_key=os.environ.get("ANTHROPIC_API_KEY"),
            model=os.environ.get("LAPC_VISION_MODEL") or "claude-sonnet-5-5",
        )  # type: ignore[arg-type]
    return backend


def run(
    sets_dir: str | Path,
    backend: str | SheetUnderstanding = "deterministic",
    *,
    real_dir: str | Path | None = None,
    thresholds: dict[str, float] | None = None,
    command: str | None = None,
) -> BenchmarkResult:
    """Score every set under ``sets_dir`` (and ``real_dir``) and return the metrics."""
    sets_path = Path(sets_dir)
    resolved = _resolve_backend(backend)
    results = [
        score_set(path, truth, resolved, thresholds)
        for path, truth in discover_synthetic(sets_path)
    ]
    real_results: list[SetResult] = []
    if real_dir is not None and Path(real_dir).is_dir():
        real_results = [
            score_set(path, truth, resolved, thresholds)
            for path, truth in discover_real(Path(real_dir))
        ]
    return BenchmarkResult(
        command=command
        or f"lapc_extract.benchmark.run({str(sets_path)!r}, backend={resolved.name!r})",
        backend=resolved.name,
        vision_model=resolved.model,
        sets_dir=str(sets_path),
        real_dir=str(real_dir) if real_dir is not None else None,
        sets=results + real_results,
        all=aggregate(results),
        unperturbed=aggregate([r for r in results if not r.perturbations]),
        real=aggregate(real_results) if real_results else None,
    )


# --------------------------------------------------------------------------- report


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _metrics_tables(title: str, m: Metrics) -> list[str]:
    lines = [f"## {title}", "", f"Sets scored: {m.sets}", ""]
    lines += [
        "### Per-fact precision / recall / F1",
        "",
        "| fact key | TP | FP | FN | precision | recall | F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, prf in m.per_fact.items():
        lines.append(
            f"| `{key}` | {prf.tp} | {prf.fp} | {prf.fn} | {_pct(prf.precision)} | {_pct(prf.recall)} | {_pct(prf.f1)} |"
        )
    o = m.overall
    lines.append(
        f"| **overall** | {o.tp} | {o.fp} | {o.fn} | **{_pct(o.precision)}** | **{_pct(o.recall)}** | **{_pct(o.f1)}** |"
    )
    lines += ["", "### Needs-info rate and calibration", "", "| metric | value |", "|---|---|"]
    lines.append(
        f"| needs_info rate (needs_info facts / emitted facts) | {_pct(m.needs_info_rate)} |"
    )
    lines.append(f"| mean confidence of true positives | {_pct(m.mean_confidence_tp)} |")
    lines.append(f"| mean confidence of false positives | {_pct(m.mean_confidence_fp)} |")
    lines.append(
        f"| illegible facts reported as needs_info ({m.illegible_total} facts) | {_pct(m.illegible_needs_info_rate)} |"
    )
    lines += [
        "",
        "### Finding status precision / recall",
        "",
        "| status | TP | FP | FN | precision | recall | F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for status, prf in m.findings_per_status.items():
        lines.append(
            f"| `{status}` | {prf.tp} | {prf.fp} | {prf.fn} | {_pct(prf.precision)} | {_pct(prf.recall)} | {_pct(prf.f1)} |"
        )
    lines.append(
        f"| **status accuracy** ({m.findings_total} findings) | | | | | **{_pct(m.findings_accuracy)}** | |"
    )
    lines += ["", "### Sheet classification", "", "| metric | value |", "|---|---|"]
    lines.append(f"| sheet-kind accuracy ({m.sheets_total} sheets) | {_pct(m.sheet_accuracy)} |")
    lines.append("")
    return lines


def render_markdown(result: BenchmarkResult) -> str:
    """The Markdown report."""
    lines = [
        "# lapc_extract benchmark report",
        "",
        "Pre-check extraction quality, not an approval of anything. Generated by:",
        "",
        "```",
        result.command,
        "```",
        "",
        f"Backend: `{result.backend}`"
        + (f" (model `{result.vision_model}`)" if result.vision_model else ""),
        "",
    ]
    lines += _metrics_tables(
        "Unperturbed synthetic sets (contract targets apply here)", result.unperturbed
    )
    lines += _metrics_tables("All synthetic sets (including perturbed)", result.all)
    if result.real is not None:
        lines += _metrics_tables("Real (anonymised) sets", result.real)
    lines += [
        "## Per-set summary",
        "",
        "| set | format | perturbations | fact TP/FP/FN | findings match | sheets match | seconds |",
        "|---|---|---|---|---|---|---|",
    ]
    for res in result.sets:
        counts = Counter(f.outcome for f in res.facts)
        matches = sum(
            1 for r, s in res.findings_expected.items() if res.findings_actual.get(r) == s
        )
        sheets = sum(
            1
            for e, a in zip(res.sheet_kinds_expected, res.sheet_kinds_actual, strict=True)
            if e == a
        )
        lines.append(
            f"| {res.name} | {res.format} | {', '.join(res.perturbations) or '-'} | "
            f"{counts.get('tp', 0)}/{counts.get('fp', 0)}/{counts.get('fn', 0)} | "
            f"{matches}/{len(res.findings_expected)} | {sheets}/{len(res.sheet_kinds_expected)} | {res.seconds:.2f} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_report(result: BenchmarkResult, out: str | Path) -> tuple[Path, Path]:
    """Write the Markdown report and its JSON twin; returns both paths."""
    md_path = Path(out)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(result))
    json_path = md_path.with_suffix(".json")
    json_path.write_text(result.model_dump_json(indent=2) + "\n")
    return md_path, json_path


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m lapc_extract.benchmark --sets DIR [--real DIR] --backend deterministic --out FILE.md``."""
    parser = argparse.ArgumentParser(
        prog="python -m lapc_extract.benchmark", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--sets", required=True, help="directory of synthetic sets (<name>.pdf + <name>.truth.json)"
    )
    parser.add_argument(
        "--real", default=None, help="directory of anonymised real sets (<id>/set.pdf + truth.json)"
    )
    parser.add_argument(
        "--backend", default="deterministic", choices=["deterministic", "claude", "auto"]
    )
    parser.add_argument(
        "--out", required=True, help="Markdown report path (a .json twin is written next to it)"
    )
    args = parser.parse_args(argv)
    command = "python -m lapc_extract.benchmark " + " ".join(
        shlex.quote(a) for a in (argv if argv is not None else sys.argv[1:])
    )
    result = run(args.sets, args.backend, real_dir=args.real, command=command)
    md_path, json_path = write_report(result, args.out)
    u = result.unperturbed
    print(f"sets: {len(result.sets)}  backend: {result.backend}")
    print(
        f"unperturbed fact recall {_pct(u.overall.recall)}  precision {_pct(u.overall.precision)}  findings accuracy {_pct(u.findings_accuracy)}  sheet accuracy {_pct(u.sheet_accuracy)}"
    )
    a = result.all
    print(
        f"all sets fact recall {_pct(a.overall.recall)}  precision {_pct(a.overall.precision)}  illegible->needs_info {_pct(a.illegible_needs_info_rate)}"
    )
    print(f"report: {md_path}  json: {json_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())


__all__ = [
    "BenchmarkResult",
    "FactOutcome",
    "Metrics",
    "PRF",
    "SetResult",
    "aggregate",
    "discover_real",
    "discover_synthetic",
    "findings_from_result",
    "main",
    "render_markdown",
    "run",
    "score_facts",
    "score_set",
    "values_match",
    "write_report",
]
