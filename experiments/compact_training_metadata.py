"""Deduplicate repeated split manifests without changing any training measurements."""

import json
from pathlib import Path

from extended_common import write_json

from pidefense.provenance import sha256, write_metadata


def main() -> None:
    """Replace repeated ID/hash arrays with a checked adjacent shared JSON reference."""
    for path in sorted(Path("results/tables").glob("m10_*_training_log_*.metadata.json")):
        metadata = json.loads(path.read_text(encoding="utf-8"))
        if "splits" not in metadata:
            continue
        protocol = metadata["config"]["data"]["split_strategy"]
        scope = metadata["compute_budget"]["scope"]
        target = path.parent / f"m10_{protocol}_split_members_{scope}.json"
        value = {"split_digest": metadata["split_digest"], "splits": metadata["splits"]}
        if target.exists():
            if json.loads(target.read_text(encoding="utf-8")) != value:
                raise ValueError("Shared split manifest differs; do not overwrite another run")
        else:
            write_json(target, value)
            shared = {
                key: metadata[key]
                for key in (
                    "seed",
                    "git_commit",
                    "git_dirty",
                    "versions",
                    "sources",
                    "source_sha256",
                )
            }
            shared["config"] = {"data": metadata["config"]["data"], "scope": scope}
            shared["compaction_script_sha256"] = sha256(Path(__file__))
            write_metadata(target.with_suffix(".metadata.json"), shared, [target])
        original_hash = sha256(path)
        metadata.pop("splits")
        metadata["split_members_reference"] = {"path": str(target), "sha256": sha256(target)}
        metadata["compaction"] = {
            "original_metadata_sha256": original_hash,
            "script_sha256": sha256(Path(__file__)),
        }
        write_json(path, metadata)
    print("Training metadata split references verified and compacted")


if __name__ == "__main__":
    main()
