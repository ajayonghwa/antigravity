"""Deterministic JSON Mechanism Specification -> SymPy KanesMethod Compiler.

Allows small offline LLMs (2B~26B models like Gemma 4 e2b / 26b) to describe
practical mechanical systems in a compact JSON specification instead of writing
error-prone SymPy mechanics boilerplate by hand.

Supported mechanical elements:
  Joints:
    - fixed:            ground point at (x, y)
    - slider_x/y:       1D translation along N.x or N.y
    - shaft:            pure rotational shaft about N.z (for motors, gears, screws)
    - pin_rod:          uniform slender rod hinged at parent (angle_zero: down/right/up)
  Bodies:
    - particle:         point mass at a point
    - rod:              uniform slender rod on a pin_rod joint (I_zz = mL^2/12)
    - rotor:            rotating inertia J on a shaft joint (T = 0.5*J*u^2)
  Power transmission & constraints:
    - rigid_gear_pair:      kinematic ratio (external: q1 + i*q2 = 0, internal: q1 - i*q2 = 0)
    - compliant_gear_mesh:  elastic tooth mesh stiffness k_m, damping c_m, optional backlash
    - lead_screw:           rotational-to-linear pitch constraint x = (lead/(2*pi))*theta,
                            exact thread wedge friction (forward/backdrive efficiency & self-locking),
                            and optional axial thrust reaction extraction
    - loop_closure:         closed-loop 2D pin constraint (e.g., 4-bar linkage, slider-crank)
  Forces / Dissipation:
    - linear_spring / viscous_damper (on sliders)
    - torsional_spring / torsional_damper (on shafts / pin_rods)
    - coulomb_friction:     smooth -mu*N*tanh(u/eps) on sliders or shafts
    - applied_force / applied_torque: constant or symbolic function of time `t`
"""

from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

import numpy as np
import sympy as sp
from sympy.physics.mechanics import (
    KanesMethod,
    Particle,
    Point,
    ReferenceFrame,
    RigidBody,
    dynamicsymbols,
    inertia,
)

from .model import DynamicsModel


DSL_SCHEMA_DOC = """
Output ONLY ONE ```json ... ``` block matching this exact schema (no Python code needed!):

```json
{
  "name": "Short mechanism name",
  "description": "One-sentence physical description",
  "gravity": 9.81,
  "t_span": [0.0, 5.0],
  "coords": [
    {"name": "theta1", "q0": 0.0, "u0": 0.0},
    {"name": "x", "q0": 0.0, "u0": 0.0}
  ],
  "joints": [
    {"name": "O", "type": "fixed", "x": 0.0, "y": 0.0},
    {"name": "screw_shaft", "type": "shaft", "coord": "theta1"},
    {"name": "nut_pt", "type": "slider_x", "parent": "O", "coord": "x"}
  ],
  "bodies": [
    {"name": "screw_rotor", "type": "rotor", "joint": "screw_shaft", "inertia": 0.002},
    {"name": "table", "type": "particle", "at": "nut_pt", "mass": 10.0}
  ],
  "elements": [
    {
      "type": "lead_screw",
      "rot_coord": "theta1",
      "trans_coord": "x",
      "lead": 0.005,
      "pitch_radius": 0.010,
      "friction_mu": 0.05,
      "axial_load_ref": 200.0,
      "extract_axial_force": true
    },
    {"type": "applied_torque", "coord": "theta1", "value": 1.2},
    {"type": "applied_force", "coord": "x", "value": -200.0}
  ],
  "extract_pin_reactions": []
}
```

Supported JSON building blocks:
- `coords`: `[{"name": str, "q0": float, "u0": float}]` (list ALL coordinates; constrained ones are automatically classified as dependent by `rigid_gear_pair`, `lead_screw`, or `loop_closure`!)
- `joints`:
  - `{"name": "O", "type": "fixed", "x": 0.0, "y": 0.0}`
  - `{"name": str, "type": "slider_x" | "slider_y", "parent": str, "coord": str}`
  - `{"name": str, "type": "shaft", "coord": str}` (pure rotation about N.z)
  - `{"name": str, "type": "pin_rod", "parent": str, "coord": str, "length": float, "angle_zero": "down"|"right"|"up"}`
    (Chaining another `pin_rod` with `"parent": "<rod_joint>"` attaches to its tip!)
- `bodies`:
  - `{"name": str, "type": "particle", "at": point_name, "mass": float}`
  - `{"name": str, "type": "rod", "joint": pin_rod_joint_name, "mass": float}`
  - `{"name": str, "type": "rotor", "joint": shaft_joint_name, "inertia": float}`
- `elements` (any combination):
  - `{"type": "linear_spring", "coord": str, "stiffness": float, "rest": 0.0}`
  - `{"type": "viscous_damper", "coord": str, "damping": float}`
  - `{"type": "torsional_spring", "coord": str, "stiffness": float, "rest": 0.0}`
  - `{"type": "torsional_damper", "coord": str, "damping": float}`
  - `{"type": "coulomb_friction", "coord": str, "mu": float, "normal_load": float, "v_eps": 0.002}`
  - `{"type": "applied_force", "coord": str, "value": float_or_expr_in_t}` (e.g., `-200.0` or `"10*sin(5*t)"`)
  - `{"type": "applied_torque", "coord": str, "value": float_or_expr_in_t}`
  - `{"type": "rigid_gear_pair", "coord_1": str, "coord_2": str, "ratio": float, "mesh_type": "external"|"internal", "extract_mesh_torque": true}`
    (Here `ratio = N2/N1 = r2/r1`, so `theta1 + ratio*theta2 = 0` for external mesh; `coord_2` becomes dependent.)
  - `{"type": "compliant_gear_mesh", "coord_1": str, "coord_2": str, "r1": float, "r2": float, "stiffness": float, "damping": float, "mesh_type": "external"|"internal"}`
    (Elastic tooth mesh without rigid constraint — models gear torsional vibration!)
  - `{"type": "lead_screw", "rot_coord": str, "trans_coord": str, "lead": float, "pitch_radius": float, "friction_mu": float, "axial_load_ref": float, "extract_axial_force": true}`
    (`lead` in [m/rev], `trans_coord` becomes dependent via `x = (lead/(2*pi))*theta`. Set `friction_mu: 0.0` for ideal frictionless screw.)
  - `{"type": "ball_screw", "rot_coord": str, "trans_coord": str, "lead": float, "mode": "compliant"|"rigid", "axial_stiffness": float, "axial_damping": float, "efficiency": 0.92, "preload_torque": 0.0}`
    (Dedicated ball screw: `"compliant"` models elastic axial vibration between screw `(lead/2pi)*theta` and nut `x` with no rigid constraint; `"rigid"` enforces kinematic pitch constraint.)
    (Can also specify `"screw_diameter"`, `"screw_length"`, `"nut_stiffness"`, `"youngs_modulus"` instead of `"axial_stiffness"` to compute series axial stiffness automatically!)
  - `{"type": "helical_spring", "coord": str, "wire_diameter": float, "mean_diameter": float, "active_coils": float, "shear_modulus": 79.3e9, "density": 7850.0, "include_spring_mass": true, "damping": 0.0, "rest": 0.0}`
    (Computes exact $k = G d^4 / (8 D^3 N_a)$, Rayleigh effective mass $m_s/3$, surge frequency, and Wahl peak shear stress observable!)
  - `{"type": "leaf_spring", "coord": str, "support": "cantilever"|"simply_supported"|"guided", "length": float, "width": float, "thickness": float, "num_leaves": 1, "youngs_modulus": 207e9, "density": 7850.0, "include_beam_mass": true, "damping": 0.0, "rest": 0.0}`
    (Computes exact beam stiffness $k$, Rayleigh-Ritz effective mass, and peak bending stress observable!)
  - `{"type": "loop_closure", "point_a": str, "point_b": str, "dependent_coords": [str, ...], "axes": ["x", "y"], "extract_reaction": true}`
    (Closes a planar kinematic loop, e.g., 4-bar linkage or slider-crank! `axes` can be `["x", "y"]` or `["y"]`.)
- `extract_pin_reactions`: list of `pin_rod` joint names for (Rx, Ry) reaction extraction.
""".strip()


