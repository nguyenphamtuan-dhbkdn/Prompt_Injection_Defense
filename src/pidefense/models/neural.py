"""Lazy optional TextCNN and pretrained encoders with validation early stopping."""

import copy
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from time import perf_counter
from types import ModuleType
from typing import Any

from numpy.random import Generator

from pidefense.data.schema import PromptSample
from pidefense.models.extended import loss_row
from pidefense.models.registry import Prediction

# Runtime backend values avoid importing optional torch solely for annotations.
TorchValue = Any


def torch_backend() -> ModuleType:
    """Keep neural imports optional for every classical training and service path."""
    try:
        return import_module("torch")
    except ImportError:
        raise ImportError("Install optional transformer extra for neural training") from None


def tokens(text: str) -> list[str]:
    """Tokenize Unicode word runs and individual punctuation after casefold."""
    return re.findall(r"\w+|[^\w\s]", text.casefold())


def vocabulary(train: Sequence[PromptSample], max_vocab: int) -> dict[str, int]:
    """Count tokens only in train; ties use lexical order, PAD=0 and UNK=1."""
    counts = Counter(token for row in train for token in tokens(row.text))
    return {
        token: i + 2
        for i, token in enumerate(sorted(counts, key=lambda t: (-counts[t], t))[: max_vocab - 2])
    }


def cnn_network(size: int, settings: dict[str, Any]) -> TorchValue:
    """Embed learned tokens, convolve windows 3/4/5, max-pool then classify."""
    torch = torch_backend()

    module_base: Any = torch.nn.Module

    class CNN(module_base):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.embedding = torch.nn.Embedding(
                size, settings.get("embedding_dim", 32), padding_idx=0
            )
            self.convs = torch.nn.ModuleList(
                [
                    torch.nn.Conv1d(
                        settings.get("embedding_dim", 32), settings.get("channels", 24), k
                    )
                    for k in (3, 4, 5)
                ]
            )
            self.head = torch.nn.Linear(3 * settings.get("channels", 24), 2)

        def forward(self, input_ids: TorchValue) -> TorchValue:
            x = self.embedding(input_ids).transpose(1, 2)
            return self.head(torch.cat([torch.relu(c(x)).amax(dim=2) for c in self.convs], dim=1))

    return CNN()


@dataclass
class NeuralDetector:
    """Expose the Detector contract for CNN or HF encoders on CPU or CUDA."""

    model: Any
    settings: dict[str, Any]
    random_state: int
    vocab: dict[str, int] | None = None
    tokenizer: Any = None
    device: str = "cpu"

    def encode(self, texts: Sequence[str]) -> dict[str, Any]:
        """Pad/truncate train-vocabulary tokens or pinned pretrained tokenizer inputs."""
        torch = torch_backend()
        length = int(self.settings.get("max_length", 128))
        if self.vocab is not None:
            token_rows = [[self.vocab.get(token, 1) for token in tokens(t)[:length]] for t in texts]
            return {
                "input_ids": torch.tensor(
                    [row + [0] * (length - len(row)) for row in token_rows],
                    dtype=torch.long,
                    device=self.device,
                )
            }
        encoded = {
            k: v.to(self.device)
            for k, v in self.tokenizer(
                list(texts), padding=True, truncation=True, max_length=length, return_tensors="pt"
            ).items()
        }
        if getattr(self.model.config, "model_type", "") == "distilbert":
            encoded.pop("token_type_ids", None)
        return encoded

    def logits(self, encoded: dict[str, Any]) -> TorchValue:
        """Return two logits; CNN and Hugging Face outputs share the same label order."""
        result = self.model(**encoded)
        return result if self.vocab is not None else result.logits

    def score_batch(self, texts: Sequence[str]) -> list[float]:
        """Evaluate with dropout disabled; return softmax(logits)[injection]."""
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Detector input must be non-empty text")
        torch = torch_backend()
        self.model.eval()
        result: list[float] = []
        batch = int(self.settings.get("batch_size", 32))
        with torch.inference_mode():
            for start in range(0, len(texts), batch):
                scores = torch.softmax(self.logits(self.encode(texts[start : start + batch])), -1)[
                    :, 1
                ]
                result.extend(float(v) for v in scores.cpu().tolist())
        return result

    def predict(self, text: str) -> Prediction:
        """Use injection score >=0.5; external guard applies the validation operating point."""
        score = self.score_batch([text])[0]
        return ("injection" if score >= 0.5 else "benign", score)


