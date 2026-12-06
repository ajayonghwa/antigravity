# 02. Combined-Loaded Rotating Shafts, Failure Criteria & Column Buckling

This playbook covers 3D multiaxial stress states, static yield criteria, Shigley DE-Goodman shaft fatigue, and analytical/eigenvalue column buckling.

---

## 1. Combined 3D Loading on Rotating Shafts

Consider a circular shaft (solid diameter $d$, or hollow outer/inner diameters $d_o, d_i$; outer radius $c = d_o/2$) subjected at a critical cross-section to orthogonal bending moments $M_y, M_z$, torque $T$, axial force $F_a$, and transverse shear forces $V_y, V_z$:

$$A = \frac{\pi}{4}(d_o^2 - d_i^2), \qquad I = \frac{\pi}{64}(d_o^4 - d_i^4), \qquad J = 2I = \frac{\pi}{32}(d_o^4 - d_i^4)$$
$$M = \sqrt{M_y^2 + M_z^2}, \qquad V = \sqrt{V_y^2 + V_z^2}$$

### 1-1. Nominal Stress Components

| Load Component | Stress Formula (General Circular) | Solid Shaft ($d_i = 0$) | Location of Peak |
| :--- | :--- | :--- | :--- |
| **Bending** ($M$) | $\sigma_b = \dfrac{M c}{I}$ | $\dfrac{32 M}{\pi d^3}$ | Outer surface aligned with $\mathbf{M}$ normal |
| **Axial** ($F_a$) | $\sigma_a = \dfrac{F_a}{A}$ | $\dfrac{4 F_a}{\pi d^2}$ | Uniform across section |
| **Torsion** ($T$) | $\tau_t = \dfrac{T c}{J}$ | $\dfrac{16 T}{\pi d^3}$ | Entire outer surface ($r = c$) |
| **Transverse Shear** ($V$) | $\tau_{v,\max} = \dfrac{4 V}{3 A}\dfrac{d_o^2 + d_o d_i + d_i^2}{d_o^2 + d_i^2}$ | $\dfrac{16 V}{3\pi d^2}$ | Neutral axis of bending ($\sigma_b = 0$) |

### 1-2. Critical Inspection Points on the Cross-Section

Always evaluate **both** candidate points when transverse shear $V$ is significant (stubby shafts, $L/d < 8$):
1. **Point A (Outer Bending Extreme Fiber):** $\sigma_x = \operatorname{sgn}(F_a)\,\sigma_b + \sigma_a$ (worst-case additive sign), $\tau_{xy} = \tau_t$, $\tau_v = 0$.
2. **Point B (Outer Neutral Axis of Bending):** $\sigma_x = \sigma_a$, $\tau_{xy} = \tau_t + \tau_{v,\max}$ (where torsional and transverse shear vectors align).

---

## 2. 3D Principal Stresses, von Mises & Tresca Criteria

### 2-1. 3D Principal Stresses

For a symmetric Cauchy stress tensor $\boldsymbol{\sigma}$:
$$\det(\boldsymbol{\sigma} - \sigma \mathbf{I}) = 0 \iff \sigma^3 - I_1 \sigma^2 + I_2 \sigma - I_3 = 0$$
$$I_1 = \operatorname{tr}(\boldsymbol{\sigma}), \qquad I_2 = \frac{1}{2}\left[(\operatorname{tr}\boldsymbol{\sigma})^2 - \operatorname{tr}(\boldsymbol{\sigma}^2)\right], \qquad I_3 = \det(\boldsymbol{\sigma})$$
Order the three real eigenvalues as $\sigma_1 \ge \sigma_2 \ge \sigma_3$ (compute numerically via `np.linalg.eigvalsh(sigma_tensor)`).

For plane stress on a free shaft surface ($\sigma_x, \sigma_y = 0, \tau_{xy}$):
$$\sigma_{a,b} = \frac{\sigma_x}{2} \pm \sqrt{\left(\frac{\sigma_x}{2}\right)^2 + \tau_{xy}^2}, \qquad \sigma_c = 0 \quad \text{(sort to } \sigma_1 \ge \sigma_2 \ge \sigma_3\text{)}$$

### 2-2. Ductile Static Yield Criteria

