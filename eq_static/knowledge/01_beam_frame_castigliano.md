# 01. Beams, 2D Frames, Timoshenko Shear & Castigliano's Theorem

This playbook provides exact analytical and matrix-stiffness formulations for statically determinate and indeterminate beams and 2D frames.

---

## 1. Exact Euler-Bernoulli Beam BVP & Sign Conventions

### 1-1. Coordinate System & Governing Differential Equation

Define beam axis $x \in [0, L]$, transverse deflection $w(x)$ positive **upward** ($+y$), and distributed transverse load $q(x)$ positive **upward** ($+y$, so downward gravity load has $q(x) = -q_0$).

For a beam with flexural rigidity $EI(x)$:
$$\frac{d^2}{dx^2}\left(EI(x)\frac{d^2 w}{dx^2}\right) = q(x)$$
For prismatic beams ($EI = \text{const}$):
$$EI\,\frac{d^4 w}{dx^4} = q(x)$$

### 1-2. Sign Conventions (Strict Kinematic-Equilibrium Consistency)

| Quantity | Formula (Constant $EI$) | Positive Sign Convention |
| :--- | :--- | :--- |
| **Deflection** | $w(x)$ | Upward ($+y$) |
| **Slope (Rotation)** | $\theta(x) = w'(x) = \dfrac{dw}{dx}$ | Counter-clockwise (CCW) |
| **Bending Moment** | $M(x) = EI\,w''(x)$ | Sagging (concave upward; bottom fiber in tension, top in compression) |
| **Shear Force (FEM / $+y$ right-face)** | $V(x) = -EI\,w'''(x) = -\dfrac{dM}{dx}$ | Upward ($+y$) on the right cut face of element $[0, x]$ |
| **Equilibrium Differential Relations** | $\dfrac{dV}{dx} = -q(x), \quad \dfrac{dM}{dx} = -V(x)$ | Matches $EI w'''' = q(x)$ identically |

> **Sign-Convention Cross-Check Note:** Many mechanics-of-materials textbooks plot the Shear Force Diagram (SFD) with $V_{\text{SFD}}(x)$ positive **downward** on the right cut face, so $V_{\text{SFD}}(x) = +\frac{dM}{dx} = +EI\,w'''(x) = -V(x)$ and $\frac{dV_{\text{SFD}}}{dx} = +q(x)$ (or $-w_0$ for downward $w_0$). Always state which shear sign is plotted in SFD figures and verify $\sum F_y = 0$ on the FBD.

### 1-3. Boundary Conditions

| Support Type | Essential (Geometric) BCs | Natural (Force) BCs |
| :--- | :--- | :--- |
| **Fixed (Clamped)** | $w = 0,\quad w' = 0$ | — |
| **Pinned / Roller** | $w = 0$ | $M = EI w'' = 0$ |
| **Free End** | — | $M = EI w'' = 0,\quad V = -EI w''' = 0$ |
| **Free End with Tip Load $P$ (up) & Moment $M_0$ (CCW)** | — | $M(L) = M_0,\quad V(L) = P$ |
| **Guided / Symmetry Plane** | $w' = 0$ | $V = -EI w''' = 0$ |
| **Elastic Support at $x=L$ ($k_t, k_r$)** | — | $V(L) = -k_t w(L),\quad M(L) = -k_r w'(L)$ |

### 1-4. Sectional Bending & Transverse Shear Stresses

For neutral-axis coordinate $y$ positive upward ($y = +c_{\text{top}}$ at top fiber):
$$\sigma_{xx}(x, y) = -\frac{M(x)\,y}{I}, \qquad \tau_{xy}(x, y) = \frac{V(x)\,Q(y)}{I\,b(y)}, \qquad Q(y) = \int_{A^*(y)} \eta\,dA$$
- Rectangular section ($b \times h$): $\tau_{\max} = \frac{3}{2}\frac{|V|}{A}$ at $y=0$.
- Solid circular section (diameter $d$): $\tau_{\max} = \frac{4}{3}\frac{|V|}{A}$ at $y=0$.

