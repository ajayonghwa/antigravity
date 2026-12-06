# 00. Structural Statics Decision Tree & 3D Idealization Protocol

This playbook governs problem formulation, 3D-to-analytical idealization, validity gating, automated verification (`core.StaticVerifier`), and 9-section Korean engineering reporting (`core.generate_static_report`) for all structural statics and mechanics-of-materials tasks in `eq_static`.

---

## Step 0: Arbitrary 3D Geometry Idealization Protocol

Before writing any equilibrium equation, map the real 3D mechanical part into an analytically solvable structural idealization and verify every dimensionless validity gate below.

### 0-1. 3D Component-to-Element Mapping

| Real 3D Mechanical Geometry | Analytical Idealization | Local Stress / Detail Correction | Escalate to 3D FEM When... |
| :--- | :--- | :--- | :--- |
| **L/U-Brackets, C-Frames, Mounts** | 2D/3D frame elements (axial + bending + shear); model gusset intersections as rigid end offsets | Apply Peterson $K_t$ at re-entrant fillets; check gusset web shear | Web-to-flange warping or asymmetric 3D torsion dominates |
| **Stepped Shafts, Spindles, Axles** | Piecewise Euler-Bernoulli / Timoshenko beam + Saint-Venant torsion | Shoulder fillets, keyways, snap-ring grooves via $K_t$ and Neuber $K_f$ | Short stubby shaft ($L/d < 4$) or spline tooth root contact |
| **Housings, Cylinders, Pressure Shells** | Thin cylinder ($t/r_i \le 0.1$) or Lamé thick cylinder ($t/r_i > 0.1$); flat lids as Roark plates | Nozzle/port cutout $K_t$; flange bolt-circle bending | Non-axisymmetric ribs, ports, or thermal gradients |
| **Pins, Clevises, Dowels** | Single/double shear ($\tau = F/nA$) + bearing ($\sigma_b = F/td$) + short-beam Timoshenko bending | Contact edge pressure / Hertzian line contact if crowned or loose fit | Plastic pin ovalization or tight clearance-dependent contact |
| **Ribbed Plates / Stiffened Webs** | Transformed composite beam ($I_{\text{eq}}$ via parallel-axis theorem) + shear flow $q = VQ/I$ | Local flange/web plate buckling check ($b/t$) | Complex multi-cell torsion or post-buckling behavior |
| **Bolted Flanges & Clamped Joints** | Shigley 30° frusta stiffness ($k_m$) + bolt stiffness ($k_b$); rigid-plate eccentric bolt group | Gasket nonlinearity; prying action if flange is thin | Non-uniform bolt preload relaxation or flange lift-off |

### 0-2. Mandatory Validity Dimensionless Checks

Run and record these dimensionless checks in Section 4 (Assumptions) and Section 9 (Limitations) of the report:

1. **Beam Slenderness Ratio ($L/h$)**
   - $L/h \ge 10$: Euler-Bernoulli beam theory valid (shear deflection $< 3\%$).
   - $4 \le L/h < 10$: **Timoshenko shear deformation mandatory** (add $w_{\text{shear}}$).
   - $L/h < 4$: Deep-beam / 2D-3D continuum regime — analytical beam formulas are lower-bound estimates only; escalate to 2D/3D FEM.

2. **Timoshenko Shear Parameter ($\Phi_s$ & $h/L$)**
   $$\Phi_s = \frac{12 E I}{\kappa G A L^2}$$
   For a rectangular section ($\kappa = 5/6$, $\nu = 0.3$), $\Phi_s = \frac{2(1+\nu)}{\kappa}(h/L)^2 \approx 3.12\,(h/L)^2$.
   - $\Phi_s \le 0.05$ ($h/L \lesssim 0.12$): Euler-Bernoulli acceptable.
   - $\Phi_s > 0.05$: Include Timoshenko shear term in deflection and stiffness matrix.

