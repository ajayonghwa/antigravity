# 03. Thick-Walled Press-Fits (Lamé), Hertzian Contact, Plates & Preloaded Bolted Joints

This playbook provides textbook-exact closed-form solutions for axisymmetric thick cylinders and interference fits, Hertzian contact mechanics, Kirchhoff circular/rectangular plates, and Shigley preloaded bolted joints.

---

## 1. Lamé Thick-Walled Cylinder & Shrink/Press-Fit

Applicable whenever wall thickness ratio $t/r_i > 0.1$ (and exact for all $t/r_i$).

### 1-1. Axisymmetric Equilibrium PDE & Lamé Stress Distribution

Governing radial equilibrium equation (verify symbolically via `verif.check_bvp_residual`):
$$\frac{d\sigma_r}{dr} + \frac{\sigma_r - \sigma_\theta}{r} = 0$$

For a cylinder with inner radius $a$ (internal pressure $p_i$) and outer radius $b$ (external pressure $p_o$):
$$\sigma_r(r) = \frac{a^2 p_i - b^2 p_o}{b^2 - a^2} - \frac{a^2 b^2 (p_i - p_o)}{(b^2 - a^2)\,r^2}$$
$$\sigma_\theta(r) = \frac{a^2 p_i - b^2 p_o}{b^2 - a^2} + \frac{a^2 b^2 (p_i - p_o)}{(b^2 - a^2)\,r^2}$$

- **Axial Stress $\sigma_z$:** $\sigma_z = 0$ (open ends / press-fit, plane stress); $\sigma_z = \frac{a^2 p_i - b^2 p_o}{b^2 - a^2}$ (closed-end pressure vessel); $\sigma_z = \nu(\sigma_r + \sigma_\theta)$ (rigidly constrained ends, plane strain).
- **Radial Displacement (Plane Stress):**
  $$u_r(r) = \frac{r}{E}\left(\sigma_\theta(r) - \nu\,\sigma_r(r)\right)$$

### 1-2. Shrink-Fit / Press-Fit Interference Pressure & Torque Capacity

Consider an inner shaft (inner radius $r_i$, interface radius $R$, $E_i, \nu_i$) fitted into an outer hub (interface radius $R$, outer radius $r_o$, $E_o, \nu_o$) with **radial interference** $\delta_r = \frac{\delta_d}{2}$ (where $\delta_d = d_{\text{shaft}} - d_{\text{bore}}$ is diametral interference).

Enforcing radial compatibility $u_{r,\text{hub}}(R) - u_{r,\text{shaft}}(R) = \delta_r$ gives the interface contact pressure $p_i$:
$$p_i = \frac{\delta_r}{R\left[\dfrac{1}{E_o}\left(\dfrac{r_o^2 + R^2}{r_o^2 - R^2} + \nu_o\right) + \dfrac{1}{E_i}\left(\dfrac{R^2 + r_i^2}{R^2 - r_i^2} - \nu_i\right)\right]}$$

**Special Case (Same Material $E_i = E_o = E,\ \nu_i = \nu_o = \nu$, Solid Shaft $r_i = 0$):**
$$p_i = \frac{E\,\delta_r}{2 R}\left(1 - \frac{R^2}{r_o^2}\right) = \frac{E\,\delta_d}{4 R}\left(1 - \frac{R^2}{r_o^2}\right)$$

**Critical Stresses at Interface $r = R$:**
- Outer hub (governing yield location):
  $$\sigma_{r,\text{hub}}(R) = -p_i, \qquad \sigma_{\theta,\text{hub}}(R) = p_i\frac{r_o^2 + R^2}{r_o^2 - R^2}, \qquad \sigma_{\text{vm,hub}}(R) = \sqrt{\sigma_\theta^2 - \sigma_\theta\sigma_r + \sigma_r^2}$$
- Solid inner shaft ($r_i = 0$): $\sigma_r(r) = \sigma_\theta(r) = -p_i$ (uniform biaxial compression, $\sigma_{\text{vm,shaft}} = p_i$).

**Assembly Force, Torque Capacity & Thermal Shrink-Fit Temperature:**
For fit engagement length $L$ and static friction coefficient $\mu$:
$$F_{\text{press}} = 2\pi R L \mu p_i, \qquad T_{\max} = 2\pi R^2 L \mu p_i, \qquad \Delta T_{\text{hub}} = \frac{\delta_r + c_{\text{clr}}}{\alpha_{\text{CTE}}\,R}$$

