"""ANSYS Workbench & Classic MAPDL Command Snippet exporters for Expansion Crash Pads.

Provides three ready-to-paste APDL generators:
  1. `generate_user300_workbench_snippet`:
       Exact USER300 UPF snippet (3D NLGEOM spherical-joint swing + Cowper-Symonds
       + bottoming-out + tilt angle post-processing).
  2. `generate_method1_6pad_apdl_macro`:
       Complete 6-pad Method-1 Workbench Named Selection swap (`CM_PAD_XY`, `CM_PAD_Z`).
  3. `generate_combin39_fallback_snippet`:
       Zero-DLL native ANSYS COMBIN39 quasi-static approximation (when Fortran compiler
       is unavailable on the target PC).
"""

from __future__ import annotations

from typing import Optional

from crash_pad.core.expansion_tube import ExpansionTubeAbsorber, ExpansionTubeParams
from crash_pad.core.materials import MaterialModel, get_material
from crash_pad.upf.upf_config import (
    N_REAL_CONST,
    N_RSLT_VAR,
    N_SAVE_VARS,
    UnitSystem,
    pack_real_constants,
)


def _fmt_real_cards(rc, et_id: str) -> str:
    """Format 14 Real Constants into APDL R + RMORE cards (6 entries per card, full precision)."""
    v = [f"{float(x):.10g}" for x in rc]
    lines = [
        f"R,     {et_id}, {', '.join(v[0:6])}",
        f"RMORE, {', '.join(v[6:12])}",
        f"RMORE, {', '.join(v[12:14])}",
    ]
    return "\n".join(lines)


def generate_user300_workbench_snippet(
    params: ExpansionTubeParams,
    material: MaterialModel | str = "S235_mild_steel",
    *,
    bidirectional: bool = False,
    unit_system: UnitSystem = "mm",
    target_cm_name: Optional[str] = None,
    et_id: str = "_sid",
    emit_usrelem_header: bool = True,
) -> str:
    """Generate an ANSYS Workbench Command Snippet for the USER300 Expansion Crash Pad.

    If `target_cm_name` is None (default): insert directly under Connection > Spring
    (Workbench defines `_sid` automatically).
    If `target_cm_name` is given: swaps all 2-node spring elements in that Element Named Selection.
    """
    mat = get_material(material) if isinstance(material, str) else material
    rc = pack_real_constants(params, mat, unit_system=unit_system)
    ab = ExpansionTubeAbsorber(params, mat)
    ch = ab.characteristics()

    kopt1 = 1 if bidirectional else 0
    kopt2 = 1 if params.yield_criterion == "von_mises" else 0
    unit_label = "mm-tonne-s-N-MPa" if unit_system == "mm" else "m-kg-s-N-Pa"
    eid = "300" if (target_cm_name is not None and et_id == "_sid") else et_id

    lines = [
        "! ===========================================================================",
        "! ANSYS USER300 UPF Command Snippet — Expansion-Type Tube Crash Pad",
        f"! Material: {mat.name} | Unit System: {unit_label}",
        f"! Quasi-static F_ss = {ch.F_ss/1e3:.2f} kN | Stroke = {params.stroke_length*1e3:.1f} mm | "
        f"SF_yield = {ch.SF_yield:.2f} | SF_euler = {ch.SF_euler:.2f}",
        "! Requires: Built USER300 DLL in ANS_USER_PATH (or ANS_USER_PATH_261) + NLGEOM,ON",
        "! ===========================================================================",
    ]
    if emit_usrelem_header:
        lines.extend([
            f"USRELEM, 2, 3, LINE, {N_REAL_CONST}, {N_SAVE_VARS}, {N_RSLT_VAR}, 0, 1, 0, 0",
            "USRDOF, DEFINE, UX, UY, UZ",
        ])
    lines.extend([
        f"ET, {eid}, USER300",
        f"KEYOPT, {eid}, 1, {kopt1}    ! 0=Compression-only (Method 1), 1=Bidirectional",
        f"KEYOPT, {eid}, 2, {kopt2}    ! 0=Tresca, 1=von Mises",
        "! R(1..6)   : D_i0, t_0, D_m, alpha_deg, L_stroke, L_tube",
        "! R(7..12)  : mu, E_mod, sigma_y, K_hard, n_hard, cs_D",
        "! R(13..14) : cs_q, n_par",
        _fmt_real_cards(rc, eid),
    ])

    if target_cm_name is not None:
        lines.extend([
            f"CMSEL, S, {target_cm_name}    ! Must be an Element Named Selection of 2-node springs",
            f"EMODIF, ALL, TYPE, {eid}",
            f"EMODIF, ALL, REAL, {eid}",
            "ALLSEL, ALL",
        ])

    return "\n".join(lines) + "\n"


