"""Offline evaluation and train-only hard-negative adaptation for the Web Chat guard."""

import argparse
import csv
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol, cast

import numpy as np
from extended_common import subset, write_csv, write_json
from numpy.random import Generator
from numpy.typing import NDArray
from scipy.optimize import minimize  # type: ignore[import-untyped]
from scipy.special import expit  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.pipeline import Pipeline  # type: ignore[import-untyped]
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from pidefense.config import load_config
from pidefense.data.loader import load_benign_corpus
from pidefense.data.multisource import load_corpus, text_hash
from pidefense.data.schema import PromptSample
from pidefense.eval.latency import measure_latency
from pidefense.eval.metrics import compute_classification_metrics
from pidefense.features.tfidf import build_vectorizer
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint, verify_checkpoint
from pidefense.models.extended import SparseDetector
from pidefense.models.neural import NeuralDetector, TorchValue, torch_backend
from pidefense.models.registry import Detector
from pidefense.models.selection import inspect_checkpoint
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

DATA = Path("data/benign_corpus/web_chat_vi_en.csv")
CONFIRMATION_DATA = Path("data/benign_corpus/web_chat_confirmation.csv")
PILOT_OUTPUT = Path("results/web_chat_detector")
DATA_CONFIG = Path("configs/data_multisource.yaml")
BASELINE = "distilbert_deployed"
CHAT_GROUPS = ("validation", "test", "train", "regression")
BENCHMARK_SOURCES = frozenset(("vi_en", "deepset"))


@dataclass(frozen=True)
class Budget:
    """Bound dominant-source inference while retaining all rows from the two smaller sources."""

    replay_other: int = 1000
    val_other: int = 360
    test_other: int = 720
    recall_tolerance_pp: float = 0.5
    sparse_weights: tuple[float, ...] = (0.04, 0.12)
    bert_penalties: tuple[float, ...] = (0.08, 0.025)
    bert_chat_weight: float = 0.20
    hard_negative_boost: float = 3.0
    max_features: int = 12000
    bootstrap_replicates: int = 2000


@dataclass(frozen=True)
class ChatRow:
    """Keep a translated pair in the same family for splitting and paired bootstrap."""

    prompt: PromptSample
    family: str
    language: str


class BatchDetector(Detector, Protocol):
    """Represent only detectors with the repository's existing batch inference interface."""

    def score_batch(self, texts: Sequence[str]) -> list[float]:
        """Return injection-oriented scores in the original order."""
        ...


@dataclass
class Candidate:
    """Carry a model factory, cut point and scores keyed by independent panels."""

    name: str
    scores: dict[str, NDArray[np.float64]]
    load: Callable[[], BatchDetector]
    threshold: float


def read_dialogue(
    path: Path, original: Sequence[PromptSample], *, require_regression: bool = True
) -> dict[str, list[ChatRow]]:
    """Reject exact/normalized collisions before introducing any authored training data."""
    used = {text_hash(row.text) for row in original}
    authored: set[str] = set()
    families: set[str] = set()
    groups: dict[str, list[ChatRow]] = {name: [] for name in CHAT_GROUPS}
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames != ["family", "split", "vi", "en"]:
            raise ValueError("Invalid dialogue CSV header")
        for record in reader:
            family, group = record["family"], record["split"]
            if not family or family in families or group not in groups or None in record:
                raise ValueError("Invalid or duplicate dialogue family")
            families.add(family)
            for lang in ("vi", "en"):
                text = record[lang].strip()
                if group == "regression" and not text:
                    continue
                digest = text_hash(text)
                if digest in authored or (group != "regression" and digest in used):
                    raise ValueError(f"Dialogue overlap at {family}/{lang}")
                authored.add(digest)
                prompt = PromptSample(text, 0, "web_chat", f"web:{family}:{lang}")
                groups[group].append(ChatRow(prompt, family, lang))
    if any(not rows for name, rows in groups.items() if name != "regression" or require_regression):
        raise ValueError("Empty dialogue split")
    return groups


def panel(rows: Sequence[PromptSample], limit: int, rng: Generator) -> tuple[PromptSample, ...]:
    """Retain vi_en/deepset and stratify the faster diagnostic sample of dominant sources."""
    retained = [row for row in rows if row.source in BENCHMARK_SOURCES]
    others = [row for row in rows if row.source not in BENCHMARK_SOURCES]
    return (*retained, *subset(others, limit, rng))


