"""ARPES cut/map file interchange."""
from pathlib import Path
import sys

# Legacy manual installs only. Isolated and packaged runs use their own libraries.
_local = Path(__file__).resolve().parents[1] / ".deps"
if sys.prefix == sys.base_prefix and not getattr(sys, "frozen", False) and _local.is_dir():
    sys.path.append(str(_local))

from .converter import convert, read
from .model import Spectrum

__all__ = ["convert", "read", "Spectrum"]
