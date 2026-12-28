"""Hezardastan: a small Persian text-to-speech system trained on one Mac."""
import sys
from pathlib import Path

_VENDOR = str(Path(__file__).resolve().parent.parent / "vendor")
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)
