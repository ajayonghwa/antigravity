"""Universal mathematical Sweepability & mesh-quality evaluator (no shape hardcoding).

Determines whether ANY 3D solid is directly sweepable for Hex/MultiZone meshing
by testing constant cross-section along candidate sweep axes, verifying that all
internal holes are parallel to the sweep axis, and checking for transverse
concave (reflex) edges and thin sliver geometry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .geometry_ops import (
    PlaneSpec,
    axis_label,
    canonicalize_normal,
    detect_concave_edges,
    detect_holes,
)


@dataclass(frozen=True)
class SweepabilityReport:
    """Objective sweep-meshability assessment of a 3D solid."""

    is_sweepable: bool
    sweep_axis: str | None
    score: float
    is_sliver: bool
    min_dim_mm: float
    volume_mm3: float
    bbox: tuple[float, float, float, float, float, float]
    concave_edge_count: int
    hole_count: int
    hole_axes: list[str]
    reasons: list[str]


def _candidate_sweep_axes(shape: cq.Shape) -> list[tuple[float, float, float]]:
    """Collect unique candidate sweep axes from planar face normals + global X/Y/Z."""
    axes: list[tuple[float, float, float]] = [
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() == GeomAbs_Plane:
            d = surf.Plane().Axis().Direction()
            cn = canonicalize_normal((d.X(), d.Y(), d.Z()))
            if not any(abs(sum(a * b for a, b in zip(cn, ex))) > 0.999 for ex in axes):
                axes.append(cn)
        exp.Next()
    return axes


def _cross_section_area_along_axis(
    shape: cq.Shape,
    axis: tuple[float, float, float],
    d_val: float,
    slab_thickness: float,
    box_size: float,
) -> float:
    """Measure cross-sectional area at coordinate ``d_val`` via thin-slab volume / thickness."""
    origin = (axis[0] * d_val, axis[1] * d_val, axis[2] * d_val)
    cq_plane = cq.Plane(origin=cq.Vector(*origin), normal=cq.Vector(*axis))
    slab = (
        cq.Workplane(cq_plane)
        .box(box_size, box_size, slab_thickness, centered=(True, True, True))
        .val()
    )
    inter = shape.intersect(slab)
    return float(inter.Volume()) / slab_thickness


def _axis_extent(shape: cq.Shape, axis: tuple[float, float, float]) -> tuple[float, float]:
    """Compute min/max projection of solid vertices along ``axis``."""
    verts = shape.Vertices()
    if not verts:
        bb = shape.BoundingBox()
        pts = [
            (x, y, z)
            for x in (bb.xmin, bb.xmax)
            for y in (bb.ymin, bb.ymax)
            for z in (bb.zmin, bb.zmax)
        ]
    else:
        pts = [(v.X, v.Y, v.Z) for v in verts]
    projs = [p[0] * axis[0] + p[1] * axis[1] + p[2] * axis[2] for p in pts]
    return min(projs), max(projs)


def evaluate_sweepability(
    target: cq.Workplane | cq.Shape,
    *,
    min_thickness_mm: float = 3.0,
    area_rel_tol: float = 0.02,
) -> SweepabilityReport:
    """Evaluate whether a solid can be cleanly swept into Hex elements along some axis."""
    shape = target.val() if isinstance(target, cq.Workplane) else target
    vol = float(shape.Volume())
    bb = shape.BoundingBox()
    dims = sorted([bb.xlen, bb.ylen, bb.zlen])
    min_dim = float(dims[0])
    max_dim = float(dims[2])
    bbox_vol = max(bb.xlen * bb.ylen * bb.zlen, 1e-12)
    diag = math.sqrt(bb.xlen**2 + bb.ylen**2 + bb.zlen**2)

    is_sliver = (
        min_dim < min_thickness_mm
        or (max_dim / max(min_dim, 1e-9)) > 80.0
        or (vol / bbox_vol) < 0.01
    )

    holes = detect_holes(shape)
    hole_axes = sorted({h.axis_name for h in holes})
    concave_edges = detect_concave_edges(shape)

    best_sweep_axis: str | None = None
    best_axis_score = 0.0
    reasons: list[str] = []

    if is_sliver:
        reasons.append(f"thin/sliver solid (min_dim={min_dim:.2f} mm < {min_thickness_mm} mm)")

    box_size = max(diag * 2.5, 50.0)
    for axis in _candidate_sweep_axes(shape):
        # 1) All internal cylindrical holes must be parallel to the candidate sweep axis
        holes_aligned = all(
            abs(sum(a * b for a, b in zip(h.axis, axis))) > 0.99 for h in holes
        )
        if not holes_aligned:
            continue

        # 2) All concave edges must be parallel to the sweep axis (transverse concave edge = step/boss!)
        transverse_concave = False
        for ce in concave_edges:
            n1 = np.array(ce.plane1.normal, dtype=float)
            n2 = np.array(ce.plane2.normal, dtype=float)
            edge_dir = np.cross(n1, n2)
            enorm = float(np.linalg.norm(edge_dir))
            if enorm > 1e-6:
                edge_dir /= enorm
                if abs(float(np.dot(edge_dir, np.array(axis, dtype=float)))) < 0.98:
                    transverse_concave = True
                    break
        if transverse_concave:
            continue

        d_min, d_max = _axis_extent(shape, axis)
        span = d_max - d_min
        if span <= 1e-3:
            continue

        # 3) Constant cross-section test at 15%, 50%, 85% along sweep axis
        slab_t = max(min(span * 0.02, 0.5), 0.05)
        samples = [
            _cross_section_area_along_axis(shape, axis, d_min + span * frac, slab_t, box_size)
            for frac in (0.15, 0.50, 0.85)
        ]
        avg_area = sum(samples) / len(samples)
        if avg_area <= 1e-6:
            continue
        max_dev = max(abs(a - avg_area) / avg_area for a in samples)
        expected_vol = avg_area * span
        vol_dev = abs(expected_vol - vol) / max(vol, 1e-12)

        if max_dev <= area_rel_tol and vol_dev <= area_rel_tol:
            axis_score = 100.0 - 50.0 * max(max_dev, vol_dev)
            if axis_score > best_axis_score:
                best_axis_score = axis_score
                best_sweep_axis = axis_label(axis)

    is_sweepable = (best_sweep_axis is not None) and (not is_sliver)

    if not is_sweepable:
        if len(hole_axes) > 1:
            reasons.append(f"multi-axis holes detected ({', '.join(hole_axes)})")
        if concave_edges:
            reasons.append(f"{len(concave_edges)} planar concave (reflex) edge(s) present")
        if best_sweep_axis is None and not reasons:
            reasons.append("non-constant cross-section along all candidate sweep axes")

    # Compute continuous 0..100 progress score so planner can rank partial improvements
    if is_sweepable:
        score = round(best_axis_score, 1)
    else:
        penalty = (
            min(len(concave_edges) * 12.0, 48.0)
            + (25.0 if len(hole_axes) > 1 else 0.0)
            + (30.0 if is_sliver else 0.0)
        )
        score = round(max(5.0, 70.0 - penalty), 1)

    return SweepabilityReport(
        is_sweepable=is_sweepable,
        sweep_axis=best_sweep_axis,
        score=score,
        is_sliver=is_sliver,
        min_dim_mm=round(min_dim, 3),
        volume_mm3=round(vol, 3),
        bbox=(
            round(bb.xmin, 3),
            round(bb.xmax, 3),
            round(bb.ymin, 3),
            round(bb.ymax, 3),
            round(bb.zmin, 3),
            round(bb.zmax, 3),
        ),
        concave_edge_count=len(concave_edges),
        hole_count=len(holes),
        hole_axes=hole_axes,
        reasons=reasons,
    )