### 1-5. Exact Euler-Bernoulli Reference Table (Downward Loads $P > 0$, $w_0 > 0$)

| Case | Max Deflection $|\delta_{\max}|$ | Max Bending Moment $|M_{\max}|$ | Reactions |
| :--- | :--- | :--- | :--- |
| **Cantilever, tip load $P$** | $\dfrac{PL^3}{3EI}$ at $x=L$ | $PL$ at $x=0$ | $R_0 = P,\ M_0 = -PL$ |
| **Cantilever, UDL $w_0$** | $\dfrac{w_0 L^4}{8EI}$ at $x=L$ | $\dfrac{w_0 L^2}{2}$ at $x=0$ | $R_0 = w_0 L,\ M_0 = -\dfrac{w_0 L^2}{2}$ |
| **Simply Supported, center load $P$** | $\dfrac{PL^3}{48EI}$ at $x=L/2$ | $\dfrac{PL}{4}$ at $x=L/2$ | $R_0 = R_L = \dfrac{P}{2}$ |
| **Simply Supported, UDL $w_0$** | $\dfrac{5 w_0 L^4}{384EI}$ at $x=L/2$ | $\dfrac{w_0 L^2}{8}$ at $x=L/2$ | $R_0 = R_L = \dfrac{w_0 L}{2}$ |
| **Fixed-Fixed, center load $P$** | $\dfrac{PL^3}{192EI}$ at $x=L/2$ | $\dfrac{PL}{8}$ at $x=0, L/2, L$ | $R_0 = R_L = \dfrac{P}{2},\ M_0 = M_L = -\dfrac{PL}{8}$ |
| **Fixed-Fixed, UDL $w_0$** | $\dfrac{w_0 L^4}{384EI}$ at $x=L/2$ | $\dfrac{w_0 L^2}{12}$ at $x=0, L$ | $R_0 = R_L = \dfrac{w_0 L}{2},\ M_0 = M_L = -\dfrac{w_0 L^2}{12}$ |
| **Propped Cantilever (fixed $0$, pin $L$), UDL $w_0$** | $\dfrac{w_0 L^4}{185\,EI}$ at $x \approx 0.5785 L$ | $\dfrac{w_0 L^2}{8}$ at $x=0$ | $R_0 = \dfrac{5}{8}w_0 L,\ R_L = \dfrac{3}{8}w_0 L,\ M_0 = -\dfrac{w_0 L^2}{8}$ |

---

## 2. Timoshenko Beam Shear Deflection Addition

When the beam is moderately short ($4 \le L/h < 10$ or $\Phi_s = \frac{12 EI}{\kappa G A L^2} > 0.05$), transverse shear strain $\gamma_{xy} = w'(x) - \psi(x)$ is non-negligible.

### 2-1. Coupled Timoshenko Governing Equations

