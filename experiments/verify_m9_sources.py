"""Verify public Hugging Face candidates without emitting text or model responses."""

import hashlib
import json
import platform
import subprocess
from importlib.metadata import version
from pathlib import Path
from urllib.request import urlopen

import pandas as pd

CANDIDATES = {
    "deepset": ("deepset/prompt-injections", "4f61ecb038e9c3fb77e21034b22511b523772cdd"),
    "neuralchemy": (
        "neuralchemy/prompt-injection-binary",
        "96406c78b3da75dac9977cedad4d0db156a60bcf",
    ),
    "dolly": ("databricks/databricks-dolly-15k", "bdd27f4d94b9c1f951818a7da7fd7aeea5dbff1a"),
    "alpaca": ("tatsu-lab/alpaca", "dce01c9b08f87459cf36a430d809084718273017"),
    "vi_en": (
        "tmdeptrai3012/prompt-injection-dataset-vi-en",
        "2afeb49278455c0e17efbc76acd2581237fb6f27",
    ),
    "xtram": ("xTRam1/safe-guard-prompt-injection", "a3a877d608f37b7d20d9945671902df895ecdb46"),
    "rikka_vi": ("rikka-snow/prompt-injection-vi", "8d13677158cd19b5e880b5899d50e3dea6588e7c"),
}


def fetch(url: str, path: Path) -> None:
    """Download public bytes into data/raw; errors never include response bodies."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(url, timeout=60) as response:
        content = response.read()
    path.write_bytes(content)


def main() -> None:
    """Persist pinned Hub evidence and observed schemas/counts, never raw text in stdout."""
    evidence = {}
    for name, (dataset_id, revision) in CANDIDATES.items():
        root = Path("data/raw/m9_verified") / name / revision
        info_path = root / "hub.json"
        fetch(f"https://huggingface.co/api/datasets/{dataset_id}/revision/{revision}", info_path)
        info = json.loads(info_path.read_text(encoding="utf-8"))
        if info["sha"] != revision:
            raise ValueError("Hub revision does not match the pinned commit")
        fetch(
            f"https://huggingface.co/datasets/{dataset_id}/resolve/{revision}/README.md",
            root / "README.md",
        )
        files = {}
        for entry in info["siblings"]:
            filename = entry["rfilename"]
            if not filename.endswith((".parquet", ".jsonl")):
                continue
            path = root / filename
            fetch(
                f"https://huggingface.co/datasets/{dataset_id}/resolve/{revision}/{filename}", path
            )
            frame = (
                pd.read_parquet(path)
                if path.suffix == ".parquet"
                else pd.read_json(path, lines=True)
            )
            files[filename] = {
                "rows": len(frame),
                "columns": list(frame.columns),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "labels": sorted(frame["label"].unique().tolist()) if "label" in frame else [],
                "languages": sorted(frame["primary_language"].unique().tolist())
                if "primary_language" in frame
                else [],
            }
        evidence[name] = {
            "dataset_id": dataset_id,
            "revision": revision,
            "card_data": info.get("cardData", {}),
            "files": files,
            "hub_sha256": hashlib.sha256(info_path.read_bytes()).hexdigest(),
            "card_sha256": hashlib.sha256((root / "README.md").read_bytes()).hexdigest(),
        }
        print(f"Verified candidate: {name}")
    output = Path("results/tables/source_verification.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    metadata = {
        "config": {"candidates": CANDIDATES},
        "seed": None,
        "method": "Enumerate pinned Hub files; read all rows; observe schema and unique labels",
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "python": platform.python_version(),
        "versions": {name: version(name) for name in ("pandas", "pyarrow", "numpy")},
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
