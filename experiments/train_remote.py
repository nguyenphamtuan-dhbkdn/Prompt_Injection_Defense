"""Colab/Kaggle entry point for the same pinned M10/M9 training protocol."""

import os

# Set before lazy torch import; GPU determinism still depends on hardware/version.
os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")

from train_models import main  # noqa: E402

if __name__ == "__main__":
    main()