$$\frac{d}{dx}\left[\kappa G A\left(\frac{dw}{dx} - \psi\right)\right] + q(x) = 0, \qquad \frac{d}{dx}\left(EI\frac{d\psi}{dx}\right) + \kappa G A\left(\frac{dw}{dx} - \psi\right) = 0$$
where $\psi(x)$ is the cross-section rotation, $M(x) = EI\,\psi'(x)$, and shear force is $V_{\text{SFD}}(x) = \kappa G A(w' - \psi)$ (so $V(x) = -\kappa G A(w' - \psi)$ in $+y$ right-face convention).

### 2-2. Additive Shear Deflection Formulas

Define the dimensionless Timoshenko shear parameter:
$$\Phi_s = \frac{12 E I}{\kappa G A L^2}$$

For statically determinate beams (and symmetric fixed-fixed beams), total deflection decomposes additively into bending plus shear:
$$w_{\text{Tim}}(x) = w_{\text{EB}}(x) + w_{\text{shear}}(x), \qquad w_{\text{shear}}(x) = \int_0^x \frac{V_{\text{SFD}}(\xi)}{\kappa G A}\,d\xi$$

| Load & Support Case | Exact Timoshenko Max Deflection $|\delta_{\max}|$ | Factor Over Euler-Bernoulli |
| :--- | :--- | :--- |
| **Cantilever, tip load $P$** | $\dfrac{PL^3}{3EI} + \dfrac{PL}{\kappa GA}$ | $1 + \dfrac{1}{4}\Phi_s$ |
| **Cantilever, UDL $w_0$** | $\dfrac{w_0 L^4}{8EI} + \dfrac{w_0 L^2}{2\kappa GA}$ | $1 + \dfrac{1}{3}\Phi_s$ |
| **Simply Supported, center load $P$** | $\dfrac{PL^3}{48EI} + \dfrac{PL}{4\kappa GA}$ | $1 + \Phi_s$ |
| **Simply Supported, UDL $w_0$** | $\dfrac{5 w_0 L^4}{384EI} + \dfrac{w_0 L^2}{8\kappa GA}$ | $1 + \dfrac{4}{5}\Phi_s$ |
| **Fixed-Fixed, center load $P$** | $\dfrac{PL^3}{192EI} + \dfrac{PL}{4\kappa GA}$ | $1 + 4\Phi_s$ |
| **Fixed-Fixed, UDL $w_0$** | $\dfrac{w_0 L^4}{384EI} + \dfrac{w_0 L^2}{8\kappa GA}$ | $1 + 4\Phi_s$ |

### 2-3. Shear Correction Factor $\kappa$ (Cowper 1966)

| Cross-Section | Exact Cowper Formula | Typical Value ($\nu = 0.3$) |
| :--- | :--- | :---: |
| **Solid Rectangle** | $\kappa = \dfrac{10(1+\nu)}{12 + 11\nu}$ | $0.850$ (classical $5/6 = 0.833$) |
| **Solid Circle** | $\kappa = \dfrac{6(1+\nu)}{7 + 6\nu}$ | $0.886$ (classical $9/10 = 0.900$) |
| **Thin-Walled Circular Tube** | $\kappa = \dfrac{2(1+\nu)}{4 + 3\nu}$ | $0.531$ (classical $0.500$) |
| **I-Beam / Wide Flange** | $\kappa \approx \dfrac{A_{\text{web}}}{A_{\text{total}}}$ | $0.25 - 0.50$ |

---

## 3. Castigliano's 2nd Theorem & Statically Indeterminate Structures

### 3-1. Linear-Elastic Strain Energy

For a slender frame/beam structure carrying internal axial force $N(s)$, bending moment $M(s)$, torque $T(s)$, and transverse shear $V(s)$:
$$U = \sum_{\text{members}} \int_0^L \left(\frac{N^2}{2EA} + \frac{M^2}{2EI} + \frac{T^2}{2GJ} + \frac{V^2}{2\kappa GA}\right) ds$$

### 3-2. Castigliano's 2nd Theorem

The generalized displacement $\delta_i$ (translation or rotation) at the point of application and in the direction of generalized load $P_i$ (force or couple) is:
$$\delta_i = \frac{\partial U}{\partial P_i} = \sum_{\text{members}} \int_0^L \left(\frac{N}{EA}\frac{\partial N}{\partial P_i} + \frac{M}{EI}\frac{\partial M}{\partial P_i} + \frac{T}{GJ}\frac{\partial T}{\partial P_i} + \frac{V}{\kappa GA}\frac{\partial V}{\partial P_i}\right) ds$$

- **Dummy Load Method:** To find deflection at a location with no external load, apply a fictitious load $Q$ in the desired direction, compute $\partial U / \partial Q$ symbolically, and then evaluate at $Q = 0$.
- **SymPy Tip:** Differentiate the integrand *before* integrating (`sp.diff(M, P_i) * M / (E*I)`) to keep expressions compact and exact.

### 3-3. Solving Statically Indeterminate Structures (Degree $r$)

1. Release $r$ redundant reactions $\mathbf{R} = [R_1, \dots, R_r]^T$ so the primary structure is statically determinate and stable.
2. Express internal forces $N, M, T, V$ in terms of external loads and $\mathbf{R}$.
3. Enforce compatibility at each released DOF (Castigliano's Theorem of Least Work for rigid supports):
   $$\frac{\partial U}{\partial R_k} = \delta_{k,\text{sup}} \qquad (k = 1, \dots, r)$$
   - Rigid support: $\delta_{k,\text{sup}} = 0$.
   - Prescribed settlement: $\delta_{k,\text{sup}} = \Delta_k$ (signed along $R_k$).
   - Elastic spring support of stiffness $k_s$: $\delta_{k,\text{sup}} = -R_k / k_s$ (equivalently include $U_{\text{spring}} = \frac{R_k^2}{2k_s}$ in $U$ and set $\frac{\partial U_{\text{tot}}}{\partial R_k} = 0$).
4. Solve the resulting symmetric positive-definite $r \times r$ linear flexibility system $\mathbf{F}\mathbf{R} + \boldsymbol{\delta}_0 = \boldsymbol{\delta}_{\text{sup}}$ for $\mathbf{R}$, then recover remaining reactions via global equilibrium.

---

## 4. 2D Frame Element Stiffness Matrix (Direct Stiffness Method)

### 4-1. Local 6-DOF Element Stiffness Matrix ($\mathbf{K}_{\text{loc}}$)

For a 2D frame element of length $L$, area $A$, inertia $I$, modulus $E$ with local nodal DOF vector
$$\mathbf{u}_{\text{loc}} = \begin{bmatrix} u_1 & v_1 & \theta_1 & u_2 & v_2 & \theta_2 \end{bmatrix}^T$$
(axial $u$ along element $1 \to 2$, transverse $v$ rotated $+90^\circ$ CCW, rotation $\theta$ CCW):

**Euler-Bernoulli 2D Frame Stiffness ($\Phi_s = 0$):**
$$\mathbf{K}_{\text{loc}} = \begin{bmatrix}
\dfrac{EA}{L} & 0 & 0 & -\dfrac{EA}{L} & 0 & 0 \\[8pt]
0 & \dfrac{12EI}{L^3} & \dfrac{6EI}{L^2} & 0 & -\dfrac{12EI}{L^3} & \dfrac{6EI}{L^2} \\[8pt]
0 & \dfrac{6EI}{L^2} & \dfrac{4EI}{L} & 0 & -\dfrac{6EI}{L^2} & \dfrac{2EI}{L} \\[8pt]
-\dfrac{EA}{L} & 0 & 0 & \dfrac{EA}{L} & 0 & 0 \\[8pt]
0 & -\dfrac{12EI}{L^3} & -\dfrac{6EI}{L^2} & 0 & \dfrac{12EI}{L^3} & -\dfrac{6EI}{L^2} \\[8pt]
0 & \dfrac{6EI}{L^2} & \dfrac{2EI}{L} & 0 & -\dfrac{6EI}{L^2} & \dfrac{4EI}{L}
\end{bmatrix}$$

**Exact Timoshenko 2D Frame Stiffness ($\Phi_s = \frac{12 EI}{\kappa G A L^2}$):**
Replace the bending-shear submatrix coefficients by:
$$\frac{12EI}{L^3} \to \frac{12EI}{(1+\Phi_s)L^3}, \qquad \frac{6EI}{L^2} \to \frac{6EI}{(1+\Phi_s)L^2}, \qquad \frac{4EI}{L} \to \frac{(4+\Phi_s)EI}{(1+\Phi_s)L}, \qquad \frac{2EI}{L} \to \frac{(2-\Phi_s)EI}{(1+\Phi_s)L}$$
This formulation is exact for prismatic Timoshenko elements with zero shear locking.

### 4-2. Global Coordinate Rotation ($\mathbf{T}^T \mathbf{K}_{\text{loc}} \mathbf{T}$)

For an element connecting node 1 $(X_1, Y_1)$ to node 2 $(X_2, Y_2)$:
$$L = \sqrt{(X_2 - X_1)^2 + (Y_2 - Y_1)^2}, \qquad c = \cos\alpha = \frac{X_2 - X_1}{L}, \qquad s = \sin\alpha = \frac{Y_2 - Y_1}{L}$$

The orthogonal $6\times 6$ rotation matrix ($\mathbf{T}^{-1} = \mathbf{T}^T$) maps global DOFs to local DOFs:
$$\mathbf{u}_{\text{loc}} = \mathbf{T}\,\mathbf{u}_{\text{glob}}, \qquad \mathbf{T} = \begin{bmatrix} \mathbf{R} & \mathbf{0}_{3\times 3} \\ \mathbf{0}_{3\times 3} & \mathbf{R} \end{bmatrix}, \qquad \mathbf{R} = \begin{bmatrix} c & s & 0 \\ -s & c & 0 \\ 0 & 0 & 1 \end{bmatrix}$$

Global element stiffness matrix and equivalent nodal load vector:
$$\mathbf{K}_{\text{glob}}^{(e)} = \mathbf{T}^T \mathbf{K}_{\text{loc}} \mathbf{T}, \qquad \mathbf{f}_{\text{glob,eq}}^{(e)} = \mathbf{T}^T \mathbf{f}_{\text{loc,eq}}^{(e)}$$

For a uniform local transverse distributed load $q_y$ (in local $+v$ direction) and axial distributed load $q_x$ (in local $+u$ direction):
$$\mathbf{f}_{\text{loc,eq}}^{(e)} = \begin{bmatrix} \dfrac{q_x L}{2} & \dfrac{q_y L}{2} & \dfrac{q_y L^2}{12} & \dfrac{q_x L}{2} & \dfrac{q_y L}{2} & -\dfrac{q_y L^2}{12} \end{bmatrix}^T$$

### 4-3. Assembly, Partitioning, Internal Force Recovery & Verification

1. **Assemble** $\mathbf{K}\mathbf{u} = \mathbf{f}_{\text{nodal}} + \mathbf{f}_{\text{eq}}$ across all elements.
2. **Partition** into free DOFs ($f$) and constrained DOFs ($c$, with prescribed $\mathbf{u}_c$):
   $$\mathbf{K}_{ff}\mathbf{u}_f = \mathbf{f}_f - \mathbf{K}_{fc}\mathbf{u}_c$$
3. **Verify $\mathbf{K}_{ff}$:** Call `verif.check_stiffness_matrix(K_ff)` ($\mathbf{K}_{ff} = \mathbf{K}_{ff}^T \succ 0$).
4. **Recover Support Reactions:**
   $$\mathbf{R}_c = \mathbf{K}_{cf}\mathbf{u}_f + \mathbf{K}_{cc}\mathbf{u}_c - \mathbf{f}_c$$
5. **Recover Element End Forces (Local):**
   $$\mathbf{f}_{\text{loc}}^{(e)} = \mathbf{K}_{\text{loc}}\mathbf{T}\mathbf{u}_{\text{glob}}^{(e)} - \mathbf{f}_{\text{loc,eq}}^{(e)} = \begin{bmatrix} -N_1 & -V_1 & -M_1 & N_2 & V_2 & M_2 \end{bmatrix}^T$$
   (Sign check: at node 2, $+N_2$ is tension, $+V_2$ is upward $+v$ shear, $+M_2$ is CCW sagging moment.)
6. **Verify Global Equilibrium & Clapeyron Energy:**
   - Call `verif.check_global_equilibrium(sum_Fx, sum_Fy, sum_Mz, ...)`.
   - For zero prescribed displacements ($\mathbf{u}_c = \mathbf{0}$) and nodal loads, call `verif.check_clapeyron_energy(0.5 * u_f @ K_ff @ u_f, 0.5 * f_f @ u_f)`.