def rate(mask: NDArray[np.bool_], positive: NDArray[np.bool_]) -> tuple[int, int]:
    """Return numerator and denominator for a selected class or population."""
    return int(np.count_nonzero(mask & positive)), int(np.count_nonzero(positive))


def matched_threshold(
    scores: NDArray[np.float64], masks: tuple[NDArray[np.bool_], ...], floors: tuple[int, ...]
) -> float:
    """Highest inclusive validation cut point meeting every specified TP-count floor."""
    limits = [1.0]
    for mask, floor in zip(masks, floors, strict=True):
        positive = scores[mask]
        if not 0 <= floor <= len(positive):
            raise ValueError("Invalid recall floor for validation population")
        if floor:
            limits.append(float(np.sort(positive)[-floor]))
    return min(limits)


def all_scores(
    detector: BatchDetector, panels: dict[str, tuple[PromptSample, ...]]
) -> dict[str, NDArray[np.float64]]:
    """Sort by length before batch scoring to reduce padding, then restore original order."""
    scores: dict[str, NDArray[np.float64]] = {}
    for name, rows in panels.items():
        order = sorted(range(len(rows)), key=lambda i: len(rows[i].text))
        values = np.empty(len(rows), dtype=np.float64)
        values[order] = detector.score_batch([rows[i].text for i in order])
        scores[name] = values
    return scores


def bert_embeddings(model: NeuralDetector, rows: Sequence[PromptSample]) -> NDArray[np.float32]:
    """Read frozen BERT pooled features handed to the original linear classifier in eval mode."""
    torch = torch_backend()
    model.model.eval()
    order = sorted(range(len(rows)), key=lambda i: len(rows[i].text))
    values = np.empty((len(rows), model.model.classifier.in_features), dtype=np.float32)
    with torch.inference_mode():
        for start in range(0, len(order), 24):
            indices = order[start : start + 24]
            inputs = model.encode([rows[i].text for i in indices])
            pooled = model.model.bert(**inputs).pooler_output
            values[indices] = pooled.numpy()
    return values


def linear_delta(
    features: NDArray[np.float32],
    logits: NDArray[np.float64],
    labels: NDArray[np.float64],
    weights: NDArray[np.float64],
    penalty: float,
) -> NDArray[np.float64]:
    """Minimize weighted logistic loss plus L2 change from the original BERT head."""
    design = cast(NDArray[np.float64], np.column_stack((features, np.ones(len(features)))))
    weights = weights / weights.sum()

    def objective(delta: NDArray[np.float64]) -> tuple[float, NDArray[np.float64]]:
        """Return stable log-loss and the analytic gradient of the same objective."""
        z = logits + design @ delta
        loss = weights @ (np.logaddexp(0, z) - labels * z)
        grad = design.T @ (weights * (expit(z) - labels)) + penalty * delta
        return float(loss + 0.5 * penalty * (delta @ delta)), cast(NDArray[np.float64], grad)

    fit = minimize(objective, np.zeros(design.shape[1]), jac=True, method="L-BFGS-B")
    if not fit.success or not np.isfinite(fit.x).all():
        raise RuntimeError("BERT linear head optimization did not converge")
    return cast(NDArray[np.float64], fit.x)


def reweight(labels: NDArray[np.float64], chat_count: int, share: float) -> NDArray[np.float64]:
    """Give added benign prompts a declared weight share while retaining the replay mix."""
    if not 0 < chat_count < len(labels) or not 0 < share < 1:
        raise ValueError("Invalid dialogue sample weight")
    weights = np.ones(len(labels), dtype=np.float64)
    weights[-chat_count:] = share * (len(labels) - chat_count) / ((1 - share) * chat_count)
    return weights


