# 03. Mechanical Element Building Blocks (Gears, Screws, Friction, Dampers)

Use these standard analytical formulations when modeling real mechanical drivetrains.

## 1. Linear & Torsional Springs / Dampers
- **Linear spring** between points $P_1, P_2$ with free length $L_0$, stiffness $k$:
  - Potential energy: $V_s = \frac{1}{2} k (d - L_0)^2$.
  - Force on $P_2$: $-k (d - L_0) \hat{e}_{12}$, and opposite on $P_1$.
- **Viscous damper** with coefficient $c$:
  - Non-conservative force on $P_2$: $-c (\vec{v}_{P2/P1} \cdot \hat{e}_{12}) \hat{e}_{12}$ (set `is_conservative=False`).
- **Torsional spring + damper** between frames $A, B$ about axis $\hat{e}$ with relative angle $\theta$, speed $\dot{\theta}$:
  - Torque on $B$: $(-k_t \theta - c_t \dot{\theta})\hat{e}$; equal-and-opposite on $A$.

## 2. Smooth Coulomb Friction (Avoids Stiff Discontinuities in `solve_ivp`)
For sliding speed $v$, normal load $N \ge 0$, friction coefficient $\mu$, and smoothing speed $\epsilon \approx 10^{-3}\text{ m/s}$:
$$F_{\text{fric}} = -\mu N \tanh\!\left(\frac{v}{\epsilon}\right)$$
Set `is_conservative=False`.

## 3. Gear Pair (Ratio $i = N_2 / N_1 = r_2 / r_1$)
- **Ideal rigid mesh (holonomic constraint)**:
  - External mesh (opposite spin): $h = \theta_1 + i \theta_2 = 0$, $u_1 + i u_2 = 0$.
  - Internal mesh (same spin): $h = \theta_1 - i \theta_2 = 0$, $u_1 - i u_2 = 0$.
  - Equivalent reflected inertia seen at shaft 1: $J_{\text{eq}} = J_1 + J_2 / i^2$.
- **Compliant mesh (vibration/backlash model, no rigid constraint)**:
  - Relative mesh deflection: $\delta = r_1 \theta_1 + r_2 \theta_2$.
  - Mesh force: $F_m = k_m \delta + c_m \dot{\delta}$ (for backlash $2b$, replace $\delta$ with deadband function).
  - Torques: $T_1 = -r_1 F_m$, $T_2 = -r_2 F_m$.

## 4. Lead Screw / Ball Screw Power Transmission
Let screw lead be $p$ [m/rev], pitch radius $r_m$, lead angle $\lambda = \arctan(p / (2\pi r_m))$, thread friction coefficient $\mu$ (friction angle $\phi = \arctan \mu$):
- **Kinematic pitch constraint** (screw angle $\theta$, nut translation $x$):
  $$x - \frac{p}{2\pi}\theta = 0 \quad \Longrightarrow \quad v_x = \frac{p}{2\pi}\omega$$
- **Equivalent reflected inertia at screw shaft**:
  $$J_{\text{eq}} = J_{\text{screw}} + m_{\text{nut}}\left(\frac{p}{2\pi}\right)^2$$
- **Thread friction torque under axial load $F_a$**:
  - Forward driving (lifting/pushing against $F_a$): $T_{\text{fwd}} = F_a r_m \tan(\lambda + \phi)$, efficiency $\eta_f = \frac{\tan\lambda}{\tan(\lambda+\phi)}$.
  - Backdriving: $T_{\text{back}} = F_a r_m \tan(\lambda - \phi)$.
  - **Self-locking condition**: $\lambda \le \phi$ (i.e. $\tan\lambda \le \mu$) → nut cannot backdrive the screw!
