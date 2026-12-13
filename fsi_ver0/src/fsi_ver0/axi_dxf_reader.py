"""Axisymmetric 3D DXF Reader (SpaceClaim Vertical Section -> AxisymmetricBody).

Reads an ASCII DXF vertical cross-section (in mm or m) and automatically
constructs 3D `AxisymmetricBody` objects for `Axisymmetric3DBEMSolver`:
- Auto-detects the rotation axis r = 0:
  * If all geometry lies in x >= -tol (right half-section): axis_x = 0.0.
  * If geometry spans both sides of an axis (full symmetric vertical section,
    as produced by SpaceClaim Section Cut): axis_x = midpoint of outer vessel
    (0.5 * (x_min + x_max)).
- Clips loops straddling the axis to the right half-plane (r >= 0) and removes
  the artificial axis-line segment (r = 0), producing exact open meridian curves.
- Keeps off-axis loops (e.g., toroidal coil rings) only on the r > 0 side,
  automatically discarding left-side mirror duplicates (r < 0).
- Auto-ignores outer vessel exterior wall thickness and hollow inner bores.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import numpy as np

from fsi_ver0.axisymmetric_3d import AxisymmetricBody
from fsi_ver0.dxf_reader import (
    DXFLoop,
    _arc_points,
    _bulge_arc_points,
    _chain_open_segments,
    _read_dxf_pairs,
    resample_closed_polygon,
)
from fsi_ver0.laplace_2d import _points_in_polygon


def _clip_polygon_right_halfplane(pts: np.ndarray, x_axis: float, tol: float = 1e-6) -> np.ndarray:
    """Clip a closed 2D polygon to x >= x_axis using Sutherland-Hodgman and return
    an open meridian polyline running from r=0 around r>0 back to r=0 (excluding the
    segment lying on r=0)."""
    pts = np.asarray(pts, dtype=float)
    n = len(pts)
    clipped: List[np.ndarray] = []

    def _inside(p: np.ndarray) -> bool:
        return p[0] >= x_axis - tol

    for k in range(n):
        p0 = pts[k]
        p1 = pts[(k + 1) % n]
        in0, in1 = _inside(p0), _inside(p1)
        if in0 and in1:
            clipped.append(p1)
        elif in0 and not in1:
            t = (x_axis - p0[0]) / (p1[0] - p0[0])
            clipped.append(np.array([x_axis, p0[1] + t * (p1[1] - p0[1])]))
        elif (not in0) and in1:
            t = (x_axis - p0[0]) / (p1[0] - p0[0])
            clipped.append(np.array([x_axis, p0[1] + t * (p1[1] - p0[1])]))
            clipped.append(p1)

    if len(clipped) < 3:
        return np.empty((0, 2), dtype=float)

    poly = np.asarray(clipped, dtype=float)
    poly[:, 0] = np.maximum(poly[:, 0] - x_axis, 0.0)

    # Remove consecutive duplicate points
    clean = [poly[0]]
    for p in poly[1:]:
        if np.hypot(*(p - clean[-1])) > tol:
            clean.append(p)
    if len(clean) >= 2 and np.hypot(*(clean[0] - clean[-1])) <= tol:
        clean.pop()
    poly = np.asarray(clean, dtype=float)

    # Identify edges lying ON the axis r <= tol*5; remove them to get the open wet meridian curve
    m = len(poly)
    on_axis_edge = []
    for k in range(m):
        p0 = poly[k]
        p1 = poly[(k + 1) % m]
        on_axis_edge.append(p0[0] <= 5.0 * tol and p1[0] <= 5.0 * tol)

    if any(on_axis_edge):
        # Find the first edge AFTER an on-axis edge so the open chain starts at r=0 and ends at r=0
        start_idx = 0
        for k in range(m):
            if on_axis_edge[k] and not on_axis_edge[(k + 1) % m]:
                start_idx = (k + 1) % m
                break
        ordered: List[np.ndarray] = [poly[start_idx]]
        cur = start_idx
        for _ in range(m):
            if not on_axis_edge[cur]:
                nxt = (cur + 1) % m
                ordered.append(poly[nxt])
                cur = nxt
            else:
                break
        return np.asarray(ordered, dtype=float)

    # Fallback if polygon didn't actually touch the axis
    return poly


def load_axisymmetric_dxf(
    filepath: str,
    unit: str = "mm",
    axis_x_mm: Optional[float] = None,
    circle_panels: int = 32,
    max_panel_mm: float = 12.0,
    min_edge_mm: float = 0.2,
    snap_tol_mm: float = 0.2,
) -> Dict[str, object]:
    """Parse an ASCII DXF vertical cross-section into 3D `AxisymmetricBody` objects.

    Parameters
    ----------
    filepath : str
        Path to ASCII .dxf file (SpaceClaim vertical section cut, full or right-half).
    unit : {'mm', 'm', 'cm', 'inch'}
        Drawing unit of DXF (default 'mm').
    axis_x_mm : float, optional
        Explicit rotation axis X-coordinate in DXF units. If None, auto-detects:
        0.0 for right-half DXFs, or horizontal midpoint of outer vessel for full sections.
    """
    unit_scale_map = {"mm": 1e-3, "m": 1.0, "cm": 1e-2, "inch": 0.0254, "in": 0.0254}
    scale = unit_scale_map[unit.lower()]
    pairs = _read_dxf_pairs(filepath)

    # Parse ENTITIES identically to dxf_reader
    in_entities = False
    entities: List[Tuple[str, List[Tuple[int, str]]]] = []
    cur_type: Optional[str] = None
    cur_data: List[Tuple[int, str]] = []
    i = 0
    while i < len(pairs):
        code, val = pairs[i]
        if code == 0 and val == "SECTION":
            if i + 1 < len(pairs) and pairs[i + 1][0] == 2 and pairs[i + 1][1] == "ENTITIES":
                in_entities = True
                i += 2
                continue
        elif code == 0 and val == "ENDSEC":
            if in_entities:
                if cur_type is not None:
                    entities.append((cur_type, cur_data))
                in_entities = False
                cur_type = None
                cur_data = []
        elif in_entities:
            if code == 0:
                if cur_type is not None:
                    entities.append((cur_type, cur_data))
                cur_type = val.upper()
                cur_data = []
            else:
                cur_data.append((code, val))
        i += 1

    loops: List[DXFLoop] = []
    open_segments: List[Tuple[np.ndarray, str]] = []

    for etype, data in entities:
        layer = next((v for c, v in data if c == 8), "0")
        if etype == "CIRCLE":
            cx = float(next((v for c, v in data if c == 10), 0.0)) * scale
            cy = float(next((v for c, v in data if c == 20), 0.0)) * scale
            r = float(next((v for c, v in data if c == 40), 0.0)) * scale
            if r > 1e-9:
                dth = 2.0 * np.pi / circle_panels
                r_eff = r * np.sqrt(dth / np.sin(dth))
                th = np.linspace(0.0, 2.0 * np.pi, circle_panels, endpoint=False)
                verts = np.column_stack([cx + r_eff * np.cos(th), cy + r_eff * np.sin(th)])
                loops.append(DXFLoop(vertices=verts, is_circle=True, center=(cx, cy), radius=r, layer=layer))
        elif etype == "LINE":
            x0 = float(next((v for c, v in data if c == 10), 0.0)) * scale
            y0 = float(next((v for c, v in data if c == 20), 0.0)) * scale
            x1 = float(next((v for c, v in data if c == 11), 0.0)) * scale
            y1 = float(next((v for c, v in data if c == 21), 0.0)) * scale
            if np.hypot(x1 - x0, y1 - y0) > 1e-9:
                open_segments.append((np.array([[x0, y0], [x1, y1]], dtype=float), layer))
        elif etype == "ARC":
            cx = float(next((v for c, v in data if c == 10), 0.0)) * scale
            cy = float(next((v for c, v in data if c == 20), 0.0)) * scale
            r = float(next((v for c, v in data if c == 40), 0.0)) * scale
            a0 = float(next((v for c, v in data if c == 50), 0.0))
            a1 = float(next((v for c, v in data if c == 51), 0.0))
            if r > 1e-9:
                open_segments.append((_arc_points(cx, cy, r, a0, a1, segs_per_360=circle_panels), layer))
        elif etype == "LWPOLYLINE":
            flag = int(next((v for c, v in data if c == 70), "0"))
            is_closed = bool(flag & 1)
            xs, ys, bulges = [], [], []
            for c, v in data:
                if c == 10:
                    xs.append(float(v) * scale)
                    ys.append(0.0)
                    bulges.append(0.0)
                elif c == 20 and ys:
                    ys[-1] = float(v) * scale
                elif c == 42 and bulges:
                    bulges[-1] = float(v)
            if len(xs) >= 2:
                raw_pts = np.column_stack([xs, ys])
                n_v = len(raw_pts)
                seg_pts = [_bulge_arc_points(raw_pts[k], raw_pts[(k + 1) % n_v], bulges[k])
                           for k in range(n_v if is_closed else n_v - 1)]
                if not is_closed:
                    seg_pts.append(raw_pts[-1:])
                poly = np.vstack(seg_pts)
                if is_closed or (len(poly) >= 3 and np.hypot(*(poly[0] - poly[-1])) <= snap_tol_mm * 1e-3):
                    if np.hypot(*(poly[0] - poly[-1])) <= snap_tol_mm * 1e-3:
                        poly = poly[:-1]
                    loops.append(DXFLoop(vertices=poly, is_circle=False, layer=layer))
                else:
                    open_segments.append((poly, layer))

    if open_segments:
        for verts, layer in _chain_open_segments(open_segments, tol=snap_tol_mm * 1e-3):
            loops.append(DXFLoop(vertices=verts, is_circle=False, layer=layer))

    if not loops:
        raise ValueError(f"No closed 2D loops found in axisymmetric DXF: {filepath}")

    loops.sort(key=lambda lp: lp.area, reverse=True)
    n_lp = len(loops)
    parent = [-1] * n_lp
    for i_l in range(n_lp):
        test_pt = loops[i_l].vertices[0:1]
        for j_l in range(i_l - 1, -1, -1):
            if _points_in_polygon(test_pt, loops[j_l].vertices)[0]:
                parent[i_l] = j_l
                break

    # Skip outer vessel exterior wall thickness if present
    root_idx = 0
    ignored_loops: List[Tuple[str, DXFLoop]] = []
    while True:
        children = [k for k in range(n_lp) if parent[k] == root_idx]
        if len(children) == 1:
            child = children[0]
            if any(parent[k] == child for k in range(n_lp)):
                ignored_loops.append(("vessel_exterior_wall", loops[root_idx]))
                root_idx = child
                continue
        break

    outer_loop = loops[root_idx]
    internal_indices = [k for k in range(n_lp) if parent[k] == root_idx]
    for k in range(n_lp):
        if k != root_idx and k not in internal_indices and not any(lp is loops[k] for _, lp in ignored_loops):
            ignored_loops.append(("internal_bore_ignored", loops[k]))

    # Auto-detect rotation axis X_axis [m]
    all_x = outer_loop.vertices[:, 0]
    x_min_all, x_max_all = float(np.min(all_x)), float(np.max(all_x))
    tol_m = snap_tol_mm * 1e-3

    if axis_x_mm is not None:
        axis_x_m = axis_x_mm * scale
        section_mode = "explicit_axis"
    elif x_min_all >= -5.0 * tol_m:
        axis_x_m = 0.0
        section_mode = "right_half_section"
    else:
        axis_x_m = 0.5 * (x_min_all + x_max_all)
        section_mode = "full_symmetric_section"

    max_p_m = max_panel_mm * 1e-3
    min_e_m = min_edge_mm * 1e-3

    def _resample_open_meridian(pts: np.ndarray) -> np.ndarray:
        out = [pts[0:1]]
        for k in range(len(pts) - 1):
            p0, p1 = pts[k], pts[k + 1]
            L = float(np.hypot(*(p1 - p0)))
            if L < min_e_m:
                continue
            n_sub = max(1, int(np.ceil(L / max_p_m)))
            s = np.linspace(0.0, 1.0, n_sub + 1)[1:]
            out.append(p0[None, :] + s[:, None] * (p1 - p0)[None, :])
        arr = np.vstack(out)
        # Ensure endpoints on axis are exact r=0
        if arr[0, 0] < 5.0 * tol_m:
            arr[0, 0] = 0.0
        if arr[-1, 0] < 5.0 * tol_m:
            arr[-1, 0] = 0.0
        return arr

    # Convert internal loops to AxisymmetricBody (discard left-side off-axis mirror duplicates!)
    axi_internals: List[AxisymmetricBody] = []
    body_meta: List[Dict[str, float | str | bool]] = []
    b_cnt = 0
    for idx in internal_indices:
        lp = loops[idx]
        x_lo = float(np.min(lp.vertices[:, 0]))
        x_hi = float(np.max(lp.vertices[:, 0]))

        # Strictly on left side (x < axis_x): mirror duplicate of a right-side torus ring!
        if x_hi <= axis_x_m + tol_m:
            ignored_loops.append(("left_mirror_duplicate", lp))
            continue

        b_cnt += 1
        if x_lo > axis_x_m + 5.0 * tol_m:
            # Off-axis closed torus ring (r > 0)
            verts_rs = lp.vertices.copy() if lp.is_circle else resample_closed_polygon(lp.vertices, max_p_m, min_e_m, min_panels=20)
            verts_rs[:, 0] = verts_rs[:, 0] - axis_x_m
            name = f"Ring{b_cnt}" if lp.is_circle else f"Annulus{b_cnt}"
            body = AxisymmetricBody(name=name, rz_points=verts_rs, is_outer=False, is_closed=True)
            axi_internals.append(body)
            body_meta.append({
                "name": name, "type": "torus_ring",
                "r_center_mm": round(float(np.mean(verts_rs[:, 0])) * 1e3, 2),
                "z_center_mm": round(float(np.mean(verts_rs[:, 1])) * 1e3, 2),
                "volume_cm3": round(body.volume_3d * 1e6, 2),
            })
        else:
            # Straddles or touches rotation axis r = 0 (disk, cylinder, dome, sphere)
            meridian = _clip_polygon_right_halfplane(lp.vertices, axis_x_m, tol=tol_m)
            if len(meridian) < 2:
                continue
            meridian_rs = _resample_open_meridian(meridian)
            name = f"AxiBody{b_cnt}"
            body = AxisymmetricBody(name=name, rz_points=meridian_rs, is_outer=False, is_closed=False)
            axi_internals.append(body)
            body_meta.append({
                "name": name, "type": "on_axis_solid",
                "r_max_mm": round(float(np.max(meridian_rs[:, 0])) * 1e3, 2),
                "z_center_mm": round(float(np.mean(meridian_rs[:, 1])) * 1e3, 2),
                "volume_cm3": round(body.volume_3d * 1e6, 2),
            })

    # Convert outer vessel loop to open meridian curve
    outer_merid = _clip_polygon_right_halfplane(outer_loop.vertices, axis_x_m, tol=tol_m)
    outer_merid_rs = _resample_open_meridian(outer_merid)
    outer_body = AxisymmetricBody(name="Vessel", rz_points=outer_merid_rs, is_outer=True, is_closed=False)

    bodies = axi_internals + [outer_body]

    return {
        "bodies": bodies,
        "axis_x_mm": round(axis_x_m * 1e3, 4),
        "section_mode": section_mode,
        "body_meta": body_meta,
        "ignored_loops": ignored_loops,
        "vessel_volume_cm3": round(outer_body.volume_3d * 1e6, 2),
    }


def write_sample_axisymmetric_dxf(filepath: str) -> None:
    """Write a realistic SpaceClaim full symmetric vertical section DXF (in mm) with:
    - Outer cylindrical vessel (ID=600mm -> R=300mm, OD=630mm -> auto-ignored exterior wall)
    - Lower circular disk (D=340mm -> R=170mm, thickness 25mm)
    - Central inner cylinder (D=260mm -> R=130mm, height 220mm)
    - 3 helical torus coil turns (OD=20mm, R_coil=160mm) drawn on BOTH left & right sides!
    """
    lines: List[str] = ["0", "SECTION", "2", "ENTITIES"]

    def add_rect(x0: float, y0: float, x1: float, y1: float, layer: str = "0"):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for k in range(4):
            a, b = pts[k], pts[(k + 1) % 4]
            lines.extend(["0", "LINE", "8", layer, "10", f"{a[0]:.4f}", "20", f"{a[1]:.4f}", "11", f"{b[0]:.4f}", "21", f"{b[1]:.4f}"])

    def add_circle(cx: float, cy: float, r: float, layer: str = "0"):
        lines.extend(["0", "CIRCLE", "8", layer, "10", f"{cx:.4f}", "20", f"{cy:.4f}", "40", f"{r:.4f}"])

    # Vessel exterior & wetted inner wall (shifted to x_axis = 50mm to test non-zero auto-axis detection!)
    xc = 50.0
    add_rect(xc - 315.0, -315.0, xc + 315.0, 315.0, "VESSEL")  # exterior wall (auto-ignored)
    add_rect(xc - 300.0, -300.0, xc + 300.0, 300.0, "VESSEL")  # wetted inner wall

    # Lower disk (R=170mm, z in [-210, -185])
    add_rect(xc - 170.0, -210.0, xc + 170.0, -185.0, "DISK")

    # Inner cylinder (R=130mm, z in [-110, +110])
    add_rect(xc - 130.0, -110.0, xc + 130.0, 110.0, "CYLINDER")

    # 3 helical coil turns at R_coil=160mm (g=20mm to cylinder), drawn on BOTH +r and -r sides!
    for zc in (-50.0, 0.0, 50.0):
        add_circle(xc + 160.0, zc, 10.0, "COIL")
        add_circle(xc - 160.0, zc, 10.0, "COIL")  # left mirror (auto-ignored!)

    lines.extend(["0", "ENDSEC", "0", "EOF"])
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