1. **von Mises (Distortion Energy, DE) Criterion** — primary criterion for ductile metals:
   $$\sigma_{\text{vm}} = \sqrt{\frac{1}{2}\left[(\sigma_1 - \sigma_2)^2 + (\sigma_2 - \sigma_3)^2 + (\sigma_3 - \sigma_1)^2\right]}$$
   $$= \sqrt{\frac{1}{2}\left[(\sigma_x-\sigma_y)^2 + (\sigma_y-\sigma_z)^2 + (\sigma_z-\sigma_x)^2 + 6(\tau_{xy}^2 + \tau_{yz}^2 + \tau_{zx}^2)\right]}$$
   Shaft surface specialization: $\sigma_{\text{vm}} = \sqrt{\sigma_x^2 + 3\tau_{xy}^2}$.
   $$n_{y,\text{vm}} = \frac{S_y}{\sigma_{\text{vm}}}$$

2. **Tresca (Maximum Shear Stress, MSS) Criterion** — conservative lower-bound cross-check:
   $$\tau_{\max} = \frac{\sigma_1 - \sigma_3}{2}, \qquad \sigma_{\text{Tresca}} = \sigma_1 - \sigma_3$$
   Shaft surface specialization: $\sigma_{\text{Tresca}} = \sqrt{\sigma_x^2 + 4\tau_{xy}^2}$.
   $$n_{y,\text{Tresca}} = \frac{S_y}{\sigma_1 - \sigma_3}$$
   **Invariant Cross-Check:** For any stress state, $1.0 \le \dfrac{\sigma_{\text{Tresca}}}{\sigma_{\text{vm}}} \le \dfrac{2}{\sqrt{3}} \approx 1.1547$ (equality at pure shear).

---

## 3. Shigley DE-Goodman Shaft Fatigue Analysis

### 3-1. Endurance Limit & Marin Modification Factors

$$S_e = k_a\, k_b\, k_c\, k_d\, k_e\, k_f\, S_e'$$