---

## 2. Hertzian Contact Mechanics

Assumes smooth, frictionless, elastic, non-conforming solids with contact half-size $a \ll R^*$ (or $b \ll R^*$).

### 2-1. Effective Modulus & Curvature

$$\frac{1}{E^*} = \frac{1 - \nu_1^2}{E_1} + \frac{1 - \nu_2^2}{E_2}, \qquad \frac{1}{R^*} = \frac{1}{R_1} + \frac{1}{R_2}$$
(Sign convention: convex $R > 0$; concave socket $R < 0$; flat plane $R \to \infty \implies 1/R = 0$.)

### 2-2. Spherical Point Contact (Sphere-Sphere & Sphere-Flat)

For Sphere-Flat, set $R_2 \to \infty \implies R^* = R_1$. Under normal force $F$:

- **Contact patch radius:**
  $$a = \left(\frac{3 F R^*}{4 E^*}\right)^{1/3}$$
- **Peak contact pressure & pressure profile ($0 \le r \le a$):**
  $$p_0 = \frac{3 F}{2\pi a^2} = \left(\frac{6 F (E^*)^2}{\pi^3 (R^*)^2}\right)^{1/3}, \qquad p(r) = p_0\sqrt{1 - \left(\frac{r}{a}\right)^2}$$
- **Normal approach (indentation depth):**
  $$\delta = \frac{a^2}{R^*} = \left(\frac{9 F^2}{16 R^* (E^*)^2}\right)^{1/3}$$
- **Subsurface stresses along symmetry axis ($r = 0$, depth $z \ge 0$):**
  $$\sigma_z(z) = -\frac{p_0}{1 + (z/a)^2}, \qquad \sigma_r(z) = \sigma_\theta(z) = -p_0\left[(1+\nu)\left(1 - \frac{z}{a}\arctan\frac{a}{z}\right) - \frac{1}{2\left(1 + (z/a)^2\right)}\right]$$
- **Maximum subsurface shear stress (for $\nu = 0.3$):**
  $$\tau_{\max} = \max_z \frac{|\sigma_z - \sigma_r|}{2} \approx 0.31\,p_0 \quad \text{at depth } z \approx 0.48\,a$$
  *(At patch rim $r = a, z = 0$: radial tension $\sigma_r(a) = \frac{1-2\nu}{3}p_0$, critical for brittle materials.)*

### 2-3. Cylindrical Line Contact (Parallel Cylinder-Cylinder & Cylinder-Flat)

