"""PyVista 3D visual inspector for verifying geometric node/component selections.

Renders the full mesh in neutral translucent gray and highlights selected nodes
or named components (e.g. ``BASE_FIX``, ``TOP_LOAD``) in distinct colors to a
headless PNG snapshot so geometric selection rules can be verified visually on
macOS without a live ANSYS license.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pyvista as pv

from src.geometry.mesher import MeshData

# Map canonical element names to VTK cell type constants
_VTK_CELL_TYPE_MAP: dict[str, int] = {
    "triangle": pv.CellType.TRIANGLE,
    "quad": pv.CellType.QUAD,
    "tetra": pv.CellType.TETRA,
    "hexahedron": pv.CellType.HEXAHEDRON,
    "wedge": pv.CellType.WEDGE,
    "pyramid": pv.CellType.PYRAMID,
    "triangle6": pv.CellType.QUADRATIC_TRIANGLE,
    "tetra10": pv.CellType.QUADRATIC_TETRA,
}

_PALETTE = [
    "#e63946",  # vivid red
    "#1d70b8",  # strong blue
    "#2a9d8f",  # teal green
    "#f4a261",  # orange
    "#9b5de5",  # purple
    "#e9c46a",  # yellow
]


@dataclass(frozen=True)
class SelectionSummary:
    """Numeric summary of a highlighted node selection for test assertions."""

    label: str
    node_count: int
    total_nodes: int
    ratio: float
    bbox: tuple[float, float, float, float, float, float] | None


def summarize_node_selection(
    nodes: Mapping[int, tuple[float, float, float]],
    selected_ids: Sequence[int] | set[int],
    label: str = "SELECTED",
) -> SelectionSummary:
    """Compute count, fraction, and bounding box of a node selection."""
    valid_coords = [nodes[nid] for nid in selected_ids if nid in nodes]
    total = len(nodes)
    count = len(valid_coords)
    ratio = (count / total) if total > 0 else 0.0
    if not valid_coords:
        return SelectionSummary(
            label=label, node_count=0, total_nodes=total, ratio=0.0, bbox=None
        )
    xs = [c[0] for c in valid_coords]
    ys = [c[1] for c in valid_coords]
    zs = [c[2] for c in valid_coords]
    return SelectionSummary(
        label=label,
        node_count=count,
        total_nodes=total,
        ratio=ratio,
        bbox=(min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)),
    )


def _extract_mesh_tables(
    source: MeshData | Any,
) -> tuple[
    dict[int, tuple[float, float, float]],
    dict[int, tuple[int, ...]],
    dict[int, str],
]:
    if isinstance(source, MeshData):
        return source.nodes, source.elements, source.element_types
    # Support MockMAPDL or compatible objects exposing .nodes / .elements
    nodes = dict(source.nodes)
    elements = dict(source.elements)
    element_types = dict(getattr(source, "element_types", {}))
    return nodes, elements, element_types


def mesh_to_pyvista(source: MeshData | Any) -> pv.UnstructuredGrid:
    """Convert ``MeshData`` or ``MockMAPDL`` tables into a ``pyvista.UnstructuredGrid``."""
    nodes, elements, element_types = _extract_mesh_tables(source)
    if not nodes:
        raise ValueError("Cannot build PyVista grid: no nodes available.")

    sorted_nids = sorted(nodes.keys())
    nid_to_idx = {nid: idx for idx, nid in enumerate(sorted_nids)}
    points = np.array([nodes[nid] for nid in sorted_nids], dtype=float)

    cells: list[int] = []
    cell_types: list[int] = []
    for eid, conn in elements.items():
        if not all(n in nid_to_idx for n in conn):
            continue
        etype_name = element_types.get(eid)
        if etype_name is None:
            # Infer basic cell type by node count when not specified
            if len(conn) == 4:
                etype_name = "tetra"
            elif len(conn) == 8:
                etype_name = "hexahedron"
            elif len(conn) == 3:
                etype_name = "triangle"
            elif len(conn) == 6:
                etype_name = "wedge"
            else:
                continue
        vtk_type = _VTK_CELL_TYPE_MAP.get(etype_name)
        if vtk_type is None:
            continue
        cells.append(len(conn))
        cells.extend(nid_to_idx[n] for n in conn)
        cell_types.append(vtk_type)

    if not cell_types:
        # Fallback: point-cloud UnstructuredGrid of vertices
        verts = np.column_stack([np.ones(len(points), dtype=int), np.arange(len(points))])
        return pv.UnstructuredGrid(
            verts.ravel(),
            np.full(len(points), pv.CellType.VERTEX, dtype=np.uint8),
            points,
        )

    return pv.UnstructuredGrid(
        np.array(cells, dtype=np.int64),
        np.array(cell_types, dtype=np.uint8),
        points,
    )


def render_selection_snapshot(
    source: MeshData | Any,
    output_path: Path | str,
    *,
    highlights: Mapping[str, Sequence[int] | set[int]] | None = None,
    title: str = "ANSYS Mock Selection Verification (mm)",
    window_size: tuple[int, int] = (1200, 900),
    point_size: float = 12.0,
    off_screen: bool = True,
) -> tuple[Path, list[SelectionSummary]]:
    """Render mesh + highlighted node groups to a PNG image and return summaries.

    If ``highlights`` is omitted and ``source`` is a ``MockMAPDL`` instance:
    - All defined NODE components (``CM``) are highlighted automatically;
    - Otherwise ``source.selected_nodes`` is highlighted.
    """
    if off_screen:
        os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

    nodes, _, _ = _extract_mesh_tables(source)
    grid = mesh_to_pyvista(source)

    resolved_highlights: dict[str, set[int]] = {}
    if highlights is not None:
        for label, ids in highlights.items():
            resolved_highlights[label] = set(ids)
    else:
        comps = getattr(source, "components", None)
        if isinstance(comps, dict) and comps:
            for cname, (etype, ids) in comps.items():
                if etype == "NODE":
                    resolved_highlights[cname] = set(ids)
        if not resolved_highlights and hasattr(source, "selected_nodes"):
            resolved_highlights["SELECTED_NODES"] = set(source.selected_nodes)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(off_screen=off_screen, window_size=window_size)
    plotter.set_background("white")
    plotter.add_mesh(
        grid,
        color="#d0d7de",
        opacity=0.35,
        show_edges=True,
        edge_color="#6e7781",
        line_width=0.6,
        label="Mesh",
    )

    summaries: list[SelectionSummary] = []
    for idx, (label, ids) in enumerate(resolved_highlights.items()):
        summary = summarize_node_selection(nodes, ids, label=label)
        summaries.append(summary)
        if summary.node_count == 0:
            continue
        pts = np.array([nodes[nid] for nid in sorted(ids) if nid in nodes], dtype=float)
        color = _PALETTE[idx % len(_PALETTE)]
        plotter.add_points(
            pv.PolyData(pts),
            color=color,
            point_size=point_size,
            render_points_as_spheres=True,
            label=f"{label} ({summary.node_count} nodes)",
        )

    plotter.add_title(title, font_size=12, color="black")
    plotter.add_axes()
    plotter.add_legend(loc="lower right", bcolor=(0.97, 0.97, 0.97), border=True)
    plotter.view_isometric()
    plotter.show(screenshot=str(out), auto_close=True)

    return out, summaries