- **Rotary-Beam Baseline ($S_e'$ for Steels):**
  $$S_e' = \begin{cases} 0.5\,S_{ut}, & S_{ut} \le 1400\text{ MPa} \\ 700\text{ MPa}, & S_{ut} > 1400\text{ MPa} \end{cases}$$
- **Surface Factor ($k_a = a\,S_{ut}^b$, $S_{ut}$ in MPa, Shigley Table 6-2):**

| Surface Finish | $a$ (MPa) | $b$ |
| :--- | :---: | :---: |
| Ground | $1.58$ | $-0.085$ |
| Machined or Cold-Drawn | $4.51$ | $-0.265$ |
| Hot-Rolled | $57.7$ | $-0.718$ |
| As-Forged | $272.0$ | $-0.995$ |

- **Size Factor ($k_b$, rotating round bar, $d$ in mm):**
  $$k_b = \begin{cases} 1.24\,d^{-0.107}, & 2.79 \le d \le 51\text{ mm} \\ 1.51\,d^{-0.157}, & 51 < d \le 254\text{ mm} \end{cases}$$
  (For non-rotating circular shaft, use equivalent diameter $d_e = 0.370\,d$; for rectangle $b\times h$, $d_e = 0.808\sqrt{bh}$.)
- **Loading Factor ($k_c$):** $1.0$ (bending / combined DE-von Mises), $0.85$ (pure axial), $0.59$ (pure torsion).
- **Temperature Factor ($k_d$):** $1.0$ at room temperature ($T \le 250^\circ\text{C}$ for steel).
- **Reliability Factor ($k_e$):** $1.000$ ($50\%$), $0.897$ ($90\%$), $0.868$ ($95\%$), $0.814$ ($99\%$), $0.753$ ($99.9\%$), $0.702$ ($99.99\%$).

### 3-2. Fatigue Stress Concentration & Notch Sensitivity

$$K_f = 1 + q\,(K_t - 1), \qquad K_{fs} = 1 + q_s\,(K_{ts} - 1)$$
Neuber's notch sensitivity ($r$ = notch root radius in mm; $S_{ut}$ in MPa):
$$q = \frac{1}{1 + \sqrt{a}/\sqrt{r}}, \qquad q_s = \frac{1}{1 + \sqrt{a_s}/\sqrt{r}}$$
For steels (Shigley Eqs. 6-35):
- Bending/axial ($340 \le S_{ut} \le 1700\text{ MPa}$): $\sqrt{a} \approx 1.24 - 2.25\times 10^{-3}S_{ut} + 1.60\times 10^{-6}S_{ut}^2 - 4.11\times 10^{-10}S_{ut}^3\ \text{mm}^{1/2}$ (equivalently in ksi: $0.246 - 3.08\times 10^{-3}S_{ut} + 1.51\times 10^{-5}S_{ut}^2 - 2.67\times 10^{-8}S_{ut}^3\ \text{in}^{1/2}$).
- Torsion: use $S_{ut} + 138\text{ MPa}$ ($+20\text{ ksi}$) in the bending formula (or Shigley Eq. 6-35b).

### 3-3. DE-Goodman Alternating/Midrange Stresses & Safety Factor

In a steadily loaded **rotating** shaft, a stationary transverse bending moment produces **fully reversed** alternating bending ($M_a = M$, $M_m = 0$), while steady transmitted torque produces **midrange** torsional shear ($T_m = T$, $T_a = 0$).

General alternating and midrange von Mises stresses (applying $K_f, K_{fs}$ to both components conservatively, or per Shigley):
$$\sigma_a' = \sqrt{\left(K_f\sigma_{b,a} + K_f\frac{\sigma_{a,a}}{0.85}\right)^2 + 3\left(K_{fs}\tau_{t,a}\right)^2}, \qquad \sigma_m' = \sqrt{\left(K_f\sigma_{b,m} + K_f\sigma_{a,m}\right)^2 + 3\left(K_{fs}\tau_{t,m}\right)^2}$$

**DE-Goodman Fatigue Safety Factor ($n_f$):**
$$\frac{1}{n_f} = \frac{\sigma_a'}{S_e} + \frac{\sigma_m'}{S_{ut}}$$
For a solid circular shaft of diameter $d$ with bending $(M_a, M_m)$ and torsion $(T_a, T_m)$ (zero axial load):
$$\frac{1}{n_f} = \frac{16}{\pi d^3}\left\{\frac{1}{S_e}\sqrt{4(K_f M_a)^2 + 3(K_{fs} T_a)^2} + \frac{1}{S_{ut}}\sqrt{4(K_f M_m)^2 + 3(K_{fs} T_m)^2}\right\}$$
Design sizing form for target $n_f$:
$$d = \left(\frac{16 n_f}{\pi}\left\{\frac{1}{S_e}\sqrt{4(K_f M_a)^2 + 3(K_{fs} T_a)^2} + \frac{1}{S_{ut}}\sqrt{4(K_f M_m)^2 + 3(K_{fs} T_m)^2}\right\}\right)^{1/3}$$

### 3-4. Mandatory First-Cycle Yield Check (Langer)

Always check first-cycle yielding alongside infinite-life fatigue:
$$n_y = \frac{S_y}{\sigma_{\max}'} \ge \frac{S_y}{\sigma_a' + \sigma_m'}$$
(Exact von Mises peak uses $\sigma_{\max}' = \sqrt{(\sigma_{x,\max})^2 + 3(\tau_{xy,\max})^2}$ with unfactored nominal stresses for ductile gross yield, or notched stresses for local notch yielding.)

---

## 4. Column Buckling (Analytical & Eigenvalue FEM)

### 4-1. Effective Length Factor $K$ & Slenderness Ratio

$$L_e = K L, \qquad r = \sqrt{\frac{I_{\min}}{A}}, \qquad S_r = \frac{K L}{r}$$

| End Boundary Conditions | Theoretical $K$ | Recommended Design $K$ (AISC) | End-Condition Constant $C_{\text{end}} = 1/K^2$ |
| :--- | :---: | :---: | :---: |
| **Pinned – Pinned** | $1.0$ | $1.0$ | $1.0$ |
| **Fixed – Free (Cantilever)** | $2.0$ | $2.1$ | $0.25$ |
| **Fixed – Pinned** | $0.699 \approx 0.7$ | $0.8$ | $2.04 \approx 2.0$ |
| **Fixed – Fixed** | $0.5$ | $0.65$ | $4.0$ |
| **Fixed – Guided (Sway Allowed)** | $1.0$ | $1.2$ | $1.0$ |

> Always verify **both** principal cross-section axes ($I_y, I_z$ with their respective $K_y L_y, K_z L_z$); buckling governs along the maximum effective slenderness ratio $\max(K_y L_y / r_y,\ K_z L_z / r_z)$.

### 4-2. Transition Slenderness, Euler & J.B. Johnson Formulas

The critical transition slenderness where the Euler hyperbola and J.B. Johnson parabola meet smoothly ($C^1$ tangent at $\sigma_{cr} = S_y/2$) is:
$$S_{r,\text{crit}} = \left(\frac{K L}{r}\right)_1 = \sqrt{\frac{2\pi^2 E}{S_y}}$$

- **Slender Columns ($S_r \ge S_{r,\text{crit}}$) — Euler Elastic Buckling:**
  $$P_{cr} = \frac{\pi^2 E I_{\min}}{(K L)^2}, \qquad \sigma_{cr} = \frac{P_{cr}}{A} = \frac{\pi^2 E}{(K L / r)^2}$$

- **Intermediate Columns ($S_r < S_{r,\text{crit}}$) — J.B. Johnson Parabolic Formula:**
  $$\sigma_{cr} = S_y - \left(\frac{S_y}{2\pi}\right)^2 \frac{1}{E}\left(\frac{K L}{r}\right)^2 = S_y\left[1 - \frac{1}{2}\left(\frac{S_r}{S_{r,\text{crit}}}\right)^2\right], \qquad P_{cr} = A\,\sigma_{cr}$$

- **Buckling Safety Factor:** $n_{\text{buck}} = \dfrac{P_{cr}}{P_{\text{applied}}}$.

### 4-3. Secant Formula for Eccentric Axial Loads

When compressive load $P$ acts with eccentricity $e$ from the centroidal axis (distance $c$ to outermost compression fiber, eccentricity ratio $ec/r^2$):
$$\sigma_{\max} = \frac{P}{A}\left[1 + \frac{e c}{r^2}\sec\left(\frac{K L}{2 r}\sqrt{\frac{P}{E A}}\right)\right] \le S_y$$
- The critical load $P_{\text{sec}}$ that initiates first-fiber yielding ($\sigma_{\max} = S_y$) is found numerically via root-finding (`scipy.optimize.brentq`) on $P \in (0, P_{\text{Euler}})$.
- As $e \to 0$, $P_{\text{sec}} \to \min(A S_y,\ P_{\text{Euler}})$.

### 4-4. Matrix Eigenvalue Buckling ($\mathbf{K}_e \boldsymbol{\phi} = \lambda \mathbf{K}_g \boldsymbol{\phi}$)

For stepped columns, variable axial loads, elastic end restraints, or multi-member 2D frames, linear bifurcation buckling solves the generalized symmetric eigenvalue problem:
$$\left(\mathbf{K}_e - \lambda\,\mathbf{K}_g\right)\boldsymbol{\phi} = \mathbf{0}, \qquad P_{cr} = \lambda_{\min}\,P_{\text{ref}}$$

For a 2D Euler-Bernoulli beam element of length $L$ under compressive reference axial force $P_{\text{ref}} > 0$ (tension uses $-P_{\text{ref}}$), the consistent Hermitian **geometric stiffness matrix** on transverse DOFs $[v_1, \theta_1, v_2, \theta_2]^T$ is:
$$\mathbf{K}_{g,\text{bend}}^{(e)} = \frac{P_{\text{ref}}}{30 L}\begin{bmatrix}
36 & 3L & -36 & 3L \\
3L & 4L^2 & -3L & -L^2 \\
-36 & -3L & 36 & -3L \\
3L & -L^2 & -3L & 4L^2
\end{bmatrix}$$
In 6-DOF frame coordinates $[u_1, v_1, \theta_1, u_2, v_2, \theta_2]^T$, axial rows/columns $(1, 4)$ are zero, and global assembly uses $\mathbf{K}_{g,\text{glob}}^{(e)} = \mathbf{T}^T \mathbf{K}_{g,\text{loc}}^{(e)} \mathbf{T}$.

- **Mesh Convergence Rule:** Discretize each column member into at least $N_e = 6\text{--}10$ elements; for a uniform column, $N_e = 8$ matches the exact analytical Euler load to $< 0.005\%$ (`check_quantity_match`).
- **Verification:** Solve on reduced free DOFs via `scipy.linalg.eigh(K_e_ff, K_g_ff)` (or `eig` if some members are unloaded/in tension so $\mathbf{K}_g$ is indefinite), extract the smallest positive real eigenvalue $\lambda_{\min} > 0$, and cross-check against Euler $P_{cr}$ for uniform cases.