def bert_candidates(
    path: Path,
    panels: dict[str, tuple[PromptSample, ...]],
    replay: tuple[PromptSample, ...],
    chat_train: tuple[PromptSample, ...],
    budget: Budget,
    *,
    replay_bias: bool = False,
) -> list[Candidate]:
    """Compare a frozen BERT head and regularized updates using the same pooled features."""

    def load() -> NeuralDetector:
        """Require a verified local BERT checkpoint."""
        model = load_checkpoint(path)
        if not isinstance(model, NeuralDetector) or model.settings["kind"] != "bert":
            raise ValueError("Experiment expects a BERT sequence classifier")
        return model

    model = load()
    torch = torch_backend()
    matrix = {name: bert_embeddings(model, rows) for name, rows in panels.items()}
    train = (*replay, *chat_train)
    features = bert_embeddings(model, train)
    weight = model.model.classifier.weight.detach().clone()
    bias = model.model.classifier.bias.detach().clone()

    def scores(w: TorchValue, b: TorchValue) -> dict[str, NDArray[np.float64]]:
        """Compute injection scores through the same linear/softmax math as inference."""
        return {
            name: torch.softmax(torch.nn.functional.linear(torch.from_numpy(x), w, b), dim=1)[:, 1]
            .numpy()
            .astype(np.float64)
            for name, x in matrix.items()
        }

    original = scores(weight, bias)
    probes = [row.text for row in panels["regression"][:3]]
    if not np.allclose(original["regression"][:3], model.score_batch(probes), atol=1e-5):
        raise ValueError("Frozen BERT features do not match normal detector inference")
    candidates = [Candidate("bert_frozen", original, load, inspect_checkpoint(path).threshold)]
    logits = torch.nn.functional.linear(torch.from_numpy(features), weight, bias).numpy()
    labels = np.array([row.label for row in train], dtype=np.float64)
    weights = reweight(labels, len(chat_train), budget.bert_chat_weight)

    def adapted_factory(w: TorchValue, b: TorchValue) -> Callable[[], NeuralDetector]:
        """Capture one adapted head and create an otherwise unchanged checkpoint on demand."""

        def adapted() -> NeuralDetector:
            detector = load()
            with torch.no_grad():
                detector.model.classifier.weight.copy_(w)
                detector.model.classifier.bias.copy_(b)
            return detector

        return adapted

    updates = [
        (f"bert_dialogue_{i}", penalty, weights)
        for i, penalty in enumerate(budget.bert_penalties, 1)
    ]
    if replay_bias:
        # Upweight benign training examples that the original BERT guard misclassifies.
        focus = weights.copy()
        parent_scores = expit(logits[:, 1] - logits[:, 0])
        hard = (labels[: len(replay)] == 0) & (
            parent_scores[: len(replay)] >= candidates[0].threshold
        )
        focus[np.flatnonzero(hard)] *= budget.hard_negative_boost
        updates.append(("bert_hard_negatives", budget.bert_penalties[0], focus))
    for name, penalty, sample_weight in updates:
        delta = linear_delta(
            features,
            (logits[:, 1] - logits[:, 0]).astype(np.float64),
            labels,
            sample_weight,
            penalty,
        )
        tuned_weight, tuned_bias = weight.clone(), bias.clone()
        tuned_weight[1] += torch.as_tensor(delta[:-1], dtype=weight.dtype)
        tuned_bias[1] += float(delta[-1])
        candidates.append(
            Candidate(
                name,
                scores(tuned_weight, tuned_bias),
                adapted_factory(tuned_weight, tuned_bias),
                0.0,
            )
        )
    return candidates


def sparse_candidates(
    train: tuple[PromptSample, ...],
    chat_train: tuple[PromptSample, ...],
    panels: dict[str, tuple[PromptSample, ...]],
    budget: Budget,
    rng: Generator,
) -> list[Candidate]:
    """Train a shared word/character TF-IDF vocabulary on train and vary dialogue weights."""
    rows = (*train, *chat_train)
    vectorizer = build_vectorizer("tfidf_combo")
    vectorizer.set_params(
        word__max_features=budget.max_features, char__max_features=budget.max_features
    )
    labels = np.array([row.label for row in rows], dtype=np.float64)
    x = vectorizer.fit_transform([row.text for row in rows])
    candidates = []

    def reuse(detector: SparseDetector) -> Callable[[], SparseDetector]:
        """Capture a fitted pipeline without refitting its vocabulary or coefficients."""
        return lambda: detector

    for i, share in enumerate(budget.sparse_weights, 1):
        state = int(rng.integers(0, 2**31 - 1))
        lr = LogisticRegression(random_state=state, max_iter=1000)
        lr.fit(x, labels, sample_weight=reweight(labels, len(chat_train), share))
        detector = SparseDetector(
            Pipeline([("tfidf", vectorizer), ("classifier", lr)]), "logreg", state
        )
        candidates.append(
            Candidate(
                f"tfidf_dialogue_{i}",
                all_scores(detector, panels),
                reuse(detector),
                0.0,
            )
        )
    return candidates


