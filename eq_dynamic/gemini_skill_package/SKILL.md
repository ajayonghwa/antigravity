---
name: eq-dynamic
description: >-
  Analytical mechanics, multibody dynamics, vibration, and drivetrain modeling skill
  using SymPy (Kane's and Lagrange's methods), SciPy numerical simulation, and automated
  physics verification (energy conservation, mass matrix symmetry/PD, constraint residuals,
  gyroscopic whirl / Campbell analysis, and reaction force extraction). Use whenever the
  user asks to derive equations of motion, analyze linkages, gears, ball/lead screws,
  helical/leaf springs, rolling bodies, gyroscopic rotors, reaction wheels, or pre-FEM
  dynamic reaction loads.
---

# eq-dynamic — Analytical Mechanics & Multibody Dynamics Skill

Follow this structured analytical mechanics protocol whenever solving dynamics, vibration,
mechanism, drivetrain, or pre-FEM load problems.

## Step 0: Arbitrary 3D Geometry Idealization Protocol (for Real Complex Parts)

When given a real 3D mechanical assembly, first present a concise **Idealization Table** mapping each real component to rigid bodies, lumped inertias, joints/gears/screws, or equivalent springs/dampers, explicitly noting what is kept vs. omitted (local elasticity, backlash, 3D contact) in Sections 4 & 9.

## Core Principle: LLM = Physicist/Modeler, Python (SymPy/SciPy) = Mathematician/Verifier

Never derive multi-step coupled equations of motion purely by hand in prose (sign errors,
Coriolis terms, and gyroscopic terms are error-prone). Always use Python (`sympy.physics.mechanics`
+ `scipy.integrate.solve_ivp`) to derive, simplify, simulate, and **physically verify** the model.

## Step-by-Step Procedure

1. **Physics Formulation Plan (before coding)**
   Consult [00_decision_tree.md](./references/00_decision_tree.md) and state concisely:
   - Bodies, reference frames, independent vs. dependent coordinates ($q$), and DOFs.
   - Constraint classification: unconstrained open-chain, holonomic closed-loop ($f_h(q)=0$), or non-holonomic rolling/velocity constraint ($f_{nh}(q,u)=0$).
   - Conservation & dissipation ledger: conservative energies ($T, V$) vs. non-conservative forces/torques (damping, friction, motor/external loads) vs. workless constraints.
   - Formulation choice:
     - **Kane's Method (`KanesMethod`)**: default for 3D rigid bodies, closed loops, non-holonomic rolling, and reaction force extraction (`u_auxiliary`).
     - **Lagrange's Method (`LagrangesMethod`)**: clean for linear/small-angle vibration & gyroscopic rotor models (e.g., reaction wheels).
     - **Hamiltonian**: when symplectic integration or phase-space analysis is explicitly requested.

2. **Exact Modeling & Element Rules**
   - Follow [01_modeling_rules.md](./references/01_modeling_rules.md) and [02_sympy_cookbook.md](./references/02_sympy_cookbook.md):
     - Always multiply velocities and forces by basis unit vectors (`N.x`, `N.y`, `A.x`, etc.).
     - In 2D planar motion (`N.x` horizontal, `N.y` vertical UP), rotation is always about `N.z`.
     - For 3D gyroscopic rotors, ALWAYS derive angular velocity via `ReferenceFrame` kinematics (never guess gyroscopic cross-term signs by hand) and check skew-symmetry ($G + G^T = 0$).
     - Use `kane.kanes_equations(bodies, loads)` (bodies FIRST, loads SECOND in SymPy 1.13+).
     - Extract bearing/pin/contact reactions via `u_auxiliary` (Kane) or interface spring-damper transmission equations.
   - For practical drivetrains & springs (gears, lead/ball screws, helical springs, leaf springs, Coulomb friction), use the exact formulas in [03_mechanical_elements.md](./references/03_mechanical_elements.md).

3. **Mandatory Physics Verification (Before Finalizing Answer)**
   Run code execution (when available) or include verification code that checks:
   - **Mass matrix**: symmetric ($M = M^T$) and positive definite ($\lambda_{\min} > 0$) for unconstrained systems; well-conditioned ($\kappa(M) < 10^{10}$) for constrained systems.
   - **Energy conservation**: set damping/friction/external work to zero and verify $\max |E(t)-E(0)| / |E_{\text{scale}}| < 10^{-5}$.
   - **Constraint satisfaction**: holonomic $|f_h(q(t))| < 10^{-5}$ and velocity $|f_{nh}(q, u)| < 10^{-5}$ (use Baumgarte stabilization $\alpha = \beta = 15$ for closed-loop linkages).
   - **Limiting/static sanity check**: verify static equilibrium or steady-state reactions (e.g., $N_c = mg$, self-locking $\mu \ge \tan\lambda$, Newton-Euler balance $\sum \mathbf{F} = m\mathbf{a}_G$).

4. **Mandatory 9-Section Engineering Report Structure**
   Always organize your final explanation into these 9 clear, human-readable sections:
   1. **주어진 조건 (Given)**: geometry, physical parameters, operating regime
   2. **얻고자 하는 것 (Objectives)**: target displacements, accelerations, reactions, frequencies, or stresses
   3. **경계조건 및 초기조건 (Boundary, Constraint & Initial Conditions)**: holonomic/non-holonomic constraints and initial state
   4. **가정 (Assumptions)**: rigid-body/lumped idealizations, friction/damping assumptions, linearization limits
   5. **핵심 수식 및 풀이 방법 (Governing Equations & Method)**: formulation choice (Kane/Lagrange/Hamilton), $T, V$, and governing $M\dot{u} = F$
   6. **중간 결과 (Intermediate Results)**: $t=0$ initial acceleration direction, energy trend, modal/Campbell results, key plots
   7. **최종 결과 (Final Results)**: peak/mean displacements, accelerations, reaction forces (FEM load inputs), efficiencies/stresses
   8. **검증 (Verification)**: energy conservation/passivity/work-energy balance, Kane vs. Lagrange check, constraint residuals, limiting sanity checks
   9. **시도 및 실패 이력 / 한계점 (Tried & Failed Attempts / Limitations)**: document any modeling/formulation approach that failed or did not work and *why*, plus practical limits before FEM

5. **Output Formats for the User's Local/Offline `eq_dynamic` Workbench**
   - When the user asks for an offline-ready spec for their local `eq_dynamic` workbench, output either:
     - A clean **JSON DSL spec** matching [dsl_schema.md](./references/dsl_schema.md) (for gears, ball/lead screws, helical/leaf springs, linkages, friction), OR
     - A `def build_model() -> DynamicsModel:` Python file following [02_sympy_cookbook.md](./references/02_sympy_cookbook.md).
