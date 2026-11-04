"""Shared fixtures: an in-test PDF builder and a session-scoped synthetic corpus."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest
from lapc_extract_testhelpers import H, Op, W, draw_ops

from lapc_extract.synth import generate


@pytest.fixture
def make_pdf(tmp_path: Path) -> Callable[[list[list[Op]]], Path]:
    """Build a multi-page landscape PDF from per-page op lists and return its path."""

    counter = {"n": 0}

    def build(
        pages: list[list[Op]], *, name: str | None = None, size: tuple[float, float] = (W, H)
    ) -> Path:
        counter["n"] += 1
        doc = pymupdf.open()
        for ops in pages:
            page = doc.new_page(width=size[0], height=size[1])
            draw_ops(page, ops)
        path = tmp_path / (name or f"set{counter['n']}.pdf")
        doc.save(str(path))
        doc.close()
        return path

    return build


@pytest.fixture(scope="session")
def synthetic_corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two sets per project type with DXF twins, seed 7 (set 01 of each type is unperturbed)."""
    out = tmp_path_factory.mktemp("synthetic")
    generate(out, seed=7, count_per_type=2, dxf=True)
    return out