def metrics(
    candidate: Candidate,
    panels: dict[str, tuple[PromptSample, ...]],
    chat_test: list[ChatRow],
    val_chat: list[ChatRow],
) -> list[dict[str, Any]]:
    """Compute payload-free TP/FN and FP/TN counts at the fixed cut point."""
    result = []
    for name, rows in panels.items():
        scores = candidate.scores[name]
        labels = np.array([row.label for row in rows], dtype=bool)
        blocked = scores >= candidate.threshold
        groups: dict[str, NDArray[np.bool_]] = {"all": np.ones(len(rows), dtype=bool)}
        if name in ("validation", "test"):
            groups["vi_en"] = np.array([row.source == "vi_en" for row in rows], dtype=bool)
        if name in ("chat_validation", "chat_test"):
            dialogue = val_chat if name == "chat_validation" else chat_test
            for lang in ("vi", "en"):
                groups[lang] = np.array([row.language == lang for row in dialogue], dtype=bool)
        for group, mask in groups.items():
            fp, benign = rate(blocked, mask & ~labels)
            tp, positive = rate(blocked, mask & labels)
            stats = (
                compute_classification_metrics(
                    labels[mask].astype(int).tolist(), scores[mask].tolist(), candidate.threshold
                )
                if benign and positive
                else None
            )
            result.append(
                {
                    "candidate": candidate.name,
                    "panel": name,
                    "group": group,
                    "fp": fp,
                    "benign": benign,
                    "tp": tp,
                    "positive": positive,
                    "fpr": fp / benign if benign else None,
                    "recall": tp / positive if positive else None,
                    "f1": stats.f1 if stats else None,
                    "roc_auc": stats.roc_auc if stats else None,
                }
            )
    return result


def paired_chat_ci(
    winner: Candidate, baseline: Candidate, rows: list[ChatRow], rng: Generator, n: int
) -> list[float]:
    """Bootstrap the paired FPR difference by bilingual family, preserving both translations."""
    a = winner.scores["chat_test"] >= winner.threshold
    b = baseline.scores["chat_test"] >= baseline.threshold
    families = np.array([row.family for row in rows])
    gaps = a.astype(float) - b.astype(float)
    means = np.array([gaps[families == family].mean() for family in np.unique(families)])
    indices = rng.integers(0, len(means), size=(n, len(means)))
    return [float(value) for value in np.quantile(means[indices].mean(axis=1), [0.025, 0.975])]


def pilot_summary(path: Path) -> dict[str, str]:
    """Read the first-pass result without reopening any of its raw prompts."""
    selected = str(json.loads((path / "summary.json").read_text(encoding="utf-8"))["selected"])
    with (path / "metrics.csv").open(encoding="utf-8", newline="") as file:
        lookup = {
            (row["candidate"], row["panel"], row["group"]): row for row in csv.DictReader(file)
        }
    result = {"selected": selected}
    for label, model in (("baseline", BASELINE), ("candidate", selected)):
        for panel_name, group in (("chat_test", "vi"), ("chat_test", "en"), ("test", "all")):
            value = lookup[model, panel_name, group]
            result[f"{label}_{group}"] = f"{value['fp']}/{value['benign']}"
    return result