For two parallel cylinders of contact length $L$ under total force $F$ (line load $F' = F/L$):

- **Contact strip half-width:**
  $$b = \sqrt{\frac{4 F R^*}{\pi L E^*}} = \sqrt{\frac{4 F' R^*}{\pi E^*}}$$
- **Peak contact pressure & pressure profile ($|x| \le b$):**
  $$p_0 = \frac{2 F}{\pi b L} = \sqrt{\frac{F E^*}{\pi L R^*}}, \qquad p(x) = p_0\sqrt{1 - \left(\frac{x}{b}\right)^2}$$
- **Subsurface stresses along $x = 0$ (plane strain, depth $z \ge 0$):**
  $$\sigma_z(z) = -\frac{p_0}{\sqrt{1 + (z/b)^2}}, \qquad \sigma_x(z) = -p_0\left[\frac{1 + 2(z/b)^2}{\sqrt{1 + (z/b)^2}} - 2\frac{z}{b}\right], \qquad \sigma_y(z) = \nu\left(\sigma_x + \sigma_z\right)$$
- **Maximum subsurface shear stress (for $\nu = 0.3$):**
  $$\tau_{\max} = \max_z \frac{|\sigma_z - \sigma_x|}{2} \approx 0.30\,p_0 \quad \text{at depth } z \approx 0.786\,b$$

---

## 3. Circular & Rectangular Plate Bending (Roark's / Timoshenko)

Valid for thin linear-elastic Kirchhoff plates: $h/a < 0.1$ and $w_{\max}/h < 0.2$.

### 3-1. Kirchhoff Governing Equations

Flexural rigidity and axisymmetric biharmonic PDE:
$$D = \frac{E h^3}{12(1 - \nu^2)}, \qquad \nabla^4 w = \frac{1}{r}\frac{d}{dr}\left\{r\frac{d}{dr}\left[\frac{1}{r}\frac{d}{dr}\left(r\frac{dw}{dr}\right)\right]\right\} = \frac{p(r)}{D}$$

Internal moments and extreme-fiber bending stresses ($+w$ downward under downward pressure $p$):
$$M_r = -D\left(\frac{d^2 w}{dr^2} + \frac{\nu}{r}\frac{dw}{dr}\right), \qquad M_\theta = -D\left(\frac{1}{r}\frac{dw}{dr} + \nu\frac{d^2 w}{dr^2}\right), \qquad \sigma_r = \frac{6 M_r}{h^2}, \quad \sigma_\theta = \frac{6 M_\theta}{h^2}$$

### 3-2. Solid Circular Plate Closed-Form Solutions (Outer Radius $a$)

For central concentrated load $P$ applied over a small circular pad of radius $r_0 \ll a$, use Roark's equivalent radius $r_0' = \sqrt{1.6 r_0^2 + h^2} - 0.675 h$ when $r_0 < 0.5h$ (else $r_0' = r_0$).

| Edge BC & Loading | Exact Deflection $w(r)$ | Max Deflection $w_{\max} = w(0)$ | Peak Bending Stress $|\sigma_{\max}|$ & Location |
| :--- | :--- | :--- | :--- |
| **Clamped, Uniform $p_0$** | $\dfrac{p_0}{64 D}(a^2 - r^2)^2$ | $\dfrac{p_0 a^4}{64 D}$ | Edge ($r=a$): $\dfrac{3}{4}\dfrac{p_0 a^2}{h^2}$ *(Center: $\frac{3(1+\nu)}{8}\frac{p_0 a^2}{h^2}$)* |
| **Simply Supported, Uniform $p_0$** | $\dfrac{p_0(a^2-r^2)}{64 D}\left(\dfrac{5+\nu}{1+\nu}a^2 - r^2\right)$ | $\dfrac{5+\nu}{1+\nu}\dfrac{p_0 a^4}{64 D}$ | Center ($r=0$): $\dfrac{3(3+\nu)}{8}\dfrac{p_0 a^2}{h^2}$ |
| **Clamped, Central Load $P$** | $\dfrac{P}{16\pi D}\left(2r^2\ln\dfrac{r}{a} + a^2 - r^2\right)$ | $\dfrac{P a^2}{16\pi D}$ | Center: $\dfrac{3P(1+\nu)}{2\pi h^2}\ln\dfrac{a}{r_0'}$; Edge: $\dfrac{3P}{2\pi h^2}$ |
| **Simply Supported, Central Load $P$** | $\dfrac{P}{16\pi D}\left(\dfrac{3+\nu}{1+\nu}(a^2-r^2) + 2r^2\ln\dfrac{r}{a}\right)$ | $\dfrac{3+\nu}{1+\nu}\dfrac{P a^2}{16\pi D}$ | Center ($r=0$): $\dfrac{3P}{2\pi h^2}\left[(1+\nu)\ln\dfrac{a}{r_0'} + 1\right]$ |

### 3-3. Rectangular Plates Under Uniform Pressure $p_0$ (Timoshenko, $\nu = 0.3$)

For short side $a$ and long side $b$ ($\beta = b/a \ge 1$), $w_{\max} = \alpha\,\dfrac{p_0 a^4}{D}$ and $\sigma_{\max} = \gamma\,\dfrac{p_0 a^2}{h^2}$:

| Aspect Ratio $b/a$ | All Simply Supported ($\alpha$, $\gamma_{\text{center}}$) | All Clamped ($\alpha$, $\gamma_{\text{edge}}$) |
| :---: | :---: | :---: |
| $1.0$ (Square) | $\alpha = 0.00406,\quad \gamma = 0.2874$ | $\alpha = 0.00126,\quad \gamma = 0.3078$ |
| $1.5$ | $\alpha = 0.00772,\quad \gamma = 0.4872$ | $\alpha = 0.00220,\quad \gamma = 0.4542$ |
| $2.0$ | $\alpha = 0.01013,\quad \gamma = 0.6102$ | $\alpha = 0.00254,\quad \gamma = 0.4974$ |
| $\infty$ (1D Strip) | $\alpha = 0.01302,\quad \gamma = 0.7500$ | $\alpha = 0.00260,\quad \gamma = 0.5000$ |

---

## 4. Preloaded Bolted Joints (Shigley Chapter 8)

### 4-1. Bolt Stiffness $k_b$

For a bolt with grip length $L = l_d + l_t$ (unthreaded shank length $l_d$ with nominal area $A_d = \frac{\pi}{4}d^2$, threaded length in grip $l_t$ with tensile stress area $A_t$, modulus $E_b$):
$$\frac{1}{k_b} = \frac{l_d}{A_d E_b} + \frac{l_t}{A_t E_b} \implies k_b = \frac{A_d A_t E_b}{A_d l_t + A_t l_d}$$

### 4-2. Clamped Member Stiffness $k_m$ (Shigley 30° Frusta Method)

For each conical pressure-cone frustum ($\alpha = 30^\circ$, $\tan 30^\circ = 0.5774$) of thickness $t$, small face diameter $D$, bolt hole diameter $d$, and modulus $E$:
$$k_i = \frac{0.5774\,\pi E d}{\ln\left[\dfrac{(1.155\,t + D - d)(D + d)}{(1.155\,t + D + d)(D - d)}\right]}, \qquad \frac{1}{k_m} = \sum_i \frac{1}{k_i}$$

**Special Case (Uniform Material Across Grip $L$, Washer Face $d_w = 1.5 d$, Two Symmetric Frusta):**
$$k_m = \frac{0.5774\,\pi E d}{2\ln\left(5\,\dfrac{0.5774 L + 0.5 d}{0.5774 L + 2.5 d}\right)}$$
*(Quick cross-check curve fit for identical material & $d_w = 1.5 d$: $k_m = E d A \exp(B d / L)$ with Steel $A = 0.78715, B = 0.62873$; Aluminum $A = 0.79670, B = 0.63816$.)*

### 4-3. Joint Constant, Preload & Load Sharing

$$C = \frac{k_b}{k_b + k_m}$$

- **Recommended Preload $F_i$:** $F_i = 0.75\,F_p$ (reusable connections) or $F_i = 0.90\,F_p$ (permanent connections), where proof load $F_p = A_t S_p$.
- **Tightening Torque:** $T = K_{\text{nut}}\,F_i\,d$ ($K_{\text{nut}} \approx 0.20$ dry/non-plated, $0.15\text{--}0.18$ lubricated).
- **Resultant Bolt & Member Loads** under external separating tensile load $P$ (valid prior to joint separation, $F_m < 0$):
  $$F_b = F_i + C P, \qquad F_m = (1 - C)P - F_i \quad (\text{remaining clamp force } F_{\text{clamp}} = F_i - (1 - C)P)$$
  *(Equilibrium check: $F_b - F_m = P$ identically.)*

### 4-4. Mandatory Shigley Bolted-Joint Safety Factors

| Criterion | Exact Formula | Engineering Meaning |
| :--- | :--- | :--- |
| **Proof-Load / Yield Factor ($n_p$)** | $n_p = \dfrac{S_p A_t}{F_b} = \dfrac{S_p A_t}{F_i + C P}$ | Ratio of bolt proof strength to actual bolt tension |
| **Overload Factor ($n_L$)** | $n_L = \dfrac{S_p A_t - F_i}{C P}$ | Multiplier on external load $P$ before bolt reaches proof load |
| **Joint Separation Factor ($n_0$)** | $n_0 = \dfrac{F_i}{(1 - C) P}$ | Multiplier on external load $P$ before clamping force vanishes ($F_{\text{clamp}} = 0$) |

**Cyclic Tensile Fatigue Check ($0 \to P$ repeated load, Goodman):**
$$\sigma_a = \frac{C P}{2 A_t}, \qquad \sigma_m = \frac{F_i}{A_t} + \frac{C P}{2 A_t}, \qquad n_f = \frac{S_e\left(S_{ut} - F_i / A_t\right)}{\sigma_a\left(S_{ut} + S_e\right)}$$
(Use rolled-thread bolt endurance limit $S_e$ from Shigley Table 8-17, e.g., ISO Class 8.8: $S_e \approx 129\text{ MPa}$, Class 10.9: $S_e \approx 162\text{ MPa}$.)
