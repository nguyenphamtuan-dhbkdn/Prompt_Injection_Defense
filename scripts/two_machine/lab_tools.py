"""Verify metadata-only project health and validate target manifests without printing secrets."""

import argparse
import json
import os
import re
from pathlib import Path

from pidefense.attacker.client import LabClient, lab_url


def main() -> None:
    """Reject foreign URLs/keys; health uses the redirect-free, proxy-free project client."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("health", "validate"))
    parser.add_argument("--targets", type=Path, required=True)
    args = parser.parse_args()
    try:
        targets = json.loads(args.targets.read_text(encoding="utf-8-sig"))
        allowed = {
            "tag",
            "url",
            "token_env",
            "gray_box",
            "topology",
            "topology_status",
            "backend",
            "backend_digest",
            "middleware",
            "output_filter",
            "rate_limit",
            "service_config_sha256",
            "checkpoint_metadata_sha256",
            "b_preflight_ram",
        }
        if not isinstance(targets, list) or not targets:
            raise ValueError("Empty target list")
        for target in targets:
            if set(target) - allowed or target.get("token_env") != "PIDEFENSE_LAB_TOKEN":
                raise ValueError("Unexpected target keys or token source")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", target["tag"]):
                raise ValueError("Invalid tag")
            lab_url(target["url"])
            if args.action == "health":
                health = LabClient(
                    target["url"], os.environ.get("PIDEFENSE_LAB_TOKEN", "")
                ).health()
                if (
                    health.get("project") != "pidefense-lab"
                    or health.get("backend_ready") is not True
                ):
                    raise ValueError("Project/backend not verified")
        print(
            "Project/backend verified" if args.action == "health" else "Target manifest validated"
        )
    except (OSError, ValueError, KeyError, TypeError):
        parser.exit(1, "Lab metadata check failed; no payload sent\n")


if __name__ == "__main__":
    main()
