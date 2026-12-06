---
name: eq-wave
description: >-
  Structural elastic wave propagation, metal-to-metal impact stress waves (St. Venant &
  Hertzian contact), Acoustic Black Hole (ABH) tapered-beam/plate wave trapping (Krylov WKB,
  Ross-Kerwin-Ungar viscoelastic damping, variable-thickness Hermite FEM), and structure-borne
  noise / vibro-acoustics (Kirchhoff plate modes, coincidence frequency, Rayleigh integral
  sound power & radiation efficiency, Cremer STL, 2D-FFT f-k dispersion). Use whenever the
  user asks about elastic waves, impact stress waves, dispersion relations, phase/group
  velocity, Acoustic Black Holes (ABH), sound radiation, radiation efficiency, coincidence
  dip, Sound Transmission Loss (STL), or structure-borne noise.
---

# eq-wave — Structural Waves, Acoustic Black Hole & Vibro-Acoustics Skill

Follow this structured wave physics & vibro-acoustics protocol whenever solving elastic wave,
metal impact, Acoustic Black Hole (ABH), dispersion, or structure-borne noise problems.

## Step 0: Arbitrary 3D Geometry Idealization Protocol (for Real Complex Parts)

When given an arbitrary 3D metal impact, ABH, or housing noise problem, first present a concise **Idealization Table** mapping the contact zone (equivalent Hertz $R^*$ or 1D bar face) and bulk geometry (lumped mass, stepped bar, EB/Timoshenko beam, Kirchhoff plate, ABH taper), check validity ($t_c/(2L/c)$, $h/\lambda$, $p_0/\sigma_y$), and state omitted 3D effects in Sections 4 & 9.

## Core Principle: Physicist (LLM) + Mathematician/Simulator (SymPy/SciPy/2D-FFT) + Automated Verifier

Never guess dispersion signs, baffle radiation factors ($2\pi$ vs $4\pi$), or impedance flux
ratios by hand. Always derive governing PDEs symbolically with SymPy and run numerical cross-checks
with SciPy/NumPy when code execution is available.

## Step-by-Step Procedure

1. **Classify the Wave Regime & Key Cut-On Frequencies**
   Consult [00_wave_decision_tree.md](./references/00_wave_decision_tree.md) and compute upfront:
   - Slenderness ratio $h/\lambda$ (Euler-Bernoulli valid for $h/\lambda < 0.1$; otherwise Timoshenko).
   - Impact timescale $t_c$ vs. elastic wave round-trip time $2L/c$.
   - ABH cut-on frequency $f_{\text{cut-on}} = \frac{2\pi h_{\text{uni}}}{L_{\text{ABH}}^2}\sqrt{\frac{E}{12\rho(1-\nu^2)}}$.
   - Acoustic coincidence frequency $f_c = \frac{c_0^2}{2\pi}\sqrt{\frac{\rho h}{D}}$.

2. **Apply Exact Domain Physics Rules**
   - **Two-Metal Impact & Stress Waves** ([01_elastic_impact_rules.md](./references/01_elastic_impact_rules.md)):
     - 1D axial impact: St. Venant interface velocity $v_{\text{int}} = \frac{Z_1}{Z_1+Z_2}v_0$, compressive stress $\sigma_0 = -\frac{Z_1 Z_2}{A(Z_1+Z_2)}v_0$, free-end tensile spall reflection ($R_\sigma = -1$), Virieux staggered-grid FDTD with half-mass unilateral contact.
     - Sphere-to-beam/plate impact: nonlinear Hertzian contact $F_c = k_H \max(\delta, 0)^{3/2}$ coupled to flexural modes (Zener restitution $e < 1$ from elastic wave radiation, peak contact pressure $p_0$ yield check).
   - **Acoustic Black Hole (ABH)** ([02_abh_theory_rules.md](./references/02_abh_theory_rules.md)):
     - Power-law taper $h(x) = \varepsilon s^m + h_0$ ($m \ge 2$), Krylov WKB reflection $|R(\omega)| = \exp(-2\int \operatorname{Im}\{k_{\text{eff}}\} dx)$ with Ross-Kerwin-Ungar (RKU) composite loss factor $\eta_{\text{eff}}(x)$.
     - Numerical wave propagation: variable-thickness 2-node Hermite $C^1$ beam FEM with **4-point Gauss quadrature** (exact for degree-6 consistent mass!) + **implicit Newmark-$\beta$ ($\gamma=1/2, \beta=1/4$)**.
   - **Structure-Borne Noise & Vibro-Acoustics** ([03_vibro_acoustics_rules.md](./references/03_vibro_acoustics_rules.md)):
     - Kirchhoff plate modes + elemental radiator Rayleigh integral resistance matrix $R_{ij}(\omega) = \frac{\omega^2 \rho_0 (\Delta S)^2}{4\pi c_0}\frac{\sin(k_0 r_{ij})}{k_0 r_{ij}}$ ($W_{\text{rad}} = \mathbf{v}^H \mathbf{R}\mathbf{v}$ for peak amplitudes), radiation efficiency $\sigma_{\text{rad}}$, A-weighted sound power $L_{wA}$, diffuse-field Cremer STL (mass law + coincidence dip at $f_c$), and Mach-angle directivity $\theta_M = \arcsin(c_0/c_b)$.

3. **Mandatory Wave Verification Checks**
   - Symbolic PDE residual `== 0`.
   - Lossless interface energy flux unitarity $|R_\sigma|^2 + (Z_1/Z_2)|T_\sigma|^2 = 1$.
   - Energy conservation (lossless) or monotonic decay $dE/dt \le 0$ (damped/ABH).
   - Explicit FDTD stability $\text{CFL} \le 1.0$ and spatial resolution $\text{PPW} \ge 12$.
   - Dispersion verification via 2D-FFT ($k$-$f$ spectrum) vs. analytical $\omega(k)$.
   - Vibro-acoustic limits: $W_{\text{rad}} \ge 0$, baffled monopole limit $\sigma = k_0^2 S / (2\pi)$, super-critical $\sigma \approx 1/\sqrt{1 - f_c/f}$, and low-frequency Mass Law STL.

4. **Mandatory 9-Section Korean Engineering Report Structure**
   Always organize the final response into these exact 9 sections:
   1. **주어진 조건 (Given)**
   2. **얻고자 하는 것 (Objectives)**
   3. **경계조건 및 초기조건 (Boundary & Initial Conditions)**
   4. **가정 (Assumptions)**
   5. **핵심 수식 및 풀이 방법 (Governing Equations & Method)**
   6. **중간 결과 (Intermediate Results)** — key cut-on/coincidence frequencies, 5-second sanity summary, plots
   7. **최종 결과 (Final Engineering Results)** — summary table of peak stresses, absorption %, $L_w/L_{wA}$, STL dip
   8. **검증 (Verification)** — PDE residual, energy flux unitarity, energy conservation/passivity, analytical cross-checks
   9. **시도 및 실패 이력 / 한계점 (Tried & Failed Attempts / Limitations)** — explain any approach that did not work and why, plus limits before Explicit FEM / BEM.
