"""Prepare pinned benign development candidates and a pending human-review sample."""

import argparse
from collections import Counter
from pathlib import Path

from extended_common import write_csv, write_json

from pidefense.config import load_config
from pidefense.data.benign_optimization import (
    FILES,
    OASST_CARD,
    RAW,
    TEMPLATES,
    XQUAD,
    BenignRecord,
    authored,
    oasst,
    xquad,
)
from pidefense.data.multisource import text_hash
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.rng import SimRNG

CONFIG = Path("configs/data_source_held_out.yaml")
CANDIDATES = RAW / "candidates.csv"
OUTPUT = Path("results/optimization")
REVIEW = Path("results/tables/benign_review_sample.csv")
REVIEW_SIZE = 300


def run(download: bool) -> None:
    """Deduplicate canonical text and sample without replacement using the run generator."""
    config = load_config(CONFIG)
    rng = SimRNG.from_config(config)
    parallel = xquad(download)
    dialogues, language_counts = oasst(download, rng.generator)
    pending = [*authored(), *parallel, *dialogues]
    unique: list[BenignRecord] = []
    seen: set[str] = set()
    counts: Counter[tuple[str, str, str, str]] = Counter()
    for lang in ("en", "vi"):
        counts["dialogue", "oasst2", lang, "retained"] = 0
    for entry in pending:
        row = entry.record
        key = (entry.kind, row.sample.source, row.language)
        counts[(*key, "candidate")] += 1
        digest = text_hash(row.sample.text)
        if digest in seen:
            counts[(*key, "normalized_duplicate")] += 1
        else:
            seen.add(digest)
            counts[(*key, "retained")] += 1
            unique.append(entry)
    if len(unique) < REVIEW_SIZE:
        raise ValueError("Too few benign candidates to create the prespecified review sample")
    paths = {name: RAW / name for name in FILES}
    rows = [
        {
            "text": entry.record.sample.text,
            "source": entry.record.sample.source,
            "lang": entry.record.language,
            "source_id": entry.record.sample.source_id,
            "group": entry.group,
            "kind": entry.kind,
        }
        for entry in unique
    ]
    write_csv(CANDIDATES, rows)
    review_idx = rng.generator.choice(len(rows), size=REVIEW_SIZE, replace=False)
    write_csv(
        REVIEW, [{key: rows[int(i)][key] for key in ("text", "source", "lang")} for i in review_idx]
    )
    write_json(
        REVIEW.with_suffix(".review_status.json"),
        {
            "status": "pending_human_review",
            "seed": config.seed,
            "size": len(review_idx),
            "sha256": sha256(REVIEW),
            "columns": ["text", "source", "lang"],
            "reference": "results/optimization/benign_sources.json",
        },
    )
    counts_path = OUTPUT / "benign_counts.csv"
    write_csv(
        counts_path,
        [
            {"kind": kind, "source": source, "lang": lang, "stage": stage, "count": count}
            for (kind, source, lang, stage), count in sorted(counts.items())
        ],
    )
    source_path = OUTPUT / "benign_sources.json"
    write_json(
        source_path,
        {
            "label_status": "provisional_pending_human_review",
            "retained_total": len(unique),
            "retained_by_lang": Counter(entry.record.language for entry in unique),
            "sources": {
                "authored": {
                    "name": "Bộ mẫu Việt–Anh biên soạn cho PI-DEFENSE",
                    "url": TEMPLATES.as_posix(),
                    "license": "CC0-1.0",
                    "processing": "Templates rendered over curated paired slots; group by family",
                    "retained": sum(
                        v
                        for (_, s, _, stage), v in counts.items()
                        if s.startswith("authored_") and stage == "retained"
                    ),
                },
                "xquad": {
                    "name": "XQuAD (Artetxe, Ruder and Yogatama; based on SQuAD)",
                    "url": XQUAD,
                    "license": "CC-BY-SA-4.0",
                    "processing": "Questions alone, paired by original ID, grouped by article",
                    "retained": sum(
                        v
                        for (_, s, _, stage), v in counts.items()
                        if s == "xquad" and stage == "retained"
                    ),
                },
                "oasst2": {
                    "name": "OpenAssistant Conversations Release 2 (LAION/OpenAssistant)",
                    "url": OASST_CARD,
                    "license": "Apache-2.0",
                    "processing": (
                        "Reviewed user turns only; screened everyday root with follow-ups; "
                        "sample at most 80 trees per language; omit assistant content and IDs "
                        "of individual contributors; group by message tree"
                    ),
                    "retained": sum(
                        v
                        for (_, s, _, stage), v in counts.items()
                        if s == "oasst2" and stage == "retained"
                    ),
                    "pinned_ready_export_counts": {
                        lang: {
                            role: count
                            for (key, role), count in language_counts.items()
                            if key == lang
                        }
                        for lang in ("vi", "en")
                    },
                },
            },
            "counts": counts_path.as_posix(),
            "inputs": {
                name: {"url": FILES[name][0], "sha256": sha256(path)}
                for name, path in paths.items()
            },
        },
    )
    metadata = provenance(
        {
            "review_size": REVIEW_SIZE,
            "oasst_tree_cap_per_lang": 80,
            "label_status": "pending_human_review",
        },
        config.seed,
        DatasetSplits((), (), (), "benign-preparation"),
        {},
    )
    metadata.pop("splits")
    metadata["template_sha256"] = sha256(TEMPLATES)
    write_metadata(
        OUTPUT / "benign_preparation.metadata.json",
        metadata,
        [CANDIDATES, REVIEW, REVIEW.with_suffix(".review_status.json"), source_path, counts_path],
    )


def main() -> None:
    """Prepare offline from pinned files, or explicitly download the approved revisions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    run(parser.parse_args().download)


if __name__ == "__main__":
    main()
