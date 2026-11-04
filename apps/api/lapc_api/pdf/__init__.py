"""Printable reports (section 6.5): reportlab PDFs with the disclaimer footer on every page."""

from __future__ import annotations

from .base import build_pdf, make_numbered_canvas, markdown_flowables, split_disclaimer
from .feasibility_pdf import render_feasibility_pdf
from .plancheck_pdf import render_plancheck_pdf

__all__ = [
    "build_pdf",
    "make_numbered_canvas",
    "markdown_flowables",
    "render_feasibility_pdf",
    "render_plancheck_pdf",
    "split_disclaimer",
]
