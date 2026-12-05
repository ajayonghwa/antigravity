# 00. Analytical Mechanics Formulation Decision Tree

Follow this 4-step protocol BEFORE writing any SymPy code.

## Step 1 — Topology & Constraint Classification
List every rigid body / particle and classify all constraints:
1. **Unconstrained open chain** (pendulums, serial arms, spring-mass-damper networks)
   - Generalized coordinates $q$ = independent coordinates (count = DOF).
2. **Holonomic closed-loop** (4-bar linkage, slider-crank, gear mesh without slip, lead screw pitch relation)
   - Position constraint $f_h(q) = 0$ exists.
   - Split $q = [q_{\text{ind}}, q_{\text{dep}}]$ and $u = [u_{\text{ind}}, u_{\text{dep}}]$.
   - Differentiate $f_h(q)$ with respect to $t$ to form `velocity_constraints`.
3. **Non-holonomic (velocity-only)** (rolling coin/disc/wheel without slipping, knife-edge skate)
   - Velocity constraint $f_{nh}(q, u) = 0$ CANNOT be integrated to $f_h(q) = 0$.
   - Either embed no-slip directly into `kd_eqs` (e.g., $\dot{x} = r u_3 \cos q_1$) or pass `u_dependent` + `velocity_constraints`.

## Step 2 — Formulation Selector
| System Characteristics | Recommended Method | Why |
| :--- | :--- | :--- |
| 3D rigid bodies, multibody chains, closed loops, rolling/non-holonomic, or **reaction forces needed** | **Kane (`KanesMethod`)** | Minimal ODEs, handles non-holonomic & closed-loop cleanly, `u_auxiliary` extracts exact reactions without inverting huge DAE matrices. |
| Simple 1–4 DOF planar/conservative systems, spring-mass-damper vibration, Rayleigh dissipation, no reaction forces needed | **Lagrange (`LagrangesMethod`)** | Direct from scalar $L = T - V$ (fast to verify by hand). |
| Long-time energy-preserving symplectic integration, phase-space/control theory | **Hamilton** | Derive $L$ first, then Legendre transform $p_i = \partial L/\partial \dot{q}_i$, $H = \sum p_i \dot{q}_i - L$. |

**Default rule for mechanical engineering mechanisms**: Use **`KanesMethod`** unless the problem is a simple scalar $T - V$ vibration/oscillator model.

## Step 3 — Conservation & Dissipation Ledger
Explicitly state:
- **Conservative elements** (store energy in $V$, set `is_conservative=True` if no non-conservative work): gravity ($m g h$), linear/torsional springs ($\frac{1}{2} k \Delta^2$).
- **Dissipative / active non-conservative elements** (set `is_conservative=False`): viscous dampers ($-c \dot{x}$), Coulomb friction ($-\mu N \tanh(v/\epsilon)$), motor torques, external excitation $F(t)$.
- **Workless constraints**: ideal pin joints, frictionless guides, rolling without slipping (do ZERO net virtual work → `is_conservative` stays `True`!).

## Step 4 — Reaction Force Plan
- Need bearing/pin/contact forces (for FEM load inputs or slip checks)?
  - Introduce **auxiliary generalized speeds** `u_auxiliary` at each constraint point along the constrained directions.
  - Apply the unknown reaction force symbols at those points (and equal-and-opposite on internal joints!).
  - Pass `auxiliary_symbols=[...]` in `DynamicsModel`; `core.simulator` automatically solves $A_{\text{aux}} r = b_{\text{aux}}$ at every time step.