def _parse_time_expr(val: Any, t_sym: sp.Symbol) -> sp.Expr:
    """Parse a float or safe mathematical string expression in `t`."""
    if isinstance(val, (int, float)):
        return sp.Float(float(val))
    allowed = {
        "t": t_sym,
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "exp": sp.exp,
        "pi": sp.pi,
        "sqrt": sp.sqrt,
        "tanh": sp.tanh,
    }
    return sp.sympify(str(val), locals=allowed)


def compile_dsl_to_model(spec: Dict[str, Any]) -> DynamicsModel:
    """Compile a mechanism JSON specification into an exact SymPy KanesMethod DynamicsModel."""
    t = dynamicsymbols._t
    N = ReferenceFrame("N")

    g_val = float(spec.get("gravity", 9.81))
    g_sym = sp.Symbol("g", positive=True)
    params: Dict[sp.Symbol, float] = {g_sym: g_val}
    y0: Dict[Any, float] = {}

    # Pre-scan elements to identify dependent coordinates (must be ordered after independent in Kane)
    elements = list(spec.get("elements", []) or [])
    dep_coord_names: List[str] = []
    dep_set: Set[str] = set()
    for elem in elements:
        etype = str(elem["type"])
        if etype == "rigid_gear_pair":
            c2 = str(elem["coord_2"])
            if c2 not in dep_set:
                dep_set.add(c2)
                dep_coord_names.append(c2)
        elif etype == "lead_screw":
            ct = str(elem["trans_coord"])
            if ct not in dep_set:
                dep_set.add(ct)
                dep_coord_names.append(ct)
        elif etype == "ball_screw":
            # Only rigid-mode ball screws make trans_coord kinematically dependent;
            # compliant-mode ball screws keep trans_coord independent to capture axial vibration!
            if str(elem.get("mode", "compliant")).lower() == "rigid":
                ct = str(elem["trans_coord"])
                if ct not in dep_set:
                    dep_set.add(ct)
                    dep_coord_names.append(ct)
        elif etype == "loop_closure":
            for dc in elem.get("dependent_coords", []):
                dcs = str(dc)
                if dcs not in dep_set:
                    dep_set.add(dcs)
                    dep_coord_names.append(dcs)

    # 1. Generalized coordinates & speeds (independent first, dependent second!)
    q_map: Dict[str, Any] = {}
    u_map: Dict[str, Any] = {}
    q_ind: List[Any] = []
    u_ind: List[Any] = []
    q_dep: List[Any] = []
    u_dep: List[Any] = []
    kd_eqs: List[sp.Expr] = []

    for c in spec["coords"]:
        cname = str(c["name"])
        qi = dynamicsymbols(cname)
        ui = dynamicsymbols(f"u_{cname}")
        q_map[cname] = qi
        u_map[cname] = ui
        if cname in dep_set:
            q_dep.append(qi)
            u_dep.append(ui)
        else:
            q_ind.append(qi)
            u_ind.append(ui)
        kd_eqs.append(qi.diff(t) - ui)
        y0[qi] = float(c.get("q0", 0.0))
        y0[ui] = float(c.get("u0", 0.0))

    q_all = q_ind + q_dep
    u_all = u_ind + u_dep

    # 2. Build joint tree (frames, points, optional pin reaction auxiliary speeds)
    reaction_joints = set(spec.get("extract_pin_reactions", []) or [])
    points: Dict[str, Point] = {}
    frames: Dict[str, ReferenceFrame] = {"N": N}
    rod_meta: Dict[str, Dict[str, Any]] = {}
    shaft_meta: Dict[str, Dict[str, Any]] = {}
    coord_point_dir: Dict[str, Tuple[Point, Any]] = {}
    coord_frame_axis: Dict[str, Tuple[ReferenceFrame, Any]] = {}

    u_aux_list: List[Any] = []
    aux_syms: List[sp.Symbol] = []
    reaction_loads: List[Tuple[Any, Any]] = []
    observables: Dict[str, sp.Expr] = {}
    extra_notes: List[str] = []

    O_ref = Point("O_ref")
    O_ref.set_vel(N, 0)
    points["O_ref"] = O_ref

    for j in spec["joints"]:
        jname = str(j["name"])
        jtype = str(j["type"])

        if jtype == "fixed":
            px = float(j.get("x", 0.0))
            py = float(j.get("y", 0.0))
            P = O_ref.locatenew(jname, px * N.x + py * N.y)
            P.set_vel(N, 0)
            points[jname] = P

        elif jtype in ("slider_x", "slider_y"):
            parent = points[str(j["parent"])]
            cname = str(j["coord"])
            qi = q_map[cname]
            ui = u_map[cname]
            unit_vec = N.x if jtype == "slider_x" else N.y
            P = parent.locatenew(jname, qi * unit_vec)
            P.set_vel(N, parent.vel(N) + ui * unit_vec)
            points[jname] = P
            coord_point_dir[cname] = (P, unit_vec)

        elif jtype == "shaft":
            cname = str(j["coord"])
            qi = q_map[cname]
            ui = u_map[cname]
            F = N.orientnew(f"F_{jname}", "Axis", [qi, N.z])
            F.set_ang_vel(N, ui * N.z)
            P = O_ref.locatenew(jname, 0)
            P.set_vel(N, 0)
            frames[jname] = F
            points[jname] = P
            coord_frame_axis[cname] = (F, N.z)
            shaft_meta[jname] = {"frame": F, "point": P, "coord": cname}

        elif jtype == "pin_rod":
            parent_name = str(j["parent"])
            parent = points[parent_name]
            cname = str(j["coord"])
            qi = q_map[cname]
            ui = u_map[cname]
            L_val = float(j["length"])
            L_sym = sp.Symbol(f"L_{jname}", positive=True)
            params[L_sym] = L_val

            angle_zero = str(j.get("angle_zero", "down")).lower()
            F = N.orientnew(f"F_{jname}", "Axis", [qi, N.z])
            F.set_ang_vel(N, ui * N.z)
            frames[jname] = F
            coord_frame_axis[cname] = (F, N.z)

            if angle_zero == "down":
                rod_dir = -F.y
            elif angle_zero == "up":
                rod_dir = F.y
            elif angle_zero == "right":
                rod_dir = F.x
            else:
                raise ValueError(f"Unknown angle_zero '{angle_zero}' for joint '{jname}'")

            if jname in reaction_joints:
                u_rx, u_ry = dynamicsymbols(f"u_aux_{jname}_x u_aux_{jname}_y")
                Rx, Ry = sp.symbols(f"R_{jname}_x R_{jname}_y", real=True)
                u_aux_list.extend([u_rx, u_ry])
                aux_syms.extend([Rx, Ry])

                P_child = parent.locatenew(f"{jname}_hinge", 0)
                P_child.set_vel(N, parent.vel(N) + u_rx * N.x + u_ry * N.y)
                reaction_loads.append((P_child, Rx * N.x + Ry * N.y))
                reaction_loads.append((parent, -(Rx * N.x + Ry * N.y)))
                base_pt = P_child
            else:
                base_pt = parent

            G = base_pt.locatenew(f"G_{jname}", (L_sym / 2) * rod_dir)
            G.v2pt_theory(base_pt, N, F)
            Tip = base_pt.locatenew(f"{jname}_tip", L_sym * rod_dir)
            Tip.v2pt_theory(base_pt, N, F)

            points[f"{jname}_base"] = base_pt
            points[f"G_{jname}"] = G
            points[f"{jname}_tip"] = Tip
            points[jname] = Tip  # Default attachment point for child links/masses is Tip
            rod_meta[jname] = {"frame": F, "G": G, "tip": Tip, "L_sym": L_sym, "base": base_pt}
        else:
            raise ValueError(f"Unsupported joint type: {jtype}")

    # 3. Bodies & Gravity Loads
    bodies: List[Any] = []
    loads: List[Tuple[Any, Any]] = list(reaction_loads)
    V_expr: sp.Expr = sp.Integer(0)
    shafts_with_rotor: Set[str] = set()
    slider_gravity_load: Dict[str, float] = {}

    for b in spec["bodies"]:
        bname = str(b["name"])
        btype = str(b["type"])

        if btype == "particle":
            m_val = float(b["mass"])
            m_sym = sp.Symbol(f"m_{bname}", positive=True)
            params[m_sym] = m_val
            pt_name = str(b["at"])
            if pt_name not in points:
                raise ValueError(
                    f"Body '{bname}' references unknown joint/point '{pt_name}'. "
                    f"Available points: {[k for k in points if k != 'O_ref']}. "
                    f"Add a 'slider_x' or 'slider_y' joint in `joints` with name '{pt_name}' (or attach to an existing joint)."
                )
            P = points[pt_name]
            part = Particle(bname, P, m_sym)
            bodies.append(part)
            if g_val != 0.0:
                loads.append((P, -m_sym * g_sym * N.y))
                V_expr += m_sym * g_sym * P.pos_from(O_ref).dot(N.y)
                # Track vertical gravity load on slider_y coordinates for lead_screw friction fallback
                for cname_k, (pt_k, uvec_k) in coord_point_dir.items():
                    if pt_k == P and uvec_k == N.y:
                        slider_gravity_load[cname_k] = slider_gravity_load.get(cname_k, 0.0) + m_val * g_val

        elif btype == "rod":
            m_val = float(b["mass"])
            m_sym = sp.Symbol(f"m_{bname}", positive=True)
            params[m_sym] = m_val
            jname = str(b["joint"])
            meta = rod_meta[jname]
            F = meta["frame"]
            G = meta["G"]
            L_sym = meta["L_sym"]
            I_rod = inertia(F, 0, 0, sp.Rational(1, 12) * m_sym * L_sym**2)
            rb = RigidBody(bname, G, F, m_sym, (I_rod, G))
            bodies.append(rb)
            if g_val != 0.0:
                loads.append((G, -m_sym * g_sym * N.y))
                V_expr += m_sym * g_sym * G.pos_from(O_ref).dot(N.y)

        elif btype == "rotor":
            J_val = float(b["inertia"])
            J_sym = sp.Symbol(f"J_{bname}", positive=True)
            params[J_sym] = J_val
            jname = str(b["joint"])
            meta = shaft_meta[jname]
            F = meta["frame"]
            P = meta["point"]
            I_rot = inertia(F, 0, 0, J_sym)
            # Zero translational mass (fixed shaft axis); pure rotational inertia J_sym about N.z
            rb = RigidBody(bname, P, F, sp.Integer(0), (I_rot, P))
            bodies.append(rb)
            shafts_with_rotor.add(jname)

        else:
            raise ValueError(f"Unsupported body type: {btype}")

    # Guardrail: every defined shaft joint must have a rotor inertia attached
    missing_rotors = [sname for sname in shaft_meta if sname not in shafts_with_rotor]
    if missing_rotors:
        raise ValueError(
            f"Shaft joint(s) {missing_rotors} have no `rotor` body attached. "
            "Every `shaft` joint must have a matching `rotor` body with its inertia J."
        )

    # Pre-collect constant applied_force values per coord for automatic lead_screw friction fallback
    applied_force_by_coord: Dict[str, float] = {}
    for elem in elements:
        if str(elem["type"]) == "applied_force" and isinstance(elem.get("value"), (int, float)):
            cname_f = str(elem["coord"])
            applied_force_by_coord[cname_f] = applied_force_by_coord.get(cname_f, 0.0) + float(elem["value"])

    # 4. Elements: Springs, Dampers, Friction, Applied Loads, Gears, Lead Screws, Loop Closures
    is_conservative = True
    has_external_forcing = False
    P_nc_expr: sp.Expr = sp.Integer(0)
    hol_cons: List[sp.Expr] = []
    vel_cons: List[sp.Expr] = []

    for idx, elem in enumerate(elements):
        etype = str(elem["type"])

        if etype == "linear_spring":
            cname = str(elem["coord"])
            qi = q_map[cname]
            k_sym = sp.Symbol(f"k_{cname}_{idx}", positive=True)
            params[k_sym] = float(elem["stiffness"])
            rest_val = float(elem.get("rest", 0.0))
            P, uvec = coord_point_dir[cname]
            loads.append((P, -k_sym * (qi - rest_val) * uvec))
            V_expr += sp.Rational(1, 2) * k_sym * (qi - rest_val) ** 2

        elif etype == "viscous_damper":
            cname = str(elem["coord"])
            ui = u_map[cname]
            c_sym = sp.Symbol(f"c_{cname}_{idx}", positive=True)
            params[c_sym] = float(elem["damping"])
            P, uvec = coord_point_dir[cname]
            loads.append((P, -c_sym * ui * uvec))
            P_nc_expr += (-c_sym * ui) * ui
            is_conservative = False

        elif etype == "torsional_spring":
            cname = str(elem["coord"])
            qi = q_map[cname]
            kt_sym = sp.Symbol(f"kt_{cname}_{idx}", positive=True)
            params[kt_sym] = float(elem["stiffness"])
            rest_val = float(elem.get("rest", 0.0))
            F, axis = coord_frame_axis[cname]
            loads.append((F, -kt_sym * (qi - rest_val) * axis))
            V_expr += sp.Rational(1, 2) * kt_sym * (qi - rest_val) ** 2

        elif etype == "torsional_damper":
            cname = str(elem["coord"])
            ui = u_map[cname]
            ct_sym = sp.Symbol(f"ct_{cname}_{idx}", positive=True)
            params[ct_sym] = float(elem["damping"])
            F, axis = coord_frame_axis[cname]
            loads.append((F, -ct_sym * ui * axis))
            P_nc_expr += (-ct_sym * ui) * ui
            is_conservative = False

        elif etype == "coulomb_friction":
            cname = str(elem["coord"])
            ui = u_map[cname]
            mu_val = float(elem["mu"])
            N_val = float(elem["normal_load"])
            v_eps = float(elem.get("v_eps", 0.002))
            f_mag = mu_val * N_val * sp.tanh(ui / v_eps)
            if cname in coord_point_dir:
                P, uvec = coord_point_dir[cname]
                loads.append((P, -f_mag * uvec))
            elif cname in coord_frame_axis:
                F, axis = coord_frame_axis[cname]
                loads.append((F, -f_mag * axis))
            else:
                raise ValueError(f"coulomb_friction coord '{cname}' not linked to slider or shaft")
            P_nc_expr += (-f_mag) * ui
            is_conservative = False

        elif etype == "applied_force":
            cname = str(elem["coord"])
            f_expr = _parse_time_expr(elem["value"], t)
            P, uvec = coord_point_dir[cname]
            loads.append((P, f_expr * uvec))
            P_nc_expr += f_expr * u_map[cname]
            is_conservative = False
            has_external_forcing = True

        elif etype == "applied_torque":
            cname = str(elem["coord"])
            tau_expr = _parse_time_expr(elem["value"], t)
            F, axis = coord_frame_axis[cname]
            loads.append((F, tau_expr * axis))
            P_nc_expr += tau_expr * u_map[cname]
            is_conservative = False
            has_external_forcing = True

        elif etype == "rigid_gear_pair":
            c1 = str(elem["coord_1"])
            c2 = str(elem["coord_2"])
            ratio_val = float(elem["ratio"])
            mesh_type = str(elem.get("mesh_type", "external")).lower()
            sgn = 1 if mesh_type == "external" else -1
            i_sym = sp.Symbol(f"i_gear_{idx}", positive=True)
            params[i_sym] = ratio_val

            q1, q2 = q_map[c1], q_map[c2]
            u1, u2 = u_map[c1], u_map[c2]

            # Holonomic constraint: q1 + sgn * i * q2 = 0  (external: opposite rotation)
            hol_cons.append(q1 + sgn * i_sym * q2)

            if elem.get("extract_mesh_torque", False):
                u_g = dynamicsymbols(f"u_aux_gear_{idx}")
                T_mesh = sp.Symbol(f"T_gear_{idx}", real=True)
                u_aux_list.append(u_g)
                aux_syms.append(T_mesh)
                # Virtual slip u_g = u1 + sgn * i * u2 -> T_mesh is torque transmitted on shaft 1
                vel_cons.append(u1 + sgn * i_sym * u2 - u_g)
                F1, ax1 = coord_frame_axis[c1]
                F2, ax2 = coord_frame_axis[c2]
                loads.append((F1, T_mesh * ax1))
                loads.append((F2, sgn * i_sym * T_mesh * ax2))
            else:
                vel_cons.append(u1 + sgn * i_sym * u2)

        elif etype == "compliant_gear_mesh":
            c1 = str(elem["coord_1"])
            c2 = str(elem["coord_2"])
            r1_val = float(elem["r1"])
            r2_val = float(elem["r2"])
            km_val = float(elem["stiffness"])
            cm_val = float(elem.get("damping", 0.0))
            mesh_type = str(elem.get("mesh_type", "external")).lower()
            sgn = 1 if mesh_type == "external" else -1

            r1_s, r2_s = sp.symbols(f"r1_g{idx} r2_g{idx}", positive=True)
            km_s = sp.Symbol(f"km_g{idx}", positive=True)
            params[r1_s] = r1_val
            params[r2_s] = r2_val
            params[km_s] = km_val

            q1, q2 = q_map[c1], q_map[c2]
            u1, u2 = u_map[c1], u_map[c2]
            delta = r1_s * q1 + sgn * r2_s * q2
            delta_dot = r1_s * u1 + sgn * r2_s * u2

            F_mesh = km_s * delta
            V_expr += sp.Rational(1, 2) * km_s * delta**2
            if cm_val > 0.0:
                cm_s = sp.Symbol(f"cm_g{idx}", positive=True)
                params[cm_s] = cm_val
                F_mesh = F_mesh + cm_s * delta_dot
                P_nc_expr += -cm_s * delta_dot**2
                is_conservative = False

            F1, ax1 = coord_frame_axis[c1]
            F2, ax2 = coord_frame_axis[c2]
            loads.append((F1, -r1_s * F_mesh * ax1))
            loads.append((F2, -sgn * r2_s * F_mesh * ax2))
            observables[f"F_mesh_{idx}"] = F_mesh

        elif etype == "lead_screw":
            cr = str(elem["rot_coord"])
            ct = str(elem["trans_coord"])
            lead_val = float(elem["lead"])  # [m / rev]
            rm_val = float(elem.get("pitch_radius", lead_val / (2.0 * np.pi * 0.08)))
            mu_val = float(elem.get("friction_mu", 0.0))
            F_ref_val = float(elem.get("axial_load_ref", 0.0))
            if mu_val > 0.0 and F_ref_val == 0.0:
                # Auto-infer opposing axial load from gravity on vertical slider or applied_force
                inferred = slider_gravity_load.get(ct, 0.0) - applied_force_by_coord.get(ct, 0.0)
                if abs(inferred) > 0.0:
                    F_ref_val = inferred
            w_eps = float(elem.get("w_eps", 0.02))

            p_sym = sp.Symbol(f"p_screw_{idx}", positive=True)
            params[p_sym] = lead_val
            pitch_ratio = p_sym / (2 * sp.pi)  # [m / rad]

            q_r, q_t = q_map[cr], q_map[ct]
            u_r, u_t = u_map[cr], u_map[ct]

            # Holonomic pitch constraint: x - (p / 2pi) * theta = 0
            hol_cons.append(q_t - pitch_ratio * q_r)

            F_rot, ax_rot = coord_frame_axis[cr]
            P_tr, uvec_tr = coord_point_dir[ct]

            if elem.get("extract_axial_force", True):
                u_sc = dynamicsymbols(f"u_aux_screw_{idx}")
                F_ax = sp.Symbol(f"F_screw_axial_{idx}", real=True)
                u_aux_list.append(u_sc)
                aux_syms.append(F_ax)
                # Virtual nut slip u_sc = u_t - (p/2pi)*u_r
                # Workless internal pair: +F_ax on nut (along +uvec_tr), -F_ax*(p/2pi) torque on screw!
                vel_cons.append(u_t - pitch_ratio * u_r - u_sc)
                loads.append((P_tr, F_ax * uvec_tr))
                loads.append((F_rot, -pitch_ratio * F_ax * ax_rot))
            else:
                vel_cons.append(u_t - pitch_ratio * u_r)

            # Exact screw thread wedge friction torque (Shigley/Norton):
            #   tan(lambda) = p / (2*pi*r_m),  phi = atan(mu)
            #   Forward driving: T = F_a * r_m * tan(lambda + phi)
            #   Backdriving:     T = F_a * r_m * tan(lambda - phi)  (self-locking if mu >= tan(lambda))
            tan_lam = lead_val / (2.0 * np.pi * rm_val)
            lam_rad = float(np.arctan(tan_lam))
            phi_rad = float(np.arctan(mu_val))
            eta_fwd = float(tan_lam / np.tan(lam_rad + phi_rad)) if mu_val > 0 else 1.0
            self_locking = bool(mu_val >= tan_lam and mu_val > 0)
            eta_back = (
                0.0
                if self_locking
                else (float(np.tan(lam_rad - phi_rad) / tan_lam) if mu_val > 0 else 1.0)
            )
            extra_notes.append(
                f"Lead screw #{idx}: lead={lead_val*1e3:.2f} mm, r_m={rm_val*1e3:.2f} mm, "
                f"lead_angle={np.rad2deg(lam_rad):.2f} deg, mu={mu_val:.3f} -> "
                f"eta_fwd={eta_fwd*100:.1f}%, eta_back={eta_back*100:.1f}%, self_locking={self_locking}"
            )

            if mu_val > 0.0 and abs(F_ref_val) > 0.0:
                sec2_lam = 1.0 + tan_lam**2
                s_w = sp.tanh(u_r / w_eps)
                sgn_F = 1.0 if F_ref_val >= 0 else -1.0
                F_mag = abs(F_ref_val)
                # Exact excess thread friction torque over ideal pitch torque (p/2pi)*F_a:
                T_thread_fric = -(
                    F_mag * rm_val * mu_val * sec2_lam * s_w
                    / (1.0 - mu_val * tan_lam * sgn_F * s_w)
                )
                loads.append((F_rot, T_thread_fric * ax_rot))
                observables[f"T_screw_fric_{idx}"] = T_thread_fric
                P_nc_expr += T_thread_fric * u_r
                is_conservative = False

        elif etype == "ball_screw":
            cr = str(elem["rot_coord"])
            ct = str(elem["trans_coord"])
            lead_val = float(elem["lead"])
            bs_mode = str(elem.get("mode", "compliant")).lower()
            eta_val = float(elem.get("efficiency", 0.92))
            preload_tau = float(elem.get("preload_torque", 0.0))
            w_eps = float(elem.get("w_eps", 0.02))

            p_sym = sp.Symbol(f"p_bs_{idx}", positive=True)
            params[p_sym] = lead_val
            pitch_ratio = p_sym / (2 * sp.pi)

            q_r, q_t = q_map[cr], q_map[ct]
            u_r, u_t = u_map[cr], u_map[ct]
            F_rot, ax_rot = coord_frame_axis[cr]
            P_tr, uvec_tr = coord_point_dir[ct]

            if bs_mode == "compliant":
                # Series axial stiffness: 1/k_eq = 1/k_shaft + 1/k_nut + 1/k_bearing
                if "axial_stiffness" in elem and elem["axial_stiffness"] is not None:
                    k_eq_val = float(elem["axial_stiffness"])
                else:
                    d_s = float(elem.get("screw_diameter", 0.020))
                    L_s = float(elem.get("screw_length", 0.50))
                    E_s = float(elem.get("youngs_modulus", 207e9))
                    k_shaft = E_s * (np.pi * d_s**2 / 4.0) / L_s
                    k_nut = float(elem.get("nut_stiffness", 2.0e8))
                    k_brg = float(elem.get("bearing_stiffness", 3.0e8))
                    k_eq_val = 1.0 / (1.0 / k_shaft + 1.0 / k_nut + 1.0 / k_brg)
                c_eq_val = float(elem.get("axial_damping", 0.0))

                k_bs_sym = sp.Symbol(f"k_bs_{idx}", positive=True)
                params[k_bs_sym] = k_eq_val

                delta = pitch_ratio * q_r - q_t
                delta_dot = pitch_ratio * u_r - u_t
                F_ax_expr = k_bs_sym * delta
                V_expr += sp.Rational(1, 2) * k_bs_sym * delta**2

                if c_eq_val > 0.0:
                    c_bs_sym = sp.Symbol(f"c_bs_{idx}", positive=True)
                    params[c_bs_sym] = c_eq_val
                    F_ax_expr = F_ax_expr + c_bs_sym * delta_dot
                    P_nc_expr += -c_bs_sym * delta_dot**2
                    is_conservative = False

                # Elastic coupling between screw and nut
                loads.append((P_tr, F_ax_expr * uvec_tr))
                loads.append((F_rot, -pitch_ratio * F_ax_expr * ax_rot))

                # Rolling efficiency drag + preload drag torque on screw shaft
                if eta_val < 1.0:
                    drag_factor = (1.0 / eta_val) - 1.0
                    T_eff_loss = -drag_factor * pitch_ratio * sp.sqrt(F_ax_expr**2 + 1e-12) * sp.tanh(u_r / w_eps)
                    loads.append((F_rot, T_eff_loss * ax_rot))
                    P_nc_expr += T_eff_loss * u_r
                    is_conservative = False
                if preload_tau > 0.0:
                    T_pre = -preload_tau * sp.tanh(u_r / w_eps)
                    loads.append((F_rot, T_pre * ax_rot))
                    P_nc_expr += T_pre * u_r
                    is_conservative = False

                observables[f"F_ballscrew_axial_{idx}"] = F_ax_expr
                observables[f"delta_ballscrew_{idx}"] = delta
                extra_notes.append(
                    f"Ball screw #{idx} (compliant): lead={lead_val*1e3:.2f} mm, "
                    f"k_eq={k_eq_val:.3e} N/m, c_eq={c_eq_val:.2g} N*s/m, eta={eta_val*100:.1f}%, "
                    f"T_preload={preload_tau:.3g} N*m"
                )
            elif bs_mode == "rigid":
                hol_cons.append(q_t - pitch_ratio * q_r)
                if elem.get("extract_axial_force", True):
                    u_bs = dynamicsymbols(f"u_aux_bs_{idx}")
                    F_ax = sp.Symbol(f"F_ballscrew_axial_{idx}", real=True)
                    u_aux_list.append(u_bs)
                    aux_syms.append(F_ax)
                    vel_cons.append(u_t - pitch_ratio * u_r - u_bs)
                    loads.append((P_tr, F_ax * uvec_tr))
                    loads.append((F_rot, -pitch_ratio * F_ax * ax_rot))
                else:
                    vel_cons.append(u_t - pitch_ratio * u_r)
                if preload_tau > 0.0:
                    T_pre_r = -preload_tau * sp.tanh(u_r / w_eps)
                    loads.append((F_rot, T_pre_r * ax_rot))
                    P_nc_expr += T_pre_r * u_r
                    is_conservative = False
                extra_notes.append(
                    f"Ball screw #{idx} (rigid): lead={lead_val*1e3:.2f} mm, eta={eta_val*100:.1f}%"
                )
            else:
                raise ValueError(f"Unknown ball_screw mode '{bs_mode}'; use 'compliant' or 'rigid'.")

        elif etype == "helical_spring":
            cname = str(elem["coord"])
            qi = q_map[cname]
            ui = u_map[cname]
            d_w = float(elem["wire_diameter"])
            D_m = float(elem["mean_diameter"])
            N_a = float(elem["active_coils"])
            G_mod = float(elem.get("shear_modulus", 79.3e9))
            rho = float(elem.get("density", 7850.0))
            rest_val = float(elem.get("rest", 0.0))
            c_damp = float(elem.get("damping", 0.0))

            # Exact helical compression/extension spring stiffness: k = G * d^4 / (8 * D^3 * N_a)
            k_val = G_mod * (d_w**4) / (8.0 * (D_m**3) * N_a)
            C_idx = D_m / d_w
            K_wahl = (4.0 * C_idx - 1.0) / (4.0 * C_idx - 4.0) + 0.615 / C_idx
            m_spring = rho * (np.pi * d_w**2 / 4.0) * (np.pi * D_m * N_a)
            m_eff = m_spring / 3.0  # Rayleigh 1/3 active coil mass correction
            f_surge = 0.5 * np.sqrt(k_val / m_spring)

            k_sym = sp.Symbol(f"k_helical_{idx}", positive=True)
            params[k_sym] = k_val
            if cname not in coord_point_dir:
                raise ValueError(
                    f"helical_spring coord '{cname}' has no slider_x/slider_y joint in `joints`. "
                    f"Add {{\"name\": \"{cname}_pt\", \"type\": \"slider_y\", \"parent\": \"O\", \"coord\": \"{cname}\"}} to `joints` and attach the body to \"{cname}_pt\"."
                )
            P, uvec = coord_point_dir[cname]
            F_sp = k_sym * (qi - rest_val)
            loads.append((P, -F_sp * uvec))
            V_expr += sp.Rational(1, 2) * k_sym * (qi - rest_val) ** 2

            if elem.get("include_spring_mass", True):
                ms_sym = sp.Symbol(f"meff_helical_{idx}", positive=True)
                params[ms_sym] = m_eff
                bodies.append(Particle(f"helical_mass_{idx}", P, ms_sym))
                if g_val != 0.0 and uvec == N.y:
                    loads.append((P, -ms_sym * g_sym * N.y))
                    V_expr += ms_sym * g_sym * P.pos_from(O_ref).dot(N.y)

            if c_damp > 0.0:
                c_sym = sp.Symbol(f"c_helical_{idx}", positive=True)
                params[c_sym] = c_damp
                loads.append((P, -c_sym * ui * uvec))
                P_nc_expr += -c_sym * ui**2
                is_conservative = False

            # Wahl peak shear stress [Pa]: tau_max = K_w * 8 * |F| * D / (pi * d^3)
            tau_expr = K_wahl * 8.0 * sp.Abs(F_sp) * D_m / (sp.pi * d_w**3)
            observables[f"F_helical_{idx}"] = F_sp
            observables[f"tau_wahl_helical_{idx}"] = tau_expr
            extra_notes.append(
                f"Helical spring #{idx}: d={d_w*1e3:.2f} mm, D={D_m*1e3:.1f} mm, Na={N_a:g}, "
                f"C={C_idx:.2f}, K_Wahl={K_wahl:.3f} -> k={k_val:.2f} N/m, "
                f"m_spring={m_spring*1e3:.2f} g (m_eff=m/3={m_eff*1e3:.2f} g), f_surge={f_surge:.1f} Hz"
            )

        elif etype == "leaf_spring":
            cname = str(elem["coord"])
            qi = q_map[cname]
            ui = u_map[cname]
            support = str(elem.get("support", "cantilever")).lower()
            L_b = float(elem["length"])
            b_w = float(elem["width"])
            h_t = float(elem["thickness"])
            n_leaves = int(elem.get("num_leaves", 1))
            E_mod = float(elem.get("youngs_modulus", 207e9))
            rho = float(elem.get("density", 7850.0))
            rest_val = float(elem.get("rest", 0.0))
            c_damp = float(elem.get("damping", 0.0))

            I_rect = n_leaves * (b_w * h_t**3) / 12.0
            m_beam = n_leaves * rho * b_w * h_t * L_b

            if support == "cantilever":
                k_val = 3.0 * E_mod * I_rect / (L_b**3)
                m_eff = (33.0 / 140.0) * m_beam
                stress_coeff = 6.0 * L_b / (n_leaves * b_w * h_t**2)
            elif support == "simply_supported":
                k_val = 48.0 * E_mod * I_rect / (L_b**3)
                m_eff = (17.0 / 35.0) * m_beam
                stress_coeff = 1.5 * L_b / (n_leaves * b_w * h_t**2)
            elif support == "guided":
                k_val = 12.0 * E_mod * I_rect / (L_b**3)
                m_eff = (13.0 / 35.0) * m_beam
                stress_coeff = 3.0 * L_b / (n_leaves * b_w * h_t**2)
            else:
                raise ValueError(
                    f"Unknown leaf_spring support '{support}'; use 'cantilever', 'simply_supported', or 'guided'."
                )

            k_sym = sp.Symbol(f"k_leaf_{idx}", positive=True)
            params[k_sym] = k_val
            P, uvec = coord_point_dir[cname]
            F_lf = k_sym * (qi - rest_val)
            loads.append((P, -F_lf * uvec))
            V_expr += sp.Rational(1, 2) * k_sym * (qi - rest_val) ** 2

            if elem.get("include_beam_mass", True):
                mb_sym = sp.Symbol(f"meff_leaf_{idx}", positive=True)
                params[mb_sym] = m_eff
                bodies.append(Particle(f"leaf_mass_{idx}", P, mb_sym))
                if g_val != 0.0 and uvec == N.y:
                    loads.append((P, -mb_sym * g_sym * N.y))
                    V_expr += mb_sym * g_sym * P.pos_from(O_ref).dot(N.y)

            if c_damp > 0.0:
                c_sym = sp.Symbol(f"c_leaf_{idx}", positive=True)
                params[c_sym] = c_damp
                loads.append((P, -c_sym * ui * uvec))
                P_nc_expr += -c_sym * ui**2
                is_conservative = False

            sigma_expr = stress_coeff * sp.Abs(F_lf)
            observables[f"F_leaf_{idx}"] = F_lf
            observables[f"sigma_bend_leaf_{idx}"] = sigma_expr
            f_self = (1.0 / (2.0 * np.pi)) * np.sqrt(k_val / m_eff)
            extra_notes.append(
                f"Leaf spring #{idx} ({support}, {n_leaves} leaf): L={L_b*1e3:.1f} mm, b={b_w*1e3:.1f} mm, "
                f"h={h_t*1e3:.2f} mm -> k={k_val:.2f} N/m, m_beam={m_beam*1e3:.2f} g "
                f"(m_eff={m_eff*1e3:.2f} g), f1_unloaded={f_self:.1f} Hz"
            )

        elif etype == "loop_closure":
            pa = points[str(elem["point_a"])]
            pb = points[str(elem["point_b"])]
            axes_list = [str(a).lower() for a in elem.get("axes", ["x", "y"])]
            extract_r = bool(elem.get("extract_reaction", True))
            r_vec = pa.pos_from(O_ref) - pb.pos_from(O_ref)
            v_vec = pa.vel(N) - pb.vel(N)

            for ax_name in axes_list:
                uvec = N.x if ax_name == "x" else N.y
                hol_cons.append(sp.simplify(r_vec.dot(uvec)))
                if extract_r:
                    u_c = dynamicsymbols(f"u_aux_loop{idx}_{ax_name}")
                    R_c = sp.Symbol(f"R_loop{idx}_{ax_name}", real=True)
                    u_aux_list.append(u_c)
                    aux_syms.append(R_c)
                    vel_cons.append(v_vec.dot(uvec) - u_c)
                    loads.append((pa, R_c * uvec))
                    loads.append((pb, -R_c * uvec))
                else:
                    vel_cons.append(v_vec.dot(uvec))
        else:
            raise ValueError(f"Unsupported element type: {etype}")

    # 5. Kane's Equations
    kane_kwargs: Dict[str, Any] = {
        "q_ind": q_ind,
        "u_ind": u_ind,
        "kd_eqs": kd_eqs,
    }
    if q_dep:
        kane_kwargs["q_dependent"] = q_dep
        kane_kwargs["configuration_constraints"] = hol_cons
    if u_dep:
        kane_kwargs["u_dependent"] = u_dep
        kane_kwargs["velocity_constraints"] = vel_cons
    if u_aux_list:
        kane_kwargs["u_auxiliary"] = u_aux_list

    kane = KanesMethod(N, **kane_kwargs)
    kane.kanes_equations(bodies, loads)

    aux_zero = {ua: 0 for ua in u_aux_list}
    T_expr = sp.simplify(sum(b.kinetic_energy(N) for b in bodies).subs(aux_zero))
    V_expr = sp.simplify(V_expr)

    t_span_raw = spec.get("t_span", [0.0, 5.0])
    t_span = (float(t_span_raw[0]), float(t_span_raw[1]))

    has_hol = bool(hol_cons)
    return DynamicsModel(
        name=str(spec.get("name", "DSL Mechanism")),
        description=str(spec.get("description", "Compiled from JSON mechanism DSL.")),
        method="kane",
        q=q_all,
        u=u_all,
        q_dep=q_dep,
        u_dep=u_dep,
        kane=kane,
        params=params,
        y0=y0,
        kinetic_energy=T_expr,
        potential_energy=V_expr,
        is_conservative=is_conservative,
        has_external_forcing=has_external_forcing,
        nonconservative_power=P_nc_expr if not is_conservative else None,
        holonomic_constraints=hol_cons,
        nonholonomic_constraints=[eq.subs(aux_zero) for eq in vel_cons],
        auxiliary_symbols=aux_syms,
        observables=observables,
        t_span=t_span,
        baumgarte_alpha=15.0 if has_hol else 0.0,
        baumgarte_beta=15.0 if has_hol else 0.0,
        notes="\n".join(extra_notes),
    )
