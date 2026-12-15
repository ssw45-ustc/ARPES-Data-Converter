"""ARPES cut/map file interchange."""
from pathlib import Path
import sys

# Optional project-local installation for the Windows launcher.
_local = Path(__file__).resolve().parents[1] / ".deps"
if _local.is_dir():
    sys.path.append(str(_local))

from .converter import convert, read
from .model import Spectrum

__all__ = ["convert", "read", "Spectrum"]
