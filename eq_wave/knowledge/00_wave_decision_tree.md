# 00. Wave & Vibro-Acoustics Formulation Decision Tree

Follow this 4-step protocol BEFORE deriving equations or running simulations.

## Step 1 — Classify the Wave Regime
| Physical Phenomenon | Governing PDE / Model | Dispersion | Preferred Solver |
| :--- | :--- | :--- | :--- |
| **1D Rod / Bar Axial Impact** (St. Venant, Hopkinson bar, stepped bar) | $\rho A \frac{\partial^2 u}{\partial t^2} = \frac{\partial}{\partial x}(E A \frac{\partial u}{\partial x})$ | **Non-dispersive** ($c_p = c_g = \sqrt{E/\rho}$) | Exact d'Alembert + Virieux staggered-grid FDTD (velocity-stress) |
| **Slender Beam Flexural Wave** ($h/\lambda < 0.1$) | Euler-Bernoulli: $\rho A \ddot{w} + \frac{\partial^2}{\partial x^2}(E I w'') = f(x,t)$ | **Dispersive** ($\omega = \sqrt{\frac{EI}{\rho A}} k^2$, $c_g = 2 c_p$) | Modal superposition or Hermite $C^1$ Beam FEM + Newmark-$\beta$ / implicit Radau |
| **Thick Beam / High-Freq Flexural Wave** ($h/\lambda \ge 0.1$) | Timoshenko Beam (rotary inertia + shear $\kappa G A$) | **Two branches** (bending + shear cut-on) | Coupled 2-field dispersion / Timoshenko FEM |
| **Acoustic Black Hole (ABH)** ($h(x) = \varepsilon x^m + h_0, m \ge 2$) | Variable-thickness EB/Timoshenko + complex stiffness $E^*(x) = E(1 + j\eta_{\text{eff}}(x))$ | **Spatially varying** ($c_p(x) \propto \sqrt{h(x)} \to 0$) | Krylov WKB reflection + RKU damping + Variable-thickness Hermite FEM |
| **Metal Sphere-to-Structure Impact** | Nonlinear Hertzian contact $F = k_H \delta^{3/2}$ coupled to structural elastic waves/modes | Nonlinear contact + dispersive beam/plate waves | Coupled ODE (`DOP853` / `Radau`) + 2D-FFT $f$-$k$ dispersion check |
| **Structure-Borne Noise** (vibrating baffled plate/panel) | Kirchhoff plate $D \nabla^4 w + \rho h \ddot{w} = f$ + Helmholtz / Rayleigh integral | Coincidence at $f_c = \frac{c_0^2}{2\pi}\sqrt{\frac{\rho h}{D}}$ | Modal velocity + Elemental Radiator Resistance Matrix $R_{ij}(\omega)$ + Cremer STL |

## Step 2 — Identify Key Dimensionless & Cut-On Criteria
Always compute these upfront to know which physics dominates:
1. **Slenderness / Shear limit**: $h / \lambda$. If $h/\lambda > 0.1$, Euler-Bernoulli overpredicts phase speed — switch to Timoshenko!
2. **Impact timescale vs. wave transit time**: compare Hertzian contact duration $t_c$ vs. bar/beam wave round-trip time $2L/c$.
   - $t_c \ll 2L/c$: local elastic wave propagation dominates (explicit stress waves / high-mode excitation).
   - $t_c \gg 2L/c$: quasi-static / low-mode vibration dominates.
3. **ABH Cut-on frequency**: $f_{\text{cut-on}} = \frac{2\pi h_{\text{uni}}}{L_{\text{ABH}}^2} \sqrt{\frac{E}{12\rho(1-\nu^2)}}$. ABH trapping is only effective for $f \gtrsim f_{\text{cut-on}}$ (when at least 1 bending wavelength fits inside the taper).
4. **Acoustic Coincidence frequency**: $f_c = \frac{c_0^2}{2\pi}\sqrt{\frac{\rho h}{D}}$. Below $f_c$ → subsonic weak radiation ($\sigma_{\text{rad}} \ll 1$); above $f_c$ → supersonic efficient radiation ($\sigma_{\text{rad}} \approx 1$) and STL coincidence dip.

## Step 3 — Mandatory Wave Verification Checklist
Never trust a wave simulation without passing these automated checks (`core.WaveVerifier`):
- **Symbolic PDE residual == 0** for analytical solutions.
- **Energy flux unitarity**: $|R_\sigma|^2 + (Z_1/Z_2)|T_\sigma|^2 = 1$ at lossless interfaces.
- **Energy conservation (lossless)** or **monotonic passivity $dE/dt \le 0$ (damped/ABH)**.
- **Numerical stability**: CFL $\le 1.0$ (explicit FDTD) and spatial resolution $\text{PPW} = \lambda_{\min}/\Delta x \ge 12$.
- **Group velocity / dispersion cross-check**: compare simulated wavepacket ToF or 2D-FFT ($f$-$k$) ridge against analytical $\omega(k)$ and $c_g = d\omega/dk$.
- **Vibro-acoustic bounds**: $W_{\text{rad}} \ge 0$, $\sigma_{\text{rad}} \ge 0$, high-frequency $\sigma_{\text{rad}}(f \gg f_c) \to 1$, low-frequency piston monopole limit $\sigma \approx k_0^2 S / (2\pi)$.

## Step 4 — 9-Section Engineering Report Output
Always present results in the standard 9-section Korean report format (`주어진 조건 → 얻고자 하는 것 → 경계/초기조건 → 가정 → 핵심 수식 및 방법 → 중간 결과 → 최종 결과 → 검증 → 시도 및 실패 이력 / 한계점`).