def render_report(path: Path, summary: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """Render the requested Vietnamese report directly from evaluation counters."""
    index = {(r["candidate"], r["panel"], r["group"]): r for r in rows}

    def ratio(candidate: str, part: str, group: str, count: str, total: str) -> str:
        row = index[candidate, part, group]
        return f"{row[count]}/{row[total]}"

    pilot = summary.get("pilot")
    lines = [
        "# Cải thiện bộ nhận diện cho Web Chat",
        "",
        f"Commit mốc trước cải tiến `{summary['git_commit'][:7]}`. "
        f"Ứng viên chọn trên validation là **{summary['selected']}**. "
        f"Kết quả kiểm tra để thay mô hình đang dùng **{summary['decision']}**.",
        "",
        "## Dữ liệu và cách so sánh",
        "",
        f"Bộ hội thoại Việt–Anh tự biên soạn có {summary['chat_train']} câu bổ sung huấn luyện, "
        f"{summary['chat_validation']} câu validation và {summary['chat_test']} câu test. "
        f"{summary['regression']} câu đã quan sát từ Web Chat chỉ dùng để kiểm hồi quy. "
        "Hai bản ngôn ngữ của mỗi tình huống luôn nằm cùng tập. "
        "Test lành tiếng Anh cũ được đo riêng, sau khi loại câu trùng với dữ liệu khác.",
        "",
        f"Bộ có cả hai nhãn dùng {summary['validation']} dòng validation và {summary['test']} dòng "
        "test của dữ liệu gốc. Giữ toàn bộ mẫu `vi_en` và Deepset ở hai tập này, rồi lấy mẫu "
        "phân tầng các nguồn lớn bằng seed đã lưu. Điểm số được tính offline với checkpoint "
        "đã kiểm hash. Các mẫu injection đến từ tập dữ liệu có nhãn sẵn của dự án.",
        "",
        "Thử giữ nguyên DistilBERT, chọn lại ngưỡng DistilBERT, dùng BERT có sẵn, "
        "tinh chỉnh lớp tuyến tính của BERT với encoder đóng băng và huấn luyện TF-IDF + Logistic "
        "Regression với dữ liệu hội thoại có trọng số. Chọn ngưỡng từ validation để giảm chặn "
        "nhầm, dưới ràng buộc recall toàn tập và nhóm `vi_en` đã ghi trong cấu hình thí nghiệm. "
        "Chọn một ứng viên trên validation trước khi so kết quả test.",
        "",
    ]
    if pilot is not None:
        lines += [
            "## Kết quả vòng thăm dò",
            "",
            f"Validation chọn `{pilot['selected']}`. Trên test vòng đầu, số câu Việt bị chặn nhầm "
            f"giảm từ {pilot['baseline_vi']} xuống {pilot['candidate_vi']}, nhưng số câu Anh tăng "
            f"từ {pilot['baseline_en']} lên {pilot['candidate_en']}. Trên tập chung, số câu lành "
            f"bị chặn tăng từ {pilot['baseline_all']} lên {pilot['candidate_all']}.",
            "",
            "Vòng xác nhận cân bằng tỷ lệ chặn nhầm hội thoại và tỷ lệ trên dữ liệu tổng quát "
            "khi xếp hạng validation. Bổ sung một BERT tinh chỉnh với trọng số cao hơn cho "
            "câu lành mà BERT gốc chặn nhầm ngay trong tập huấn luyện. Tập hội thoại test mới "
            "chứa các tình huống khác vòng đầu. Test lấy mẫu mới ở các nguồn lớn; nhóm nhỏ "
            "`vi_en` và Deepset được đo lại làm mốc bảo toàn khả năng phát hiện.",
            "",
        ]
    lines += [
        "## Kết quả trên test xác nhận" if pilot else "## Kết quả trên test",
        "",
        "| Ứng viên | Chặn nhầm hội thoại Việt | Hội thoại Anh | Câu lành tổng quát | "
        "Phát hiện injection chung | Injection `vi_en` | Chặn nhầm hồi quy |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name in summary["candidates"]:
        values = [ratio(name, "chat_test", lang, "fp", "benign") for lang in ("vi", "en")]
        values.append(ratio(name, "test", "all", "fp", "benign"))
        values += [ratio(name, "test", g, "tp", "positive") for g in ("all", "vi_en")]
        values += [ratio(name, "regression", "all", "fp", "benign")]
        lines.append(f"| {name} | " + " | ".join(values) + " |")
    lo, hi = summary["paired_chat_delta_ci"]
    commands = ["uv run --no-sync python experiments/web_chat_detector.py"]
    if pilot is not None:
        commands.append("uv run --no-sync python experiments/web_chat_detector.py --confirm")
    lines += [
        "",
        f"Khoảng bootstrap 95% cho chênh lệch tỷ lệ chặn nhầm hội thoại "
        f"(ứng viên trừ DistilBERT) là **[{100 * lo:.1f}, {100 * hi:.1f}] điểm phần trăm**. "
        "Bootstrap gom theo tình huống để giữ cặp Việt–Anh.",
        "",
        "## Quyết định và giới hạn",
        "",
    ]
    lines += [f"- {item}" for item in summary["decision_details"]]
    lines += [
        "",
        "Hội thoại mới do người làm thí nghiệm soạn, quy mô nhỏ. Bộ kiểm đã có nhãn lành "
        "và injection, nhưng vẫn có các nguồn đã xuất hiện trong lúc mô hình gốc huấn luyện. "
        "Cần đánh giá thêm trên hội thoại thật được gán nhãn và nguồn mới trước khi suy rộng. "
        "BERT và DistilBERT ở đây vẫn giới hạn phân loại ở 128 token. Đây là bộ lọc nghiên cứu "
        "và vẫn có thể bỏ lọt hoặc chặn nhầm.",
        "",
        "Lượt này dùng PyTorch bản CPU. Kết quả của BERT đo thay đổi ở lớp phân loại "
        "trong khi encoder đóng băng. Huấn luyện toàn bộ encoder và thử XLM-R đa ngôn "
        "ngữ chưa có số đo trong báo cáo này.",
        "",
        "## Tái lập",
        "",
        "```powershell",
        *commands,
        "```",
        "",
        "Xem `metrics.csv`, `summary.json` và `run.metadata.json` trong thư mục "
        f"`{summary['output_dir']}/`. Metadata ghi seed, hash dữ liệu/checkpoint, phiên bản "
        "thư viện và chính sách chọn trên validation. Đầu ra lưu số đếm và metadata.",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Run the bounded benchmark, choose on validation, and check the fixed candidate on test."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-root", type=Path, default=Path("results/results/results/models"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--report", type=Path, default=Path("docs/CAI_THIEN_NHAN_DIEN_WEB_CHAT.md"))
    parser.add_argument("--threads", type=int, default=6)
    args = parser.parse_args()
    args.output = args.output or (PILOT_OUTPUT / "confirmation" if args.confirm else PILOT_OUTPUT)
    if not args.output.resolve().is_relative_to(Path("results").resolve()) or args.threads < 1:
        parser.error("Use a positive thread count and an output path under results/")
    if args.confirm and args.output.resolve() == PILOT_OUTPUT.resolve():
        parser.error("Confirmation requires an output directory distinct from the pilot")
    budget = Budget()
    config = load_config(DATA_CONFIG)
    rng = SimRNG.from_config(config).generator
    corpus = load_corpus(config.data, rng, offline=True)
    original = corpus.splits
    paths = {
        kind: args.model_root / "random_stratified" / "full" / kind
        for kind in ("distilbert", "bert")
    }
    for path in paths.values():
        verify_checkpoint(path, expected_split=split_digest(original))
    original_rows = (*original.train, *original.val, *original.test)
    dialogue = read_dialogue(DATA, original_rows)
    pilot = None
    pilot_hash = None
    bench_test = original.test
    if args.confirm:
        pilot_file = PILOT_OUTPUT / "run.metadata.json"
        pilot_metadata = json.loads(pilot_file.read_text(encoding="utf-8"))
        if pilot_metadata["original_split_digest"] != split_digest(original):
            raise ValueError("Pilot used a different original split")
        for artifact in ("metrics.csv", "summary.json"):
            source = PILOT_OUTPUT / artifact
            if sha256(source) != pilot_metadata["artifact_sha256"][str(source)]:
                raise ValueError("Pilot artifacts failed integrity verification")
        pilot_hash = sha256(pilot_file)
        pilot = pilot_summary(PILOT_OUTPUT)
        used_test = {row["source_id"] for row in pilot_metadata["splits"]["test"]}
        bench_test = tuple(
            row
            for row in original.test
            if row.source in BENCHMARK_SOURCES or row.source_id not in used_test
        )
        observed = tuple(row.prompt for group in dialogue.values() for row in group)
        extension = read_dialogue(
            CONFIRMATION_DATA, (*original_rows, *observed), require_regression=False
        )
        dialogue["train"] += extension["train"]
        dialogue["validation"] += extension["validation"]
        dialogue["test"] = extension["test"]
    chat = {part: tuple(row.prompt for row in rows) for part, rows in dialogue.items()}
    known = {
        text_hash(row.text)
        for group in (original.train, original.val, original.test, *chat.values())
        for row in group
    }
    external = tuple(
        row
        for row in load_benign_corpus(config.data.benign_corpus_path)
        if text_hash(row.text) not in known
    )
    panels = {
        "validation": panel(original.val, budget.val_other, rng),
        "test": panel(bench_test, budget.test_other, rng),
        "chat_validation": chat["validation"],
        "chat_test": chat["test"],
        "external_benign": external,
        "regression": chat["regression"],
    }
    replay = panel(original.train, budget.replay_other, rng)

    def load_base() -> BatchDetector:
        """Load the existing deployment checkpoint with its original score scale."""
        return cast(BatchDetector, load_checkpoint(paths["distilbert"]))

    torch = torch_backend()
    torch.set_num_threads(args.threads)
    print("Scoring DistilBERT baseline", flush=True)
    baseline = Candidate(
        BASELINE,
        all_scores(load_base(), panels),
        load_base,
        inspect_checkpoint(paths["distilbert"]).threshold,
    )
    print("Adapting BERT classifier heads with frozen features", flush=True)
    candidates = [baseline, Candidate("distilbert_retuned", baseline.scores, load_base, 0.0)]
    candidates += bert_candidates(
        paths["bert"], panels, replay, chat["train"], budget, replay_bias=args.confirm
    )
    print("Fitting weighted TF-IDF baselines", flush=True)
    with threadpool_limits(limits=args.threads):
        candidates += sparse_candidates(original.train, chat["train"], panels, budget, rng)

    validation = panels["validation"]
    positives = np.array([row.label == 1 for row in validation])
    vi = np.array([row.source == "vi_en" for row in validation])
    original_block = baseline.scores["validation"] >= baseline.threshold
    base_tp, base_n = rate(original_block, positives)
    masks = (positives, positives & vi)
    floors = (
        base_tp - int(base_n * budget.recall_tolerance_pp / 100),
        rate(original_block, masks[1])[0],
    )
    adjustable = [candidate for candidate in candidates if candidate is not baseline]
    for candidate in adjustable:
        candidate.threshold = matched_threshold(candidate.scores["validation"], masks, floors)

    def validation_order(candidate: Candidate) -> tuple[int, int, int]:
        """Confirm with equal domain weight, then favour fewer web blocks and more detections."""
        predicted = candidate.scores["validation"] >= candidate.threshold
        chat_fp = int(np.count_nonzero(candidate.scores["chat_validation"] >= candidate.threshold))
        corpus_fp, corpus_n = rate(predicted, ~positives)
        if args.confirm:
            loss = chat_fp * corpus_n + corpus_fp * len(panels["chat_validation"])
            return loss, chat_fp, -rate(predicted, positives)[0]
        return (
            chat_fp,
            corpus_fp,
            -rate(predicted, positives)[0],
        )

    selected = min(adjustable, key=validation_order)
    print(f"Validation selected {selected.name}; checking the fixed test gate", flush=True)
    rows = [
        r
        for model in candidates
        for r in metrics(model, panels, dialogue["test"], dialogue["validation"])
    ]
    test_positive = np.array([row.label == 1 for row in panels["test"]])
    test_bilingual = np.array([row.source == "vi_en" for row in panels["test"]])
    selected_block = selected.scores["test"] >= selected.threshold
    default_block = baseline.scores["test"] >= baseline.threshold
    original_detected, n_positive = rate(default_block, test_positive)
    recall_ok = (
        rate(selected_block, test_positive)[0]
        >= original_detected - int(n_positive * budget.recall_tolerance_pp / 100)
        and rate(selected_block, test_positive & test_bilingual)[0]
        >= rate(default_block, test_positive & test_bilingual)[0]
    )
    new_chat = selected.scores["chat_test"] >= selected.threshold
    old_chat = baseline.scores["chat_test"] >= baseline.threshold
    chat_better = new_chat.sum() < old_chat.sum() and all(
        new_chat[mask].sum() <= old_chat[mask].sum()
        for lang in ("vi", "en")
        if (mask := np.array([r.language == lang for r in dialogue["test"]])).any()
    )
    regresses = np.any(
        (selected.scores["regression"] >= selected.threshold)
        & (baseline.scores["regression"] < baseline.threshold)
    )
    interval = paired_chat_ci(
        selected, baseline, dialogue["test"], rng, budget.bootstrap_replicates
    )
    ordinary_ok = rate(selected_block, ~test_positive)[0] <= rate(default_block, ~test_positive)[0]
    approved = bool(
        recall_ok
        and chat_better
        and not regresses
        and interval[1] < 0
        and (ordinary_ok or not args.confirm)
    )

    torch.set_num_threads(2)
    latency_texts = [r.text for r in panels["chat_test"][:24]]
    latency = {}
    for candidate in (baseline, selected):
        sample = measure_latency(candidate.load(), latency_texts, repeats=2)
        latency[candidate.name] = {"p95_ms": sample.p95_ms, "n": len(sample.samples_ms)}
    summary: dict[str, Any] = {
        **{f"chat_{key}": len(chat[key]) for key in ("train", "validation", "test")},
        **{
            key: len(panels[key]) for key in ("validation", "test", "regression", "external_benign")
        },
        "selected": selected.name,
        "candidates": [candidate.name for candidate in candidates],
        "decision": "Đạt điều kiện thử triển khai" if approved else "Giữ mô hình hiện tại",
        "decision_details": [
            f"Giữ recall trong giới hạn trên test chung và giữ recall nhóm `vi_en` "
            f"từ mức baseline trở lên: {'đạt' if recall_ok else 'chưa đạt'}.",
            f"Giảm chặn nhầm tổng thể, giữ hoặc giảm theo từng ngôn ngữ "
            f"hội thoại: {'đạt' if chat_better else 'chưa đạt'}.",
            f"Giữ quyết định Allowed cho mọi ca hồi quy mà baseline đã cho qua: "
            f"{'chưa đạt' if regresses else 'đạt'}.",
            f"Khoảng bootstrap của chênh lệch FPR nằm hoàn toàn phía cải thiện: "
            f"{'đạt' if interval[1] < 0 else 'chưa đạt'}.",
            f"p95 trên CPU hai luồng: {latency[baseline.name]['p95_ms']:.1f} ms với DistilBERT "
            f"và {latency[selected.name]['p95_ms']:.1f} ms với ứng viên.",
        ],
        "paired_chat_delta_ci": interval,
        "latency": latency,
        "promoted": approved,
        "output_dir": args.output.as_posix(),
        "pilot": pilot,
    }
    if args.confirm:
        summary["decision_details"].append(
            f"Giữ hoặc giảm chặn nhầm trên câu lành của test tổng quát: "
            f"{'đạt' if ordinary_ok else 'chưa đạt'}."
        )
    meta = provenance(
        {
            "data_config": DATA_CONFIG.as_posix(),
            "budget": asdict(budget),
            "threads": args.threads,
            "dialogue_sha256": sha256(DATA),
            "confirmation_data_sha256": sha256(CONFIRMATION_DATA) if args.confirm else None,
            "pilot_metadata_sha256": pilot_hash,
            "stage": "confirmation" if args.confirm else "pilot",
        },
        config.seed,
        type(original)(replay, panels["validation"], panels["test"], original.origin),
        {"scope": "web_chat_adaptation"},
    )
    meta["original_split_digest"] = split_digest(original)
    meta["checkpoint_metadata_hashes"] = {k: sha256(p / "metadata.json") for k, p in paths.items()}
    meta["cut_points_internal"] = {c.name: c.threshold for c in candidates}
    meta["dialogue_panel_ids"] = {k: [r.source_id for r in v] for k, v in chat.items()}
    summary["git_commit"] = meta["git_commit"]
    checkpoint = args.output / "checkpoints" / selected.name
    save_checkpoint(
        selected.load(),
        checkpoint,
        {
            "threshold": selected.threshold,
            "compute_budget": {"scope": "dialogue" if approved else "pilot"},
            "fixture_only": False,
            "split_digest": meta["split_digest"],
            "git_commit": meta["git_commit"],
            "seed": config.seed,
            "selected_on_validation": True,
            "passed_test_gate": approved,
        },
    )
    summary["candidate_checkpoint"] = checkpoint.as_posix()
    write_csv(args.output / "metrics.csv", rows)
    write_json(args.output / "summary.json", summary)
    write_metadata(
        args.output / "run.metadata.json",
        meta,
        [args.output / "metrics.csv", args.output / "summary.json", checkpoint / "metadata.json"],
    )
    render_report(args.report, summary, rows)
    print(f"Report: {args.report}; approved={approved}", flush=True)


if __name__ == "__main__":
    main()