3. **Linear-Elastic Yield Ratio ($\sigma_{\text{vm}} / \sigma_y$)**
   - $\sigma_{\text{vm}} / \sigma_y \le 0.80$: Linear-elastic small-strain analysis valid with margin.
   - $0.80 < \sigma_{\text{vm}} / \sigma_y \le 1.0$: Near-yield warning (`WARN`); verify local $K_t$ and residual stresses.
   - $\sigma_{\text{vm}} / \sigma_y > 1.0$: **Linear elasticity invalid** — localized or gross yielding occurs; escalate to elastoplastic FEA.

4. **Buckling Slenderness Ratio ($S_r = KL/r$)**
   $$S_r = \frac{K L}{r}, \qquad r = \sqrt{\frac{I_{\min}}{A}}, \qquad S_{r,\text{crit}} = \sqrt{\frac{2\pi^2 E}{\sigma_y}}$$
   - $S_r \ge S_{r,\text{crit}}$: Elastic **Euler** buckling governs.
   - $10 \le S_r < S_{r,\text{crit}}$: Inelastic **J.B. Johnson** parabolic buckling governs.
   - $S_r < 10$: Short compression block (pure compressive yield $\sigma = P/A \le \sigma_y$).
   - Any load eccentricity $e > 0$: Use **Secant formula** instead of idealized bifurcation.

5. **Shell Thickness & Plate Thinness / Small-Deflection Ratios**
   - Cylinders: $t/r_i \le 0.1 \to$ Thin-walled; $t/r_i > 0.1 \to$ **Lamé thick-walled**.
   - Plates: $h/a < 0.1$ and $w_{\max}/h < 0.2 \to$ Kirchhoff thin-plate linear bending valid; $0.1 \le h/a \le 0.25 \to$ Reissner-Mindlin shear plate; $w_{\max}/h > 0.5 \to$ nonlinear membrane stiffening (von Kármán).

6. **Saint-Venant's Principle (Local Decay Length)**
   $$L_{\text{SV}} \approx 1.0\,D \text{ to } 1.5\,D \qquad (D = \text{characteristic section width/depth/diameter})$$
   - Analytical nominal stress formulas ($\sigma = My/I$, $\tau = Tc/J$, $\sigma = F/A$) are accurate at distance $> L_{\text{SV}}$ from point loads, supports, fillets, and bolt holes.
   - Within $L_{\text{SV}}$ of discontinuities, apply stress concentration factors ($K_t$), Hertzian contact equations, or a 3D FEM submodel.

---

## Formulation Selector Table

