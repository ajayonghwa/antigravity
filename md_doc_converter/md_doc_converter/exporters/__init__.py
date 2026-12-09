"""Format exporters for DocumentIR -> HWPX, DOCX, and PPTX (lazy imports)."""

from __future__ import annotations

from typing import Any

__all__ = ["export_hwpx", "export_docx", "export_pptx"]


def __getattr__(name: str) -> Any:
    if name == "export_hwpx":
        from .hwpx_exporter import export_hwpx
        return export_hwpx
    if name == "export_docx":
        from .docx_exporter import export_docx
        return export_docx
    if name == "export_pptx":
        from .pptx_exporter import export_pptx
        return export_pptx
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
