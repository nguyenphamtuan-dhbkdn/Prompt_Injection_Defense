"""Benign-only novelty models using word/character TF-IDF and TruncatedSVD."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import joblib  # type: ignore[import-untyped]
import numpy as np
from numpy.random import Generator
from scipy.special import expit  # type: ignore[import-untyped]
from sklearn.decomposition import TruncatedSVD  # type: ignore[import-untyped]
from sklearn.ensemble import IsolationForest  # type: ignore[import-untyped]
from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-untyped]
from sklearn.neighbors import LocalOutlierFactor  # type: ignore[import-untyped]
from sklearn.pipeline import FeatureUnion  # type: ignore[import-untyped]
from sklearn.svm import OneClassSVM  # type: ignore[import-untyped]

from pidefense.data.schema import PromptSample
from pidefense.features.tfidf import build_vectorizer
from pidefense.models.registry import Prediction

AnomalyKind = Literal["isolation_forest", "one_class_svm", "lof"]
ANOMALY_KINDS: tuple[AnomalyKind, ...] = ("isolation_forest", "one_class_svm", "lof")


@dataclass(frozen=True)
class AnomalyDetector:
    """Map negative inlier scores through sigmoid((raw - median) / IQR)."""

    kind: AnomalyKind
    vectorizer: TfidfVectorizer | FeatureUnion
    svd: TruncatedSVD
    estimator: IsolationForest | OneClassSVM | LocalOutlierFactor
    center: float
    scale: float
    threshold: float = 0.5

    def score_batch(self, texts: Sequence[str]) -> list[float]:
        """Return bounded novelty scores, scaled using only benign training rows."""
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Anomaly detector requires non-empty text")
        projected = self.svd.transform(self.vectorizer.transform(list(texts)))
        raw = -self.estimator.score_samples(projected)
        if not np.isfinite(raw).all():
            raise ValueError("Non-finite model novelty score")
        # Keep 1.0 available as the no-block operating point.
        scores = np.clip(expit((raw - self.center) / self.scale), 1e-9, 1 - 1e-9)
        return [float(score) for score in scores]

    def predict(self, text: str) -> Prediction:
        """Return the label at the persisted operating threshold and the novelty score."""
        score = self.score_batch([text])[0]
        return ("injection" if score >= self.threshold else "benign", score)

    def save(self, path: Path) -> None:
        """Replace a local joblib checkpoint atomically after serialization succeeds."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            joblib.dump(self, temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path, *, trusted: bool = False) -> "AnomalyDetector":
        """Load only a trusted local checkpoint because joblib can execute code."""
        if not trusted:
            raise ValueError("Anomaly joblib checkpoint must be trusted")
        detector = joblib.load(path)
        if not isinstance(detector, cls) or not 0 <= detector.threshold <= 1:
            raise ValueError("Invalid anomaly checkpoint")
        return detector


def train_anomaly(
    train: Sequence[PromptSample],
    rng: Generator,
    kind: AnomalyKind,
    *,
    components: int = 32,
    neighbors: int = 20,
    nu: float = 0.05,
) -> AnomalyDetector:
    """Fit every stage on label 0, using novelty-mode LOF for unseen queries."""
    benign = [row.text for row in train if row.label == 0]
    if len(benign) < 3:
        raise ValueError("Anomaly training needs at least three benign samples")
    if kind not in ANOMALY_KINDS or components < 1 or neighbors < 1 or not 0 < nu <= 1:
        raise ValueError("Invalid anomaly model or hyperparameters")
    vectorizer = build_vectorizer()
    sparse = vectorizer.fit_transform(benign)
    seed = int(rng.integers(0, 2**31 - 1))
    svd = TruncatedSVD(n_components=min(components, *sparse.shape), random_state=seed)
    dense = svd.fit_transform(sparse)
    estimator: IsolationForest | OneClassSVM | LocalOutlierFactor
    if kind == "isolation_forest":
        estimator = IsolationForest(random_state=seed, n_jobs=1)
    elif kind == "one_class_svm":
        estimator = OneClassSVM(nu=nu)
    else:
        estimator = LocalOutlierFactor(
            n_neighbors=min(neighbors, len(benign) - 1), novelty=True, n_jobs=1
        )
    estimator.fit(dense)
    raw = -(
        estimator.negative_outlier_factor_
        if isinstance(estimator, LocalOutlierFactor)
        else estimator.score_samples(dense)
    )
    low, center, high = np.quantile(raw, [0.25, 0.5, 0.75])
    scale = max(float(high - low), 1e-6)
    return AnomalyDetector(kind, vectorizer, svd, estimator, float(center), scale)
