"""Stage 5: precision@k / recall@k of a saved model on the held-out letters."""

from __future__ import annotations

from typing import Any

from .fit import Example, FrequencyModel, SklearnModel, split_letters


def precision_at_k(predicted: list[str], actual: set[str] | frozenset[str], k: int) -> float:
    """Fraction of the top-``k`` predictions that are in ``actual`` (0.0 when ``k`` is 0)."""
    if k <= 0:
        return 0.0
    top = predicted[:k]
    if not top:
        return 0.0
    return sum(1 for cid in top if cid in actual) / len(top)


def recall_at_k(predicted: list[str], actual: set[str] | frozenset[str], k: int) -> float:
    """Fraction of ``actual`` found in the top-``k`` predictions (0.0 when ``actual`` is empty)."""
    if not actual or k <= 0:
        return 0.0
    return sum(1 for cid in predicted[:k] if cid in actual) / len(actual)


def evaluate_model(
    model: FrequencyModel | SklearnModel,
    examples: dict[str, Example],
    test_ids: list[str],
    k: int = 5,
) -> dict[str, Any]:
    """Average precision@k and recall@k over ``test_ids`` (letters without labels are skipped)."""
    per_letter: list[dict[str, Any]] = []
    for letter_id in test_ids:
        features, labels = examples[letter_id]
        if not labels:
            continue
        predicted = [cid for cid, _ in model.predict(features)]
        per_letter.append(
            {
                "letter_id": letter_id,
                "n_labels": len(labels),
                "precision_at_k": precision_at_k(predicted, labels, k),
                "recall_at_k": recall_at_k(predicted, labels, k),
            }
        )
    n = len(per_letter)
    return {
        "model": model.kind,
        "k": k,
        "n_test": n,
        "precision_at_k": sum(r["precision_at_k"] for r in per_letter) / n if n else None,
        "recall_at_k": sum(r["recall_at_k"] for r in per_letter) / n if n else None,
        "letters": per_letter,
    }


def evaluate_split(
    model: FrequencyModel | SklearnModel,
    examples: dict[str, Example],
    holdout: float = 0.25,
    seed: int = 0,
    k: int = 5,
) -> dict[str, Any]:
    """Evaluate on the same held-out split ``fit`` used (falls back to every letter when empty)."""
    train_ids, test_ids = split_letters(list(examples), holdout=holdout, seed=seed)
    fallback = not test_ids
    result = evaluate_model(model, examples, test_ids or train_ids, k=k)
    result["n_train"] = len(train_ids)
    result["holdout"] = holdout
    result["seed"] = seed
    result["evaluated_on_training_letters"] = fallback
    return result
