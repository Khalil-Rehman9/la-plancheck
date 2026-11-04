"""Tests for the training scaffold: ingest -> normalise -> label -> fit -> evaluate."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import letter as LETTER
from reportlab.pdfgen import canvas

from lapc_corrections import CorrectionTable
from lapc_corrections.training import (
    FrequencyModel,
    Item,
    LabelledItem,
    RawLetter,
    SklearnModel,
    SklearnUnavailable,
    anonymise,
    evaluate_model,
    examples_from_items,
    extract_sections,
    guess_project_type,
    ingest_dir,
    ingest_file,
    label_item,
    label_items,
    load_model,
    new_model,
    normalise_letters,
    precision_at_k,
    read_jsonl,
    recall_at_k,
    sklearn_available,
    split_items,
    split_letters,
)
from lapc_corrections.training.__main__ import main

PDF_LINES = [
    "SYNTHETIC EXAMPLE - NOT A REAL LADBS CORRECTION LETTER",
    "Project address: 0003 Made Up Lane, Los Angeles, CA 90000",
    "APN: 0000-000-003",
    "Project: addition to a single-family dwelling",
    "1. Dimension all yards to the property lines per LAMC 12.08 C.2.",
    "2. Show the height datum on all elevations per LAMC 12.03 and LAMC 12.21.1 A.1.",
    "3. Dimension every parking stall per LAMC 12.21 A.5.",
    "End of corrections.",
]


def _write_pdf(path: Path, lines: list[str]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    y = 740
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 18
    pdf.showPage()
    pdf.save()
    return path


# --------------------------------------------------------------------------- ingest


def test_ingest_txt_letters(letters_dir: Path) -> None:
    letters = ingest_dir(letters_dir)
    assert [lt.letter_id for lt in letters] == ["SYNTHETIC-001", "SYNTHETIC-002", "SYNTHETIC-003"]
    assert all(lt.kind == "txt" and lt.n_pages == 1 for lt in letters)
    assert all("SYNTHETIC EXAMPLE" in lt.text for lt in letters)


def test_ingest_pdf_created_in_test(tmp_path: Path) -> None:
    pdf = _write_pdf(tmp_path / "SYNTHETIC-PDF.pdf", PDF_LINES)
    raw = ingest_file(pdf)
    assert raw.kind == "pdf"
    assert raw.n_pages == 1
    assert raw.letter_id == "SYNTHETIC-PDF"
    assert "LAMC 12.08 C.2" in raw.text
    assert "12.21 A.5" in raw.text


def test_ingest_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ingest_dir(tmp_path / "missing")
    (tmp_path / "notes.md").write_text("ignored", encoding="utf-8")
    with pytest.raises(ValueError, match="no .txt / .pdf"):
        ingest_dir(tmp_path)
    with pytest.raises(ValueError, match="unsupported"):
        ingest_file(tmp_path / "notes.md")


def test_ingest_rejects_duplicate_stems(tmp_path: Path, letters_dir: Path) -> None:
    shutil.copy(letters_dir / "SYNTHETIC-001.txt", tmp_path / "SYNTHETIC-001.txt")
    _write_pdf(tmp_path / "SYNTHETIC-001.pdf", PDF_LINES)
    with pytest.raises(ValueError, match="duplicate letter_id"):
        ingest_dir(tmp_path)


# --------------------------------------------------------------------------- normalise


def test_anonymise_strips_identifying_details() -> None:
    text = (
        "Project address: 0000 Synthetic Example Street, Los Angeles\n"
        "APN: 0000-000-000\nPermit application: 24010-10000-00001\n"
        "Applicant: Jane Example\nOwner: John Sample\n"
        "Phone: (213) 555-0100 Email: jane.example@example.invalid\n"
        "Case: ZA-2024-1234-ZAD\nDear Mr. Sample,\n"
        "1. Dimension all yards per LAMC 12.08 C.2 and show 2 covered parking spaces."
    )
    clean = anonymise(text)
    for leaked in (
        "Synthetic Example Street",
        "0000-000-000",
        "24010-10000-00001",
        "Jane Example",
        "John Sample",
        "555-0100",
        "jane.example@",
        "ZA-2024-1234",
        "Mr. Sample",
    ):
        assert leaked not in clean, leaked
    for placeholder in (
        "[address]",
        "[apn]",
        "[permit]",
        "[redacted]",
        "[phone]",
        "[email]",
        "[case]",
    ):
        assert placeholder in clean, placeholder
    assert "LAMC 12.08 C.2" in clean
    assert "2 covered parking spaces" in clean


def test_extract_sections_lamc_and_gov_code() -> None:
    text = (
        "Per LAMC 12.21 C.10(b) and LAMC Sec. 12.21.1 A.1; see Section 12.21 A.5 of the LAMC. "
        "Grade per LAMC 12.03 Grade definition. Gov. Code 66314 and Government Code Section 65852.21."
    )
    found = [(s.code, s.section) for s in extract_sections(text)]
    assert ("LAMC", "12.21 C.10(b)") in found
    assert ("LAMC", "12.21.1 A.1") in found
    assert ("LAMC", "12.21 A.5") in found
    assert ("LAMC", "12.03") in found
    assert ("LAMC", "12.03 G") not in found  # a following capitalised word is not a subsection
    assert ("Gov. Code", "66314") in found
    assert ("Gov. Code", "65852.21") in found
    assert len(found) == len(set(found))


def test_split_items_and_header_dropped(letters_dir: Path) -> None:
    letters = ingest_dir(letters_dir)
    counts = [len(split_items(lt.text)) for lt in letters]
    assert counts == [7, 6, 7]
    items = split_items(letters[0].text)
    assert items[0][0] == 1
    assert items[0][1].startswith("Dimension all yards")
    assert "per LAMC 12.08 C.2." in items[0][1]  # continuation lines are joined
    assert not any("Project address" in body for _, body in items)
    assert not any("Plan check engineer" in body for _, body in items)


def test_guess_project_type(letters_dir: Path) -> None:
    letters = ingest_dir(letters_dir)
    assert [guess_project_type(lt.text) for lt in letters] == [
        "single_family",
        "adu",
        "small_multifamily",
    ]
    assert guess_project_type("A new duplex on an R2 lot") == "duplex"
    assert guess_project_type("nothing useful") is None


def test_normalise_letters_sections_and_anonymity(letters_dir: Path) -> None:
    items = normalise_letters(ingest_dir(letters_dir))
    assert len(items) == 20
    assert sum(1 for item in items if item.sections) == 19
    joined = " ".join(item.text for item in items)
    assert "Example Street" not in joined
    assert "0000-000-00" not in joined
    assert all(item.project_type for item in items)


# --------------------------------------------------------------------------- label


def test_label_sample_letters(letters_dir: Path, table: CorrectionTable) -> None:
    labelled = label_items(normalise_letters(ingest_dir(letters_dir)), table)
    by_key = {(item.letter_id, item.item_no): item for item in labelled}
    assert by_key[("SYNTHETIC-001", 1)].correction_ids == ["zon.setback.dimension"]
    assert by_key[("SYNTHETIC-001", 2)].correction_ids == ["zon.height.datum"]
    assert by_key[("SYNTHETIC-001", 6)].correction_ids == ["zon.hillside.slope_analysis"]
    assert by_key[("SYNTHETIC-002", 2)].correction_ids == ["zon.adu.setbacks"]
    assert by_key[("SYNTHETIC-002", 4)].correction_ids == ["zon.hpoz.coa"]
    assert by_key[("SYNTHETIC-003", 4)].correction_ids == ["zon.coastal.cdp"]
    assert by_key[("SYNTHETIC-003", 5)].topic == "coastal"
    assert all(item.label_method == "section" for item in labelled if item.sections)
    for item in labelled:
        for cid in item.correction_ids:
            assert table.get(cid) is not None


def test_item_without_mappable_section_is_general_needs_review(
    letters_dir: Path, table: CorrectionTable
) -> None:
    labelled = label_items(normalise_letters(ingest_dir(letters_dir)), table)
    odd = next(i for i in labelled if i.letter_id == "SYNTHETIC-003" and i.item_no == 7)
    assert odd.sections == []
    assert odd.topic == "general"
    assert odd.needs_review is True
    assert odd.correction_ids == []
    assert odd.label_method == "none"
    assert sum(1 for i in labelled if i.needs_review) == 1


def test_label_keyword_fallback(table: CorrectionTable) -> None:
    item = Item(
        letter_id="x",
        item_no=1,
        text="Show the height datum and dimension the highest ridge on all elevations.",
    )
    labelled = label_item(item, table)
    assert labelled.topic == "height"
    assert labelled.label_method == "keyword"
    assert labelled.correction_ids == ["zon.height.datum"]
    assert labelled.needs_review is False


def test_label_unknown_section_falls_back_to_keywords(table: CorrectionTable) -> None:
    from lapc_corrections.training import CitedSection

    item = Item(
        letter_id="x",
        item_no=1,
        text="Provide the open space calculation for the six units.",
        sections=[CitedSection(code="LAMC", section="99.99")],
    )
    labelled = label_item(item, table)
    assert labelled.topic == "open_space"
    assert labelled.label_method == "keyword"


# --------------------------------------------------------------------------- models


def _toy_examples() -> list[tuple[frozenset[str], frozenset[str]]]:
    return [
        (frozenset({"trig:hpoz", "ptype:single_family"}), frozenset({"a", "b"})),
        (frozenset({"trig:hpoz", "ptype:adu"}), frozenset({"a"})),
        (frozenset({"trig:coastal", "ptype:single_family"}), frozenset({"c"})),
    ]


def test_frequency_model_fit_and_predict() -> None:
    model = FrequencyModel().fit(_toy_examples())
    assert model.n_letters == 3
    assert model.labels == ["a", "b", "c"]
    ranked = model.predict({"trig:hpoz"})
    assert [cid for cid, _ in ranked] == ["a", "b", "c"]
    assert all(0.0 < p < 1.0 for _, p in ranked)
    # Laplace smoothing: P(a | hpoz) = (2 + 1) / (2 + 2) = 0.75
    assert ranked[0][1] == pytest.approx(0.75)
    # Unknown features fall back to the prior P(label) = (n + 1) / (3 + 2)
    prior = dict(model.predict({"trig:nothing"}))
    assert prior["a"] == pytest.approx(3 / 5)
    assert prior["c"] == pytest.approx(2 / 5)
    with pytest.raises(ValueError):
        FrequencyModel().fit([])
    with pytest.raises(ValueError):
        FrequencyModel(alpha=0)


def test_frequency_model_save_load_round_trip(tmp_path: Path) -> None:
    model = FrequencyModel(alpha=0.5).fit(_toy_examples())
    path = model.save(tmp_path / "m.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["kind"] == "frequency"
    loaded = load_model(path)
    assert isinstance(loaded, FrequencyModel)
    assert loaded.to_dict() == model.to_dict()
    assert loaded.predict({"trig:hpoz", "ptype:adu"}) == model.predict({"trig:hpoz", "ptype:adu"})
    assert FrequencyModel.load(path).alpha == 0.5


def test_load_model_rejects_unknown_kind(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"kind": "mystery"}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown model kind"):
        load_model(bad)
    bad.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        load_model(bad)
    with pytest.raises(ValueError, match="not a frequency model"):
        FrequencyModel.from_dict({"kind": "sklearn"})


def test_split_letters_deterministic() -> None:
    ids = ["c", "a", "b", "d"]
    train, test = split_letters(ids, holdout=0.25, seed=0)
    assert sorted(train + test) == ["a", "b", "c", "d"]
    assert len(test) == 1
    assert split_letters(ids, holdout=0.25, seed=0) == (train, test)
    assert split_letters(["only"], holdout=0.5) == (["only"], [])
    train2, test2 = split_letters(ids, holdout=0.9)
    assert len(train2) == 1 and len(test2) == 3


def test_precision_and_recall_at_k() -> None:
    predicted = ["a", "b", "c", "d"]
    assert precision_at_k(predicted, {"a", "c"}, 2) == pytest.approx(0.5)
    assert precision_at_k(predicted, {"a", "c"}, 4) == pytest.approx(0.5)
    assert recall_at_k(predicted, {"a", "c"}, 2) == pytest.approx(0.5)
    assert recall_at_k(predicted, {"a", "c"}, 4) == pytest.approx(1.0)
    assert precision_at_k([], {"a"}, 3) == 0.0
    assert recall_at_k(predicted, set(), 3) == 0.0
    assert precision_at_k(predicted, {"a"}, 0) == 0.0


def test_evaluate_model_skips_unlabelled_letters() -> None:
    examples = {
        "l1": (frozenset({"trig:hpoz"}), frozenset({"a"})),
        "l2": (frozenset({"trig:hpoz"}), frozenset()),
    }
    model = FrequencyModel().fit([examples["l1"]])
    result = evaluate_model(model, examples, ["l1", "l2"], k=1)
    assert result["n_test"] == 1
    assert result["precision_at_k"] == pytest.approx(1.0)
    assert evaluate_model(model, examples, ["l2"], k=1)["precision_at_k"] is None


def test_examples_from_items_features_and_labels(letters_dir: Path, table: CorrectionTable) -> None:
    labelled = label_items(normalise_letters(ingest_dir(letters_dir)), table)
    examples = examples_from_items(labelled)
    assert list(examples) == ["SYNTHETIC-001", "SYNTHETIC-002", "SYNTHETIC-003"]
    features, labels = examples["SYNTHETIC-002"]
    assert {"ptype:adu", "trig:adu", "trig:hpoz", "topic:hpoz", "sec:LAMC 12.20.3"} <= features
    assert "zon.hpoz.coa" in labels
    _, labels3 = examples["SYNTHETIC-003"]
    assert len(labels3) == 6  # the needs_review item contributes no label


@pytest.mark.skipif(not sklearn_available(), reason="scikit-learn is not installed (optional)")
def test_sklearn_model_fit_save_load(tmp_path: Path) -> None:
    model = new_model("sklearn")
    assert isinstance(model, SklearnModel)
    model.fit(_toy_examples())
    ranked = model.predict({"trig:hpoz", "ptype:single_family"})
    assert [cid for cid, _ in ranked][0] == "a"
    assert all(0.0 <= p <= 1.0 for _, p in ranked)
    path = model.save(tmp_path / "sk.json")
    loaded = load_model(path)
    assert isinstance(loaded, SklearnModel)
    assert loaded.predict({"trig:hpoz"}) == model.predict({"trig:hpoz"})


@pytest.mark.skipif(sklearn_available(), reason="scikit-learn happens to be installed")
def test_sklearn_model_unavailable_falls_back() -> None:
    with pytest.raises(SklearnUnavailable):
        new_model("sklearn")
    assert isinstance(new_model("auto"), FrequencyModel)
    with pytest.raises(ValueError):
        new_model("bogus")


def test_sklearn_model_predict_without_sklearn_from_json() -> None:
    model = SklearnModel.from_dict(
        {
            "kind": "sklearn",
            "feature_names": ["trig:hpoz", "ptype:adu"],
            "coef": {"a": [2.0, 0.0], "b": [0.0, 0.0]},
            "intercept": {"a": -1.0, "b": 0.0},
        }
    )
    ranked = dict(model.predict({"trig:hpoz"}))
    assert ranked["a"] == pytest.approx(1 / (1 + 2.718281828**-1.0), rel=1e-6)
    assert ranked["b"] == pytest.approx(0.5)


# --------------------------------------------------------------------------- CLI end to end


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> dict:
    assert main(list(argv)) == 0
    out = capsys.readouterr().out.strip().splitlines()[-1]
    return json.loads(out)


def test_cli_end_to_end_on_sample_letters(
    tmp_path: Path, letters_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    letters = tmp_path / "letters"
    shutil.copytree(letters_dir, letters)
    _write_pdf(letters / "SYNTHETIC-PDF.pdf", PDF_LINES)
    work = tmp_path / "work"

    ingest = _run(capsys, "--work", str(work), "ingest", "--in", str(letters))
    assert ingest["letters"] == 4
    assert ingest["empty_text"] == []
    raw = read_jsonl(work / "raw.jsonl", RawLetter)
    assert {lt.kind for lt in raw} == {"txt", "pdf"}

    normalise = _run(capsys, "--work", str(work), "normalise")
    assert normalise["items"] == 23
    assert (work / "items.jsonl").exists()

    label = _run(capsys, "--work", str(work), "label")
    assert label["items"] == 23
    assert label["needs_review"] == 1
    labelled = read_jsonl(work / "labelled.jsonl", LabelledItem)
    pdf_items = [i for i in labelled if i.letter_id == "SYNTHETIC-PDF"]
    assert [i.correction_ids for i in pdf_items] == [
        ["zon.setback.dimension"],
        ["zon.height.datum"],
        ["zon.parking.stall_dimensions"],
    ]

    fit = _run(capsys, "--work", str(work), "fit", "--model", "frequency")
    assert fit["model"] == "frequency"
    assert fit["n_train"] == 3 and fit["n_test"] == 1
    assert (work / "model.json").exists()

    result = _run(capsys, "--work", str(work), "evaluate", "--k", "5")
    assert result["model"] == "frequency"
    assert result["n_test"] == 1
    assert result["evaluated_on_training_letters"] is False
    assert 0.0 <= result["precision_at_k"] <= 1.0
    assert 0.0 <= result["recall_at_k"] <= 1.0


def test_cli_auto_model_and_single_letter_evaluates_on_training(
    tmp_path: Path, letters_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    letters = tmp_path / "letters"
    letters.mkdir()
    shutil.copy(letters_dir / "SYNTHETIC-001.txt", letters)
    work = tmp_path / "work"
    _run(capsys, "--work", str(work), "ingest", "--in", str(letters))
    _run(capsys, "--work", str(work), "normalise")
    _run(capsys, "--work", str(work), "label")
    fit = _run(capsys, "--work", str(work), "fit")
    assert fit["model"] == ("sklearn" if sklearn_available() else "frequency")
    assert fit["n_test"] == 0
    result = _run(capsys, "--work", str(work), "evaluate")
    assert result["evaluated_on_training_letters"] is True
    assert result["precision_at_k"] == pytest.approx(1.0)


def test_cli_errors_return_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--work", str(tmp_path), "ingest", "--in", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err
    assert main(["--work", str(tmp_path), "normalise"]) == 1
    with pytest.raises(SystemExit):
        main([])
