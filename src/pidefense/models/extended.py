"""Budgeted sparse estimators and shared loss tracking, fitted only on train."""

from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import numpy as np
from numpy.random import Generator
from scipy.special import expit  # type: ignore[import-untyped]
from sklearn.ensemble import RandomForestClassifier  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression, SGDClassifier  # type: ignore[import-untyped]
from sklearn.pipeline import Pipeline  # type: ignore[import-untyped]
from sklearn.svm import LinearSVC  # type: ignore[import-untyped]

from pidefense.config import Vectorizer
from pidefense.data.schema import PromptSample
from pidefense.eval.metrics import compute_classification_metrics
from pidefense.features.tfidf import build_vectorizer
from pidefense.models.registry import Prediction


@dataclass
class SparseDetector:
    """Persist a sparse pipeline; sigmoid SVM margins are uncalibrated scores."""

    pipeline: Any
    kind: str
    random_state: int

    def score_batch(self, texts: Sequence[str]) -> list[float]:
        """Predict injection probabilities or monotonic sigmoid margins in [0,1]."""
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Detector input must be non-empty text")
        if not texts:
            return []
        values = (
            expit(self.pipeline.decision_function(list(texts)))
            if self.kind in ("svm", "sgd_hinge")
            else self.pipeline.predict_proba(list(texts))[:, 1]
        )
        return [float(v) for v in values]

    def predict(self, text: str) -> Prediction:
        """Threshold injection-oriented score at 0.5; guard may use validation threshold."""
        score = self.score_batch([text])[0]
        return ("injection" if score >= 0.5 else "benign", score)


def loss_row(
    epoch: int,
    labels: Sequence[int],
    scores: Sequence[float],
    val_labels: Sequence[int],
    val_scores: Sequence[float],
    lr: float,
    elapsed: float,
) -> dict[str, float | int]:
    """Track predictive binary log loss, validation F1/AUC and elapsed seconds.

    This common predictive loss is not the regularized optimizer objective of
    SVM/RF. SVM uses its uncalibrated sigmoid score; never compare optimizer
    objectives across families using these curves.
    """

    def bce(y: Sequence[int], p: Sequence[float]) -> float:
        probabilities = np.clip(p, 1e-7, 1 - 1e-7)
        targets = np.asarray(y)
        return float(
            -np.mean(targets * np.log(probabilities) + (1 - targets) * np.log(1 - probabilities))
        )

    metrics = compute_classification_metrics(val_labels, val_scores)
    return {
        "epoch": epoch,
        "train_loss": bce(labels, scores),
        "val_loss": bce(val_labels, val_scores),
        "val_f1": metrics.f1,
        "val_auc": metrics.roc_auc,
        "lr": lr,
        "seconds": elapsed,
    }


def train_sparse(
    train: Sequence[PromptSample],
    val: Sequence[PromptSample],
    rng: Generator,
    *,
    kind: str,
    vectorizer: Vectorizer = "tfidf_combo",
    epochs: int = 4,
    max_features: int = 12000,
    trees: int = 32,
    n_jobs: int = 1,
    tree_step: int | None = None,
    balance_svm: bool = False,
) -> tuple[SparseDetector, list[dict[str, float | int]]]:
    """Fit TF-IDF on train; optionally weight SVM classes by inverse frequency."""
    if kind not in ("logreg", "svm", "rf", "sgd", "sgd_hinge") or epochs < 1 or trees < 1:
        raise ValueError("Invalid sparse model/budget")
    if {r.label for r in train} != {0, 1} or {r.label for r in val} != {0, 1}:
        raise ValueError("Train and validation require both labels")
    features = build_vectorizer(vectorizer)
    if vectorizer == "tfidf_combo":
        features.set_params(word__max_features=max_features, char__max_features=max_features)
    else:
        features.set_params(max_features=max_features)
    x = features.fit_transform([r.text for r in train])
    seed = int(rng.integers(0, 2**31 - 1))
    incremental = kind in ("sgd", "sgd_hinge")
    choices = {
        "logreg": LogisticRegression(max_iter=1000, random_state=seed),
        "svm": LinearSVC(
            max_iter=10000, random_state=seed, class_weight="balanced" if balance_svm else None
        ),
        "rf": RandomForestClassifier(
            n_estimators=trees, max_depth=16, n_jobs=n_jobs, random_state=seed, warm_start=True
        ),
        "incremental": SGDClassifier(
            loss="hinge" if kind == "sgd_hinge" else "log_loss",
            random_state=seed,
            shuffle=False,
            learning_rate="constant",
            eta0=0.01,
        ),
    }
    estimator = choices["incremental" if incremental else kind]
    detector = SparseDetector(
        Pipeline([("tfidf", features), ("classifier", estimator)]), kind, seed
    )
    labels = [r.label for r in train]
    history = []
    stages = (
        range(1, epochs + 1)
        if incremental
        else ((max(1, trees // 2), trees) if kind == "rf" and trees > 1 else (1,))
    )
    if kind == "rf" and tree_step is not None:
        stages = (*range(tree_step, trees, tree_step), trees)
    validation = features.transform([r.text for r in val])

    def scores(matrix: object) -> list[float]:
        """Reuse fitted sparse matrices for epoch metrics without rebuilding TF-IDF."""
        if kind in ("svm", "sgd_hinge"):
            values = expit(estimator.decision_function(matrix))
        else:
            values = estimator.predict_proba(matrix)[:, 1]
        return [float(value) for value in values]

    started = perf_counter()
    for stage in stages:
        if incremental:
            order = rng.permutation(len(train))
            estimator.partial_fit(x[order], np.asarray(labels)[order], classes=np.array([0, 1]))
        else:
            if kind == "rf":
                estimator.set_params(n_estimators=stage if trees > 1 else trees)
            estimator.fit(x, labels)
        history.append(
            loss_row(
                stage,
                labels,
                scores(x),
                [r.label for r in val],
                scores(validation),
                0.01 if incremental else float("nan"),
                perf_counter() - started,
            )
        )
        if kind == "rf":
            history[-1]["n_estimators"] = stage
    return detector, history
