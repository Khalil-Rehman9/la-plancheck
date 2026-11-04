"""CLI: ``python -m lapc_corrections.training <ingest|normalise|label|fit|evaluate> ...``.

Stages exchange JSONL files under ``--work`` (default ``lapc_corrections/data/work/``, gitignored):

    ingest    --in <dir of .txt/.pdf letters> [--out raw.jsonl]
    normalise [--in raw.jsonl] [--out items.jsonl]
    label     [--in items.jsonl] [--out labelled.jsonl] [--table corrections.yaml]
    fit       [--in labelled.jsonl] [--out model.json] [--model auto|frequency|sklearn]
              [--holdout 0.25] [--seed 0]
    evaluate  [--in labelled.jsonl] [--model-path model.json] [--k 5] [--holdout 0.25] [--seed 0]

Every stage prints a one-line JSON summary. Nothing here produces findings; the fitted model only
ranks curated correction ids (see ``lapc_corrections.predict.model_predictions``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..table import load_table
from .common import (
    DEFAULT_WORK_DIR,
    ITEMS_FILE,
    LABELLED_FILE,
    MODEL_FILE,
    RAW_FILE,
    Item,
    LabelledItem,
    RawLetter,
    read_jsonl,
    write_jsonl,
)
from .evaluate import evaluate_split
from .fit import examples_from_items, fit_model, load_model, split_letters
from .ingest import ingest_dir
from .label import label_items
from .normalise import normalise_letters


def _emit(summary: dict) -> None:
    print(json.dumps(summary, sort_keys=True))


def cmd_ingest(args: argparse.Namespace) -> int:
    """Read letters from ``--in`` into ``raw.jsonl``."""
    letters = ingest_dir(args.inp)
    out = write_jsonl(args.out or Path(args.work) / RAW_FILE, letters)
    empty = [letter.letter_id for letter in letters if not letter.text.strip()]
    _emit({"stage": "ingest", "letters": len(letters), "empty_text": empty, "out": str(out)})
    return 0


def cmd_normalise(args: argparse.Namespace) -> int:
    """Split ``raw.jsonl`` into anonymised items in ``items.jsonl``."""
    letters = read_jsonl(args.inp or Path(args.work) / RAW_FILE, RawLetter)
    items = normalise_letters(letters)
    out = write_jsonl(args.out or Path(args.work) / ITEMS_FILE, items)
    _emit(
        {
            "stage": "normalise",
            "letters": len(letters),
            "items": len(items),
            "items_with_sections": sum(1 for item in items if item.sections),
            "out": str(out),
        }
    )
    return 0


def cmd_label(args: argparse.Namespace) -> int:
    """Label ``items.jsonl`` with topics and curated correction ids into ``labelled.jsonl``."""
    table = load_table(args.table) if args.table else None
    items = read_jsonl(args.inp or Path(args.work) / ITEMS_FILE, Item)
    labelled = label_items(items, table)
    out = write_jsonl(args.out or Path(args.work) / LABELLED_FILE, labelled)
    topics: dict[str, int] = {}
    for item in labelled:
        topics[item.topic] = topics.get(item.topic, 0) + 1
    _emit(
        {
            "stage": "label",
            "items": len(labelled),
            "needs_review": sum(1 for item in labelled if item.needs_review),
            "topics": dict(sorted(topics.items())),
            "out": str(out),
        }
    )
    return 0


def cmd_fit(args: argparse.Namespace) -> int:
    """Fit a model on the training split of ``labelled.jsonl`` and save it as JSON."""
    labelled = read_jsonl(args.inp or Path(args.work) / LABELLED_FILE, LabelledItem)
    examples = examples_from_items(labelled)
    train_ids, test_ids = split_letters(list(examples), holdout=args.holdout, seed=args.seed)
    model = fit_model(examples, kind=args.model, train_ids=train_ids)
    out = model.save(args.out or Path(args.work) / MODEL_FILE)
    _emit(
        {
            "stage": "fit",
            "model": model.kind,
            "n_train": len(train_ids),
            "n_test": len(test_ids),
            "labels": len(model.labels),
            "out": str(out),
        }
    )
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    """Print precision@k / recall@k of the saved model on the held-out split."""
    labelled = read_jsonl(args.inp or Path(args.work) / LABELLED_FILE, LabelledItem)
    examples = examples_from_items(labelled)
    model = load_model(args.model_path or Path(args.work) / MODEL_FILE)
    result = evaluate_split(model, examples, holdout=args.holdout, seed=args.seed, k=args.k)
    result["stage"] = "evaluate"
    _emit(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser (exposed for tests and ``--help``)."""
    parser = argparse.ArgumentParser(
        prog="python -m lapc_corrections.training",
        description="Training scaffold for the commonly-cited corrections model.",
    )
    parser.add_argument(
        "--work",
        default=str(DEFAULT_WORK_DIR),
        help=f"work directory for the JSONL files between stages (default {DEFAULT_WORK_DIR})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="read .txt/.pdf letters into raw.jsonl")
    p.add_argument("--in", dest="inp", required=True, help="directory of .txt / .pdf letters")
    p.add_argument("--out", default=None, help=f"output JSONL (default <work>/{RAW_FILE})")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("normalise", help="split letters into anonymised items")
    p.add_argument("--in", dest="inp", default=None, help=f"input (default <work>/{RAW_FILE})")
    p.add_argument("--out", default=None, help=f"output JSONL (default <work>/{ITEMS_FILE})")
    p.set_defaults(func=cmd_normalise)

    p = sub.add_parser("label", help="map items to topics and curated correction ids")
    p.add_argument("--in", dest="inp", default=None, help=f"input (default <work>/{ITEMS_FILE})")
    p.add_argument("--out", default=None, help=f"output JSONL (default <work>/{LABELLED_FILE})")
    p.add_argument(
        "--table", default=None, help="corrections.yaml to label against (default shipped)"
    )
    p.set_defaults(func=cmd_label)

    p = sub.add_parser("fit", help="fit a model on the training split")
    p.add_argument("--in", dest="inp", default=None, help=f"input (default <work>/{LABELLED_FILE})")
    p.add_argument("--out", default=None, help=f"model JSON (default <work>/{MODEL_FILE})")
    p.add_argument(
        "--model",
        choices=["auto", "frequency", "sklearn"],
        default="auto",
        help="auto = sklearn when importable, else the pure-python frequency model",
    )
    p.add_argument("--holdout", type=float, default=0.25, help="held-out share of letters")
    p.add_argument("--seed", type=int, default=0, help="split seed")
    p.set_defaults(func=cmd_fit)

    p = sub.add_parser("evaluate", help="precision@k on the held-out split")
    p.add_argument("--in", dest="inp", default=None, help=f"input (default <work>/{LABELLED_FILE})")
    p.add_argument("--model-path", default=None, help=f"model JSON (default <work>/{MODEL_FILE})")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--holdout", type=float, default=0.25, help="must match the fit stage")
    p.add_argument("--seed", type=int, default=0, help="must match the fit stage")
    p.set_defaults(func=cmd_evaluate)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
