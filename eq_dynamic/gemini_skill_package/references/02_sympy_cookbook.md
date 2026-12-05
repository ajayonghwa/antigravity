# 02. SymPy `physics.mechanics` + `DynamicsModel` Cookbook

Every generated dynamics model MUST be a valid Python file exposing `def build_model() -> DynamicsModel:`.

## Minimal Working Skeleton (Copy This Exact Structure!)

```python
import sympy as sp
from sympy.physics.mechanics import (
    KanesMethod,
    Point,
    ReferenceFrame,
    RigidBody,
    Particle,
    dynamicsymbols,
    inertia,
)
from core import DynamicsModel


def build_model() -> DynamicsModel:
    t = dynamicsymbols._t

    # 1. Coordinates q and speeds u (independent first, dependent second if constrained)
    q1 = dynamicsymbols("q1")
    u1 = dynamicsymbols("u1")

    # 2. Parameters (use real/positive symbols)
    m, L, g = sp.symbols("m L g", positive=True)

    # 3. Frames & Points
    N = ReferenceFrame("N")
    A = N.orientnew("A", "Axis", [q1, N.z])
    A.set_ang_vel(N, u1 * N.z)

    O = Point("O")
    O.set_vel(N, 0)
    G = O.locatenew("G", (L / 2) * A.x)
    G.v2pt_theory(O, N, A)

    # 4. Bodies & Loads
    I_A = inertia(A, 0, 0, sp.Rational(1, 12) * m * L**2)
    rod = RigidBody("rod", G, A, m, (I_A, G))
    loads = [(G, -m * g * N.y)]

    # 5. Kane's Equations
    kd_eqs = [q1.diff(t) - u1]
    kane = KanesMethod(N, q_ind=[q1], u_ind=[u1], kd_eqs=kd_eqs)
    kane.kanes_equations([rod], loads)

    # 6. Exact Energies (for automated verifier)
    T = sp.simplify(rod.kinetic_energy(N))
    V = m * g * (L / 2) * sp.sin(q1)

    # 7. Return DynamicsModel
    return DynamicsModel(
        name="Simple Rigid Pendulum",
        description="Uniform rod pivoted at O under gravity.",
        method="kane",
        q=[q1],
        u=[u1],
        kane=kane,
        params={m: 1.0, L: 1.0, g: 9.81},
        y0={q1: 0.5, u1: 0.0},
        kinetic_energy=T,
        potential_energy=V,
        is_conservative=True,
        t_span=(0.0, 5.0),
    )
```

## Top 12 SymPy Pitfalls to NEVER Make
1. **ALWAYS multiply velocities and forces by a unit vector (`N.x`, `N.y`, `A.x`, ...)!**
   - WRONG: `P.set_vel(N, u1)` or `(P, -k * q1)`
   - RIGHT: `P.set_vel(N, u1 * N.x)` and `(P, -k * q1 * N.x)`
2. **In 2D planar motion (`N.x` horizontal, `N.y` vertical UP), rotation is ALWAYS about `N.z`!**
   - WRONG: `A = N.orientnew("A", "Axis", [theta, N.y])`
   - RIGHT: `A = N.orientnew("A", "Axis", [theta, N.z])` and `A.set_ang_vel(N, u_theta * N.z)`
   - For a pendulum hanging downward at `theta=0`: rod axis points along `-A.y`, so `G = P_pivot.locatenew("G", -(L/2) * A.y)` and `G.v2pt_theory(P_pivot, N, A)` (height `h = G.pos_from(O).dot(N.y) = -(L/2)*cos(theta)`).
3. **NEVER derive CoM velocities or kinetic energy formulas by hand!**
   - ALWAYS let SymPy compute them:
     - Position & velocity: `G = P_parent.locatenew("G", vec)` then `G.v2pt_theory(P_parent, N, body_frame)`
     - Kinetic energy: `T = sp.simplify(sum(b.kinetic_energy(N) for b in bodies))`
     - Gravitational potential energy: `V_g = sum(b.mass * g * b.masscenter.pos_from(O).dot(N.y) for b in rigid_bodies)` (use `p.point.pos_from(O).dot(N.y)` for `Particle`).
4. **NEVER omit `kd_eqs`** in `KanesMethod`. Every `q` in `q_ind + q_dependent` MUST have a kinematic differential equation relating `q.diff(t)` to `u`.
5. **NEVER pass raw scalars instead of lists** to `q_ind`, `u_ind`, `kd_eqs`, `bodies`, `loads`. Always wrap in `[...]`.
6. **NEVER call `kane.kanes_equations(loads, bodies)` in the old SymPy argument order!** In SymPy 1.13+, the signature is `kane.kanes_equations(bodies, loads)` — **bodies FIRST, loads SECOND**.
7. **NEVER forget to substitute `{u_aux: 0}`** when computing `kinetic_energy` if `u_auxiliary` is used!
8. **NEVER use `q.diff(t)` inside `set_ang_vel` or `set_vel`** when using `KanesMethod` — ALWAYS use the generalized speeds `u_i`!
9. **NEVER mix `Particle` and `RigidBody` constructors**:
   - `Particle("p", P, m)` (3 arguments, no frame/inertia)
   - `RigidBody("b", G, frame, m, (I_dyadic, G))` (5 arguments!)
10. **NEVER apply a torque to a `Point` or a force to a `ReferenceFrame`**:
    - Force load: `(Point, force_vector)`
    - Torque load: `(ReferenceFrame, torque_vector)`
11. **For closed-loop holonomic systems**, ALWAYS set `q_dep=[...]`, `u_dep=[...]`, `holonomic_constraints=[...]`, and `baumgarte_alpha=15.0, baumgarte_beta=15.0` in `DynamicsModel`.
12. **ALWAYS make sure `params` covers EVERY symbolic constant** appearing in the model, and `y0` uses plain `float` values matching the user's requested initial conditions!
