# 03. Structure-Borne Noise & Vibro-Acoustics Rules

Reference: F. Fahy & P. Gardonio, *Sound and Structural Vibration* (2nd Ed.); Beranek & Vér, *Noise and Vibration Control Engineering*.

## 1. Kirchhoff Plate Bending Modes & Coincidence Frequency ($f_c$)
For an isotropic rectangular plate ($L_x \times L_y$, thickness $h$, flexural rigidity $D = \frac{E h^3}{12(1-\nu^2)}$, areal mass $m_s = \rho h$):
- **Governing PDE**: $D \nabla^4 w + \rho h \frac{\partial^2 w}{\partial t^2} = f(x, y, t)$ (with structural damping $D^* = D(1 + j\eta)$).
- **Simply-supported natural frequencies**:
  $$f_{mn} = \frac{\pi}{2}\sqrt{\frac{D}{\rho h}}\left[\left(\frac{m}{L_x}\right)^2 + \left(\frac{n}{L_y}\right)^2\right]$$
- **Free plate bending wave speed**: $c_b(f) = \left(\frac{D}{\rho h}\right)^{1/4} \sqrt{2\pi f}$ (increases with $\sqrt{f}$!).
- **Critical (Coincidence) Frequency $f_c$** where $c_b(f_c) = c_0$ (air sound speed $343\text{ m/s}$):
  $$f_c = \frac{c_0^2}{2\pi}\sqrt{\frac{\rho h}{D}} = \frac{c_0^2}{2\pi h}\sqrt{\frac{12 \rho (1-\nu^2)}{E}}$$
  *(Rule of thumb: $f_c \cdot h \approx 12\text{ Hz}\cdot\text{m}$ for both Steel and Aluminum! So a $3\text{ mm}$ steel/Al panel has $f_c \approx 4000\text{ Hz}$; a $10\text{ mm}$ panel has $f_c \approx 1200\text{ Hz}$.)*

## 2. Exact Radiated Sound Power via Elemental Radiators (Rayleigh Integral)
For a vibrating flat structure in an infinite rigid baffle, discretize into $N$ small surface patches of area $\Delta S$ ($\Delta x, \Delta y \ll \lambda_{\text{air}}/4$) with complex normal velocity vector $\mathbf{v}(\omega)$:
- **Exact Acoustic Resistance Matrix** (symmetric positive-semidefinite!):
  $$R_{ij}(\omega) = \frac{\omega^2 \rho_0 (\Delta S)^2}{4\pi c_0} \, \operatorname{sinc}\!\left(\frac{k_0 r_{ij}}{\pi}\right) = \frac{\omega^2 \rho_0 (\Delta S)^2}{4\pi c_0} \frac{\sin(k_0 r_{ij})}{k_0 r_{ij}}, \qquad k_0 = \frac{\omega}{c_0}$$
- **Time-averaged radiated acoustic power [W]**:
  $$W_{\text{rad}}(\omega) = \frac{1}{2} \mathbf{v}^H(\omega) \, \mathbf{R}(\omega) \, \mathbf{v}(\omega) \quad \text{(for peak complex amplitudes } \mathbf{v}\text{)}$$
  *(Wait: always check peak vs RMS factor $\frac{1}{2}$! For peak velocity amplitude $v_0$ of a low-frequency baffled piston $k_0 r \ll 1$: $W_{\text{rad}} = \frac{1}{2} \cdot \frac{\omega^2 \rho_0 S^2}{4\pi c_0} |v_0|^2 \text{?}$ CHECK CAREFULLY!)*
  - **EXACT RAYLEIGH INTEGRAL FACTOR CHECK**:
    - Far-field pressure of a baffled monopole of volume velocity $Q = S v_0$ (peak amplitude):
      $$p(r) = \frac{j \omega \rho_0 Q}{2\pi r} e^{-j k_0 r} \quad \text{(factor } 2\pi \text{ for hemisphere baffle, NOT } 4\pi\text{!)}$$
    - Time-averaged intensity on hemisphere ($2\pi r^2$):
      $$I = \frac{|p|^2}{2 \rho_0 c_0} = \frac{\omega^2 \rho_0 Q^2}{8 \pi^2 r^2 c_0}$$
    - Integrate over hemisphere $2\pi r^2$:
      $$W_{\text{rad}} = 2\pi r^2 I = \frac{\omega^2 \rho_0 Q^2}{4\pi c_0} = \frac{\rho_0 c_0 k_0^2 S^2}{4\pi} |v_0|^2 = \frac{1}{2} \left(\frac{\rho_0 c_0 k_0^2 S^2}{2\pi}\right) |v_0|^2 = \left(\frac{\rho_0 c_0 k_0^2 S^2}{2\pi}\right) v_{\text{rms}}^2!!$$
    - Therefore:
      - Using **peak** complex velocity $\mathbf{v}$: $W_{\text{rad}} = \mathbf{v}^H \mathbf{R}_{\text{peak}} \mathbf{v}$ with $R_{\text{peak}, ij} = \frac{\omega^2 \rho_0 (\Delta S)^2}{4\pi c_0}\frac{\sin(k_0 r_{ij})}{k_0 r_{ij}}$, AND mean-square velocity $\langle v_{\text{rms}}^2 \rangle = \frac{1}{2 N}\mathbf{v}^H \mathbf{v}$!
      - Check piston low-freq radiation efficiency: $\sigma_{\text{rad}} = \frac{W_{\text{rad}}}{\rho_0 c_0 S \langle v_{\text{rms}}^2 \rangle} = \frac{\frac{\rho_0 c_0 k_0^2 S^2}{4\pi} |v_0|^2}{\rho_0 c_0 S \frac{1}{2}|v_0|^2} = \frac{k_0^2 S}{2\pi} = \frac{(k_0 a)^2}{2}$ (EXACT textbook baffled circular piston limit!!).
- **Sound Power Level [dB]**: $L_w = 10 \log_{10}(W_{\text{rad}} / 10^{-12}\text{ W})$, A-weighted $L_{wA} = L_w + A(f)$.

## 3. Sound Transmission Loss (STL) & Coincidence Dip (Cremer Theory)
For an oblique plane wave incident at angle $\theta$ on an infinite plate with structural damping $\eta$:
- Bending impedance: $Z_p(\omega, \theta) = j\omega \rho h \left[1 - \left(\frac{f}{f_c}\right)^2 (1 + j\eta) \sin^4\theta\right]$
- Oblique transmission coefficient: $\tau(\theta) = \left|1 + \frac{Z_p(\omega, \theta)\cos\theta}{2\rho_0 c_0}\right|^{-2}$
- **Diffuse-field (field-incidence, $0^\circ \le \theta \le 78^\circ$) Sound Transmission Loss**:
  $$\tau_d = \frac{\int_0^{\theta_{\max}} \tau(\theta) \sin\theta \cos\theta \, d\theta}{\int_0^{\theta_{\max}} \sin\theta \cos\theta \, d\theta}, \qquad \text{STL} = -10 \log_{10}(\tau_d)$$
- Exhibits **Mass Law** (+6 dB/octave) for $f \ll f_c$, a sharp **Coincidence Dip** at $f = f_c$ (controlled by $\eta$!), and **Stiffness-Controlled** (+18 dB/octave) slope for $f \gg f_c$!
