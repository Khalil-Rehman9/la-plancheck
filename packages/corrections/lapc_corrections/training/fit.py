"""Stage 4: fit a model that ranks ``correction_id``s given trigger features.

Two models implement the same interface (``fit``, ``predict(flags) -> list[(correction_id,
probability)]``, ``save`` / ``load`` JSON):

* :class:`FrequencyModel` - pure python, the default. Laplace-smoothed co-occurrence of each
  correction id with each feature; the score of an id is the mean of ``P(id | feature)`` over the
  active features, falling back to the prior ``P(id)`` when no feature is known.
* :class:`SklearnModel` - one-vs-rest ``LogisticRegression``, used only when ``import sklearn``
  succeeds. The saved JSON holds the coefficients, so prediction never needs scikit-learn.

Features are strings: ``ptype:<project_type>``, ``trig:<trigger>``, ``topic:<topic>`` and, for
letters, ``sec:<cited section>``. :func:`features_for_flags` builds the same vocabulary from the
API's :class:`~lapc_corrections.models.TriggerFlags`, so a model trained on letters can score a
live project.
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Any, Protocol

from ..models import TriggerFlags
from .common import LabelledItem

#: Correction topic -> the trigger flag a letter item of that topic implies.
TOPIC_TO_TRIGGER: dict[str, str] = {
    "setbacks": "setbacks",
    "height": "height",
    "floor_area": "rfa",
    "lot_coverage": "lot_coverage",
    "parking": "parking",
    "open_space": "open_space",
    "density": "density",
    "hillside": "hillside",
    "hpoz": "hpoz",
    "coastal": "coastal",
    "specific_plan": "specific_plan",
    "adu": "adu",
    "sb9": "density",
}

Example = tuple[frozenset[str], frozenset[str]]
"""``(features, labels)`` for one letter."""


class SklearnUnavailable(RuntimeError):
    """Raised when the scikit-learn model is requested but ``sklearn`` cannot be imported."""


def sklearn_available() -> bool:
    """Return whether ``import sklearn`` succeeds (never installs anything)."""
    try:
        import sklearn  # noqa: F401
    except ImportError:
        return False
    return True


def features_for_flags(flags: TriggerFlags) -> frozenset[str]:
    """Build the feature set of a live project from the API's trigger flags."""
    features: set[str] = set()
    if flags.project_type is not None:
        features.add(f"ptype:{flags.project_type}")
    features.update(f"trig:{name}" for name in flags.active_triggers())
    features.update(f"topic:{topic}" for topic in flags.topics_at_issue())
    return frozenset(features)


def features_for_letter(items: list[LabelledItem]) -> frozenset[str]:
    """Build the feature set of one letter from its labelled items."""
    features: set[str] = set()
    for item in items:
        if item.project_type is not None:
            features.add(f"ptype:{item.project_type}")
            if item.project_type == "adu":
                features.add("trig:adu")
            if item.project_type in ("duplex", "small_multifamily"):
                features.add("trig:multi_family")
        features.add(f"topic:{item.topic}")
        trigger = TOPIC_TO_TRIGGER.get(item.topic)
        if trigger is not None:
            features.add(f"trig:{trigger}")
        features.update(f"sec:{cited.code} {cited.section}" for cited in item.sections)
    return frozenset(features)


def examples_from_items(items: list[LabelledItem]) -> dict[str, Example]:
    """Group labelled items by letter into ``{letter_id: (features, labels)}`` (sorted by id).

    Items flagged ``needs_review`` contribute their features but no label.
    """
    by_letter: dict[str, list[LabelledItem]] = defaultdict(list)
    for item in items:
        by_letter[item.letter_id].append(item)
    examples: dict[str, Example] = {}
    for letter_id in sorted(by_letter):
        letter_items = by_letter[letter_id]
        labels = frozenset(
            cid for item in letter_items if not item.needs_review for cid in item.correction_ids
        )
        examples[letter_id] = (features_for_letter(letter_items), labels)
    return examples


def split_letters(
    letter_ids: list[str], holdout: float = 0.25, seed: int = 0
) -> tuple[list[str], list[str]]:
    """Deterministically split letter ids into ``(train, test)``.

    ``round(n * holdout)`` ids are held out, keeping at least one training letter; with a single
    letter the test split is empty. ``fit`` and ``evaluate`` call this with the same arguments so
    the held-out set is the same in both.
    """
    ids = sorted(set(letter_ids))
    random.Random(seed).shuffle(ids)
    n_test = min(round(len(ids) * holdout), max(len(ids) - 1, 0))
    return sorted(ids[n_test:]), sorted(ids[:n_test])


