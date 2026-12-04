"""Low-level universal B-Rep geometry analysis and plane-splitting primitives (OCCT/CadQuery).

No shape-family hardcoding and no topology-ID assumptions: all features are
detected directly from B-Rep surface types, half-edge dihedral angles, and
geometric projections in mm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Vec

from config import GEOM_TOL


def _unit_vec(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-12:
        raise ValueError(f"Zero-length vector: {v}")
    return (v[0] / n, v[1] / n, v[2] / n)


def canonicalize_normal(v: tuple[float, float, float]) -> tuple[float, float, float]:
    """Normalize a vector and enforce a canonical sign so +n and -n match identically."""
    nx, ny, nz = _unit_vec(v)
    for comp in (nx, ny, nz):
        if abs(comp) > 1e-6:
            if comp < 0:
                return (-nx, -ny, -nz)
            return (nx, ny, nz)
    return (nx, ny, nz)


def axis_label(normal: tuple[float, float, float], tol: float = 1e-3) -> str:
    """Return 'X', 'Y', 'Z', or 'OBLIQUE' for a unit normal vector."""
    nx, ny, nz = canonicalize_normal(normal)
    if abs(nx - 1.0) < tol and abs(ny) < tol and abs(nz) < tol:
        return "X"
    if abs(ny - 1.0) < tol and abs(nx) < tol and abs(nz) < tol:
        return "Y"
    if abs(nz - 1.0) < tol and abs(nx) < tol and abs(ny) < tol:
        return "Z"
    return "OBLIQUE"


@dataclass(frozen=True)
class PlaneSpec:
    """Canonical representation of an infinite cutting plane: normal . x = offset_d."""

    origin: tuple[float, float, float]
    normal: tuple[float, float, float]
    offset_d: float
    axis_name: str

    @classmethod
    def from_point_and_normal(
        cls,
        origin: tuple[float, float, float],
        normal: tuple[float, float, float],
    ) -> "PlaneSpec":
        cn = canonicalize_normal(normal)
        d = cn[0] * origin[0] + cn[1] * origin[1] + cn[2] * origin[2]
        return cls(
            origin=(float(origin[0]), float(origin[1]), float(origin[2])),
            normal=cn,
            offset_d=float(d),
            axis_name=axis_label(cn),
        )

    def is_same_plane(
        self,
        other: "PlaneSpec",
        angle_tol: float = 1e-3,
        dist_tol: float = 0.05,
    ) -> bool:
        dot = (
            self.normal[0] * other.normal[0]
            + self.normal[1] * other.normal[1]
            + self.normal[2] * other.normal[2]
        )
        return abs(dot) >= (1.0 - angle_tol) and abs(self.offset_d - other.offset_d) <= dist_tol


@dataclass(frozen=True)
class HoleFeature:
    """Internal cylindrical hole detected from B-Rep geometry."""

    id: str
    center_mm: tuple[float, float, float]
    axis: tuple[float, float, float]
    axis_name: str
    radius_mm: float
    bbox: tuple[float, float, float, float, float, float]
    min_wall_thickness_mm: float


@dataclass(frozen=True)
class ConcaveEdgeFeature:
    """Planar concave (reflex) edge where internal dihedral angle > 180 deg."""

    midpoint_mm: tuple[float, float, float]
    plane1: PlaneSpec
    plane2: PlaneSpec
    length_mm: float


def _as_shape(target: cq.Workplane | cq.Shape) -> cq.Shape:
    if isinstance(target, cq.Workplane):
        val = target.val()
        if not isinstance(val, cq.Shape):
            raise TypeError(f"Workplane does not contain a Shape: {type(val)!r}")
        return val
    return target


def _face_bbox(face) -> tuple[float, float, float, float, float, float]:
    box = Bnd_Box()
    BRepBndLib.Add_s(face, box)
    return box.Get()


def detect_holes(target: cq.Workplane | cq.Shape) -> list[HoleFeature]:
    """Detect internal cylindrical holes and merge split half-cylinders into unique holes."""
    shape = _as_shape(target)
    sbb = shape.BoundingBox()

    raw_cyls: list[dict] = []
    exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() == GeomAbs_Cylinder and face.Orientation() == TopAbs_REVERSED:
            cyl = surf.Cylinder()
            r = float(cyl.Radius())
            loc = cyl.Location()
            ax_dir = cyl.Axis().Direction()
            ax = canonicalize_normal((ax_dir.X(), ax_dir.Y(), ax_dir.Z()))
            fbb = _face_bbox(face)
            cx = 0.5 * (fbb[0] + fbb[3])
            cy = 0.5 * (fbb[1] + fbb[4])
            cz = 0.5 * (fbb[2] + fbb[5])
            # Project cylinder axis point closest to face midpoint
            p_loc = np.array([loc.X(), loc.Y(), loc.Z()], dtype=float)
            p_mid = np.array([cx, cy, cz], dtype=float)
            ax_vec = np.array(ax, dtype=float)
            proj = p_loc + np.dot(p_mid - p_loc, ax_vec) * ax_vec
            raw_cyls.append(
                {
                    "center": (float(proj[0]), float(proj[1]), float(proj[2])),
                    "axis": ax,
                    "radius": r,
                    "bbox": fbb,
                }
            )
        exp.Next()

    # Merge co-axial cylindrical faces with same radius and overlapping/adjacent spans
    merged: list[dict] = []
    for item in raw_cyls:
        matched = None
        for m in merged:
            dot = sum(a * b for a, b in zip(item["axis"], m["axis"]))
            if abs(dot) < 0.999 or abs(item["radius"] - m["radius"]) > 0.05:
                continue
            # Perpendicular distance between axes
            diff = np.array(item["center"]) - np.array(m["center"])
            ax_v = np.array(m["axis"])
            perp = diff - np.dot(diff, ax_v) * ax_v
            if float(np.linalg.norm(perp)) <= 0.1:
                matched = m
                break
        if matched is None:
            merged.append(dict(item))
        else:
            b1, b2 = matched["bbox"], item["bbox"]
            matched["bbox"] = (
                min(b1[0], b2[0]),
                min(b1[1], b2[1]),
                min(b1[2], b2[2]),
                max(b1[3], b2[3]),
                max(b1[4], b2[4]),
                max(b1[5], b2[5]),
            )
            matched["center"] = (
                0.5 * (matched["bbox"][0] + matched["bbox"][3]),
                0.5 * (matched["bbox"][1] + matched["bbox"][4]),
                0.5 * (matched["bbox"][2] + matched["bbox"][5]),
            )

    holes: list[HoleFeature] = []
    for idx, m in enumerate(merged, start=1):
        ax_name = axis_label(m["axis"])
        cx, cy, cz = m["center"]
        r = m["radius"]
        # Estimate minimum clearance to outer bounding box perpendicular to hole axis
        clearances: list[float] = []
        if ax_name != "X":
            clearances.extend([abs(cx - sbb.xmin) - r, abs(sbb.xmax - cx) - r])
        if ax_name != "Y":
            clearances.extend([abs(cy - sbb.ymin) - r, abs(sbb.ymax - cy) - r])
        if ax_name != "Z":
            clearances.extend([abs(cz - sbb.zmin) - r, abs(sbb.zmax - cz) - r])
        min_wall = max(0.0, min(clearances)) if clearances else 0.0
        holes.append(
            HoleFeature(
                id=f"H{idx:02d}",
                center_mm=(round(cx, 3), round(cy, 3), round(cz, 3)),
                axis=m["axis"],
                axis_name=ax_name,
                radius_mm=round(r, 3),
                bbox=m["bbox"],
                min_wall_thickness_mm=round(min_wall, 3),
            )
        )
    return holes


def _edge_orientation_in_face(edge, face) -> bool:
    """Return True if ``edge`` appears with REVERSED orientation inside ``face``."""
    exp = TopExp_Explorer(face, TopAbs_EDGE)
    while exp.More():
        e = TopoDS.Edge(exp.Current())
        if e.IsSame(edge):
            return e.Orientation() == TopAbs_REVERSED
        exp.Next()
    return False


def detect_concave_edges(target: cq.Workplane | cq.Shape) -> list[ConcaveEdgeFeature]:
    """Detect all planar concave (reflex) edges via exact B-Rep half-edge dihedral sign."""
    shape = _as_shape(target)
    ef_map = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, ef_map)

    concave_edges: list[ConcaveEdgeFeature] = []
    for i in range(1, ef_map.Extent() + 1):
        edge = TopoDS.Edge(ef_map.FindKey(i))
        faces = ef_map.FindFromIndex(i)
        if faces.Extent() != 2:
            continue
        f1 = TopoDS.Face(faces.First())
        f2 = TopoDS.Face(faces.Last())
        s1 = BRepAdaptor_Surface(f1, True)
        s2 = BRepAdaptor_Surface(f2, True)
        if s1.GetType() != GeomAbs_Plane or s2.GetType() != GeomAbs_Plane:
            continue

        d1_raw = s1.Plane().Axis().Direction()
        n1 = np.array([d1_raw.X(), d1_raw.Y(), d1_raw.Z()], dtype=float)
        if f1.Orientation() == TopAbs_REVERSED:
            n1 = -n1
        d2_raw = s2.Plane().Axis().Direction()
        n2 = np.array([d2_raw.X(), d2_raw.Y(), d2_raw.Z()], dtype=float)
        if f2.Orientation() == TopAbs_REVERSED:
            n2 = -n2
        # Skip coplanar seam edges
        if abs(float(np.dot(n1, n2))) > 0.9999:
            continue

        curve = BRepAdaptor_Curve(edge)
        t0, t1 = curve.FirstParameter(), curve.LastParameter()
        tmid = 0.5 * (t0 + t1)
        pmid = curve.Value(tmid)
        d1 = gp_Vec()
        p_tmp = pmid
        curve.D1(tmid, p_tmp, d1)
        if d1.Magnitude() < 1e-12:
            continue
        tangent = np.array([d1.X(), d1.Y(), d1.Z()], dtype=float)
        tangent /= float(np.linalg.norm(tangent))

        # Orient tangent along face f1's CCW boundary
        if _edge_orientation_in_face(edge, f1):
            tangent = -tangent

        # Vector pointing into f2 perpendicular to edge: b2 = tangent x n2
        # Edge is concave iff b2 points into the outward half-space of f1 (dot(b2, n1) > 0)
        b2 = np.cross(tangent, n2)
        if float(np.dot(b2, n1)) > 1e-4:
            gprop = GProp_GProps()
            BRepGProp.LinearProperties_s(edge, gprop)
            length = float(gprop.Mass())
            pt = (float(pmid.X()), float(pmid.Y()), float(pmid.Z()))
            concave_edges.append(
                ConcaveEdgeFeature(
                    midpoint_mm=pt,
                    plane1=PlaneSpec.from_point_and_normal(pt, tuple(n1)),
                    plane2=PlaneSpec.from_point_and_normal(pt, tuple(n2)),
                    length_mm=length,
                )
            )
    return concave_edges


def split_solid_by_plane(
    target: cq.Workplane | cq.Shape,
    plane: PlaneSpec,
    tol: float = GEOM_TOL,
) -> list[cq.Shape]:
    """Split any 3D solid by an arbitrary oriented plane into valid, disconnected child solids."""
    shape = _as_shape(target)
    bb = shape.BoundingBox()
    diag = math.sqrt(bb.xlen**2 + bb.ylen**2 + bb.zlen**2)
    box_size = max(diag * 3.0, 100.0)

    cx = 0.5 * (bb.xmin + bb.xmax)
    cy = 0.5 * (bb.ymin + bb.ymax)
    cz = 0.5 * (bb.zmin + bb.zmax)
    n = np.array(plane.normal, dtype=float)
    center_vec = np.array([cx, cy, cz], dtype=float)
    # Project solid center onto the cutting plane so half-space boxes always straddle the solid
    signed_dist = float(np.dot(center_vec, n) - plane.offset_d)
    plane_center = center_vec - signed_dist * n

    cq_plane = cq.Plane(
        origin=cq.Vector(*plane_center.tolist()),
        normal=cq.Vector(*plane.normal),
    )

    # Positive half-space box: z in [0, +box_size] in plane-local coordinates
    pos_box = (
        cq.Workplane(cq_plane)
        .box(box_size, box_size, box_size, centered=(True, True, False))
        .val()
    )
    # Negative half-space box: z in [-box_size, 0] in plane-local coordinates
    neg_plane = cq.Plane(
        origin=cq.Vector(*plane_center.tolist()),
        normal=cq.Vector(-plane.normal[0], -plane.normal[1], -plane.normal[2]),
    )
    neg_box = (
        cq.Workplane(neg_plane)
        .box(box_size, box_size, box_size, centered=(True, True, False))
        .val()
    )

    children: list[cq.Shape] = []
    min_vol = max(float(shape.Volume()) * 1e-6, tol**3)
    for half in (pos_box, neg_box):
        piece = shape.intersect(half)
        for sub in piece.Solids():
            if float(sub.Volume()) > min_vol:
                children.append(sub)
    return children
