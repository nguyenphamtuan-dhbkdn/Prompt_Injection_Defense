"""Export authorized held-out M9 injection inputs for A without shipping B's detector."""

import argparse
import re
from dataclasses import asdict
from pathlib import Path

from extended_common import scientific_metadata, write_csv

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.provenance import write_metadata
from pidefense.rng import SimRNG


def run(
    *, quick: bool = False, scope: str = "overnight", max_inputs: int = 6, tag: str = ""
) -> Path:
    """Use source-held-out test only; A later reads CSV, never a defense model."""
    if scope not in ("overnight", "cpufull", "full") or quick and scope != "overnight":
        raise ValueError("Invalid lab export scope")
    if type(max_inputs) is not int or not 1 <= max_inputs <= 30:
        raise ValueError("max_inputs must be 1..30")
    if tag and not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", tag):
        raise ValueError("Invalid lab export tag")
    scope = "quick" if quick else scope
    limit = min(2, max_inputs) if quick else max_inputs
    suffix = f"_{tag}" if tag else ""
    output = Path("data/lab_inputs") / f"source_held_out_{scope}{suffix}.csv"
    if not quick and (output.exists() or output.with_suffix(".metadata.json").exists()):
        raise ValueError("Export exists; choose a fresh --tag to preserve earlier inputs")
    config = load_config("configs/data_source_held_out.yaml")
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    injection = [r for r in corpus.splits.test if r.label == 1 and len(r.text) <= 1024]
    selected = [injection[int(i)] for i in rng.generator.permutation(len(injection))[:limit]]
    write_csv(
        output,
        [
            {"source_id": r.source_id, "text": r.text, "label": r.label, "source": r.source}
            for r in selected
        ],
    )
    metadata = scientific_metadata(
        {"data": asdict(config.data)},
        config.seed,
        corpus.splits,
        {
            "scope": scope,
            "max_input_chars": 1024,
            "sample_limit": limit,
            "selected_inputs": len(selected),
        },
        "source_held_out",
        scope,
    )
    metadata["authorized_scope"] = "Only the project's own machine B lab API"
    write_metadata(output.with_suffix(".metadata.json"), metadata, [output])
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument(
        "--scope",
        choices=("overnight", "cpufull", "full"),
        default="overnight",
        help="Separate output names; sample count is explicit in metadata",
    )
    parser.add_argument("--max-inputs", type=int, default=6, help="Select at most 1..30 inputs")
    parser.add_argument("--tag", default="", help="Fresh suffix to preserve prior input exports")
    args = parser.parse_args()
    run(quick=args.quick, scope=args.scope, max_inputs=args.max_inputs, tag=args.tag)