def _to_features(flags_or_features: TriggerFlags | frozenset[str] | set[str]) -> frozenset[str]:
    if isinstance(flags_or_features, TriggerFlags):
        return features_for_flags(flags_or_features)
    return frozenset(flags_or_features)


class CorrectionModel(Protocol):
    """The interface both models implement."""

    kind: str

    def fit(self, examples: list[Example]) -> CorrectionModel: ...

    def predict(
        self, flags: TriggerFlags | frozenset[str] | set[str]
    ) -> list[tuple[str, float]]: ...

    def to_dict(self) -> dict[str, Any]: ...

    def save(self, path: str | Path) -> Path: ...


class FrequencyModel:
    """Laplace-smoothed co-occurrence of correction ids with trigger features (pure python)."""

    kind = "frequency"

    def __init__(self, alpha: float = 1.0) -> None:
        if alpha <= 0:
            raise ValueError("alpha must be > 0")
        self.alpha = alpha
        self.n_letters = 0
        self.label_counts: dict[str, int] = {}
        self.feature_counts: dict[str, int] = {}
        self.cooccurrence: dict[str, dict[str, int]] = {}

    @property
    def labels(self) -> list[str]:
        """Every correction id seen in training, sorted."""
        return sorted(self.label_counts)

    def fit(self, examples: list[Example]) -> FrequencyModel:
        """Count letters, labels, features and feature/label co-occurrences."""
        if not examples:
            raise ValueError("cannot fit on zero examples")
        self.n_letters = len(examples)
        label_counts: dict[str, int] = defaultdict(int)
        feature_counts: dict[str, int] = defaultdict(int)
        cooccurrence: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for features, labels in examples:
            for label in labels:
                label_counts[label] += 1
            for feature in features:
                feature_counts[feature] += 1
                for label in labels:
                    cooccurrence[feature][label] += 1
        self.label_counts = dict(sorted(label_counts.items()))
        self.feature_counts = dict(sorted(feature_counts.items()))
        self.cooccurrence = {f: dict(sorted(c.items())) for f, c in sorted(cooccurrence.items())}
        return self

    def prior(self, label: str) -> float:
        """Smoothed ``P(label)`` over letters."""
        return (self.label_counts.get(label, 0) + self.alpha) / (self.n_letters + 2 * self.alpha)

    def conditional(self, label: str, feature: str) -> float:
        """Smoothed ``P(label | feature)``."""
        n_feature = self.feature_counts.get(feature, 0)
        n_both = self.cooccurrence.get(feature, {}).get(label, 0)
        return (n_both + self.alpha) / (n_feature + 2 * self.alpha)

    def predict(self, flags: TriggerFlags | frozenset[str] | set[str]) -> list[tuple[str, float]]:
        """Return every known correction id with its probability, best first (ties by id)."""
        features = _to_features(flags)
        known = sorted(f for f in features if f in self.feature_counts)
        scored: list[tuple[str, float]] = []
        for label in self.labels:
            if known:
                probability = sum(self.conditional(label, f) for f in known) / len(known)
            else:
                probability = self.prior(label)
            scored.append((label, probability))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (``kind`` tells :func:`load_model` which class to build)."""
        return {
            "kind": self.kind,
            "alpha": self.alpha,
            "n_letters": self.n_letters,
            "label_counts": self.label_counts,
            "feature_counts": self.feature_counts,
            "cooccurrence": self.cooccurrence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FrequencyModel:
        """Rebuild a model from :meth:`to_dict` output."""
        if data.get("kind") != cls.kind:
            raise ValueError(f"not a {cls.kind} model: kind={data.get('kind')!r}")
        model = cls(alpha=float(data.get("alpha", 1.0)))
        model.n_letters = int(data["n_letters"])
        model.label_counts = {k: int(v) for k, v in data["label_counts"].items()}
        model.feature_counts = {k: int(v) for k, v in data["feature_counts"].items()}
        model.cooccurrence = {
            f: {k: int(v) for k, v in c.items()} for f, c in data["cooccurrence"].items()
        }
        return model

    def save(self, path: str | Path) -> Path:
        """Write the model as JSON."""
        return _save_json(self.to_dict(), path)

    @classmethod
    def load(cls, path: str | Path) -> FrequencyModel:
        """Read a model saved by :meth:`save`."""
        return cls.from_dict(_read_json(path))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


class SklearnModel:
    """One-vs-rest logistic regression over binary features (scikit-learn needed only to fit).

    A label that is constant in the training set (present in every letter or in none) gets a
    smoothed constant probability instead of a fitted classifier.
    """

    kind = "sklearn"

    def __init__(self, c: float = 1.0, alpha: float = 1.0) -> None:
        self.c = c
        self.alpha = alpha
        self.feature_names: list[str] = []
        self.coef: dict[str, list[float]] = {}
        self.intercept: dict[str, float] = {}

    @property
    def labels(self) -> list[str]:
        """Every correction id seen in training, sorted."""
        return sorted(self.intercept)

    def _vector(self, features: frozenset[str]) -> list[float]:
        return [1.0 if name in features else 0.0 for name in self.feature_names]

    def fit(self, examples: list[Example]) -> SklearnModel:
        """Fit one ``LogisticRegression`` per label; raises :class:`SklearnUnavailable`."""
        try:
            from sklearn.linear_model import LogisticRegression
        except ImportError as exc:  # pragma: no cover - exercised only without sklearn
            raise SklearnUnavailable("scikit-learn is not installed") from exc
        if not examples:
            raise ValueError("cannot fit on zero examples")
        self.feature_names = sorted({f for features, _ in examples for f in features})
        labels = sorted({label for _, labels in examples for label in labels})
        matrix = [self._vector(features) for features, _ in examples]
        n = len(examples)
        for label in labels:
            y = [1 if label in labels_ else 0 for _, labels_ in examples]
            positives = sum(y)
            if 0 < positives < n:
                clf = LogisticRegression(C=self.c, max_iter=500)
                clf.fit(matrix, y)
                self.coef[label] = [float(v) for v in clf.coef_[0]]
                self.intercept[label] = float(clf.intercept_[0])
            else:
                self.coef[label] = [0.0] * len(self.feature_names)
                self.intercept[label] = _logit((positives + self.alpha) / (n + 2 * self.alpha))
        return self

    def predict(self, flags: TriggerFlags | frozenset[str] | set[str]) -> list[tuple[str, float]]:
        """Return every known correction id with its probability, best first (ties by id)."""
        x = self._vector(_to_features(flags))
        scored = [
            (
                label,
                _sigmoid(
                    self.intercept[label]
                    + sum(w * xi for w, xi in zip(self.coef[label], x, strict=True))
                ),
            )
            for label in self.labels
        ]
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return {
            "kind": self.kind,
            "c": self.c,
            "alpha": self.alpha,
            "feature_names": self.feature_names,
            "coef": self.coef,
            "intercept": self.intercept,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SklearnModel:
        """Rebuild a model from :meth:`to_dict` output (no scikit-learn needed)."""
        if data.get("kind") != cls.kind:
            raise ValueError(f"not a {cls.kind} model: kind={data.get('kind')!r}")
        model = cls(c=float(data.get("c", 1.0)), alpha=float(data.get("alpha", 1.0)))
        model.feature_names = list(data["feature_names"])
        model.coef = {k: [float(v) for v in vs] for k, vs in data["coef"].items()}
        model.intercept = {k: float(v) for k, v in data["intercept"].items()}
        return model

    def save(self, path: str | Path) -> Path:
        """Write the model as JSON."""
        return _save_json(self.to_dict(), path)

    @classmethod
    def load(cls, path: str | Path) -> SklearnModel:
        """Read a model saved by :meth:`save`."""
        return cls.from_dict(_read_json(path))


MODEL_KINDS: dict[str, type[FrequencyModel] | type[SklearnModel]] = {
    FrequencyModel.kind: FrequencyModel,
    SklearnModel.kind: SklearnModel,
}


def _save_json(data: dict[str, Any], path: str | Path) -> Path:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return file


def _read_json(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"model file {path} must hold a JSON object")
    return data


def load_model(path: str | Path) -> FrequencyModel | SklearnModel:
    """Load a saved model of either kind (dispatch on its ``kind`` field)."""
    data = _read_json(path)
    kind = data.get("kind")
    if kind not in MODEL_KINDS:
        raise ValueError(f"unknown model kind {kind!r} in {path}; expected {sorted(MODEL_KINDS)}")
    return MODEL_KINDS[kind].from_dict(data)


def new_model(kind: str = "auto") -> FrequencyModel | SklearnModel:
    """Build an unfitted model: ``frequency``, ``sklearn`` or ``auto`` (sklearn when importable)."""
    if kind == "auto":
        kind = "sklearn" if sklearn_available() else "frequency"
    if kind == "frequency":
        return FrequencyModel()
    if kind == "sklearn":
        if not sklearn_available():
            raise SklearnUnavailable("scikit-learn is not installed; use --model frequency")
        return SklearnModel()
    raise ValueError(f"unknown model kind {kind!r}")


def fit_model(
    examples: dict[str, Example], kind: str = "auto", train_ids: list[str] | None = None
) -> FrequencyModel | SklearnModel:
    """Fit a model of ``kind`` on ``examples`` (restricted to ``train_ids`` when given)."""
    ids = sorted(examples) if train_ids is None else [i for i in train_ids if i in examples]
    rows = [examples[i] for i in ids]
    return new_model(kind).fit(rows)
