"""PyVista-based 3D visual verification utilities for FE meshes and selections."""

from .inspector import (
    SelectionSummary,
    mesh_to_pyvista,
    render_selection_snapshot,
    summarize_node_selection,
)

__all__ = [
    "SelectionSummary",
    "mesh_to_pyvista",
    "render_selection_snapshot",
    "summarize_node_selection",
]
