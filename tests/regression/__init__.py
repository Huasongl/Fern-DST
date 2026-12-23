"""Synthetic replays shared by the production, hunting and camp tests."""
import sys
from pathlib import Path

fern = Path(__file__).resolve().parents[2] / "Fern-DST" / "python"
for folder in (fern, fern / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
