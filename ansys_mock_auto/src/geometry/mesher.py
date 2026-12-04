"""CadQuery-to-Gmsh meshing bridge with conformal multi-body support.

Converts CadQuery shapes/slices or STEP files into 3D tetrahedral meshes using
``python-gmsh`` in mm units, returning structured ``MeshData`` ready to load
into ``MockMAPDL``, ``MockMechanical``, and the PyVista visual inspector.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import cadquery as cq

from config import GEOM_TOL
from .slicer import SliceResult, export_step


@dataclass
class MeshData:
    """In-memory representation of a generated FE mesh (coordinates in mm)."""

    nodes: dict[int, tuple[float, float, float]]
    elements: dict[int, tuple[int, ...]]
    element_types: dict[int, str] = field(default_factory=dict)
    mesh_path: Path | None = None

    @property
    def num_nodes(self) -> int:
        return len(self.nodes)

    @property
    def num_elements(self) -> int:
        return len(self.elements)

    def bbox(self) -> tuple[float, float, float, float, float, float]:
        """Return (xmin, xmax, ymin, ymax, zmin, zmax) across all mesh nodes."""
        if not self.nodes:
            raise ValueError("MeshData contains no nodes.")
        xs = [c[0] for c in self.nodes.values()]
        ys = [c[1] for c in self.nodes.values()]
        zs = [c[2] for c in self.nodes.values()]
        return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


# Gmsh element type code -> canonical element family name
_GMSH_ELEM_TYPE_MAP: dict[int, str] = {
    2: "triangle",
    3: "quad",
    4: "tetra",
    5: "hexahedron",
    6: "wedge",
    7: "pyramid",
    9: "triangle6",
    11: "tetra10",
}

_VOLUME_ELEM_CODES = {4, 5, 6, 7, 11}


def _normalize_shapes(
    targets: cq.Workplane | cq.Shape | SliceResult | Sequence[cq.Workplane | cq.Shape | SliceResult],
) -> list[cq.Shape]:
    if isinstance(targets, (cq.Workplane, cq.Shape, SliceResult)):
        items = [targets]
    else:
        items = list(targets)

    shapes: list[cq.Shape] = []
    for item in items:
        if isinstance(item, SliceResult):
            shapes.append(item.solid)
        elif isinstance(item, cq.Workplane):
            val = item.val()
            if not isinstance(val, cq.Shape):
                raise TypeError(f"Workplane does not hold a valid Shape: {type(val)!r}")
            shapes.append(val)
        elif isinstance(item, cq.Shape):
            shapes.append(item)
        else:
            raise TypeError(f"Unsupported geometry type for meshing: {type(item)!r}")
    if not shapes:
        raise ValueError("At least one geometry shape is required for meshing.")
    return shapes


def mesh_step_files(
    step_paths: Path | str | Sequence[Path | str],
    mesh_size_min: float = 2.0,
    mesh_size_max: float = 10.0,
    conformal: bool = True,
    dim: int = 3,
    output_msh_path: Path | str | None = None,
    verbosity: int = 0,
) -> MeshData:
    """Import one or more STEP files into Gmsh, mesh them, and return ``MeshData``.

    Parameters
    ----------
    step_paths:
        Single STEP path or sequence of STEP paths (mm units).
    mesh_size_min, mesh_size_max:
        Characteristic element size bounds in mm.
    conformal:
        When True and multiple 3D volumes are imported, runs
        ``gmsh.model.occ.fragment`` so shared interfaces have conformal nodes.
    dim:
        Target mesh dimension (3 for volume solids, 2 for surfaces).
    output_msh_path:
        Optional path to persist the ``.msh`` file for external inspection.
    verbosity:
        Gmsh console verbosity (0 = silent).
    """
    paths = [Path(step_paths)] if isinstance(step_paths, (str, Path)) else [Path(p) for p in step_paths]
    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"STEP file not found: {p}")

    import gmsh

    did_init = False
    if not gmsh.isInitialized():
        gmsh.initialize()
        did_init = True

    try:
        gmsh.option.setNumber("General.Terminal", 1 if verbosity > 0 else 0)
        gmsh.option.setNumber("General.Verbosity", verbosity)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", float(mesh_size_min))
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", float(mesh_size_max))

        gmsh.model.add("ansys_mock_mesh")

        imported_volumes: list[tuple[int, int]] = []
        for path in paths:
            entities = gmsh.model.occ.importShapes(str(path))
            imported_volumes.extend([e for e in entities if e[0] == 3])

        if conformal and len(imported_volumes) > 1:
            gmsh.model.occ.fragment(imported_volumes[:1], imported_volumes[1:])

        gmsh.model.occ.synchronize()
        gmsh.model.mesh.generate(dim)

        # Extract node coordinates (mm)
        node_tags, flat_coords, _ = gmsh.model.mesh.getNodes()
        nodes: dict[int, tuple[float, float, float]] = {}
        for idx, tag in enumerate(node_tags):
            base = idx * 3
            nodes[int(tag)] = (
                float(flat_coords[base]),
                float(flat_coords[base + 1]),
                float(flat_coords[base + 2]),
            )

        # Extract target-dimension elements
        elem_types_raw, elem_tags_list, elem_node_tags_list = gmsh.model.mesh.getElements(dim)
        elements: dict[int, tuple[int, ...]] = {}
        element_types: dict[int, str] = {}
        for etype_code, etags, enodes in zip(
            elem_types_raw, elem_tags_list, elem_node_tags_list
        ):
            code = int(etype_code)
            if dim == 3 and code not in _VOLUME_ELEM_CODES:
                continue
            _, _, _, num_nodes_per_elem, _, _ = gmsh.model.mesh.getElementProperties(code)
            etype_name = _GMSH_ELEM_TYPE_MAP.get(code, f"gmsh_{code}")
            for i, etag in enumerate(etags):
                start = i * num_nodes_per_elem
                conn = tuple(int(n) for n in enodes[start : start + num_nodes_per_elem])
                eid = int(etag)
                elements[eid] = conn
                element_types[eid] = etype_name

        saved_path: Path | None = None
        if output_msh_path is not None:
            saved_path = Path(output_msh_path)
            saved_path.parent.mkdir(parents=True, exist_ok=True)
            gmsh.write(str(saved_path))

        if not nodes or not elements:
            raise RuntimeError(
                f"Gmsh produced an empty mesh (nodes={len(nodes)}, elements={len(elements)})."
            )

        return MeshData(
            nodes=nodes,
            elements=elements,
            element_types=element_types,
            mesh_path=saved_path,
        )
    finally:
        if gmsh.isInitialized():
            gmsh.clear()
        if did_init and gmsh.isInitialized():
            gmsh.finalize()


def mesh_cadquery_shapes(
    targets: cq.Workplane | cq.Shape | SliceResult | Sequence[cq.Workplane | cq.Shape | SliceResult],
    mesh_size_min: float = 2.0,
    mesh_size_max: float = 10.0,
    conformal: bool = True,
    dim: int = 3,
    output_msh_path: Path | str | None = None,
    verbosity: int = 0,
) -> MeshData:
    """Export CadQuery shape(s) or ``SliceResult`` list to temporary STEP and mesh via Gmsh."""
    shapes = _normalize_shapes(targets)
    with tempfile.TemporaryDirectory(prefix="ansys_mock_step_") as tmpdir:
        tmp_root = Path(tmpdir)
        step_files: list[Path] = []
        for idx, shape in enumerate(shapes):
            step_path = export_step(shape, tmp_root / f"part_{idx}.step")
            step_files.append(step_path)

        return mesh_step_files(
            step_paths=step_files,
            mesh_size_min=mesh_size_min,
            mesh_size_max=mesh_size_max,
            conformal=conformal,
            dim=dim,
            output_msh_path=output_msh_path,
            verbosity=verbosity,
        )


def filter_nodes_by_geometry(
    mesh: MeshData,
    *,
    x_range: tuple[float, float] | None = None,
    y_range: tuple[float, float] | None = None,
    z_range: tuple[float, float] | None = None,
    tol: float = GEOM_TOL,
) -> set[int]:
    """Select node IDs in ``MeshData`` using axis-aligned coordinate bounds (mm)."""
    matched: set[int] = set()
    for nid, (x, y, z) in mesh.nodes.items():
        if x_range is not None and not (min(x_range) - tol <= x <= max(x_range) + tol):
            continue
        if y_range is not None and not (min(y_range) - tol <= y <= max(y_range) + tol):
            continue
        if z_range is not None and not (min(z_range) - tol <= z <= max(z_range) + tol):
            continue
        matched.add(nid)
    return matched
