"""Shared installation anchors. Never derive a world path from the current working directory."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FERN_ROOT = PROJECT_ROOT / "Fern-DST"
FERN_PYTHON = FERN_ROOT / "python"
