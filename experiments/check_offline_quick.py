"""Run integrated quick behind blocked network transports; retain only sanitized evidence."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from time import perf_counter

from extended_common import write_json
from extended_report import derived_metadata

from pidefense.provenance import write_metadata

OFFLINE = """
import runpy, socket, sys, urllib.request
def refuse(*args, **kwargs):
    raise RuntimeError("Offline quick attempted a network request")
socket.create_connection = refuse
urllib.request.OpenerDirector.open = refuse
try:
    import requests, urllib3.util.connection
    requests.Session.request = refuse
    urllib3.util.connection.create_connection = refuse
except ImportError:
    pass
try:
    import httpx
    httpx.HTTPTransport.handle_request = refuse
except ImportError:
    pass
sys.argv = ["experiments/run_all.py", "--quick", "--output-dir", sys.argv[1],
            "--report", sys.argv[1] + "/report.md"]
sys.path.insert(0, "experiments")
runpy.run_path("experiments/run_all.py", run_name="__main__")
"""


def run(output_root: Path, tag: str) -> int:
    """Check offline runtime including absent extras without preserving captured test text."""
    if tag not in ("classical", "service"):
        raise ValueError("Choose a predefined verification environment tag")
    started = perf_counter()
    completed = subprocess.run(
        [sys.executable, "-c", OFFLINE, str(output_root)],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        env={
            **os.environ,
            "HF_HUB_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        },
    )
    manifest = output_root / "tables/run_all_quick.json"
    value = json.loads(manifest.read_text()) if manifest.exists() else {}
    bad = [
        Path(p).name
        for p, digest in value.get("artifact_sha256", {}).items()
        if not Path(p).exists() or hashlib.sha256(Path(p).read_bytes()).hexdigest() != digest
    ]
    data_path = output_root / "tables/report_data.json"
    if data_path.exists():
        report_data = json.loads(data_path.read_text(encoding="utf-8"))
        for relative, entry in report_data["inputs"].items():
            path = output_root / relative
            if (
                not path.exists()
                or hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]
            ):
                bad.append(path.name)
    exit_code = completed.returncode or (1 if bad else 0)
    record = {
        "exit_code": exit_code,
        "manifest_and_report_mismatches": bad,
        "captured_output_sha256": hashlib.sha256(
            (completed.stdout + completed.stderr).encode()
        ).hexdigest(),
        "seconds": perf_counter() - started,
        "network": "HTTP/requests/urllib3 transports blocked; HF offline enforced",
        "optional_installed": {
            name: find_spec(name) is not None for name in ("torch", "transformers", "fastapi")
        },
        "manifest": str(manifest),
        "stages": value.get("stages", []),
    }
    target = Path("results/tables") / f"m15_{tag}_offline_check.json"
    write_json(target, record)
    write_metadata(target.with_suffix(".metadata.json"), derived_metadata([manifest]), [target])
    print(f"Offline quick ({tag}): {'PASS' if exit_code == 0 else 'FAIL'}")
    return exit_code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("results/classical_quick"))
    parser.add_argument("--tag", choices=("classical", "service"), default="classical")
    args = parser.parse_args()
    raise SystemExit(run(args.output_root, args.tag))
