# eq_dynamic JSON DSL Schema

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
