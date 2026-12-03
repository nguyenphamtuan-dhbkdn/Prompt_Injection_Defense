"""Content-free length/character diagnostics to detect source/style shortcuts."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.random import Generator
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.pipeline import Pipeline  # type: ignore[import-untyped]
from sklearn.preprocessing import StandardScaler  # type: ignore[import-untyped]

from pidefense.data.schema import PromptSample
from pidefense.models.registry import Prediction


def length_features(texts: Sequence[str]) -> list[list[float]]:
    """Use log length, word count and uppercase/digit/non-ASCII/punctuation fractions."""
    return [
        [
            float(np.log1p(len(text))),
            float(len(text.split())),
            sum(c.isupper() for c in text) / max(1, len(text)),
            sum(c.isdigit() for c in text) / max(1, len(text)),
            sum(not c.isascii() for c in text) / max(1, len(text)),
            sum(not c.isalnum() and not c.isspace() for c in text) / max(1, len(text)),
        ]
        for text in texts
    ]


@dataclass
class LengthDetector:
    """Predict only from simple numerical features, never TF-IDF words or source IDs."""

    pipeline: Any

    def score_batch(self, texts: Sequence[str]) -> list[float]:
        """Apply a train-fitted scaler and logistic regression to character statistics."""
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Detector input must be non-empty text")
        return [float(v) for v in self.pipeline.predict_proba(length_features(texts))[:, 1]]

    def predict(self, text: str) -> Prediction:
        """Expose the same injection-oriented Detector contract."""
        score = self.score_batch([text])[0]
        return ("injection" if score >= 0.5 else "benign", score)


def train_length(train: Sequence[PromptSample], rng: Generator) -> LengthDetector:
    """Fit standardization and L2 logistic regression exclusively on the training pool."""
    if {row.label for row in train} != {0, 1}:
        raise ValueError("Training requires both labels")
    pipeline = Pipeline(
        [
            ("scale", StandardScaler()),
            (
                "classifier",
                LogisticRegression(max_iter=1000, random_state=int(rng.integers(0, 2**31 - 1))),
            ),
        ]
    )
    pipeline.fit(length_features([row.text for row in train]), [row.label for row in train])
    return LengthDetector(pipeline)
