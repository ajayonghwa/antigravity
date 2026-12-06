---
name: eq-static
description: >-
  Structural statics and mechanics of materials skill using SymPy (Castigliano's theorem,
  Euler-Bernoulli/Timoshenko BVP, Lamé shrink/press-fit cylinders, Kirchhoff circular
  plates), SciPy/NumPy (2D frame/beam matrix stiffness FEM, Hermite eigenvalue buckling,
  3D principal/von Mises/Tresca stresses, DE-Goodman shaft fatigue, Hertzian contact,
  Shigley preloaded bolted joints), and automated static verification (equilibrium, BVP
  residuals, K symmetry/SPD, Clapeyron U=W). Use whenever the user asks for static stress,
  deflection, SFD/BMD, indeterminate beams/frames, shaft design/fatigue, buckling,
  press-fit, Hertzian contact, plate bending, bolted joints, or pre-FEM static calculations.
---

# eq-static — Structural Statics & Mechanics of Materials Skill

Follow this structured structural-statics protocol whenever solving beam, frame, shaft,
buckling, press-fit, Hertzian contact, plate, or bolted-joint calculation problems.

## Step 0: Arbitrary 3D Geometry Idealization Protocol (Run First for Real Parts!)

When given a complex real 3D part (bracket, ribbed housing, stepped shaft, clevis, flange):
1. Present a concise **Idealization Table** mapping each physical sub-feature to an analytically solvable element (beam, 2D frame, stepped shaft, circular/rectangular plate, Lamé hub, Hertz curvature $R^*$, Shigley bolt frusta).
2. State clearly **what is kept** vs. **what is omitted** (fillet $K_t$, bolt-hole concentration, 3D plasticity) and list omitted factors in Sections 4 and 9.
3. Check dimensionless validity upfront: beam slenderness $L/h$ (EB vs. Timoshenko), yield ratio $\sigma_{\text{vm}}/\sigma_y$, column slenderness $KL/r$ vs. $S_{r,\text{crit}} = \sqrt{2\pi^2 E / \sigma_y}$, and Saint-Venant decay length.

## Domain Playbooks

- Decision tree & Step 0 idealization: [00_static_decision_tree.md](./references/00_static_decision_tree.md)
- Beams, Timoshenko, Castigliano, 2D frame FEM: [01_beam_frame_castigliano.md](./references/01_beam_frame_castigliano.md)
- 3D shafts, von Mises/Tresca, DE-Goodman fatigue, column buckling: [02_shaft_stress_buckling.md](./references/02_shaft_stress_buckling.md)
- Lamé press-fit, Hertz contact, circular plates, Shigley bolts: [03_contact_pressfit_plate_bolt.md](./references/03_contact_pressfit_plate_bolt.md)

## Mandatory Static Physics Verification Checklist

Always verify via SymPy/SciPy (when code execution is available) before finalizing numbers:
1. **Global Static Equilibrium**: $\sum F_x = 0, \sum F_y = 0, \sum M_z = 0$ (`rel_err < 1e-8`).
2. **Symbolic BVP / Equilibrium ODE Residual**: substitute analytical $w(x), \sigma_r(r), w(r)$ back into the governing equation and assert `residual == 0`.
3. **Boundary Conditions**: verify all geometric and natural BCs (`< 1e-8`).
4. **Stiffness Matrix & Clapeyron Energy** (for FEM): $K_{ff} = K_{ff}^T \succ 0$ and $U_{\text{strain}} = \frac{1}{2} u^T K u \equiv \frac{1}{2} f^T u = W_{\text{ext}}$.
5. **Independent Cross-Check & Safety Factors**: compare two methods (e.g., FEM vs. Castigliano / Euler / Lamé) and report explicit Yield ($SF_{\text{vm}}, SF_{\text{Tresca}}$), Fatigue ($n_f$), Buckling, and Bolt Separation ($n_0$) safety factors.

## Mandatory 9-Section Korean Engineering Report Structure

Always organize the final response into these exact 9 human-readable sections:
1. **주어진 조건 (Given)**
2. **얻고자 하는 것 (Objectives)**
3. **경계조건 및 하중조건 (Boundary & Loading Conditions)**
4. **가정 (Assumptions)** — including Step 0 geometry idealization table
5. **핵심 수식 및 풀이 방법 (Governing Equations & Method)**
6. **중간 결과 (Intermediate Results)** — 5-second sanity card + key plots (SFD/BMD, stress, buckling)
7. **최종 결과 (Final Engineering Results)** — peak deflections, stresses, safety factors
8. **검증 (Verification)** — equilibrium, BVP residual, Clapeyron energy, analytical cross-checks
9. **시도 및 실패 이력 / 한계점 (Tried & Failed Attempts / Limitations)** — explain any approach that failed and why, plus 3D FEM escalation triggers.
