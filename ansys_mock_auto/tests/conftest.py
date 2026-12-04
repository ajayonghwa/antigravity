"""Pytest configuration for headless macOS Apple Silicon testing."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Prevent macOS GUI window hangs during headless PyVista operations
os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

# Ensure project root is importable regardless of pytest invocation directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
