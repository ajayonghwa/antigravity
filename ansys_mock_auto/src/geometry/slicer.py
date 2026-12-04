"""Geometry simplification and Z-elevation slicing built on CadQuery.

All geometry queries use bounding boxes and coordinate intervals rather than
hardcoded topological Face/Edge IDs so logic stays portable to offline ANSYS.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cadquery as cq

from config import GEOM_TOL


@dataclass(frozen=True)
class SliceResult:
    """Represents a single Z-sliced solid segment with geometric metadata."""

    index: int
    z_min: float
    z_max: float
    solid: cq.Shape
    volume: float
    bbox: tuple[float, float, float, float, float, float]


def _extract_shape(target: cq.Workplane | cq.Shape) -> cq.Shape:
    """Extract the underlying CadQuery Shape from a Workplane or Shape."""
    if isinstance(target, cq.Workplane):
        shape = target.val()
        if not isinstance(shape, cq.Shape):
            raise TypeError(f"Workplane does not contain a valid Shape: {type(shape)!r}")
        return shape
    if isinstance(target, cq.Shape):
        return target
    raise TypeError(f"Expected cq.Workplane or cq.Shape, got {type(target)!r}")


def slice_solid_by_z(
    target: cq.Workplane | cq.Shape,
    z_planes: Sequence[float],
    tol: float = GEOM_TOL,
) -> list[SliceResult]:
    """Slice a 3D solid along specified Z-elevation planes (units: mm).

    Uses oversized geometric bounding-box slabs intersected with the input solid
    to avoid relying on brittle topological face indices.
    """
    shape = _extract_shape(target)
    bb = shape.BoundingBox()

    margin = max(bb.xlen, bb.ylen, 1.0) * 0.5 + 10.0
    slab_xlen = bb.xlen + 2.0 * margin
    slab_ylen = bb.ylen + 2.0 * margin
    cx = 0.5 * (bb.xmin + bb.xmax)
    cy = 0.5 * (bb.ymin + bb.ymax)

    valid_cuts = sorted(
        {float(z) for z in z_planes if (bb.zmin + tol) < float(z) < (bb.zmax - tol)}
    )
    z_bounds = [bb.zmin, *valid_cuts, bb.zmax]

    results: list[SliceResult] = []
    for idx, (z0, z1) in enumerate(zip(z_bounds[:-1], z_bounds[1:])):
        height = z1 - z0
        if height <= tol:
            continue
        cz = 0.5 * (z0 + z1)
        slab = (
            cq.Workplane("XY")
            .transformed(offset=(cx, cy, cz))
            .box(slab_xlen, slab_ylen, height, centered=(True, True, True))
            .val()
        )
        piece = shape.intersect(slab)
        vol = float(piece.Volume())
        if vol <= tol**3:
            continue
        pbb = piece.BoundingBox()
        results.append(
            SliceResult(
                index=idx,
                z_min=z0,
                z_max=z1,
                solid=piece,
                volume=vol,
                bbox=(pbb.xmin, pbb.xmax, pbb.ymin, pbb.ymax, pbb.zmin, pbb.zmax),
            )
        )
    return results


def slice_solid_equal_z(
    target: cq.Workplane | cq.Shape,
    num_slices: int,
    tol: float = GEOM_TOL,
) -> list[SliceResult]:
    """Split a 3D solid into ``num_slices`` equal-height Z layers."""
    if num_slices < 1:
        raise ValueError("num_slices must be >= 1")
    shape = _extract_shape(target)
    if num_slices == 1:
        return slice_solid_by_z(shape, [], tol=tol)

    bb = shape.BoundingBox()
    step = (bb.zmax - bb.zmin) / num_slices
    z_planes = [bb.zmin + step * i for i in range(1, num_slices)]
    return slice_solid_by_z(shape, z_planes, tol=tol)


def export_step(target: cq.Workplane | cq.Shape, output_path: Path | str) -> Path:
    """Export a CadQuery Workplane or Shape to a STEP file (mm units)."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(_extract_shape(target), str(path))
    return path
