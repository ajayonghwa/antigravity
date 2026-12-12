"""Pure-Python ASCII DXF Cross-Section Reader for SpaceClaim / CAD -> 2D BEM.

Reads standard ASCII DXF files (exported in mm or m from ANSYS SpaceClaim,
Discovery, SolidWorks, AutoCAD, etc.) with ZERO external dependencies:
- Supports CIRCLE, ARC, LINE, LWPOLYLINE (with optional bulge arcs), and SPLINE.
- Chains loose LINE/ARC segments into closed 2D loops automatically.
- Automatically identifies the wetted fluid domain:
  1. If the outer vessel has wall thickness (two nested outer loops), selects
     the INNERMOST enclosing loop (the actual wetted inner vessel wall).
  2. Automatically ignores hollow-tube inner bores (loops strictly inside an
     internal structure) so users do NOT have to delete pipe inner diameters!
- Resamples arbitrary complex contours (L-shapes, curved baffles, ribs, arcs)
  to clean panel lengths suitable for `Laplace2DBEMSolver`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np

from fsi_ver0.laplace_2d import Body2D, _points_in_polygon, _signed_polygon_area


@dataclass
class DXFLoop:
    """Parsed closed 2D contour from a DXF file (in meters)."""

    vertices: np.ndarray        # (N, 2) in meters
    is_circle: bool = False
    center: Tuple[float, float] = (0.0, 0.0)
    radius: float = 0.0
    layer: str = "0"

    @property
    def area(self) -> float:
        return abs(_signed_polygon_area(self.vertices))


def _read_dxf_pairs(filepath: str) -> List[Tuple[int, str]]:
    """Read (group_code, value) pairs from an ASCII DXF file."""
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        raw_lines = [line.strip() for line in f]
    pairs: List[Tuple[int, str]] = []
    i = 0
    n = len(raw_lines)
    while i + 1 < n:
        try:
            code = int(raw_lines[i])
        except ValueError:
            i += 1
            continue
        val = raw_lines[i + 1]
        pairs.append((code, val))
        i += 2
    return pairs


def _arc_points(cx: float, cy: float, r: float, a0_deg: float, a1_deg: float, segs_per_360: int = 48) -> np.ndarray:
    a0 = a0_deg % 360.0
    a1 = a1_deg % 360.0
    sweep = (a1 - a0) % 360.0
    if sweep < 1e-6:
        sweep = 360.0
    n_seg = max(3, int(np.ceil(segs_per_360 * sweep / 360.0)))
    angs = np.deg2rad(np.linspace(a0, a0 + sweep, n_seg + 1))
    return np.column_stack([cx + r * np.cos(angs), cy + r * np.sin(angs)])


def _bulge_arc_points(p0: np.ndarray, p1: np.ndarray, bulge: float, n_seg: int = 8) -> np.ndarray:
    """Sample intermediate points along a DXF LWPOLYLINE bulge arc (excludes p1)."""
    if abs(bulge) < 1e-9:
        return p0[None, :]
    theta = 4.0 * np.arctan(bulge)
    chord = p1 - p0
    c_len = float(np.hypot(chord[0], chord[1]))
    if c_len < 1e-12:
        return p0[None, :]
    r = c_len / (2.0 * np.sin(0.5 * abs(theta)))
    # Center offset perpendicular to chord
    mid = 0.5 * (p0 + p1)
    perp = np.array([-chord[1], chord[0]]) / c_len
    d_center = r * np.cos(0.5 * theta) * np.sign(bulge)
    center = mid + d_center * perp
    a0 = np.arctan2(p0[1] - center[1], p0[0] - center[0])
    angs = np.linspace(a0, a0 + theta, max(3, n_seg), endpoint=False)
    return np.column_stack([center[0] + r * np.cos(angs), center[1] + r * np.sin(angs)])


def _chain_open_segments(
    segments: List[Tuple[np.ndarray, str]],
    tol: float,
) -> List[Tuple[np.ndarray, str]]:
    """Chain open polylines/lines/arcs whose endpoints meet within `tol` into closed loops."""
    remaining = [(seg.copy(), layer) for seg, layer in segments]
    closed_loops: List[Tuple[np.ndarray, str]] = []

    while remaining:
        chain, layer = remaining.pop(0)
        progressed = True
        while progressed:
            progressed = False
            # Check if chain is already closed
            if len(chain) >= 3 and np.hypot(*(chain[0] - chain[-1])) <= tol:
                closed_loops.append((chain[:-1], layer))
                chain = None
                break
            end_pt = chain[-1]
            start_pt = chain[0]
            best_idx = -1
            best_mode = ""
            best_dist = tol
            for idx, (cand, _) in enumerate(remaining):
                d_ef = float(np.hypot(*(end_pt - cand[0])))
                d_er = float(np.hypot(*(end_pt - cand[-1])))
                d_sf = float(np.hypot(*(start_pt - cand[0])))
                d_sr = float(np.hypot(*(start_pt - cand[-1])))
                d_min = min(d_ef, d_er, d_sf, d_sr)
                if d_min <= best_dist:
                    best_dist = d_min
                    best_idx = idx
                    if d_min == d_ef:
                        best_mode = "end_fwd"
                    elif d_min == d_er:
                        best_mode = "end_rev"
                    elif d_min == d_sf:
                        best_mode = "start_rev"
                    else:
                        best_mode = "start_fwd"
            if best_idx >= 0:
                cand, _ = remaining.pop(best_idx)
                if best_mode == "end_fwd":
                    chain = np.vstack([chain, cand[1:]])
                elif best_mode == "end_rev":
                    chain = np.vstack([chain, cand[-2::-1]])
                elif best_mode == "start_rev":
                    chain = np.vstack([cand[::-1], chain[1:]])
                else:  # start_fwd
                    chain = np.vstack([cand[:-1], chain])
                progressed = True

        if chain is not None and len(chain) >= 3 and np.hypot(*(chain[0] - chain[-1])) <= tol * 2.0:
            closed_loops.append((chain[:-1], layer))

    return closed_loops


def resample_closed_polygon(
    verts: np.ndarray,
    max_panel_len: float,
    min_edge_len: float = 1e-4,
    min_panels: int = 24,
) -> np.ndarray:
    """Clean tiny sliver edges and subdivide long edges so every panel <= max_panel_len."""
    pts = np.asarray(verts, dtype=float)
    # 1) Remove near-duplicate consecutive vertices (< min_edge_len)
    cleaned = [pts[0]]
    for p in pts[1:]:
        if np.hypot(*(p - cleaned[-1])) >= min_edge_len:
            cleaned.append(p)
    if len(cleaned) >= 2 and np.hypot(*(cleaned[0] - cleaned[-1])) < min_edge_len:
        cleaned.pop()
    pts = np.asarray(cleaned, dtype=float)
    if len(pts) < 3:
        raise ValueError("Degenerate polygon after cleaning.")

    # Compute perimeter to ensure at least min_panels panels
    nxt = np.roll(pts, -1, axis=0)
    edge_lens = np.hypot(nxt[:, 0] - pts[:, 0], nxt[:, 1] - pts[:, 1])
    perim = float(np.sum(edge_lens))
    eff_max_len = min(max_panel_len, perim / max(min_panels, 12))

    out_pts: List[np.ndarray] = []
    for k in range(len(pts)):
        p0 = pts[k]
        p1 = nxt[k]
        L = float(edge_lens[k])
        n_sub = max(1, int(np.ceil(L / max(eff_max_len, 1e-6))))
        if n_sub == 1:
            out_pts.append(p0[None, :])
        else:
            s = np.linspace(0.0, 1.0, n_sub, endpoint=False)
            out_pts.append(p0[None, :] + s[:, None] * (p1 - p0)[None, :])
    return np.vstack(out_pts)


def load_dxf_cross_section(
    filepath: str,
    unit: str = "mm",
    circle_panels: int = 48,
    max_panel_mm: float = 5.0,
    min_edge_mm: float = 0.2,
    snap_tol_mm: float = 0.2,
    tube_max_diameter_mm: Optional[float] = None,
    target_indices_1based: Optional[Sequence[int]] = None,
) -> Dict[str, object]:
    """Parse an ASCII DXF 2D cross-section and build `Body2D` objects for `Laplace2DBEMSolver`.

    Parameters
    ----------
    filepath : str
        Path to ASCII .dxf file (e.g., SpaceClaim Section Cut export).
    unit : {'mm', 'm', 'cm', 'inch'}
        Drawing unit of the DXF file (default 'mm' for SpaceClaim).
    circle_panels : int
        Number of BEM panels per circular contour.
    max_panel_mm : float
        Maximum panel length [mm] for arbitrary polygon/curved contours.
    min_edge_mm : float
        Minimum sliver edge length [mm] to merge tiny CAD fillet artifacts.
    snap_tol_mm : float
        Endpoint snapping tolerance [mm] for chaining LINE/ARC segments into closed loops.
    tube_max_diameter_mm : float, optional
        Circular internal bodies with diameter <= this threshold are labeled as
        `Tube` (small structure); larger or non-circular internal bodies are
        labeled as `Heavy` (surrounding structure). If None, auto-classifies
        by circle area vs median/largest internal body.
    """
    unit_scale_map = {"mm": 1e-3, "m": 1.0, "cm": 1e-2, "inch": 0.0254, "in": 0.0254}
    if unit.lower() not in unit_scale_map:
        raise ValueError(f"Unsupported unit '{unit}'. Use mm, m, cm, or inch.")
    scale = unit_scale_map[unit.lower()]

    pairs = _read_dxf_pairs(filepath)

    # Extract ENTITIES section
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
                pts = _arc_points(cx, cy, r, a0, a1, segs_per_360=circle_panels)
                open_segments.append((pts, layer))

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
                # Expand any bulge arcs
                n_v = len(raw_pts)
                seg_pts: List[np.ndarray] = []
                n_edges = n_v if is_closed else n_v - 1
                for k in range(n_edges):
                    p0 = raw_pts[k]
                    p1 = raw_pts[(k + 1) % n_v]
                    seg_pts.append(_bulge_arc_points(p0, p1, bulges[k]))
                if not is_closed:
                    seg_pts.append(raw_pts[-1:])
                poly = np.vstack(seg_pts)
                if is_closed or (len(poly) >= 3 and np.hypot(*(poly[0] - poly[-1])) <= snap_tol_mm * 1e-3):
                    if np.hypot(*(poly[0] - poly[-1])) <= snap_tol_mm * 1e-3:
                        poly = poly[:-1]
                    loops.append(DXFLoop(vertices=poly, is_circle=False, layer=layer))
                else:
                    open_segments.append((poly, layer))

        elif etype == "SPLINE":
            # Use fit points (11, 21) if present, else control points (10, 20)
            fx = [float(v) * scale for c, v in data if c == 11]
            fy = [float(v) * scale for c, v in data if c == 21]
            if len(fx) >= 2 and len(fx) == len(fy):
                pts = np.column_stack([fx, fy])
            else:
                cx_s = [float(v) * scale for c, v in data if c == 10]
                cy_s = [float(v) * scale for c, v in data if c == 20]
                pts = np.column_stack([cx_s, cy_s]) if len(cx_s) >= 2 else np.empty((0, 2))
            if len(pts) >= 2:
                if len(pts) >= 3 and np.hypot(*(pts[0] - pts[-1])) <= snap_tol_mm * 1e-3:
                    loops.append(DXFLoop(vertices=pts[:-1], is_circle=False, layer=layer))
                else:
                    open_segments.append((pts, layer))

    # Chain any open LINE/ARC/LWPOLYLINE segments into closed loops
    if open_segments:
        chained = _chain_open_segments(open_segments, tol=snap_tol_mm * 1e-3)
        for verts, layer in chained:
            loops.append(DXFLoop(vertices=verts, is_circle=False, layer=layer))

    if not loops:
        raise ValueError(f"No closed 2D loops found in DXF file: {filepath}")

    # Sort loops by area descending
    loops.sort(key=lambda lp: lp.area, reverse=True)

    # Determine containment hierarchy: parent[i] = smallest loop strictly containing loop i
    n_lp = len(loops)
    parent = [-1] * n_lp
    for i in range(n_lp):
        # Test a sample point (centroid or first vertex) of loop i inside larger loops j < i
        test_pt = loops[i].vertices[0:1]
        for j in range(i - 1, -1, -1):
            if _points_in_polygon(test_pt, loops[j].vertices)[0]:
                parent[i] = j
                break

    # Identify outer fluid wall vs outer vessel exterior thickness:
    # Top-level loop 0 is the outermost curve. If loop 0 has exactly ONE child that
    # itself contains other internal loops, then loop 0 is the vessel's OUTSIDE wall
    # and its child is the WETTED INNER wall of the vessel!
    root_idx = 0
    ignored_loops: List[Tuple[str, DXFLoop]] = []
    while True:
        children = [k for k in range(n_lp) if parent[k] == root_idx]
        if len(children) == 1:
            child = children[0]
            grandchildren = [k for k in range(n_lp) if parent[k] == child]
            if len(grandchildren) >= 1:
                ignored_loops.append(("vessel_exterior_wall", loops[root_idx]))
                root_idx = child
                continue
        break

    outer_loop = loops[root_idx]
    internal_indices = [k for k in range(n_lp) if parent[k] == root_idx]
    # Any loop deeper than internal_indices (e.g., hollow pipe inner bore!) is auto-ignored!
    for k in range(n_lp):
        if k != root_idx and k not in internal_indices and not any(lp is loops[k] for _, lp in ignored_loops):
            ignored_loops.append(("internal_bore_ignored", loops[k]))

    # Classify internal structures as Thin Tube vs Heavy Structure
    max_p_m = max_panel_mm * 1e-3
    min_e_m = min_edge_mm * 1e-3

    tube_bodies: List[Body2D] = []
    heavy_bodies: List[Body2D] = []
    tube_meta: List[Dict[str, float | str]] = []
    heavy_meta: List[Dict[str, float | str]] = []

    if tube_max_diameter_mm is None:
        # Auto heuristic: circles whose diameter < 0.25 * equivalent outer diameter
        d_outer_eq = 2.0 * np.sqrt(outer_loop.area / np.pi)
        d_thresh = 0.25 * d_outer_eq
    else:
        d_thresh = tube_max_diameter_mm * 1e-3

    t_cnt, h_cnt = 0, 0
    target_set = set(int(i) for i in target_indices_1based) if target_indices_1based else None
    has_target_layer = any(
        loops[idx].layer.upper() in ("TARGET", "LOCAL", "SMALL") for idx in internal_indices
    )

    for body_num_1based, idx in enumerate(internal_indices, start=1):
        lp = loops[idx]
        verts_rs = lp.vertices if lp.is_circle else resample_closed_polygon(lp.vertices, max_p_m, min_e_m)
        cx, cy = (lp.center if lp.is_circle else tuple(np.mean(verts_rs, axis=0)))

        if target_set is not None:
            is_target = body_num_1based in target_set
        elif has_target_layer:
            is_target = lp.layer.upper() in ("TARGET", "LOCAL", "SMALL")
        else:
            is_target = bool(lp.is_circle and (2.0 * lp.radius) <= d_thresh)

        if is_target:
            t_cnt += 1
            name = f"Target{t_cnt}_B{body_num_1based}" if not lp.is_circle else f"Tube{t_cnt}_B{body_num_1based}"
            tube_bodies.append(Body2D(name=name, vertices=verts_rs, is_outer=False))
            od_eq = 2.0 * lp.radius if lp.is_circle else 2.0 * np.sqrt(lp.area / np.pi)
            tube_meta.append(
                {
                    "body_id": body_num_1based,
                    "name": name,
                    "is_circle": lp.is_circle,
                    "cx_mm": round(cx * 1e3, 3),
                    "cy_mm": round(cy * 1e3, 3),
                    "od_mm": round(od_eq * 1e3, 3),
                    "area_mm2": round(lp.area * 1e6, 2),
                }
            )
        else:
            h_cnt += 1
            name = f"Heavy{h_cnt}_B{body_num_1based}"
            heavy_bodies.append(Body2D(name=name, vertices=verts_rs, is_outer=False))
            heavy_meta.append(
                {
                    "body_id": body_num_1based,
                    "name": name,
                    "cx_mm": round(cx * 1e3, 3),
                    "cy_mm": round(cy * 1e3, 3),
                    "area_mm2": round(lp.area * 1e6, 2),
                }
            )

    outer_verts_rs = (
        outer_loop.vertices
        if outer_loop.is_circle
        else resample_closed_polygon(outer_loop.vertices, max_p_m * 1.5, min_e_m)
    )
    outer_body = Body2D(name="Vessel", vertices=outer_verts_rs, is_outer=True)

    # Order: [Tubes..., Heavy..., Vessel] — matches Phase 2/3/4 partitioning!
    bodies = tube_bodies + heavy_bodies + [outer_body]

    return {
        "bodies": bodies,
        "n_tubes": len(tube_bodies),
        "n_heavy": len(heavy_bodies),
        "tube_meta": tube_meta,
        "heavy_meta": heavy_meta,
        "outer_area_mm2": round(outer_body.area * 1e6, 2),
        "ignored_loops": ignored_loops,
    }


def write_sample_spaceclaim_dxf(filepath: str) -> None:
    """Write a realistic SpaceClaim-style ASCII DXF (in mm) featuring:
    - Outer vessel with wall thickness (outer OD=440mm + wetted ID=400mm) -> tests inner-wall auto-detection!
    - Complex L-shaped heavy internal baffle drawn with loose LINE segments -> tests arbitrary polygon chaining!
    - 4 hollow thin tubes (OD=24mm, ID=21mm) -> tests hollow inner-bore auto-filtering!
    """
    lines: List[str] = ["0", "SECTION", "2", "ENTITIES"]

    def add_circle(cx: float, cy: float, r: float, layer: str = "0"):
        lines.extend(["0", "CIRCLE", "8", layer, "10", f"{cx:.6f}", "20", f"{cy:.6f}", "40", f"{r:.6f}"])

    def add_line(x0: float, y0: float, x1: float, y1: float, layer: str = "0"):
        lines.extend(["0", "LINE", "8", layer, "10", f"{x0:.6f}", "20", f"{y0:.6f}", "11", f"{x1:.6f}", "21", f"{y1:.6f}"])

    # 1. Vessel outer & inner wall (mm)
    add_circle(0.0, 0.0, 220.0, "VESSEL")  # exterior wall (auto-ignored)
    add_circle(0.0, 0.0, 200.0, "VESSEL")  # wetted inner wall (auto-selected)

    # 2. Complex L-shaped heavy internal structure (mm) via loose LINE entities
    l_pts = [
        (-120.0, -90.0),
        (-20.0, -90.0),
        (-20.0, -25.0),
        (-65.0, -25.0),
        (-65.0, 90.0),
        (-120.0, 90.0),
    ]
    for k in range(len(l_pts)):
        p0 = l_pts[k]
        p1 = l_pts[(k + 1) % len(l_pts)]
        add_line(p0[0], p0[1], p1[0], p1[1], "HEAVY_BAFFLE")

    # 3. Four hollow thin tubes (OD=24mm -> R_o=12mm, ID=21mm -> R_i=10.5mm auto-ignored!)
    tube_centers = [(15.0, 50.0), (15.0, 0.0), (15.0, -50.0), (75.0, 0.0)]
    for cx, cy in tube_centers:
        add_circle(cx, cy, 12.0, "TUBES")
        add_circle(cx, cy, 10.5, "TUBES")  # inner bore (auto-ignored!)

    lines.extend(["0", "ENDSEC", "0", "EOF"])
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
