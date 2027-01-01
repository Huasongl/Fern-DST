"""Shared installation anchors. Never derive a world path from the current working directory."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FERN_ROOT = PROJECT_ROOT / "Fern-DST"
FERN_PYTHON = FERN_ROOT / "python"


def runtime_root() -> Path:
    """Keep each checkout independent unless a lab supplies its own runtime."""
    return Path(os.environ.get("DST_BUDDY_HOME") or PROJECT_ROOT)


def role_state_dir() -> Path:
    return Path(os.environ.get("DST_BUDDY_STATE") or runtime_root() / "role_state")
