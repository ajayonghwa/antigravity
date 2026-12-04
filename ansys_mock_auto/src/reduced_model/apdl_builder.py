"""ANSYS APDL / PyMAPDL builder & PyVista 3D visual inspector for Stick Beam models.

Generates validated APDL commands using ``create_mapdl()`` (switches seamlessly
to live PyMAPDL on offline Windows 11 when ``config.USE_MOCK = False``):
- ``BEAM188`` with ``SECTYPE,,BEAM,ASEC`` & ``SECDATA``
- ``MP,DENS,1,0.0`` (default decoupled mass) or actual solid density if enabled
- ``MASS21`` (``KEYOPT,2,3,0``) with principal-axis ``LOCAL``/``NROTAT`` alignment
  and ``CERIG`` rigid offset link when CoG != spine node
- Optional ``COMBIN14`` springs
- Geometry-based ``select_nodes_by_bbox`` / ``select_nodes_by_z`` boundary conditions
  (zero hardcoded topology/node IDs in constraints!)
- ``ANTYPE,MODAL``, ``MODOPT,LANB``, ``MXPAND``, ``ALLSEL``, ``SOLVE``
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np

import config
from src.mock_ansys.factory import create_mapdl
from src.mock_ansys.mock_mapdl import MockMAPDL, select_nodes_by_bbox
from src.mock_ansys.validation import ValidationReport
from .models import StickBeamModel


def _rotation_matrix_to_ansys_euler_deg(rot_3x3: np.ndarray) -> tuple[float, float, float]:
    """Convert a right-handed 3x3 principal axes matrix to ANSYS LOCAL (THXY, THYZ, THZX) deg.

    ANSYS ``LOCAL`` applies intrinsic rotations in order:
      1) ``THXY`` about global Z (X -> Y)
      2) ``THYZ`` about new X (Y -> Z)
      3) ``THZX`` about new Y (Z -> X)
    i.e., ``R = Rz(alpha) @ Rx(beta) @ Ry(gamma)``.
    """
    r21 = float(np.clip(rot_3x3[2, 1], -1.0, 1.0))
    beta = math.asin(r21)
    cos_b = math.cos(beta)
    if abs(cos_b) > 1e-6:
        alpha = math.atan2(-float(rot_3x3[0, 1]), float(rot_3x3[1, 1]))
        gamma = math.atan2(-float(rot_3x3[2, 0]), float(rot_3x3[2, 2]))
    else:
        gamma = 0.0
        alpha = math.atan2(float(rot_3x3[1, 0]), float(rot_3x3[0, 0]))
    return (math.degrees(alpha), math.degrees(beta), math.degrees(gamma))


def build_beam_modal_apdl(
    model: StickBeamModel,
    *,
    num_modes: int = 12,
    use_mock: bool | None = None,
    output_inp_path: Path | str | None = None,
) -> tuple[Path | None, ValidationReport | None]:
    """Build and validate an ANSYS MAPDL modal analysis script for ``StickBeamModel``."""
    mapdl = create_mapdl(use_mock=use_mock)
    is_mock = isinstance(mapdl, MockMAPDL)

    mapdl.prep7()
    mapdl.run(f"! Reduced Stick Beam Modal Model: {model.name} (units: {config.UNIT_SYSTEM})")

    # 1) Element types
    mapdl.et(1, "BEAM188")
    mapdl.et(2, "MASS21")
    mapdl.keyopt(2, 3, 0)  # 3D mass with rotary inertia (MX, MY, MZ, IXX, IYY, IZZ)
    if model.springs:
        mapdl.et(3, "COMBIN14")

    # 2) Material (DENS=0 by default for decoupled mass-stiffness tuning)
    beam_dens = 0.0 if model.beam_density_zero else model.material.density_tonne_mm3
    mapdl.mp("EX", 1, model.material.youngs_modulus_mpa)
    mapdl.mp("PRXY", 1, model.material.poissons_ratio)
    mapdl.mp("DENS", 1, beam_dens)

    # 3) Spine nodes
    for nid in sorted(model.nodes.keys()):
        x, y, z = model.nodes[nid]
        mapdl.n(nid, round(x, 6), round(y, 6), round(z, 6))

    # Orientation node (+X direction) for vertical Z-spine BEAM188 alignment
    next_nid = max(model.nodes.keys()) + 100
    spine_xs = [c[0] for c in model.nodes.values()]
    spine_ys = [c[1] for c in model.nodes.values()]
    spine_zs = [c[2] for c in model.nodes.values()]
    orient_nid = next_nid
    next_nid += 1
    mapdl.n(
        orient_nid,
        round(max(spine_xs) + 1000.0, 4),
        round(float(np.mean(spine_ys)), 4),
        round(float(np.mean(spine_zs)), 4),
    )

    # 4) Beam sections (SECTYPE ASEC) & BEAM188 elements
    mapdl.type(1)
    mapdl.mat(1)
    for seg in model.segments:
        sec = seg.section
        mapdl.sectype(seg.segment_id, "BEAM", "ASEC", seg.label[:8])
        # SECDATA, A, Iyy, Iyz, Izz, Iw, J (Iyz=0.0 matches solver principal-axis tuning)
        mapdl.secdata(
            round(sec.area_mm2, 6),
            round(sec.iyy_mm4, 6),
            0.0,
            round(sec.izz_mm4, 6),
            0.0,
            round(sec.j_mm4, 6),
        )
        mapdl.secnum(seg.segment_id)
        mapdl.e(seg.node_i, seg.node_j, orient_nid)

    # 5) Lumped 6-DOF MASS21 elements at exact slice CoGs with principal-axis alignment & CERIG offset
    mapdl.type(2)
    next_real = 10
    next_csys = 11
    for lm in model.lumped_masses:
        cx, cy, cz = lm.cog_mm
        ax, ay, az = model.nodes[lm.attached_node_id]
        offset_dist = math.dist((cx, cy, cz), (ax, ay, az))

        # Place MASS21 at exact CoG if offset > tolerance, else directly on attached spine node
        if offset_dist > config.GEOM_TOL:
            mass_nid = next_nid
            next_nid += 1
            mapdl.n(mass_nid, round(cx, 6), round(cy, 6), round(cz, 6))
        else:
            mass_nid = lm.attached_node_id

        # Align nodal CSYS to principal inertia axes so off-diagonal Ixy/Ixz/Iyz are preserved.
        # IMPORTANT: Select the node in global CSYS=0 BEFORE calling LOCAL (which switches active CSYS)!
        axes_mat = np.array(lm.principal_axes_3x3, dtype=float)
        thxy, thyz, thzx = _rotation_matrix_to_ansys_euler_deg(axes_mat)
        if max(abs(thxy), abs(thyz), abs(thzx)) > 0.05:
            mapdl.csys(0)
            select_nodes_by_bbox(
                mapdl,
                cx,
                cx,
                cy,
                cy,
                cz,
                cz,
                component_name=f"MNODE_{lm.mass_id:02d}",
                tol=max(config.GEOM_TOL, 1e-3),
            )
            mapdl.local(
                next_csys,
                0,
                round(cx, 6),
                round(cy, 6),
                round(cz, 6),
                round(thxy, 4),
                round(thyz, 4),
                round(thzx, 4),
            )
            mapdl.nrotat("ALL")
            mapdl.allsel()
            mapdl.csys(0)
            next_csys += 1

        ip1, ip2, ip3 = lm.principal_inertia_tonne_mm2
        mapdl.r(
            next_real,
            lm.mass_tonne,
            lm.mass_tonne,
            lm.mass_tonne,
            ip1,
            ip2,
            ip3,
        )
        mapdl.real(next_real)
        mapdl.e(mass_nid)
        next_real += 1

        # Rigid link (CERIG) from attached spine node to offset CoG node
        if offset_dist > config.GEOM_TOL:
            mapdl.cerig(lm.attached_node_id, mass_nid, "ALL")

    # 6) Optional COMBIN14 springs (per active DOF)
    if model.springs:
        dof_keyopt2 = [1, 2, 3, 4, 5, 6]  # UX, UY, UZ, ROTX, ROTY, ROTZ
        for sp in model.springs:
            xi, yi, zi = model.nodes[sp.node_i]
            if sp.node_j is None:
                ground_nid = next_nid
                next_nid += 1
                mapdl.n(ground_nid, round(xi, 6), round(yi, 6), round(zi - 1.0, 6))
                select_nodes_by_bbox(
                    mapdl,
                    xi,
                    xi,
                    yi,
                    yi,
                    zi - 1.0,
                    zi - 1.0,
                    component_name=f"SPR_GND_{sp.spring_id:02d}",
                    tol=max(config.GEOM_TOL, 1e-3),
                )
                mapdl.d("ALL", "ALL", 0.0)
                mapdl.allsel()
                target_j = ground_nid
            else:
                target_j = sp.node_j

            stiffs = (sp.kx, sp.ky, sp.kz, sp.krx, sp.kry, sp.krz)
            for k_val, kopt2 in zip(stiffs, dof_keyopt2):
                if k_val <= 0.0:
                    continue
                et_id = 30 + sp.spring_id * 10 + kopt2
                mapdl.et(et_id, "COMBIN14")
                mapdl.keyopt(et_id, 2, kopt2)
                mapdl.type(et_id)
                mapdl.r(next_real, k_val)
                mapdl.real(next_real)
                mapdl.e(sp.node_i, target_j)
                next_real += 1

    # 7) Geometric Boundary Conditions (zero hardcoded node IDs!)
    mapdl.solu()
    mapdl.antype("MODAL")
    mapdl.modopt("LANB", int(num_modes))
    mapdl.mxpand(int(num_modes), "", "", "YES")

    for bc_idx, bc in enumerate(model.boundary_conditions, start=1):
        bx, by, bz = model.nodes[bc.node_id]
        cname = f"BC_FIX_{bc_idx:02d}"
        select_nodes_by_bbox(
            mapdl,
            bx,
            bx,
            by,
            by,
            bz,
            bz,
            component_name=cname,
            tol=max(config.GEOM_TOL, 1e-3),
        )
        mapdl.cmsel("S", cname)
        if set(d.upper() for d in bc.dofs) >= {"UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"} or "ALL" in [
            d.upper() for d in bc.dofs
        ]:
            mapdl.d("ALL", "ALL", 0.0)
        else:
            for d_lab in bc.dofs:
                mapdl.d("ALL", d_lab.upper(), 0.0)
        mapdl.allsel()

    mapdl.allsel()
    mapdl.solve()
    mapdl.finish()

    report: ValidationReport | None = None
    saved_path: Path | None = None
    if is_mock:
        report = mapdl.validate()
        if output_inp_path is not None:
            saved_path = mapdl.export_apdl_script(output_inp_path)
    elif output_inp_path is not None:
        saved_path = Path(output_inp_path)
    return saved_path, report


def render_stick_beam_snapshot(
    model: StickBeamModel,
    output_path: Path | str,
    *,
    source_step: Path | str | None = None,
) -> Path:
    """Render 3D visual check: translucent solid silhouette + Beam spine + MASS21 CoGs + CERIG links."""
    import pyvista as pv

    from src.geometry.mesher import mesh_step_files
    from src.visualization.inspector import mesh_to_pyvista

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(off_screen=True, window_size=(1280, 960))
    plotter.set_background("white")

    # 1) Optional translucent 3D solid silhouette for direct geometry alignment check
    if source_step is not None and Path(source_step).exists():
        mesh = mesh_step_files(source_step, mesh_size_min=15.0, mesh_size_max=40.0, conformal=False)
        grid = mesh_to_pyvista(mesh)
        plotter.add_mesh(
            grid,
            color="#c9d1d9",
            opacity=0.22,
            show_edges=False,
            label="Original 3D Solid",
        )

    # 2) Beam spine segments (thick blue tubes)
    for idx, seg in enumerate(model.segments):
        p1 = model.nodes[seg.node_i]
        p2 = model.nodes[seg.node_j]
        line = pv.Line(p1, p2)
        plotter.add_mesh(
            line,
            color="#1d4ed8",
            line_width=6.0,
            label="BEAM188 Spine (DENS=0)" if (idx == 0 and model.beam_density_zero) else ("BEAM188 Spine" if idx == 0 else None),
        )

    # 3) Spine nodes
    spine_pts = np.array([model.nodes[nid] for nid in sorted(model.nodes.keys())], dtype=float)
    plotter.add_points(
        pv.PolyData(spine_pts),
        color="#0f172a",
        point_size=10.0,
        render_points_as_spheres=True,
        label="Spine Nodes",
    )

    # 4) MASS21 CoG spheres + CERIG offset links
    if model.lumped_masses:
        cog_pts = np.array([m.cog_mm for m in model.lumped_masses], dtype=float)
        plotter.add_points(
            pv.PolyData(cog_pts),
            color="#e63946",
            point_size=18.0,
            render_points_as_spheres=True,
            label=f"MASS21 CoGs ({len(model.lumped_masses)} slices)",
        )
        added_link_label = False
        for lm in model.lumped_masses:
            p_spine = model.nodes[lm.attached_node_id]
            if math.dist(p_spine, lm.cog_mm) > 0.5:
                link = pv.Line(p_spine, lm.cog_mm)
                plotter.add_mesh(
                    link,
                    color="#f4a261",
                    line_width=3.5,
                    label="CERIG Offset Link" if not added_link_label else None,
                )
                added_link_label = True

    dens_tag = "DENS=0" if model.beam_density_zero else "DENS>0"
    plotter.add_title(
        f"Reduced Stick Beam + MASS21 Verification ({dens_tag}, mm)",
        font_size=12,
        color="black",
    )
    plotter.add_axes()
    plotter.add_legend(loc="lower right", bcolor=(0.97, 0.97, 0.97), border=True)
    plotter.view_isometric()
    plotter.show(screenshot=str(out), auto_close=True)
    return out
