# 02. Acoustic Black Hole (ABH) Analytical & Numerical Modeling Rules

Reference: V. V. Krylov (2004, 2014), Pelat et al. (2020) *Journal of Sound and Vibration*.

## 1. Power-Law Taper Geometry & Wave Slowing Physics
An ABH wedge/tapered beam has spatially varying thickness:
$$h(x) = \varepsilon x^m + h_0, \qquad m \ge 2, \quad x \in [0, L_{\text{ABH}}]$$
where $h_0$ is the unavoidable manufacturing truncation thickness at the tip ($x=0$), and $h(L_{\text{ABH}}) = h_{\text{uni}}$.

Local Euler-Bernoulli flexural wavenumber & wave speeds:
$$k(x, \omega) = \left(\frac{12 \rho (1 - \nu^2) \omega^2}{E \, h(x)^2}\right)^{1/4} \propto h(x)^{-1/2}$$
$$c_p(x, \omega) = \frac{\omega}{k(x)} \propto \sqrt{h(x)}, \qquad c_g(x, \omega) = 2 c_p(x, \omega) \propto \sqrt{h(x)}$$
- For an **ideal** ABH ($h_0 = 0, m \ge 2$), the travel time $\int_0^{L_{\text{ABH}}} \frac{dx}{c_g(x)} \propto \int_0^{L_{\text{ABH}}} x^{-m/2} dx = \infty$: flexural waves slow to zero speed, compress in wavelength ($\lambda(x) \propto \sqrt{h(x)}$), and never reflect!
- **ABH Cut-On Frequency** ($\lambda_{\text{uni}} = L_{\text{ABH}}$):
  $$f_{\text{cut-on}} = \frac{2\pi h_{\text{uni}}}{L_{\text{ABH}}^2} \sqrt{\frac{E}{12 \rho (1 - \nu^2)}}$$
  Effective wave trapping occurs above $f_{\text{cut-on}}$.

## 2. Truncation Effect ($h_0 > 0$) & Ross-Kerwin-Ungar (RKU) Viscoelastic Damping
In real hardware, $h_0 > 0$ breaks the infinite travel time, causing reflection $|R| \approx 1$ for bare metal!
**Solution**: Apply a thin viscoelastic damping patch (thickness $h_d$, modulus $E_d$, loss factor $\eta_d$) near the thin ABH tip.
- Effective composite loss factor via **Ross-Kerwin-Ungar (RKU)** approximation for a free damping layer on local beam thickness $h(x)$:
  Let $e_2 = E_d / E$, $h_2(x) = h_d / h(x)$, $H_{31}(x) = \frac{1 + h_2(x)}{2}$:
  $$\frac{D_{\text{eff}}(x)}{D_{\text{base}}(x)} \approx 1 + e_2 h_2^3 + \frac{3 (1 + h_2)^2 e_2 h_2}{1 + e_2 h_2}$$
  $$\eta_{\text{eff}}(x) \approx \frac{\eta_{\text{base}} + \eta_d \left[ e_2 h_2^3 + \frac{3 (1 + h_2)^2 e_2 h_2}{(1 + e_2 h_2)^2} \right]}{1 + e_2 h_2^3 + \frac{3 (1 + h_2)^2 e_2 h_2}{1 + e_2 h_2}}$$
  *(Notice why ABH works miracles: where $h(x)$ becomes very small near the tip, $h_2(x) = h_d / h(x)$ becomes large, boosting $\eta_{\text{eff}}(x)$ dramatically with tiny added mass!)*
- **Krylov WKB Reflection Coefficient**:
  $$|R_{\text{WKB}}(\omega)| = \exp\!\left( -2 \int_0^{L_{\text{ABH}}} \operatorname{Im}\{k_{\text{eff}}(x, \omega)\}\,dx \right), \qquad \operatorname{Im}(k_{\text{eff}}) \approx \frac{\eta_{\text{eff}}(x)}{4} \operatorname{Re}(k_{\text{eff}}(x))$$
  WKB validity criterion: $\left|\frac{1}{k^2}\frac{dk}{dx}\right| \ll 1$ (smoothness condition; valid above $f_{\text{cut-on}}$).

## 3. Numerical Wave Propagation in Variable-Thickness ABH: Hermite $C^1$ Beam FEM
NEVER use naive finite differences on a strongly tapered 4th-order PDE $\frac{\partial^2}{\partial x^2}(EI(x) w'')$ — boundary instabilities ruin the tip!
Instead, use **2-node Hermite cubic Euler-Bernoulli finite elements** (DOFs $[w_i, \theta_i, w_{i+1}, \theta_{i+1}]$):
- Evaluate $EI(x)$ and $\rho A(x)$ via 3-point Gauss quadrature inside each element (captures exact $h(x)^3$ stiffness variation!).
- Mesh refinement near tip: ensure local element size $\Delta x(x) \le \lambda_{\min}(x) / 12$ even where $h(x) = h_0$!
- Time integration: **Implicit Newmark-$\beta$ ($\gamma = 1/2, \beta = 1/4$, unconditionally stable & exact energy-conserving when $C = 0$!)** — handles the stiff thin-tip elements effortlessly without tiny explicit $\Delta t \propto \Delta x^2$ blow-up!
- Add localized viscoelastic damping matrix $C_{\text{ABH}} = \sum_{e \in \text{patch}} \frac{\eta_{\text{eff}, e}}{\omega_0} K_e$ (equivalent viscous damping at wavepacket carrier frequency $\omega_0$) → verify strict passivity $dE/dt \le 0$ and compare reflected energy against an identical uniform reference beam!
