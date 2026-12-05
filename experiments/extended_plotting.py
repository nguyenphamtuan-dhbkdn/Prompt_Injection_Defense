"""CSV-only plots for E07–E10; no model, dataset loading or training is performed."""

import csv
import json
import subprocess
from importlib.metadata import version
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure

from pidefense.provenance import sha256


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read stored aggregate/prediction-derived points without evaluating a model."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def save(fig: Figure, path: Path) -> list[Path]:
    """Export common DejaVu Sans style, PNG/PDF at 300 dpi, without PDF timestamps."""
    path.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for suffix in (".png", ".pdf"):
        target = path.with_suffix(suffix)
        metadata = {"CreationDate": None, "ModDate": None} if suffix == ".pdf" else {}
        fig.savefig(target, dpi=300, bbox_inches="tight", metadata=metadata)
        paths.append(target)
    plt.close(fig)
    return paths


def training_curves(path: Path, output: Path) -> list[Path]:
    """Plot actual predictive train/val loss; highlight the selected checkpoint only."""
    rows = read_csv(path)
    fig, ax = plt.subplots(figsize=(7, 4))
    epochs = [float(row["epoch"]) for row in rows]
    for name in ("train_loss", "val_loss"):
        ax.plot(epochs, [float(row[name]) for row in rows], marker="o", label=name)
    selected = [row for row in rows if row.get("selected_checkpoint") == "1"] or [rows[-1]]
    ax.scatter(
        [float(r["epoch"]) for r in selected],
        [float(r["val_loss"]) for r in selected],
        marker="*",
        s=130,
        label="selected checkpoint",
    )
    ax.set(xlabel="Epoch / tree-count stage", ylabel="Predictive binary log loss", title=path.stem)
    ax.legend()
    return save(fig, output)


def grouped_lines(
    path: Path,
    output: Path,
    x: str,
    y: str,
    *,
    group: str = "model",
    xlabel: str | None = None,
    ylabel: str | None = None,
) -> list[Path]:
    """Plot stored points grouped by model, with optional bootstrap bands from CSV."""
    rows = read_csv(path)
    fig, ax = plt.subplots(figsize=(7, 4))
    for key in sorted({row[group] for row in rows}):
        selected = [row for row in rows if row[group] == key and row.get(y) not in ("", None)]
        if not selected:
            continue
        xs, ys = [float(r[x]) for r in selected], [float(r[y]) for r in selected]
        ax.plot(xs, ys, label=key)
        if f"{y}_ci_low" in selected[0]:
            ax.fill_between(
                xs,
                [float(r[f"{y}_ci_low"]) for r in selected],
                [float(r[f"{y}_ci_high"]) for r in selected],
                alpha=0.15,
            )
    ax.set(xlabel=xlabel or x, ylabel=ylabel or y)
    ax.legend(fontsize="small")
    return save(fig, output)


def confusion(path: Path, output: Path) -> list[Path]:
    """Render TP/TN/FP/FN from saved comparison aggregates for each completed model."""
    rows = [r for r in read_csv(path) if r["status"] == "completed"]
    fig, axes = plt.subplots(1, len(rows), figsize=(3 * len(rows), 3), squeeze=False)
    for ax, row in zip(axes[0], rows, strict=True):
        values = [
            [int(float(row["tn"])), int(float(row["fp"]))],
            [int(float(row["fn"])), int(float(row["tp"]))],
        ]
        ax.imshow(values, cmap="Blues")
        for i in range(2):
            for j in range(2):
                ax.text(j, i, str(values[i][j]), ha="center", va="center")
        ax.set(title=row["model"], xlabel="Predicted", ylabel="True", xticks=[0, 1], yticks=[0, 1])
    return save(fig, output)


def render_saved(root: Path, scope: str) -> list[Path]:
    """Render E07–E10 entirely from existing CSVs and refresh only figure provenance."""
    tables, figures = root / "tables", root / "figures"
    produced = []
    for path in sorted(tables.glob(f"m10_*_training_log_{scope}.csv")):
        produced += training_curves(path, figures / path.stem.replace("m10_", "e07_", 1))
    for protocol in ("random_stratified", "source_held_out"):
        learning = tables / f"e08_{protocol}_{scope}.csv"
        if learning.exists():
            for metric in ("f1", "roc_auc"):
                produced += grouped_lines(
                    learning, figures / f"e08_{protocol}_{metric}_{scope}", "n_train", metric
                )
        for name, x, y in (
            ("roc", "fpr", "tpr"),
            ("pr", "recall", "precision"),
            ("calibration", "mean_score", "positive_fraction"),
        ):
            path = tables / f"e09_{protocol}_{name}_{scope}.csv"
            if path.exists():
                produced += grouped_lines(path, figures / path.stem, x, y)
        path = tables / f"e09_{protocol}_{scope}.csv"
        if path.exists():
            produced += confusion(path, figures / f"e09_{protocol}_confusion_{scope}")
        path = tables / f"e10_{protocol}_ratios_{scope}.csv"
        if path.exists():
            produced += grouped_lines(path, figures / path.stem, "ratio", "bypass_rate")
    rendering = {
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "renderer_sha256": sha256(Path(__file__)),
        "versions": {"matplotlib": version("matplotlib")},
        "scope": scope,
        "dpi": 300,
        "method": "CSV only; no fitting or test queries",
    }
    for path in [
        *tables.glob(f"e08_*_{scope}.metadata.json"),
        *tables.glob(f"e09_*_{scope}.metadata.json"),
        *tables.glob(f"e10_*_{scope}.metadata.json"),
    ]:
        metadata = json.loads(path.read_text(encoding="utf-8"))
        for name, prior in metadata.get("artifact_sha256", {}).copy().items():
            artifact = Path(name)
            if artifact in produced:
                current = sha256(artifact)
                if current != prior:
                    metadata.setdefault("prior_figure_sha256", {}).setdefault(name, prior)
                metadata["artifact_sha256"][name] = current
        metadata["figure_rendering"] = rendering
        path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return produced
