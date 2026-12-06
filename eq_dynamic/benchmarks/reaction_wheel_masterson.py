"""Benchmark 6 (Final Boss): Masterson (1999, MIT) Analytical Reaction Wheel Disturbance Model.

Reference:
  - Rebecca A. Masterson (1999), *Development and Validation of Empirical and Analytical
    Reaction Wheel Disturbance Models*, MIT Master's Thesis (Space Systems Laboratory).
  - Masterson, Miller & Grogan (2002), *Development and Validation of Reaction Wheel
    Disturbance Models: Empirical Model*, Journal of Sound and Vibration.

Analytical Mechanics Formulation (SymPy `LagrangesMethod`):
  - 5-DOF spinning rigid flywheel on compliant bearings/housing:
      q = [x, y, z, theta_x, theta_y]
      (radial translations x, y; axial translation z; rocking tilts theta_x, theta_y)
  - Exact 3D gyroscopic kinetic energy term (-I_a * Omega * theta_y * theta_x_dot)
    yielding skew-symmetric gyroscopic matrix G(Omega) and whirl bifurcation.
  - Bearing-to-CoM axial offset `h` coupling radial translation and rocking tilt.
  - Internal harmonic excitations:
      * Static imbalance U_s * Omega^2 at 1x Omega (radial F_x, F_y)
      * Dynamic imbalance U_d * Omega^2 at 1x Omega (rocking M_x, M_y)
      * Representative ball-bearing harmonics h = 2.0, 2.81, 3.16
  - Outputs:
      1. Exact symbolic M, C + G(Omega), K verification + undamped gyroscopic energy conservation.
      2. Exact closed-form forward/backward whirl eigenvalue cross-check (< 1e-10).
      3. Campbell Diagram (0-3000 RPM) with auto-detected critical speeds.
      4. Empirical (C*Omega^2) vs Analytical (structural resonance amplification) base load sweep.
      5. Masterson-style Waterfall Spectrogram + Critical-speed time-domain FFT + FEM CSV.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp
from sympy.physics.mechanics import LagrangesMethod, dynamicsymbols

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import DynamicsModel, generate_report, simulate_model, verify_model


# Representative ITHACO E-type / Hubble-class RWA physical parameters
DEFAULT_RWA_PARAMS = {
    "m": 6.8,          # Flywheel mass [kg]
    "Ia": 0.088,       # Axial (polar) moment of inertia about spin axis z [kg*m^2]
    "Ir": 0.048,       # Radial (transverse) moment of inertia about x, y [kg*m^2]
    "kr": 5.65e6,      # Radial bearing stiffness [N/m] (~145 Hz radial mode)
    "kt": 8.0e3,       # Rocking (tilt) bearing stiffness [N*m/rad] (~65 Hz zero-spin rocking mode)
    "kz": 3.55e6,      # Axial bearing stiffness [N/m] (~115 Hz axial mode)
    "h": 0.012,        # Axial offset between CoM and bearing stiffness center [m]
    "cr": 185.0,       # Radial damping [N*s/m] (~1.5% modal damping)
    "ct": 0.59,        # Rocking damping [N*m*s/rad] (~1.5% modal damping)
    "cz": 147.0,       # Axial damping [N*s/m] (~1.5% modal damping)
    "Us": 1.5e-5,      # Static imbalance [kg*m] (15 g*mm)
    "Ud": 1.2e-6,      # Dynamic imbalance [kg*m^2]
    # Bearing sub-/super-harmonic amplitudes C_i (F_i = C_i * Omega^2, M_i = C_mi * Omega^2)
    "C_r2": 1.8e-6,    # 2.0x radial bearing harmonic [kg*m]
    "C_m281": 2.2e-7,  # 2.81x rocking ball-pass harmonic [kg*m^2]
    "C_z316": 2.5e-6,  # 3.16x axial bearing harmonic [kg*m]
}


def build_symbolic_rwa(
    omega_val: float = 200.0,
    damped: bool = True,
    excited: bool = True,
    h_override: float | None = None,
) -> Tuple[DynamicsModel, Dict[str, sp.Matrix], Dict[str, sp.Symbol]]:
    """Derive the 5-DOF Masterson RWA model symbolically via SymPy LagrangesMethod."""
    t = dynamicsymbols._t
    x, y, z, tx, ty = dynamicsymbols("x y z theta_x theta_y")
    q = [x, y, z, tx, ty]
    qd = [qi.diff(t) for qi in q]

    m, Ia, Ir = sp.symbols("m I_a I_r", positive=True)
    kr, kt, kz, h = sp.symbols("k_r k_t k_z h", real=True)
    cr, ct, cz = sp.symbols("c_r c_t c_z", real=True)
    Omega = sp.Symbol("Omega", real=True)
    Us, Ud = sp.symbols("U_s U_d", real=True)
    Cr2, Cm281, Cz316 = sp.symbols("C_r2 C_m281 C_z316", real=True)

    sym_map = {
        "m": m, "Ia": Ia, "Ir": Ir, "kr": kr, "kt": kt, "kz": kz, "h": h,
        "cr": cr, "ct": ct, "cz": cz, "Omega": Omega,
        "Us": Us, "Ud": Ud, "Cr2": Cr2, "Cm281": Cm281, "Cz316": Cz316,
    }

    # 1. Exact small-angle 3D kinetic energy of spinning axisymmetric rotor (derived directly from
    #    SymPy 3D ReferenceFrame kinematics so right-hand-rule gyroscopic signs cannot be flipped!):
    #      N -> A (tx about N.x) -> B (ty about A.y), rotor spins at +Omega about B.z
    #      omega_B = [tx_dot*cos(ty), ty_dot, Omega + tx_dot*sin(ty)]
    #      => 2nd-order kinetic energy includes +I_a * Omega * theta_y * theta_x_dot
    #      => EOMs: I_r*tx_dd + I_a*Omega*ty_d + ... = Mx,  I_r*ty_dd - I_a*Omega*tx_d + ... = My
    from sympy.physics.mechanics import Point, ReferenceFrame

    N = ReferenceFrame("N")
    A_rot = N.orientnew("A_rot", "Axis", [tx, N.x])
    B_rot = A_rot.orientnew("B_rot", "Axis", [ty, A_rot.y])
    w_rotor = B_rot.ang_vel_in(N) + Omega * B_rot.z
    wz_exact = w_rotor.dot(B_rot.z)
    # Verify exact 3D vector kinematics gives d/d(ty)[wz]|_{ty=0} = +tx_dot (positive sign!)
    xd, yd, zd, txd, tyd = qd
    assert sp.simplify(wz_exact.diff(ty).subs(ty, 0) - txd) == 0

    # Quadratic small-angle kinetic energy (linear gyroscopic model):
    T = (
        sp.Rational(1, 2) * m * (xd**2 + yd**2 + zd**2)
        + sp.Rational(1, 2) * Ir * (txd**2 + tyd**2)
        + sp.Rational(1, 2) * Ia * Omega**2
        + Ia * Omega * ty * txd
    )

    # 2. Bearing / spider elastic potential energy (with CoM-to-bearing axial offset h):
    #    Deflection at bearing plane: dx_b = x + h*ty, dy_b = y - h*tx
    dx_b = x + h * ty
    dy_b = y - h * tx
    dx_bd = xd + h * tyd
    dy_bd = yd - h * txd

    V = (
        sp.Rational(1, 2) * kr * (dx_b**2 + dy_b**2)
        + sp.Rational(1, 2) * kt * (tx**2 + ty**2)
        + sp.Rational(1, 2) * kz * z**2
    )

    # 3. Non-conservative generalized forces Q = -dR/dq_dot + Q_disturbance
    #    Rayleigh dissipation function R:
    R_damp = (
        sp.Rational(1, 2) * cr * (dx_bd**2 + dy_bd**2)
        + sp.Rational(1, 2) * ct * (txd**2 + tyd**2)
        + sp.Rational(1, 2) * cz * zd**2
    )
    Q_damp = [-sp.diff(R_damp, qdi) for qdi in qd]

    # Harmonic disturbance forces & moments (static/dynamic imbalance + bearing harmonics)
    h_r2 = sp.Float(2.0)
    h_m281 = sp.Float(2.81)
    h_z316 = sp.Float(3.16)

    Fx_dist = Us * Omega**2 * sp.cos(Omega * t) + Cr2 * Omega**2 * sp.cos(h_r2 * Omega * t)
    Fy_dist = Us * Omega**2 * sp.sin(Omega * t) + Cr2 * Omega**2 * sp.sin(h_r2 * Omega * t)
    Fz_dist = Cz316 * Omega**2 * sp.cos(h_z316 * Omega * t)
    Mx_dist = Ud * Omega**2 * sp.cos(Omega * t) + Cm281 * Omega**2 * sp.cos(h_m281 * Omega * t)
    My_dist = Ud * Omega**2 * sp.sin(Omega * t) + Cm281 * Omega**2 * sp.sin(h_m281 * Omega * t)
    Q_dist = [Fx_dist, Fy_dist, Fz_dist, Mx_dist, My_dist]

    # 5 virtual coordinate points for LagrangesMethod non-conservative generalized forces
    pts = []
    for i, qi in enumerate(q):
        p_i = Point(f"P_{i}")
        p_i.set_vel(N, qi.diff(t) * N.x)
        pts.append(p_i)

    flist = []
    for i in range(5):
        Qi = (Q_damp[i] if damped else 0) + (Q_dist[i] if excited else 0)
        if Qi != 0:
            flist.append((pts[i], Qi * N.x))

    L = T - V
    lm = LagrangesMethod(L, q, forcelist=flist if flist else None, frame=N if flist else None)
    eom = sp.simplify(lm.form_lagranges_equations())

    # Extract exact symbolic 5x5 matrices M, CG (= C + G(Omega)), K from eom = M*qdd + (C+G)*qd + K*q - Q_dist
    qdd = [qi.diff(t, 2) for qi in q]
    M_sym = sp.simplify(eom.jacobian(qdd))
    CG_sym = sp.simplify(eom.jacobian(qd))
    K_sym = sp.simplify(eom.jacobian(q))

    # Transmitted base reaction forces & moments into spacecraft structure (FEM interface loads!)
    c_r_eff = cr if damped else 0
    c_t_eff = ct if damped else 0
    c_z_eff = cz if damped else 0
    Fx_base = kr * dx_b + c_r_eff * dx_bd
    Fy_base = kr * dy_b + c_r_eff * dy_bd
    Fz_base = kz * z + c_z_eff * zd
    Mx_base = kt * tx + c_t_eff * txd - h * Fy_base
    My_base = kt * ty + c_t_eff * tyd + h * Fx_base

    p_def = DEFAULT_RWA_PARAMS
    params = {
        m: p_def["m"],
        Ia: p_def["Ia"],
        Ir: p_def["Ir"],
        kr: p_def["kr"],
        kt: p_def["kt"],
        kz: p_def["kz"],
        h: p_def["h"] if h_override is None else h_override,
        cr: p_def["cr"],
        ct: p_def["ct"],
        cz: p_def["cz"],
        Omega: omega_val,
        Us: p_def["Us"],
        Ud: p_def["Ud"],
        Cr2: p_def["C_r2"],
        Cm281: p_def["C_m281"],
        Cz316: p_def["C_z316"],
    }

    y0 = {qi: 0.0 for qi in q}
    y0.update({qdi: 0.0 for qdi in qd})
    if not excited:
        # Small initial rocking & radial perturbation for free gyroscopic precession test
        y0[tx] = 1.0e-3
        y0[x] = 1.0e-4

    # True mechanical energy conserved in free gyroscopic motion (constant spin Omega):
    #   E = 0.5*m*(xd^2+yd^2+zd^2) + 0.5*Ir*(txd^2+tyd^2) + V
    #   (Notice: the linear-in-velocity gyroscopic term -Ia*Omega*ty*txd cancels out of the
    #    Jacobi / Hamiltonian energy H = sum(qd * dL/dqd) - L = T_quad + V!)
    T_quad = sp.Rational(1, 2) * m * (xd**2 + yd**2 + zd**2) + sp.Rational(1, 2) * Ir * (txd**2 + tyd**2)

    model = DynamicsModel(
        name="Masterson (1999) 5-DOF Gyroscopic Reaction Wheel Disturbance Model",
        description=(
            "5-DOF analytical spacecraft reaction wheel model (radial x, y; axial z; gyroscopically "
            "coupled rocking theta_x, theta_y) derived via SymPy LagrangesMethod. Computes Campbell "
            "whirl bifurcation, harmonic resonance amplification, and spacecraft base interface loads."
        ),
        method="lagrange",
        q=q,
        u=qd,
        lagrange=lm,
        params=params,
        y0=y0,
        kinetic_energy=T_quad,
        potential_energy=V,
        is_conservative=(not damped and not excited),
        has_external_forcing=excited,
        reactions={
            "Fx_base": Fx_base,
            "Fy_base": Fy_base,
            "Fz_base": Fz_base,
            "Mx_base": Mx_base,
            "My_base": My_base,
        },
        observables={
            "F_radial_mag": sp.sqrt(Fx_base**2 + Fy_base**2),
            "M_rock_mag": sp.sqrt(Mx_base**2 + My_base**2),
        },
        t_span=(0.0, 0.5),
        num_points=4000,
        integrator="Radau",
        rtol=1e-8,
        atol=1e-11,
    )
    return model, {"M": M_sym, "CG": CG_sym, "K": K_sym}, sym_map


def _eval_matrices(
    mats: Dict[str, sp.Matrix], sym_map: Dict[str, sp.Symbol], p_num: Dict[str, float], omega_rad_s: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    subs = {sym_map[k]: v for k, v in p_num.items() if k in sym_map}
    subs[sym_map["Omega"]] = omega_rad_s
    M = np.array(mats["M"].subs(subs).evalf(), dtype=float)
    CG = np.array(mats["CG"].subs(subs).evalf(), dtype=float)
    K = np.array(mats["K"].subs(subs).evalf(), dtype=float)
    return M, CG, K


def compute_campbell_and_waterfall(
    mats: Dict[str, sp.Matrix], sym_map: Dict[str, sp.Symbol], out_dir: Path
) -> Tuple[float, Dict[str, Any]]:
    """Compute Campbell diagram (0-3000 RPM), critical speeds, Empirical vs Analytical
    base disturbance sweep, and Masterson-style Waterfall spectrogram.
    """
    p = DEFAULT_RWA_PARAMS
    rpms = np.linspace(10.0, 3000.0, 600)
    omegas = rpms * 2.0 * np.pi / 60.0  # [rad/s]
    wheel_hz = rpms / 60.0

    # 1. Modal frequencies vs wheel speed (Campbell diagram)
    # Build undamped matrices for clean modal frequencies (or damped imaginary parts)
    modal_freqs_hz = np.zeros((len(rpms), 5))
    for i, om in enumerate(omegas):
        M, CG, K = _eval_matrices(mats, sym_map, p, om)
        # 10x10 state-space matrix A = [[0, I], [-M^-1 K, -M^-1 (C+G)]]
        Minv = np.linalg.inv(M)
        Z = np.zeros((5, 5))
        I5 = np.eye(5)
        A = np.block([[Z, I5], [-Minv @ K, -Minv @ CG]])
        eigs = np.linalg.eigvals(A)
        pos_imag = np.sort(np.imag(eigs[np.imag(eigs) > 1e-3])) / (2.0 * np.pi)
        modal_freqs_hz[i, : len(pos_imag)] = pos_imag

    # Detect critical speed intersections where harmonic h_i * f_wheel crosses modal branches
    harmonics = [
        (1.0, "1.0x (Static/Dynamic Imbalance)", "#1f77b4", "--"),
        (2.0, "2.0x (Radial Bearing)", "#2ca02c", "--"),
        (2.81, "2.81x (Rocking Ball-Pass)", "#d62728", "-."),
        (3.16, "3.16x (Axial Bearing)", "#9467bd", ":"),
    ]
    critical_speeds = []
    for h_mult, h_label, _, _ in harmonics:
        ray_hz = h_mult * wheel_hz
        for m_idx in range(5):
            diff = modal_freqs_hz[:, m_idx] - ray_hz
            crossings = np.where(np.diff(np.sign(diff)) != 0)[0]
            for c_idx in crossings:
                # Linear interpolation for exact crossing RPM
                t_frac = abs(diff[c_idx]) / (abs(diff[c_idx]) + abs(diff[c_idx + 1]) + 1e-15)
                rpm_c = rpms[c_idx] + t_frac * (rpms[c_idx + 1] - rpms[c_idx])
                hz_c = h_mult * rpm_c / 60.0
                critical_speeds.append((h_mult, m_idx + 1, rpm_c, hz_c))

    # Plot 1: Campbell Diagram
    fig, ax = plt.subplots(figsize=(10, 6))
    branch_names = [
        "Mode 1: Rocking Backward Whirl (BW)",
        "Mode 2: Rocking Forward Whirl (FW)",
        "Mode 3: Axial Bounce Mode",
        "Mode 4: Radial Mode (Lower)",
        "Mode 5: Radial Mode (Upper)",
    ]
    branch_colors = ["#003f5c", "#bc5090", "#ffa600", "#58508d", "#ff6361"]
    for m_idx in range(5):
        ax.plot(rpms, modal_freqs_hz[:, m_idx], linewidth=2.2, color=branch_colors[m_idx], label=branch_names[m_idx])
    for h_mult, h_label, col, ls in harmonics:
        ax.plot(rpms, h_mult * wheel_hz, linestyle=ls, color=col, alpha=0.8, linewidth=1.4, label=h_label)
    for h_mult, m_num, rpm_c, hz_c in critical_speeds:
        ax.plot(rpm_c, hz_c, "ko", markersize=6, zorder=6)
        ax.annotate(
            f"{rpm_c:.0f} RPM\n({hz_c:.1f} Hz)",
            xy=(rpm_c, hz_c),
            xytext=(rpm_c + 60, hz_c + 6),
            fontsize=7.5,
            arrowprops={"arrowstyle": "->", "lw": 0.8},
        )
    ax.set_title("Masterson (1999) RWA Campbell Diagram — Gyroscopic Whirl Bifurcation & Critical Speeds")
    ax.set_xlabel("Wheel Spin Speed [RPM]")
    ax.set_ylabel("Frequency [Hz]")
    ax.set_xlim(0, 3000)
    ax.set_ylim(0, 185)
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    fig.tight_layout()
    p_campbell = out_dir / "masterson_campbell_diagram.png"
    fig.savefig(p_campbell, dpi=150)
    plt.close(fig)

    # 2. Exact Frequency-Domain Steady-State Disturbance Sweep (Empirical C*Omega^2 vs Analytical)
    #    For each harmonic h_k at frequency w_exc = h_k * Omega:
    #      q_hat = [K - w_exc^2 * M + j * w_exc * (C + G(Omega))]^-1 * Q_hat
    #      Transmitted base loads:
    #        Fx_b = (kr + j*w*cr)*(x + h*ty),  Mx_b = (kt + j*w*ct)*tx - h*Fy_b,  Fz_b = (kz + j*w*cz)*z
    Fx_emp_1x = np.zeros_like(rpms)
    Fx_ana_1x = np.zeros_like(rpms)
    Mx_emp_total = np.zeros_like(rpms)
    Mx_ana_total = np.zeros_like(rpms)
    Fz_emp_316 = np.zeros_like(rpms)
    Fz_ana_316 = np.zeros_like(rpms)

    # Also build a 2D Waterfall matrix (RPM x Freq_bin) of transmitted Rocking Moment |Mx_base| [N*m]
    freq_grid = np.linspace(0.0, 180.0, 360)
    waterfall_mx = np.full((len(rpms), len(freq_grid)), 1e-7)

    for i, om in enumerate(omegas):
        M, CG, K = _eval_matrices(mats, sym_map, p, om)

        def solve_harmonic(h_mult: float, Q_hat: np.ndarray) -> Tuple[complex, complex, complex]:
            w = h_mult * om
            D = K - (w**2) * M + 1j * w * CG
            q_hat = np.linalg.solve(D, Q_hat)
            xh, yh, zh, txh, tyh = q_hat
            kr_c = p["kr"] + 1j * w * p["cr"]
            kt_c = p["kt"] + 1j * w * p["ct"]
            kz_c = p["kz"] + 1j * w * p["cz"]
            Fx_b = kr_c * (xh + p["h"] * tyh)
            Fy_b = kr_c * (yh - p["h"] * txh)
            Fz_b = kz_c * zh
            Mx_b = kt_c * txh - p["h"] * Fy_b
            return Fx_b, Fz_b, Mx_b

        # Harmonic 1: 1.0x Static + Dynamic Imbalance (forward rotating: cos -> 1, sin -> -j)
        Q_1x = np.array([p["Us"], -1j * p["Us"], 0.0, p["Ud"], -1j * p["Ud"]], dtype=complex) * (om**2)
        Fx1, _, Mx1 = solve_harmonic(1.0, Q_1x)
        Fx_emp_1x[i] = p["Us"] * om**2
        Fx_ana_1x[i] = abs(Fx1)

        # Harmonic 2: 2.0x Radial Bearing Harmonic
        Q_2x = np.array([p["C_r2"], -1j * p["C_r2"], 0.0, 0.0, 0.0], dtype=complex) * (om**2)
        _, _, Mx2 = solve_harmonic(2.0, Q_2x)

        # Harmonic 3: 2.81x Rocking Ball-Pass Harmonic (both forward & backward components exist in bearing!)
        # Bearing waviness excites linear/standing oscillation cos(h*Om*t) -> excites BOTH BW and FW whirl!
        Q_281 = np.array([0.0, 0.0, 0.0, p["C_m281"], 0.0], dtype=complex) * (om**2)
        _, _, Mx281 = solve_harmonic(2.81, Q_281)

        # Harmonic 4: 3.16x Axial Bearing Harmonic
        Q_316 = np.array([0.0, 0.0, p["C_z316"], 0.0, 0.0], dtype=complex) * (om**2)
        _, Fz316, _ = solve_harmonic(3.16, Q_316)
        Fz_emp_316[i] = p["C_z316"] * om**2
        Fz_ana_316[i] = abs(Fz316)

        # RSS total rocking moment across harmonics (Empirical vs Analytical)
        Mx_emp_total[i] = np.hypot(p["Ud"] * om**2, p["C_m281"] * om**2)
        Mx_ana_total[i] = np.sqrt(abs(Mx1) ** 2 + abs(Mx2) ** 2 + abs(Mx281) ** 2)

        # Populate Waterfall plot with sharp Gaussian spectral lines at each harmonic frequency
        for h_m, amp in [(1.0, abs(Mx1)), (2.0, abs(Mx2)), (2.81, abs(Mx281))]:
            f_h = h_m * om / (2.0 * np.pi)
            if f_h <= freq_grid[-1]:
                waterfall_mx[i, :] += amp * np.exp(-0.5 * ((freq_grid - f_h) / 1.2) ** 2)

    # Plot 2: Masterson Empirical (C*Omega^2) vs Analytical Amplification Sweep
    fig, axes = plt.subplots(3, 1, figsize=(10, 9.5), sharex=True)
    axes[0].semilogy(rpms, Fx_emp_1x, "--", color="gray", label="Empirical Baseline ($U_s \\Omega^2$)")
    axes[0].semilogy(rpms, Fx_ana_1x, color="#1f77b4", linewidth=1.8, label="Analytical Coupled Gyroscopic $|F_{x,\\mathrm{base}}|$")
    axes[0].set_ylabel("Radial Force $|F_x|$ [N]")
    axes[0].set_title("Masterson (1999): Empirical ($C\\Omega^2$) vs Analytical Structural Amplification")
    axes[0].grid(True, which="both", alpha=0.3)
    axes[0].legend(loc="lower right")

    axes[1].semilogy(rpms, Mx_emp_total, "--", color="gray", label="Empirical Baseline (RSS $C_m \\Omega^2$)")
    axes[1].semilogy(rpms, Mx_ana_total, color="#d62728", linewidth=1.8, label="Analytical Rocking Torque $|M_{x,\\mathrm{base}}|$")
    axes[1].set_ylabel("Rocking Torque $|M_x|$ [N·m]")
    axes[1].grid(True, which="both", alpha=0.3)
    axes[1].legend(loc="lower right")

    axes[2].semilogy(rpms, Fz_emp_316, "--", color="gray", label="Empirical Baseline ($C_{z,3.16} \\Omega^2$)")
    axes[2].semilogy(rpms, Fz_ana_316, color="#9467bd", linewidth=1.8, label="Analytical Axial Force $|F_{z,\\mathrm{base}}|$")
    axes[2].set_ylabel("Axial Force $|F_z|$ [N]")
    axes[2].set_xlabel("Wheel Spin Speed [RPM]")
    axes[2].grid(True, which="both", alpha=0.3)
    axes[2].legend(loc="lower right")

    fig.tight_layout()
    p_sweep = out_dir / "masterson_disturbance_sweep.png"
    fig.savefig(p_sweep, dpi=150)
    plt.close(fig)

    # Plot 3: Masterson Waterfall Spectrogram of Rocking Disturbance Torque
    fig, ax = plt.subplots(figsize=(10, 5.5))
    im = ax.pcolormesh(
        rpms,
        freq_grid,
        20.0 * np.log10(waterfall_mx.T + 1e-8),
        shading="auto",
        cmap="inferno",
        vmin=-100,
        vmax=-20,
    )
    for m_idx in range(2):
        ax.plot(rpms, modal_freqs_hz[:, m_idx], "c--", linewidth=1.2, alpha=0.85)
    cbar = fig.colorbar(im, ax=ax)
    cbar.set_label("Transmitted Rocking Torque $20\\log_{10}|M_{x,\\mathrm{base}}|$ [dB ref 1 N·m]")
    ax.set_title("Masterson (1999) Waterfall Plot — Rocking Torque Resonance Hotspots (Cyan = BW/FW Modes)")
    ax.set_xlabel("Wheel Spin Speed [RPM]")
    ax.set_ylabel("Disturbance Frequency [Hz]")
    fig.tight_layout()
    p_wf = out_dir / "masterson_waterfall.png"
    fig.savefig(p_wf, dpi=150)
    plt.close(fig)

    # Pick the strongest rocking resonance RPM (from 2.81x crossing BW or FW) for time-domain simulation
    peak_idx = int(np.argmax(Mx_ana_total))
    peak_rpm = float(rpms[peak_idx])
    peak_amp_ratio = float(Mx_ana_total[peak_idx] / Mx_emp_total[peak_idx])

    summary = {
        "critical_speeds": critical_speeds,
        "peak_rocking_rpm": peak_rpm,
        "peak_rocking_amplification": peak_amp_ratio,
        "plots": [str(p_campbell), str(p_sweep), str(p_wf)],
    }
    return peak_rpm, summary


def verify_gyroscopic_physics() -> None:
    """Two independent textbook cross-checks:
      1. Undamped free gyroscopic precession conserves total mechanical energy (dE/dt = 0).
      2. Decoupled (h=0) forward & backward whirl eigenvalues match closed-form formula to < 1e-10!
    """
    print("\n=== Cross-Check 1: Undamped Free Gyroscopic Energy Conservation (2000 RPM) ===")
    om_test = 2000.0 * 2.0 * np.pi / 60.0
    m_free, mats_free, sym_free = build_symbolic_rwa(omega_val=om_test, damped=False, excited=False)
    sim_free = simulate_model(m_free, t_span=(0.0, 0.1), num_points=1000)
    verif_free = verify_model(m_free, sim_free)
    print(verif_free.summary_text())
    assert verif_free.passed, "Undamped free gyroscopic precession energy check failed!"

    print("\n=== Cross-Check 2: Exact Forward / Backward Whirl Bifurcation Formula (h=0) ===")
    _, mats_h0, sym_h0 = build_symbolic_rwa(omega_val=om_test, damped=False, excited=False, h_override=0.0)
    p0 = dict(DEFAULT_RWA_PARAMS)
    p0["h"] = 0.0
    Ia, Ir, kt = p0["Ia"], p0["Ir"], p0["kt"]
    max_whirl_err = 0.0
    for rpm in [0.0, 600.0, 1500.0, 3000.0]:
        om = rpm * 2.0 * np.pi / 60.0
        M, G, K = _eval_matrices(mats_h0, sym_h0, p0, om)
        # Check skew-symmetry of gyroscopic matrix G: G + G^T = 0
        assert np.linalg.norm(G + G.T) < 1e-12, "Gyroscopic matrix G must be skew-symmetric!"
        Minv = np.linalg.inv(M)
        A = np.block([[np.zeros((5, 5)), np.eye(5)], [-Minv @ K, -Minv @ G]])
        eigs = np.sort(np.imag(np.linalg.eigvals(A)[np.imag(np.linalg.eigvals(A)) > 1e-3]))
        # Analytical rocking forward & backward whirl frequencies
        half_g = (Ia * om) / (2.0 * Ir)
        rad = np.sqrt(half_g**2 + kt / Ir)
        w_bw_exact = rad - half_g
        w_fw_exact = rad + half_g
        # Match closest eigenvalues
        err_bw = float(np.min(np.abs(eigs - w_bw_exact))) / w_bw_exact
        err_fw = float(np.min(np.abs(eigs - w_fw_exact))) / w_fw_exact
        max_whirl_err = max(max_whirl_err, err_bw, err_fw)
        print(
            f"  RPM={rpm:6.1f} | BW={w_bw_exact/(2*np.pi):6.2f} Hz (err={err_bw:.2e}) | "
            f"FW={w_fw_exact/(2*np.pi):6.2f} Hz (err={err_fw:.2e})"
        )
    assert max_whirl_err < 1e-10
    print(f"PASS: Closed-form gyroscopic whirl formula matched to {max_whirl_err:.2e}!")


def main() -> None:
    out_dir = ROOT / "outputs" / "reaction_wheel_masterson"
    out_dir.mkdir(parents=True, exist_ok=True)

    verify_gyroscopic_physics()

    # Build full damped + harmonically excited Masterson model
    model, mats, sym_map = build_symbolic_rwa(omega_val=150.0, damped=True, excited=True)
    peak_rpm, summary = compute_campbell_and_waterfall(mats, sym_map, out_dir)

    print("\n=== Detected Critical Resonance Speeds (Campbell Intersections) ===")
    for h_m, m_num, rpm_c, hz_c in summary["critical_speeds"]:
        print(f"  Harmonic {h_m:.2f}x crosses Mode {m_num} at {rpm_c:7.1f} RPM ({hz_c:6.2f} Hz)")
    print(
        f"\nPeak Rocking Torque Amplification: {summary['peak_rocking_amplification']:.1f}x "
        f"above empirical C*Omega^2 baseline at {peak_rpm:.1f} RPM!"
    )

    # Run full time-domain simulation right at the peak resonance RPM + compute FFT spectrum!
    peak_omega = peak_rpm * 2.0 * np.pi / 60.0
    model_peak, _, _ = build_symbolic_rwa(omega_val=peak_omega, damped=True, excited=True)

    def _plot_critical_fft(mdl, sim, odir: Path) -> List[str]:
        # Steady-state second half of time record -> Hann-windowed FFT of transmitted Mx_base & Fx_base
        n_half = len(sim.t) // 2
        t_ss = sim.t[n_half:]
        dt = float(t_ss[1] - t_ss[0])
        mx_ss = sim.reactions["Mx_base"][n_half:]
        fx_ss = sim.reactions["Fx_base"][n_half:]
        win = np.hanning(len(t_ss))
        freqs = np.fft.rfftfreq(len(t_ss), d=dt)
        mx_fft = 2.0 * np.abs(np.fft.rfft(mx_ss * win)) / np.sum(win)
        fx_fft = 2.0 * np.abs(np.fft.rfft(fx_ss * win)) / np.sum(win)

        fig, axes = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
        axes[0].semilogy(freqs, fx_fft + 1e-8, color="#1f77b4")
        axes[0].set_ylabel("|Fx_base(f)| [N]")
        axes[0].set_title(f"Transmitted Spacecraft Base Load FFT at Critical Speed ({peak_rpm:.1f} RPM)")
        axes[0].set_xlim(0, 180)
        axes[0].grid(True, which="both", alpha=0.3)

        axes[1].semilogy(freqs, mx_fft + 1e-9, color="#d62728")
        axes[1].set_ylabel("|Mx_base(f)| [N·m]")
        axes[1].set_xlabel("Frequency [Hz]")
        axes[1].set_xlim(0, 180)
        axes[1].grid(True, which="both", alpha=0.3)

        fig.tight_layout()
        p_fft = odir / "critical_speed_fft.png"
        fig.savefig(p_fft, dpi=150)
        plt.close(fig)
        return summary["plots"] + [str(p_fft)]

    model_peak.custom_plotter = _plot_critical_fft
    crit_lines = [
        f"- Harmonic `{h_m:.2f}x` crosses Mode `{m_num}` at **{rpm_c:.1f} RPM** ({hz_c:.2f} Hz)"
        for h_m, m_num, rpm_c, hz_c in summary["critical_speeds"]
    ]
    model_peak.notes = (
        f"Simulated at peak rocking resonance **{peak_rpm:.1f} RPM** "
        f"(amplification = **{summary['peak_rocking_amplification']:.1f}x** over empirical $C\\Omega^2$ baseline).\n\n"
        "Detected Campbell critical speeds:\n" + "\n".join(crit_lines)
    )

    sim_peak = simulate_model(model_peak, t_span=(0.0, 0.5), num_points=4000)
    verif_peak = verify_model(model_peak, sim_peak)
    print("\n" + verif_peak.summary_text())
    assert verif_peak.passed

    report_path = generate_report(model_peak, sim_peak, verif_peak, out_dir)
    print(f"\nPASS Benchmark 6 (Masterson 1999 RWA)! Report: {report_path}")
    print(f"Spacecraft Interface Loads CSV: {out_dir / 'reactions_and_motion.csv'}")


if __name__ == "__main__":
    main()