| Problem Class / Engineering Trigger | Primary Formulation | Independent Cross-Check | Key Limits & Failure Modes | Playbook |
| :--- | :--- | :--- | :--- | :--- |
| **Determinate / Indeterminate Beams** (cantilever, propped, continuous, stepped) | Exact Euler-Bernoulli BVP ($EI w'''' = q$) + Timoshenko shear addition | Castigliano's 2nd Theorem or 2D Frame Matrix FEM ($K_f u_f = f_f$) | Check $L/h$, $\Phi_s$, $\sigma_{\max} = Mc/I$, $\tau_{\max} = VQ/(Ib)$ | [01_beam_frame_castigliano.md](01_beam_frame_castigliano.md) |
| **2D Portal Frames, Brackets, Trusses** (multi-member rigid/pinned joints) | Direct Stiffness Method ($6\times 6$ local $\mathbf{K}_{\text{loc}}$, $\mathbf{T}^T \mathbf{K}_{\text{loc}} \mathbf{T}$) | Castigliano redundant-force method & global $\sum F = 0, \sum M = 0$ | Check $\mathbf{K}_{ff} \succ 0$ (no mechanism), Clapeyron $U = W$ | [01_beam_frame_castigliano.md](01_beam_frame_castigliano.md) |
| **Combined-Loaded Rotating Shafts** (3D $M_y, M_z, T, F_a, V$) | 3D principal stresses, von Mises / Tresca static + Shigley DE-Goodman fatigue | Tresca conservative bound ($\le 1.155\times$ von Mises) + Langer first-cycle yield | Check both outer bending fiber and neutral axis ($\tau_v$); apply $K_f$ | [02_shaft_stress_buckling.md](02_shaft_stress_buckling.md) |
| **Column & Frame Buckling** (axial compression, eccentric or stepped) | Euler ($S_r \ge S_{r,\text{crit}}$) vs J.B. Johnson ($S_r < S_{r,\text{crit}}$) vs Secant ($e > 0$) | Matrix eigenvalue buckling $(\mathbf{K}_e - \lambda \mathbf{K}_g)\boldsymbol{\phi} = \mathbf{0}$ | Effective length factor $K$ (theo vs AISC design); weak axis $I_{\min}$ | [02_shaft_stress_buckling.md](02_shaft_stress_buckling.md) |
| **Thick-Walled Cylinders & Press/Shrink Fits** (hub-on-shaft, pressure vessels) | Lamé equations ($\sigma_r, \sigma_\theta$), radial interference $\delta_r \to p_i$, $T_{\max} = 2\pi R^2 L \mu p_i$ | Symbolic Lamé PDE residual $\frac{d\sigma_r}{dr} + \frac{\sigma_r - \sigma_\theta}{r} = 0$ + thin-wall limit | Hub inner bore max von Mises; loss of fit under centrifugal/thermal expansion | [03_contact_pressfit_plate_bolt.md](03_contact_pressfit_plate_bolt.md) |
| **Hertzian Contact** (bearings, cams, rollers, gear teeth, ball-on-flat) | Hertzian $E^*, R^* \to a$ (or $b$), $p_0$, subsurface $\tau_{\max} \approx 0.31 p_0$ (sphere) / $0.30 p_0$ (cyl) | Load integral $\int p\,dA = F$ and depth-profile peak verification | Requires $a \ll R^*$, frictionless elastic non-conforming contact | [03_contact_pressfit_plate_bolt.md](03_contact_pressfit_plate_bolt.md) |
| **Circular & Rectangular Plates** (covers, diaphragms, flanges under pressure/point load) | Kirchhoff-Love plate theory ($D = Eh^3/[12(1-\nu^2)]$, Roark's / Timoshenko) | Symbolic biharmonic residual $\nabla^4 w - p/D = 0$ & edge BC check | Valid for $h/a < 0.1$ and $w_{\max}/h < 0.2$; point load needs finite $r_0'$ | [03_contact_pressfit_plate_bolt.md](03_contact_pressfit_plate_bolt.md) |
| **Preloaded Bolted Joints** (flanges, covers, tension joints) | Shigley $k_b$, 30° frusta $k_m$, $C = k_b/(k_b+k_m)$, safety factors $n_p, n_L, n_0$ | Force balance $F_b - F_m = P$ and stiffness series limit check | Check proof yield $n_p$, overload $n_L$, joint separation $n_0$, and fatigue | [03_contact_pressfit_plate_bolt.md](03_contact_pressfit_plate_bolt.md) |

---

## Mandatory Static Verification Checklist (`core.StaticVerifier`)

Every analysis script MUST instantiate `verif = StaticVerifier(model_name)` from `eq_static.core` and execute all applicable checks below before generating the report. A report with any `FAIL` status must not be accepted as final until the root cause is resolved (or explicitly documented in Section 9 as a structural design failure).

| # | Verification Check | `StaticVerifier` Method | Pass Criterion | Physical Meaning |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **Global Static Equilibrium** | `check_global_equilibrium(sum_Fx, sum_Fy, sum_Mz, force_scale, moment_scale)` | $\max(\text{rel err}) < 10^{-8}$ | $\sum F_x = 0,\ \sum F_y = 0,\ \sum M_z = 0$ on entire FBD |
| 2 | **Symbolic BVP / PDE Residual** | `check_bvp_residual(name, residual_expr)` | `sp.simplify(res) == 0` | Exact ODE/PDE satisfied (e.g., $EI w'''' - q = 0$, Lamé, $\nabla^4 w - p/D = 0$) |
| 3 | **Boundary Conditions** | `check_boundary_conditions(name, bc_residuals)` | $\max\|r_{\text{BC}}\| < 10^{-8}$ | All geometric ($w, \theta, u$) and natural ($M, V, \sigma_r$) BCs exact |
| 4 | **Stiffness Matrix Quality** | `check_stiffness_matrix(K_free)` | `rel_asym` $< 10^{-10}$, $\lambda_{\min} > 0$, $\kappa < 10^{13}$ | Betti-Maxwell reciprocity ($\mathbf{K}=\mathbf{K}^T$) & no rigid-body mechanism |
| 5 | **Clapeyron Energy Balance** | `check_clapeyron_energy(U_strain, W_ext_half)` | $U \ge 0$, $\text{rel err} < 10^{-6}$ | $U = \frac{1}{2}\mathbf{u}^T\mathbf{K}\mathbf{u} = \frac{1}{2}\mathbf{f}^T\mathbf{u} = W_{\text{ext}}$ |
| 6 | **Cross-Method Analytical Check** | `check_quantity_match(name, measured, expected, rel_tol)` | $\text{rel err} \le 10^{-4}$ (default) | Independent verification (e.g., FEM vs Castigliano / Roark / Euler / Lamé) |
| 7 | **Design Safety Factors** | `check_safety_factor(name, sf, min_sf)` | $\text{SF} \ge \text{SF}_{\min}$ (`WARN` if below) | Yield ($n_y$), Buckling ($n_{\text{buck}}$), Fatigue ($n_f$), Separation ($n_0$) |
| 8 | **5-Second Sanity Card** | `add_sanity_line(line)` | 3–6 concise headline lines | Instant human review of governing deflection, peak stress, and min SF |

---

## 9-Section Korean Engineering Report Format (`core.generate_static_report`)

All final deliverables MUST be generated via `core.generate_static_report(...)` producing `report.md` with the exact 9-section engineering structure:

1. **1. 주어진 조건 (Given)** — Problem context and markdown table of geometry, material ($E, \nu, G, S_y, S_{ut}$), and load parameters.
2. **2. 얻고자 하는 것 (Objectives)** — Bulleted target quantities (reactions, peak deflection, SFD/BMD, von Mises/fatigue/buckling/separation safety factors).
3. **3. 경계조건 및 하중조건 (Boundary & Loading Conditions)** — Explicit support constraints ($u, v, \theta$ or $w, w', M, V$) and applied loads/torques/pressures.
4. **4. 가정 (Assumptions)** — Idealization assumptions from Step 0 including dimensionless validity metrics ($L/h, \Phi_s, S_r, t/r_i, h/a$, Saint-Venant zone).
5. **5. 핵심 수식 및 풀이 방법 (Governing Equations & Method)** — Clean LaTeX governing equations, failure criteria, and numerical/symbolic solution pipeline.
6. **6. 중간 결과 (Intermediate Results)**
   - **6-1. 5초 검수용 구조 정해석 요약 카드** (`verif.sanity_card_markdown()`)
   - **6-2. 중간 해석 및 교차검증 요약** (method-to-method comparison & sensitivity notes)
   - **6-3. 응력 / 처짐 / SFD-BMD / 설계 곡선 그래프** (embedded high-DPI `.png` figures)
7. **7. 최종 결과 (Final Engineering Results)** — Summary table (`항목 | 결과값 | 공학적 의미 / 안전율 판정`) + links to FEM comparison `.csv` files.
8. **8. 검증 (Verification)** — Auto-generated `verif.to_markdown()` PASS/WARN/FAIL table from `core.StaticVerifier`.
9. **9. 시도 및 실패 이력 / 한계점 (Tried & Failed Attempts / Limitations)** — Attempt audit table (if any prior formulation failed) + explicit scope boundaries and 3D FEM escalation triggers.
