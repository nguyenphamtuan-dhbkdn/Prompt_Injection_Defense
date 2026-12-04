"""Export authorized held-out M9 injection inputs for A without shipping B's detector."""

import argparse
from dataclasses import asdict
from pathlib import Path

from extended_common import scientific_metadata, write_csv

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.provenance import write_metadata
from pidefense.rng import SimRNG


def run(*, quick: bool = False, scope: str = "overnight") -> Path:
    """Use source-held-out test only; A later reads CSV, never a defense model."""
    if scope not in ("overnight", "cpufull", "full") or quick and scope != "overnight":
        raise ValueError("Invalid lab export scope")
    scope = "quick" if quick else scope
    config = load_config("configs/data_source_held_out.yaml")
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    injection = [r for r in corpus.splits.test if r.label == 1 and len(r.text) <= 1024]
    selected = [
        injection[int(i)] for i in rng.generator.permutation(len(injection))[: (2 if quick else 6)]
    ]
    output = Path("data/lab_inputs") / f"source_held_out_{scope}.csv"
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
            "sample_limit": 2 if quick else 6,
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
        help="Separate output names; live input selection remains capped at six",
    )
    args = parser.parse_args()
    run(quick=args.quick, scope=args.scope)