def generate_method1_6pad_apdl_macro(
    params_xy: ExpansionTubeParams,
    params_z: ExpansionTubeParams,
    material: MaterialModel | str = "S235_mild_steel",
    *,
    cm_xy: str = "CM_PAD_XY",
    cm_z: str = "CM_PAD_Z",
    unit_system: UnitSystem = "mm",
) -> str:
    """Generate a single Workbench snippet swapping both horizontal (4 pads) and vertical (2 pads)."""
    s_xy = generate_user300_workbench_snippet(
        params_xy, material, bidirectional=False, unit_system=unit_system,
        target_cm_name=cm_xy, et_id="_etxy", emit_usrelem_header=False,
    )
    s_z = generate_user300_workbench_snippet(
        params_z, material, bidirectional=False, unit_system=unit_system,
        target_cm_name=cm_z, et_id="_etz", emit_usrelem_header=False,
    )
    header = "\n".join([
        "! ===========================================================================",
        "! Method 1: 3D Orthogonal 6-Pad Expansion Assembly (USER300 UPF)",
        f"!   - Horizontal 4 pads (+X, -X, +Y, -Y): Element Named Selection '{cm_xy}'",
        f"!   - Vertical   2 pads (+Z, -Z):         Element Named Selection '{cm_z}'",
        "! Dynamically allocates non-colliding ET/REAL IDs above Workbench max ET.",
        "! Enable Large Deflection (NLGEOM,ON) in Analysis Settings for 3D joint swing.",
        "! ===========================================================================",
        f"USRELEM, 2, 3, LINE, {N_REAL_CONST}, {N_SAVE_VARS}, {N_RSLT_VAR}, 0, 1, 0, 0",
        "USRDOF, DEFINE, UX, UY, UZ",
        "*GET, _etmax, ETYP, 0, NUM, MAX",
        "_etxy = _etmax + 1",
        "_etz  = _etmax + 2",
        "",
    ])
    return header + s_xy + "\n" + s_z


def generate_combin39_fallback_snippet(
    params: ExpansionTubeParams,
    material: MaterialModel | str = "S235_mild_steel",
    *,
    unit_system: UnitSystem = "mm",
    et_id: str = "_sid",
) -> str:
    """Zero-DLL native ANSYS COMBIN39 quasi-static approximation (no Fortran compiler needed).

    COMBIN39 convention:
      - Deflection D = u_J - u_I along element axis (KEYOPT(4)=1 for 3D longitudinal).
      - Compression lies in the 3rd quadrant (D < 0, F < 0), ordered by strictly
        increasing D from most negative (-L_bot) up to (0, 0) and (+delta_t, 0).
      - KEYOPT(1)=1: Irreversible unloading along initial slope near origin (stiff k_e).
      - KEYOPT(2)=0: Uses explicit 1st/3rd quadrant curve (1st quadrant zero -> compression-only).
    """
    mat = get_material(material) if isinstance(material, str) else material
    ab = ExpansionTubeAbsorber(params, mat)
    ch = ab.characteristics()

    len_scale = 1e3 if unit_system == "mm" else 1.0
    unit_label = "mm-tonne-s-N-MPa" if unit_system == "mm" else "m-kg-s-N-Pa"

    L_c = params.cone_length
    L_s = params.stroke_length
    k_e = ab.elastic_stiffness
    # Stiff initial elastic segment near origin so KEYOPT(1)=1 unloads at elastic slope k_e
    delta_el = min(0.05 * L_c, 0.05 * L_s, max(0.02 * ch.F_ss / k_e, 1e-5))
    f_el = k_e * delta_el

    # Collect strictly positive stroke sample points, sorted & deduplicated
    raw_pos = sorted({
        delta_el,
        min(0.45 * L_c, 0.45 * L_s),
        min(L_c, 0.85 * L_s),
        L_s,
        L_s * 1.05,
    })
    # Ensure strictly increasing forces along compressive stroke
    comp_pts = []
    prev_f = 0.0
    for idx, x in enumerate(raw_pos):
        f_val = f_el if idx == 0 else ab.envelope_force(x, velocity=0.0)
        if f_val <= prev_f:
            f_val = prev_f * 1.002 + 1.0
        comp_pts.append((x, f_val))
        prev_f = f_val

    # Map to 3rd quadrant (-x, -f) in ascending D order, followed by (0, 0) and (+10, 0)
    curve = [(-x * len_scale, -f) for x, f in reversed(comp_pts)]
    curve.append((0.0, 0.0))
    curve.append((max(10.0, 0.1 * L_s * len_scale), 0.0))

    vals = []
    for d_val, f_val in curve:
        vals.append(f"{d_val:.8g}")
        vals.append(f"{f_val:.8g}")

    # Pack 6 values per R / RMORE card
    r_lines = [f"R,     {et_id}, {', '.join(vals[0:6])}"]
    for start in range(6, len(vals), 6):
        r_lines.append(f"RMORE, {', '.join(vals[start:start+6])}")

    lines = [
        "! ===========================================================================",
        "! Zero-DLL Native ANSYS COMBIN39 Fallback (Quasi-Static Expansion Tube)",
        f"! Material: {mat.name} | Unit System: {unit_label}",
        f"! Quasi-static F_ss = {ch.F_ss/1e3:.2f} kN | Stroke = {L_s*1e3:.1f} mm",
        "! Compression in 3rd quadrant (D<0, F<0); 1st quadrant zero (compression-only).",
        "! NOTE: Approximates quasi-static irreversible unloading, omits CS rate effect.",
        "! ===========================================================================",
        f"ET, {et_id}, COMBIN39",
        f"KEYOPT, {et_id}, 1, 1     ! Irreversible unloading along initial stiff slope near origin",
        f"KEYOPT, {et_id}, 2, 0     ! Follow explicit 3rd/1st quadrant F-D curve (compression-only)",
        f"KEYOPT, {et_id}, 4, 1     ! 3-D longitudinal option along Node I -> Node J axis",
        *r_lines,
    ]
    return "\n".join(lines) + "\n"
