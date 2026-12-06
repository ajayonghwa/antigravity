# 01. Two-Metal Impact & Elastic Stress Wave Rules

## 1. 1D Collinear Axial Impact (St. Venant Stress Wave Theory)
When Striker Bar 1 ($E_1, \rho_1, A_1, L_1$, speed $v_0$) strikes stationary Target Bar 2 ($E_2, \rho_2, A_2, L_2$):
- **Bar wave speed**: $c_i = \sqrt{E_i / \rho_i}$ (typical steel $\approx 5135\text{ m/s}$, aluminum $\approx 5055\text{ m/s}$).
- **Mechanical impedance**: $Z_i = \rho_i c_i A_i$ [N·s/m] (steel has $\sim 3\times$ the specific impedance of aluminum!).
- **Immediate post-impact interface velocity & compressive force/stress**:
  $$v_{\text{int}} = \frac{Z_1}{Z_1 + Z_2} v_0, \qquad F_0 = \frac{Z_1 Z_2}{Z_1 + Z_2} v_0, \qquad \sigma_{0,i} = -\frac{F_0}{A_i}$$
- **Wave reflection & transmission across a bonded dissimilar-metal interface ($1 \to 2$, equal $A$)**:
  $$R_\sigma = \frac{Z_2 - Z_1}{Z_2 + Z_1}, \qquad T_\sigma = \frac{2 Z_2}{Z_2 + Z_1}$$
  - **Energy flux unitarity check**: $|R_\sigma|^2 + \frac{Z_1}{Z_2}|T_\sigma|^2 = 1$ (EXACT!).
  - **Free end ($Z_2 = 0$)**: $R_\sigma = -1$ → a **compressive pulse reflects as a tensile (spall) wave** of equal magnitude!
  - **Rigid fixed end ($Z_2 \to \infty$)**: $R_\sigma = +1$ → compressive stress **doubles** at the fixed wall!
- **Unilateral contact separation**: Two colliding metal bars cannot sustain tension across the contact interface ($\sigma_{\text{int}} \le 0$). When the reflected tensile wave from the striker's free rear end returns to the interface at $t_c = 2 L_1 / c_1$, the bars separate cleanly (if $Z_1 = Z_2$, striker stops dead and target carries 100% of the momentum/energy!).

## 2. Numerical Scheme for 1D Stress Waves: Virieux Staggered-Grid FDTD
To avoid artificial numerical damping and preserve exact discrete energy:
- Place velocities $v_i$ on integer nodes $x_i$ and stresses $\sigma_{i+1/2}$ on half-nodes $x_{i+1/2}$, staggered in time by $\Delta t / 2$ (leapfrog!).
- Update equations:
  $$\sigma_{i+1/2}^{n+1/2} = \sigma_{i+1/2}^{n-1/2} + E_{i+1/2} \frac{\Delta t}{\Delta x} (v_{i+1}^n - v_i^n)$$
  $$v_i^{n+1} = v_i^n + \frac{\Delta t}{\rho_i \Delta x} (\sigma_{i+1/2}^{n+1/2} - \sigma_{i-1/2}^{n+1/2})$$
- **Unilateral contact interface**: clamp interface stress $\sigma_{\text{int}} = \min(\sigma_{\text{int}}, 0)$ when the gap closes, and set $\sigma_{\text{int}} = 0$ once gap $g = u_2 - u_1 > 0$.
- **Strict stability**: $\text{CFL} = \max(c_1, c_2) \Delta t / \Delta x \le 1.0$ (use $\text{CFL} \approx 0.85\text{–}0.95$ for crisp wavefronts with minimal numerical dispersion!).

## 3. Hertzian Contact Impact on an Elastic Beam (Zener / Goldsmith Theory)
When a metal sphere (radius $R$, mass $m_s$, speed $v_0$) impacts an elastic beam/plate:
- **Combined contact modulus**: $\frac{1}{E^*} = \frac{1-\nu_1^2}{E_1} + \frac{1-\nu_2^2}{E_2}$, Hertz stiffness $k_H = \frac{4}{3} E^* \sqrt{R}$.
- **Nonlinear unilateral force**: $F_c(\delta) = k_H \max(\delta, 0)^{3/2}$, contact indentation $\delta = w_s - w_{\text{beam}}(x_c, t)$.
- **Contact radius & peak Hertzian pressure** (for yield/plasticity check before FEM!):
  $$a = \left(\frac{3 F_{\max} R}{4 E^*}\right)^{1/3}, \qquad p_0 = \frac{3 F_{\max}}{2 \pi a^2}, \qquad \tau_{\max} \approx 0.31 \, p_0$$
- **Coupled modal beam equations** (simply supported beam, mass-normalized modes $\phi_n(x) = \sqrt{\frac{2}{\rho A L}}\sin\frac{n\pi x}{L}$):
  $$m_s \ddot{w}_s = -F_c(\delta), \qquad \ddot{q}_n + \omega_n^2 q_n = \phi_n(x_c) F_c(\delta), \qquad w_{\text{beam}}(x, t) = \sum_{n=1}^{N} \phi_n(x) q_n(t)$$
- **Key physical signature (Zener 1941)**: Even with ZERO material damping, the sphere rebounds with restitution coefficient $e = -v_{\text{rebound}}/v_0 < 1$ because kinetic energy radiates away into flexural elastic waves in the beam, while **total energy $T_{\text{sphere}} + V_{\text{Hertz}} + E_{\text{beam}}$ is conserved to machine precision**!
