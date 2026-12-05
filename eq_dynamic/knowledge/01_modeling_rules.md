# 01. Analytical Mechanics Modeling Rules

## 1. Coordinate Frames & Right-Hand Rule
- Always define inertial frame `N = ReferenceFrame('N')` first.
- State clearly which axis is vertical UP (e.g., `N.y` for planar 2D, `N.z` for 3D ground plane). Gravity force is ALWAYS `-m * g * up_axis`.
- Orient child frames cleanly with `B = A.orientnew('B', 'Axis', [angle, axis])`.
- Set angular velocity explicitly in terms of generalized speeds `u`: `B.set_ang_vel(A, u_i * axis)`.

## 2. Velocities & Rigid-Body Kinematics
- Start from a fixed inertial origin `O = Point('O'); O.set_vel(N, 0)`.
- For two points fixed on the SAME rigid body `B`:
  ```python
  P2 = P1.locatenew('P2', L * B.x)
  P2.v2pt_theory(P1, N, B)
  ```
- **Rolling Contact Trap (Critical!)**:
  - Distinguish the *geometric contact point* moving along the ground from the *material point $C^*$ on the rigid body*.
  - For rolling without slipping, the material point has $\vec{v}_{C^*} = \vec{0}$ (or $\vec{v}_{C^*} = u^*_x A_x + u^*_y A_y + u^*_z N_z$ if using auxiliary speeds for ground reactions).
  - Then $\vec{v}_G$ comes directly from `G.v2pt_theory(C_star, N, D)`.

## 3. Inertia Dyadic Rules
- Always define inertia about the body's **center of mass $G$** in a frame where inertia is constant (body frame, or an axisymmetric intermediate frame):
  - Slender uniform rod of length $L$ along `A.x`: `inertia(A, 0, m*L**2/12, m*L**2/12)` (planar: `inertia(A, 0, 0, m*L**2/12)`).
  - Thin circular disc of radius $r$ with symmetry axis `B.y`: `inertia(B, m*r**2/4, m*r**2/2, m*r**2/4)`.
  - Solid cylinder of radius $r$, length $L$ along `B.z`: `inertia(B, m*(3*r**2 + L**2)/12, m*(3*r**2 + L**2)/12, m*r**2/2)`.
- Pass `(I_dyadic, G)` to `RigidBody('name', G, frame, m, (I_dyadic, G))`.

## 4. Internal Pin Joint Reaction Forces (Auxiliary Speeds Recipe)
To extract reaction force $\vec{R} = R_x N_x + R_y N_y$ at an internal pin between Body 1 (`P1`) and Body 2 (`P2`):
1. Define auxiliary speeds `uPx, uPy = dynamicsymbols('uPx uPy')`.
2. Give `P2` virtual relative velocity: `P2.set_vel(N, P1.vel(N) + uPx*N.x + uPy*N.y)`.
3. Apply Newton's 3rd law equal-and-opposite loads:
   - `(P2,  Rx*N.x + Ry*N.y)`
   - `(P1, -(Rx*N.x + Ry*N.y))`
4. For a **closed-loop cut** at pin `B` between `B2` and `B3`, include `-(uBx*N.x + uBy*N.y)` inside `velocity_constraints` so `v(B2) - v(B3) = uBx*N.x + uBy*N.y`.

## 5. Mandatory Energy & Constraint Consistency
- Always compute exact symbolic `kinetic_energy` (substituting any `u_auxiliary -> 0`) and `potential_energy` so `core.verifier` can verify $d(T+V)/dt = 0$ on conservative runs!
- For every holonomic loop constraint $h(q) = 0$, pass it in BOTH `KanesMethod(..., configuration_constraints=[...])` AND `DynamicsModel(..., holonomic_constraints=[...])`.
