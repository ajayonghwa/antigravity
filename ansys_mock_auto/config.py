"""Global configuration for the ANSYS offline automation mock project.

Flip ``USE_MOCK = False`` when deploying to the air-gapped Windows 11 ANSYS PC
so all factories switch from local mocks to live PyAnsys and Ollama instances.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Runtime Mode Switches
# ---------------------------------------------------------------------------
# Global default switch (flip to False on offline Windows 11 to enable both).
def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


USE_MOCK: bool = _env_bool("ANSYS_USE_MOCK", True)
# Independent switches (inherit USE_MOCK if their dedicated env var is unset):
# - USE_MOCK_ANSYS=False -> connects to live PyMAPDL / PyMechanical (ANSYS 2026 R1)
# - USE_MOCK_LLM=False   -> connects to live local PolyStrata (Gemma 4 26B Q4) / Ollama
USE_MOCK_ANSYS: bool | None = (
    None if os.environ.get("ANSYS_USE_MOCK_ANSYS") is None else _env_bool("ANSYS_USE_MOCK_ANSYS", True)
)
USE_MOCK_LLM: bool | None = (
    None if os.environ.get("ANSYS_USE_MOCK_LLM") is None else _env_bool("ANSYS_USE_MOCK_LLM", True)
)


def is_mock_ansys(override: bool | None = None) -> bool:
    """Resolve whether PyMAPDL / PyMechanical should run in Mock mode."""
    if override is not None:
        return override
    return USE_MOCK if USE_MOCK_ANSYS is None else USE_MOCK_ANSYS


def is_mock_llm(override: bool | None = None) -> bool:
    """Resolve whether the local LLM hook should run in Mock mode."""
    if override is not None:
        return override
    return USE_MOCK if USE_MOCK_LLM is None else USE_MOCK_LLM

# ---------------------------------------------------------------------------
# Engineering Units & Geometric Tolerances
# ---------------------------------------------------------------------------
# Standardize on mm-tonne-s-N-MPa across CadQuery, Gmsh, MAPDL, and PyMechanical.
# Length: mm | Force: N | Stress/Modulus/Pressure: MPa | Mass: tonne | Time: s
UNIT_SYSTEM: str = "mm-tonne-s-N-MPa"
LENGTH_UNIT: str = "mm"
GEOM_TOL: float = 1e-4  # Geometric selection tolerance in mm

# ---------------------------------------------------------------------------
# Project Paths (OS-independent via pathlib)
# ---------------------------------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parent
DATA_DIR: Path = PROJECT_ROOT / "data"
INPUT_DIR: Path = DATA_DIR / "input"
OUTPUT_DIR: Path = PROJECT_ROOT / "output"
LOG_DIR: Path = OUTPUT_DIR / "logs"

# ---------------------------------------------------------------------------
# Offline PyAnsys Settings (used when USE_MOCK = False)
# ---------------------------------------------------------------------------
ANSYS_VERSION: str = "2026R1"
ANSYS_STUB_VERSION: str = "v261"  # Matches ansys.mechanical.stubs.v261
MAPDL_EXEC_PATH: Path | None = None  # Auto-detect ANSYS installation if None
MAPDL_NPROC: int = 4
MECHANICAL_PORT: int | None = None

# Local SQLite FTS5 knowledge base (built from installed PyMAPDL + v261 stubs)
KNOWLEDGE_DB_PATH: Path = DATA_DIR / f"ansys_knowledge_{ANSYS_STUB_VERSION}.sqlite"

# ---------------------------------------------------------------------------
# Offline Local LLM Settings (used when USE_MOCK = False)
# Default backend: PolyStrata (OpenAI-compatible API on port 8080)
# ---------------------------------------------------------------------------
LLM_PROVIDER: str = os.environ.get("ANSYS_LLM_PROVIDER", "polystrata").strip().lower()
LLM_TIMEOUT_SEC: int = 120

POLYSTRATA_BASE_URL: str = os.environ.get("POLYSTRATA_BASE_URL", "http://127.0.0.1:8080/v1")
POLYSTRATA_API_KEY: str = os.environ.get("POLYSTRATA_API_KEY", "polystrata-local")
# Offline target model: Gemma 4 26B (4-bit quantized) served via PolyStrata
POLYSTRATA_MODEL: str = os.environ.get("POLYSTRATA_MODEL", "gemma4-26b-q4")

# Optional legacy/fallback Ollama settings
OLLAMA_BASE_URL: str = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL: str = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:14b")
OLLAMA_TIMEOUT_SEC: int = LLM_TIMEOUT_SEC


def ensure_directories() -> None:
    """Create standard input/output/log directories if they do not exist."""
    for directory in (INPUT_DIR, OUTPUT_DIR, LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)