def train_neural(
    train: Sequence[PromptSample],
    val: Sequence[PromptSample],
    rng: Generator,
    settings: dict[str, Any],
    *,
    model: TorchValue = None,
    tokenizer: TorchValue = None,
) -> tuple[NeuralDetector, list[dict[str, float | int]]]:
    """Optimize cross-entropy, optionally weighted by n/(2*n_class), with val BCE stopping.

    All initialization/dropout derives from a seed drawn from the run Generator;
    epoch permutations use that same Generator. Restore RNG/thread/determinism
    state. AMP is opt-in CUDA-only; CPU runs without mixed precision.
    """
    if {r.label for r in train} != {0, 1} or {r.label for r in val} != {0, 1}:
        raise ValueError("Train and validation require both labels")
    if int(settings.get("max_length", 128)) < 5:
        raise ValueError("CNN/token length must be at least five")
    torch = torch_backend()
    seed = int(rng.integers(0, 2**31 - 1))
    device = (
        "cuda" if settings.get("device", "auto") != "cpu" and torch.cuda.is_available() else "cpu"
    )
    threads = torch.get_num_threads()
    deterministic = torch.are_deterministic_algorithms_enabled()
    history: list[dict[str, float | int]] = []
    with torch.random.fork_rng(devices=[0] if device == "cuda" else []):
        try:
            torch.manual_seed(seed)
            torch.set_num_threads(int(settings.get("threads", 2)))
            torch.use_deterministic_algorithms(True, warn_only=True)
            vocab = None
            if settings["kind"] == "textcnn":
                vocab = vocabulary(train, int(settings.get("max_vocab", 12000)))
                model = cnn_network(len(vocab) + 2, settings)
            elif model is None:
                try:
                    hf = import_module("transformers")
                except ImportError:
                    raise ImportError("Install optional transformer extra") from None
                kwargs = {
                    "revision": settings["revision"],
                    "cache_dir": "data/raw/transformer_cache",
                }
                tokenizer = hf.AutoTokenizer.from_pretrained(
                    settings["model_id"], **kwargs,
                    use_fast=settings.get("use_fast_tokenizer", True),
                )
                model = hf.AutoModelForSequenceClassification.from_pretrained(
                    settings["model_id"], **kwargs, num_labels=2, attn_implementation="eager",
                    use_safetensors=settings.get("use_safetensors"),
                )
            detector = NeuralDetector(model.to(device), settings, seed, vocab, tokenizer, device)
            weights = None
            if settings.get("balanced_loss", False):
                positives = sum(row.label for row in train)
                counts = (len(train) - positives, positives)
                weights = torch.tensor(
                    [len(train) / (2 * count) for count in counts],
                    dtype=torch.float32,
                    device=device,
                )
            lr = float(settings.get("lr", 0.001 if vocab is not None else 2e-5))
            optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
            epochs, batch = int(settings.get("epochs", 2)), int(settings.get("batch_size", 32))
            total = math.ceil(len(train) / batch) * epochs
            warmup = max(1, int(total * 0.1))
            scheduler = torch.optim.lr_scheduler.LambdaLR(
                optimizer,
                lambda step: min(
                    (step + 1) / warmup, max(0.0, (total - step) / max(1, total - warmup))
                ),
            )
            amp = bool(settings.get("mixed_precision", False)) and device == "cuda"
            scaler = torch.amp.GradScaler("cuda", enabled=amp)
            best, stale, best_state, best_epoch = float("inf"), 0, None, 0
            started = perf_counter()
            for epoch in range(1, epochs + 1):
                model.train()
                order = rng.permutation(len(train))
                for start in range(0, len(train), batch):
                    rows = [train[int(i)] for i in order[start : start + batch]]
                    encoded = detector.encode([r.text for r in rows])
                    targets = torch.tensor([r.label for r in rows], dtype=torch.long, device=device)
                    optimizer.zero_grad(set_to_none=True)
                    with torch.autocast(device_type=device, enabled=amp):
                        loss = torch.nn.functional.cross_entropy(
                            detector.logits(encoded), targets, weight=weights
                        )
                    scaler.scale(loss).backward()
                    scaler.unscale_(optimizer)
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    scaler.step(optimizer)
                    scaler.update()
                    scheduler.step()
                row = loss_row(
                    epoch,
                    [r.label for r in train],
                    detector.score_batch([r.text for r in train]),
                    [r.label for r in val],
                    detector.score_batch([r.text for r in val]),
                    float(optimizer.param_groups[0]["lr"]),
                    perf_counter() - started,
                )
                history.append(row)
                if settings.get("log_epochs"):
                    print(f"epoch={epoch} val_loss={row['val_loss']:.6f}", flush=True)
                if row["val_loss"] < best:
                    best, stale, best_epoch = float(row["val_loss"]), 0, epoch
                    best_state = copy.deepcopy({k: v.cpu() for k, v in model.state_dict().items()})
                else:
                    stale += 1
                if stale >= int(settings.get("patience", 2)):
                    break
            if best_state is not None:
                model.load_state_dict(best_state)
            for row in history:
                row["selected_checkpoint"] = int(row["epoch"] == best_epoch)
        finally:
            torch.set_num_threads(threads)
            torch.use_deterministic_algorithms(deterministic)
    return detector, history
