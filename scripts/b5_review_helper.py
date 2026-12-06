"""PowerShell-friendly entry point; calculations live in experiments/b5_review.py."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "experiments/b5_review.py"), run_name="__main__"
    )
