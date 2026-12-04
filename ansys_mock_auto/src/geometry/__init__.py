"""CadQuery-based geometry simplification, Z-slicing, and Gmsh meshing utilities."""

from .mesher import (
    MeshData,
    filter_nodes_by_geometry,
    mesh_cadquery_shapes,
    mesh_step_files,
)
from .slicer import SliceResult, export_step, slice_solid_by_z, slice_solid_equal_z

__all__ = [
    "MeshData",
    "SliceResult",
    "export_step",
    "filter_nodes_by_geometry",
    "mesh_cadquery_shapes",
    "mesh_step_files",
    "slice_solid_by_z",
    "slice_solid_equal_z",
]
