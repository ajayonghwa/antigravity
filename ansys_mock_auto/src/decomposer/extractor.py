"""Universal cutting-plane candidate extractor & What-If lookahead digest for text-only LLMs.

Anti-over-segmentation (Parsimony) design:
- Distinguishes true hole damage (splitting a hole axially/obliquely) from valid
  transverse cross-section cuts perpendicular to a hole axis (|a . n| >= 0.99).
- Flags tiny fragments (volume ratio < ``min_volume_ratio``) and excess splits.
- Runs a lightweight bounded lookahead to estimate ``estimated_final_bodies`` so
  both text-only Gemma 4 26B Q4 and deterministic tests prefer the FEWEST cuts
  and FEWEST total sub-bodies needed to reach 100% sweepability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .evaluator import SweepabilityReport, evaluate_sweepability
from .geometry_ops import (
    HoleFeature,
    PlaneSpec,
    detect_concave_edges,
    detect_holes,
    split_solid_by_plane,
)


@dataclass(frozen=True)
class CutPlaneCandidate:
    """One exact cutting plane candidate enriched with What-If & parsimony metrics."""

    id: str
    plane: PlaneSpec
    source: str
    child_count: int
    creates_sliver: bool
    creates_tiny_fragment: bool
    min_child_volume_ratio: float
    min_child_thickness_mm: float
    damages_holes: list[str]
    transverse_cuts_holes: list[str]
    sweepable_children_count: int
    concave_edges_before: int
    concave_edges_after: int
    estimated_final_bodies: int
    avg_child_score: float

    def to_llm_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "axis": self.plane.axis_name,
            "offset_mm": round(self.plane.offset_d, 3),
            "normal": [round(c, 4) for c in self.plane.normal],
            "source": self.source,
            "child_count": self.child_count,
            "creates_sliver": self.creates_sliver,
            "creates_tiny_fragment": self.creates_tiny_fragment,
            "min_child_volume_ratio": round(self.min_child_volume_ratio, 3),
            "min_child_thickness_mm": round(self.min_child_thickness_mm, 2),
            "damages_holes": self.damages_holes,
            "transverse_cuts_holes": self.transverse_cuts_holes,
            "sweepable_children": self.sweepable_children_count,
            "concave_edges_before": self.concave_edges_before,
            "concave_edges_after": self.concave_edges_after,
            "estimated_final_bodies": self.estimated_final_bodies,
            "avg_child_score": round(self.avg_child_score, 1),
        }


@dataclass(frozen=True)
class SemanticGeometryDigest:
    """Compact, text-only LLM representation of a solid and its exact cut candidates."""

    body_id: str
    sweepability: SweepabilityReport
    holes: list[HoleFeature]
    candidates: list[CutPlaneCandidate]

    def to_compact_dict(self) -> dict[str, Any]:
        return {
            "body_id": self.body_id,
            "sweepability": {
                "is_sweepable": self.sweepability.is_sweepable,
                "score": self.sweepability.score,
                "bbox_mm": self.sweepability.bbox,
                "volume_mm3": self.sweepability.volume_mm3,
                "concave_edges": self.sweepability.concave_edge_count,
                "hole_axes": self.sweepability.hole_axes,
                "reasons": self.sweepability.reasons,
            },
            "holes": [
                {
                    "id": h.id,
                    "axis": h.axis_name,
                    "center_mm": list(h.center_mm),
                    "radius_mm": h.radius_mm,
                    "min_wall_mm": h.min_wall_thickness_mm,
                }
                for h in self.holes
            ],
            "cut_candidates": [c.to_llm_dict() for c in self.candidates],
        }


def _classify_hole_intersection(
    plane: PlaneSpec,
    hole: HoleFeature,
    margin_mm: float = 0.25,
) -> str:
    """Classify how ``plane`` interacts with ``hole``: 'none', 'transverse', or 'damage'.

    A cut perpendicular to the hole axis (|n . axis| >= 0.99) preserves the circular
    cross-section cleanly ('transverse'). An axial or oblique cut splits the hole
    cylinder lengthwise ('damage') and should be avoided.
    """
    n = np.array(plane.normal, dtype=float)
    b = hole.bbox
    corners = [
        np.array([x, y, z], dtype=float)
        for x in (b[0], b[3])
        for y in (b[1], b[4])
        for z in (b[2], b[5])
    ]
    dists = [float(np.dot(c, n) - plane.offset_d) for c in corners]
    intersects = (min(dists) < -margin_mm) and (max(dists) > margin_mm)
    if not intersects:
        return "none"

    ax = np.array(hole.axis, dtype=float)
    if abs(float(np.dot(n, ax))) >= 0.99:
        return "transverse"
    return "damage"


def _collect_raw_plane_candidates(
    shape: cq.Shape,
    holes: list[HoleFeature],
) -> list[tuple[PlaneSpec, str]]:
    """Gather unique cutting plane specs from concave edges, interior faces, and hole separators."""
    raw: list[tuple[PlaneSpec, str]] = []

    def add_unique(plane: PlaneSpec, source: str) -> None:
        for existing, _ in raw:
            if existing.is_same_plane(plane):
                return
        raw.append((plane, source))

    # Priority 1: Planes adjacent to every planar concave (reflex) edge
    for ce in detect_concave_edges(shape):
        add_unique(ce.plane1, "concave_edge_face")
        add_unique(ce.plane2, "concave_edge_face")

    # Priority 2: Interior planar faces not lying on the outer bounding box
    bb = shape.BoundingBox()
    outer_tol = 0.2
    exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() == GeomAbs_Plane:
            pln = surf.Plane()
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, g)
            c = g.CentreOfMass()
            d = pln.Axis().Direction()
            ps = PlaneSpec.from_point_and_normal((c.X(), c.Y(), c.Z()), (d.X(), d.Y(), d.Z()))
            is_outer = (
                (ps.axis_name == "X" and (abs(ps.offset_d - bb.xmin) < outer_tol or abs(ps.offset_d - bb.xmax) < outer_tol))
                or (ps.axis_name == "Y" and (abs(ps.offset_d - bb.ymin) < outer_tol or abs(ps.offset_d - bb.ymax) < outer_tol))
                or (ps.axis_name == "Z" and (abs(ps.offset_d - bb.zmin) < outer_tol or abs(ps.offset_d - bb.zmax) < outer_tol))
            )
            if not is_outer:
                add_unique(ps, "interior_planar_face")
        exp.Next()

    # Priority 3: Mid-planes separating holes that have different axes
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            h1, h2 = holes[i], holes[j]
            if h1.axis_name == h2.axis_name:
                continue
            for axis_idx, normal in enumerate(
                [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
            ):
                lo1, hi1 = h1.bbox[axis_idx], h1.bbox[axis_idx + 3]
                lo2, hi2 = h2.bbox[axis_idx], h2.bbox[axis_idx + 3]
                if hi1 + 1.0 < lo2:
                    mid = 0.5 * (hi1 + lo2)
                elif hi2 + 1.0 < lo1:
                    mid = 0.5 * (hi2 + lo1)
                else:
                    continue
                origin = [0.0, 0.0, 0.0]
                origin[axis_idx] = mid
                add_unique(
                    PlaneSpec.from_point_and_normal(tuple(origin), normal),
                    f"hole_separator({h1.id}/{h2.id})",
                )

    return raw


def _estimate_final_bodies_for_child(
    child: cq.Shape,
    report: SweepabilityReport,
    *,
    min_thickness_mm: float,
    depth_remaining: int,
) -> int:
    """Bounded lookahead estimating how many total sweepable bodies ``child`` will resolve into."""
    if report.is_sweepable:
        return 1
    if depth_remaining <= 0:
        # Lower-bound estimate from distinct remaining concave-edge planes + multi-axis holes
        return 1 + max(1, report.concave_edge_count, max(0, len(report.hole_axes) - 1))

    child_holes = detect_holes(child)
    raw = _collect_raw_plane_candidates(child, child_holes)
    best_total = 1 + max(1, report.concave_edge_count)

    for plane, _ in raw[:6]:
        if any(_classify_hole_intersection(plane, h) == "damage" for h in child_holes):
            continue
        try:
            grand_children = split_solid_by_plane(child, plane)
        except Exception:
            continue
        if len(grand_children) < 2:
            continue
        gc_reps = [
            evaluate_sweepability(gc, min_thickness_mm=min_thickness_mm) for gc in grand_children
        ]
        if any(r.is_sliver for r in gc_reps):
            continue
        total_est = sum(
            _estimate_final_bodies_for_child(
                gc,
                gr,
                min_thickness_mm=min_thickness_mm,
                depth_remaining=depth_remaining - 1,
            )
            for gc, gr in zip(grand_children, gc_reps)
        )
        if total_est < best_total:
            best_total = total_est
            if best_total == 2:
                break  # Cannot beat a clean 2-body split for a non-sweepable child
    return best_total


def extract_geometry_digest(
    target: cq.Workplane | cq.Shape,
    *,
    body_id: str = "BODY_0",
    min_thickness_mm: float = 3.0,
    min_volume_ratio: float = 0.05,
    max_candidates: int = 12,
    lookahead_depth: int = 1,
) -> SemanticGeometryDigest:
    """Extract a compact, parsimony-aware geometry digest ready for text-only LLM planning."""
    shape = target.val() if isinstance(target, cq.Workplane) else target
    parent_vol = max(float(shape.Volume()), 1e-12)
    sweep_report = evaluate_sweepability(shape, min_thickness_mm=min_thickness_mm)
    holes = detect_holes(shape)

    if sweep_report.is_sweepable:
        return SemanticGeometryDigest(
            body_id=body_id,
            sweepability=sweep_report,
            holes=holes,
            candidates=[],
        )

    raw_planes = _collect_raw_plane_candidates(shape, holes)
    evaluated: list[CutPlaneCandidate] = []

    for plane, source in raw_planes:
        try:
            children = split_solid_by_plane(shape, plane)
        except Exception:
            continue
        if len(children) < 2:
            continue

        child_reports = [
            evaluate_sweepability(ch, min_thickness_mm=min_thickness_mm) for ch in children
        ]
        creates_sliver = any(r.is_sliver for r in child_reports)
        min_vol_ratio = min(r.volume_mm3 / parent_vol for r in child_reports)
        creates_tiny = min_vol_ratio < min_volume_ratio
        min_child_thick = min(r.min_dim_mm for r in child_reports)
        sweepable_cnt = sum(1 for r in child_reports if r.is_sweepable)
        concave_after = sum(r.concave_edge_count for r in child_reports)
        avg_score = sum(r.score for r in child_reports) / len(child_reports)

        damaged: list[str] = []
        transverse: list[str] = []
        for h in holes:
            kind = _classify_hole_intersection(plane, h)
            if kind == "damage":
                damaged.append(h.id)
            elif kind == "transverse":
                transverse.append(h.id)

        est_final = sum(
            _estimate_final_bodies_for_child(
                ch,
                rep,
                min_thickness_mm=min_thickness_mm,
                depth_remaining=lookahead_depth,
            )
            for ch, rep in zip(children, child_reports)
        )

        evaluated.append(
            CutPlaneCandidate(
                id="",
                plane=plane,
                source=source,
                child_count=len(children),
                creates_sliver=creates_sliver,
                creates_tiny_fragment=creates_tiny,
                min_child_volume_ratio=min_vol_ratio,
                min_child_thickness_mm=min_child_thick,
                damages_holes=damaged,
                transverse_cuts_holes=transverse,
                sweepable_children_count=sweepable_cnt,
                concave_edges_before=sweep_report.concave_edge_count,
                concave_edges_after=concave_after,
                estimated_final_bodies=est_final,
                avg_child_score=avg_score,
            )
        )

    # Parsimony-first ranking:
    # 1) Never damage holes, 2) No slivers, 3) Avoid tiny fragments,
    # 4) FEWEST estimated final sub-bodies, 5) Clean 2-way split (child_count == 2),
    # 6) Largest concave-edge reduction & highest avg sweepability score.
    evaluated.sort(
        key=lambda c: (
            len(c.damages_holes) == 0,
            not c.creates_sliver,
            not c.creates_tiny_fragment,
            -c.estimated_final_bodies,
            -c.child_count,
            c.concave_edges_before - c.concave_edges_after,
            c.avg_child_score,
        ),
        reverse=True,
    )

    numbered = [
        CutPlaneCandidate(
            id=f"P{idx:02d}",
            plane=c.plane,
            source=c.source,
            child_count=c.child_count,
            creates_sliver=c.creates_sliver,
            creates_tiny_fragment=c.creates_tiny_fragment,
            min_child_volume_ratio=c.min_child_volume_ratio,
            min_child_thickness_mm=c.min_child_thickness_mm,
            damages_holes=c.damages_holes,
            transverse_cuts_holes=c.transverse_cuts_holes,
            sweepable_children_count=c.sweepable_children_count,
            concave_edges_before=c.concave_edges_before,
            concave_edges_after=c.concave_edges_after,
            estimated_final_bodies=c.estimated_final_bodies,
            avg_child_score=c.avg_child_score,
        )
        for idx, c in enumerate(evaluated[:max_candidates], start=1)
    ]

    return SemanticGeometryDigest(
        body_id=body_id,
        sweepability=sweep_report,
        holes=holes,
        candidates=numbered,
    )
