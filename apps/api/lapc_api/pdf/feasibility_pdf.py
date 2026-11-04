"""``render_feasibility_pdf(report) -> bytes``: the printable Phase 1 report (section 6.5).

Title, parcel/zoning table, envelope table with its citation column, flags, SB 9 / ADU, the
findings when a proposal was checked, the summary Markdown as paragraphs and the warnings. The
disclaimer is the banner at the top and the footer of every page.
"""

from __future__ import annotations

from reportlab.platypus import Flowable

from ..schemas import FeasibilityReport
from .base import (
    STYLE_BODY,
    STYLE_H2,
    STYLE_SMALL,
    STYLE_TITLE,
    banner,
    build_pdf,
    frame_width,
    markdown_flowables,
    para,
    spacer,
    table,
)


def _fmt(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value)


def site_table(report: FeasibilityReport) -> Flowable:
    """Address, APN, zone, lot dimensions."""
    parcel = report.parcel
    zoning = report.zoning
    rows = [
        ["Item", "Value"],
        ["Address", report.location.matched_address or report.input.address or "-"],
        ["APN", parcel.apn],
        ["Zone", f"{zoning.zone_string} - {zoning.zone_description}"],
        ["Height district", zoning.height_district or "-"],
        ["Lot area", f"{parcel.lot_area_sqft:,.0f} sq ft ({parcel.lot_area_source})"],
        [
            "Lot width x depth",
            f"{_fmt(parcel.lot_width_ft)} ft x {_fmt(parcel.lot_depth_ft)} ft"
            + (f" ({parcel.dimensions_source})" if parcel.dimensions_source else ""),
        ],
        ["Data mode", report.data.mode],
    ]
    width = frame_width()
    return table(rows, [width * 0.3, width * 0.7])


def envelope_table(report: FeasibilityReport) -> Flowable:
    """Envelope rows with citations and review status."""
    rows = [["Item", "Value", "Citation", "Conditions", "Review"]]
    for item in report.envelope.items:
        rows.append(
            [
                item.label,
                item.value_text,
                item.citation.short(),
                item.conditions or "-",
                item.review_status.replace("_", " "),
            ]
        )
    width = frame_width()
    return table(rows, [width * 0.26, width * 0.3, width * 0.17, width * 0.15, width * 0.12])


def flags_table(report: FeasibilityReport) -> Flowable:
    """Flags with status yes / unknown (status no is omitted)."""
    rows = [["Flag", "Status", "Severity", "Impact", "Citation"]]
    for flag in report.flags:
        if flag.status == "no":
            continue
        rows.append(
            [
                flag.label,
                flag.status,
                flag.severity,
                flag.impact if flag.status == "yes" else flag.explanation,
                flag.citation.short() if flag.citation else "-",
            ]
        )
    width = frame_width()
    return table(rows, [width * 0.22, width * 0.09, width * 0.09, width * 0.45, width * 0.15])


def findings_table(report: FeasibilityReport) -> Flowable:
    """Findings of a checked proposal."""
    rows = [["Id", "Rule", "Status", "Measured", "Limit", "Citation", "Sheets"]]
    for f in report.findings:
        unit = f" {f.unit}" if f.unit else ""
        sheets = ", ".join(
            sorted({r.sheet_number or f"p.{r.page_index + 1}" for r in f.sheet_refs})
        )
        rows.append(
            [
                f.finding_id,
                f.title,
                f.status.replace("_", " "),
                f"{_fmt(f.measured)}{unit if f.measured is not None else ''}",
                f"{_fmt(f.limit)}{unit if f.limit is not None else ''}",
                f.citation.short(),
                sheets or "-",
            ]
        )
    width = frame_width()
    return table(
        rows,
        [
            width * 0.07,
            width * 0.3,
            width * 0.1,
            width * 0.13,
            width * 0.13,
            width * 0.15,
            width * 0.12,
        ],
    )


def render_feasibility_pdf(report: FeasibilityReport) -> bytes:
    """The printable site feasibility pre-check."""
    story: list[Flowable] = [
        para("Site feasibility pre-check", STYLE_TITLE),
        banner(report.disclaimer),
        para(
            f"Report {report.report_id} - generated {report.generated_at:%Y-%m-%d %H:%M} UTC - "
            f"schema {report.schema_version} - rules {report.envelope.rules_pack} "
            f"{report.envelope.rules_version} (effective {report.envelope.effective_date})",
            STYLE_SMALL,
        ),
        spacer(),
        para("Site and zoning", STYLE_H2),
        site_table(report),
        para("Development envelope", STYLE_H2),
    ]
    if report.envelope.items:
        story.append(envelope_table(report))
    else:
        story.append(para("No residential envelope rules apply to this zone.", STYLE_BODY))
    story.append(para("Overlays and hazards", STYLE_H2))
    story.append(flags_table(report))
    story.append(para("SB 9 and ADU", STYLE_H2))
    story.append(
        para(
            f"SB 9 eligibility: **{report.sb9.eligibility.replace('_', ' ')}** "
            f"({report.sb9.citation.short()}). " + " ".join(report.sb9.reasons)
        )
    )
    if report.adu.items:
        story.append(
            para(
                "ADU: "
                + "; ".join(f"{i.label} {i.value_text}" for i in report.adu.items)
                + (f" ({report.adu.citation.short()})" if report.adu.citation else "")
            )
        )
    for note in report.adu.notes:
        story.append(para(note, STYLE_SMALL))
    if report.findings:
        story.append(para("Findings for the proposal", STYLE_H2))
        story.append(findings_table(report))
    if report.summary is not None:
        story.append(para("Summary", STYLE_H2))
        story.append(
            para(
                f"Generated by {report.summary.generated_by}"
                + (f" ({report.summary.model})" if report.summary.model else ""),
                STYLE_SMALL,
            )
        )
        story.extend(markdown_flowables(report.summary.text))
    if report.warnings:
        story.append(para("Warnings", STYLE_H2))
        for warning in report.warnings:
            story.append(para(f"- {warning}", STYLE_SMALL))
    return build_pdf(
        story, disclaimer=report.disclaimer, title=f"Feasibility pre-check {report.parcel.apn}"
    )
