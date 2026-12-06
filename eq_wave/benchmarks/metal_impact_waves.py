"""Benchmark 1: Two-Metal Impact & Elastic Stress Waves (St. Venant Axial Impact + Hertzian Beam Impact).

Covers two complementary metal-to-metal impact regimes:
  Part 1A — 1D Collinear Axial Impact of Steel Striker on Aluminum Target Bar:
            - Symbolic 1D wave PDE residual verification via SymPy.
            - Exact St. Venant interface velocity, impact stress, impedance reflection/transmission,
              and energy flux unitarity |R_sigma|^2 + (Z1/Z2)|T_sigma|^2 == 1.
            - Virieux staggered-grid FDTD with exact half-mass unilateral contact/separation,
              showing compressive stress wave entry and free-end tensile spall reflection.
  Part 1B — Steel Sphere Nonlinear Hertzian Impact on Simply-Supported Aluminum Beam:
            - Coupled nonlinear Hertz contact F_c = k_H * max(delta, 0)^(3/2) + 25 flexural modes.
            - Total mechanical energy conservation (sphere + Hertz + elastic beam waves).
            - Zener restitution e < 1 caused purely by elastic wave radiation (zero material damping!).
            - 2D-FFT (k, f) dispersion spectrum directly matching analytical Euler-Bernoulli curve!
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    MATERIALS,
    WaveVerifier,
    compute_fk_dispersion_2d,
    generate_wave_report,
)


def run_axial_bar_impact(out_dir: Path, verifier: WaveVerifier) -> Dict[str, float]:
    """Part 1A: Steel striker bar impacting stationary Aluminum target bar (Virieux FDTD)."""
    steel = MATERIALS["steel"]
    alum = MATERIALS["aluminum"]

    L1, L2 = 0.30, 0.60         # Bar lengths [m]
    A = 4.0e-4                  # Cross-sectional area (20mm x 20mm) [m^2]
    v0 = 5.0                    # Striker initial speed [m/s]

    c1, c2 = steel.c_bar, alum.c_bar
    Z1, Z2 = steel.z_bar * A, alum.z_bar * A

    # 1. Symbolic 1D wave PDE residual check for d'Alembert solution u = f(x - c*t) + g(x + c*t)
    x_s, t_s, c_s, k_s = sp.symbols("x t c k", positive=True)
    u_sol = sp.sin(k_s * (x_s - c_s * t_s)) + sp.cos(k_s * (x_s + c_s * t_s))
    pde_res = sp.diff(u_sol, t_s, 2) - c_s**2 * sp.diff(u_sol, x_s, 2)
    verifier.check_pde_residual("1D Elastic Bar Wave", pde_res, "d'Alembert u(x,t)=f(x-ct)+g(x+ct)")

    # 2. Exact St. Venant analytical impact theory & impedance unitarity
    v_int_exact = (Z1 / (Z1 + Z2)) * v0
    sigma0_exact = -(Z1 * Z2 / (A * (Z1 + Z2))) * v0  # [Pa], negative = compression
    R_sig = (Z2 - Z1) / (Z2 + Z1)
    T_sig = (2.0 * Z2) / (Z2 + Z1)
    verifier.check_energy_flux_unitarity(R_sig, T_sig, Z1, Z2, label="Steel -> Aluminum Interface")

    # 3. Virieux Staggered-Grid FDTD with exact half-mass unilateral contact
    dx = 0.002  # 2 mm grid -> 150 cells in steel, 300 cells in aluminum
    N1 = int(round(L1 / dx))
    N2 = int(round(L2 / dx))
    c_max = max(c1, c2)
    cfl = 0.90
    dt = cfl * dx / c_max
    t_total = 3.2e-4  # 320 us (covers full striker round-trip + target free-end tensile reflection!)
    n_steps = int(round(t_total / dt))

    # Check CFL & resolution (smallest resolved pulse length ~ 2*L1 = 0.60 m, sharp front ~ 20*dx)
    verifier.check_cfl_and_resolution(c_max=c_max, dt=dt, dx=dx, min_wavelength=2.0 * L1, cfl_limit=1.0, min_ppw=20.0)

    # State arrays: velocities at integer nodes, stresses at half-cell centers
    v1 = np.full(N1 + 1, v0, dtype=float)
    s1 = np.zeros(N1, dtype=float)
    v2 = np.zeros(N2 + 1, dtype=float)
    s2 = np.zeros(N2, dtype=float)

    u1_end = 0.0
    u2_start = 0.0

    # Nodal masses (half-mass at free/contact boundaries for exact 2nd-order symmetry!)
    m1_node = np.full(N1 + 1, steel.rho * A * dx)
    m1_node[0] *= 0.5
    m1_node[-1] *= 0.5
    m2_node = np.full(N2 + 1, alum.rho * A * dx)
    m2_node[0] *= 0.5
    m2_node[-1] *= 0.5

    # Recording arrays
    stride = 2
    t_hist = []
    sig_int_hist = []
    v_int_hist = []
    sig_al_mid_hist = []
    energy_hist = []
    xt_snapshots = []

    for n in range(n_steps):
        # 1) Update interior stresses s^{n+1/2} from v^n
        s1 += steel.E * (dt / dx) * (v1[1:] - v1[:-1])
        s2 += alum.E * (dt / dx) * (v2[1:] - v2[:-1])

        # 2) Trial velocity updates v^{n+1} assuming free contact interface first
        # Bar 1: left end (0) is free (s_left=0), right end (N1) sees interface stress later
        f1 = np.zeros(N1 + 1)
        f1[0] = s1[0] * A
        f1[1:-1] = (s1[1:] - s1[:-1]) * A
        f1[-1] = -s1[-1] * A
        v1_new = v1 + (dt / m1_node) * f1

        # Bar 2: left end (0) sees interface stress later, right end (N2) is free (s_right=0)
        f2 = np.zeros(N2 + 1)
        f2[0] = s2[0] * A
        f2[1:-1] = (s2[1:] - s2[:-1]) * A
        f2[-1] = -s2[-1] * A
        v2_new = v2 + (dt / m2_node) * f2

        # 3) Exact unilateral contact constraint between v1_new[-1] and v2_new[0]
        #    Check predicted gap closure and compressive impulse requirement
        u1_pred = u1_end + dt * v1_new[-1]
        u2_pred = u2_start + dt * v2_new[0]
        if u1_pred >= u2_pred and v1_new[-1] >= v2_new[0]:
            mb1, mb2 = m1_node[-1], m2_node[0]
            v_common = (mb1 * v1_new[-1] + mb2 * v2_new[0]) / (mb1 + mb2)
            # Contact stress exerted on interface (negative = compression)
            sig_int = (mb1 * (v_common - v1_new[-1])) / (A * dt)
            v1_new[-1] = v_common
            v2_new[0] = v_common
        else:
            sig_int = 0.0

        v1, v2 = v1_new, v2_new
        u1_end += dt * v1[-1]
        u2_start += dt * v2[0]

        if n % stride == 0:
            t_now = (n + 1) * dt
            t_hist.append(t_now)
            sig_int_hist.append(sig_int)
            v_int_hist.append(v2[0])
            sig_al_mid_hist.append(s2[N2 // 2])
            # Total mechanical energy = kinetic + elastic strain energy
            ke = 0.5 * np.sum(m1_node * v1**2) + 0.5 * np.sum(m2_node * v2**2)
            pe = 0.5 * A * dx * (np.sum(s1**2) / steel.E + np.sum(s2**2) / alum.E)
            energy_hist.append(ke + pe)
            xt_snapshots.append(np.concatenate([s1, s2]))

    t_arr = np.array(t_hist)
    sig_int_arr = np.array(sig_int_hist)
    sig_al_mid_arr = np.array(sig_al_mid_hist)
    energy_arr = np.array(energy_hist)
    xt_stress = np.array(xt_snapshots)  # (Nt_sub, N1+N2)

    # Verify lossless energy conservation & St. Venant stress plateau
    verifier.check_energy_conservation(energy_arr, tol=2e-2, label="1D Steel-Al Axial Impact FDTD")

    # Sample steady compressive plateau inside first round-trip (t in [20 us, 90 us])
    t_roundtrip_steel = 2.0 * L1 / c1
    plateau_mask = (t_arr >= 0.25 * t_roundtrip_steel) & (t_arr <= 0.85 * t_roundtrip_steel)
    sig_plateau_sim = float(np.median(sig_int_arr[plateau_mask]))
    v_int_sim = float(np.median(np.array(v_int_hist)[plateau_mask]))

    verifier.check_quantity_match(
        "St. Venant Impact Stress Plateau",
        sig_plateau_sim / 1e6,
        sigma0_exact / 1e6,
        rel_tol=0.02,
        unit="MPa",
        detail="Compressive stress wave amplitude at Steel-Al interface",
    )
    verifier.check_quantity_match(
        "St. Venant Interface Velocity",
        v_int_sim,
        v_int_exact,
        rel_tol=0.02,
        unit="m/s",
        detail="Post-impact interface particle speed Z1/(Z1+Z2)*v0",
    )

    # Check free-end tensile reflection in Aluminum target bar (positive peak stress!)
    max_tensile_al = float(np.max(sig_al_mid_arr))

    # Plot 1: Space-time stress wave x-t diagram + Interface & Target Midpoint stress history
    x_cells = np.concatenate([np.arange(N1) * dx + 0.5 * dx, L1 + np.arange(N2) * dx + 0.5 * dx])
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.2))

    im = axes[0].pcolormesh(
        x_cells * 1e3,
        t_arr * 1e6,
        xt_stress / 1e6,
        shading="auto",
        cmap="RdBu_r",
        vmin=-abs(sigma0_exact / 1e6) * 1.15,
        vmax=abs(sigma0_exact / 1e6) * 1.15,
    )
    axes[0].axvline(L1 * 1e3, color="k", linestyle="--", linewidth=1.3, label="Steel | Al Interface")
    cbar = fig.colorbar(im, ax=axes[0])
    cbar.set_label("Axial Stress $\\sigma_{xx}$ [MPa] (Blue=Comp, Red=Tensile)")
    axes[0].set_title("1D Elastic Stress Wave x-t Diagram (Steel -> Aluminum)")
    axes[0].set_xlabel("Position x [mm]  (0-300: Steel, 300-900: Al6061)")
    axes[0].set_ylabel("Time [$\\mu$s]")
    axes[0].legend(loc="upper right", fontsize=8)

    axes[1].plot(t_arr * 1e6, sig_int_arr / 1e6, label="Contact Interface Stress (FDTD)", color="#1f77b4", lw=1.6)
    axes[1].axhline(sigma0_exact / 1e6, color="#1f77b4", linestyle="--", alpha=0.8, label=f"St. Venant Theory ({sigma0_exact/1e6:.1f} MPa)")
    axes[1].plot(t_arr * 1e6, sig_al_mid_arr / 1e6, label="Al Target Midpoint Stress (Comp -> Tensile Spall)", color="#d62728", lw=1.4)
    axes[1].axhline(0.0, color="k", lw=0.7, alpha=0.5)
    axes[1].set_title("Impact Stress History & Free-End Tensile Reflection")
    axes[1].set_xlabel("Time [$\\mu$s]")
    axes[1].set_ylabel("Stress [MPa]")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(fontsize=8, loc="best")

    fig.tight_layout()
    p_axial = out_dir / "metal_axial_stress_waves.png"
    fig.savefig(p_axial, dpi=150)
    plt.close(fig)

    # Export CSV for FEM
    np.savetxt(
        out_dir / "axial_impact_stress.csv",
        np.column_stack([t_arr, sig_int_arr, sig_al_mid_arr, energy_arr]),
        delimiter=",",
        header="t_s,sigma_interface_Pa,sigma_al_mid_Pa,total_energy_J",
        comments="",
    )

    verifier.add_sanity_line(
        f"Part 1A (Steel->Al Axial): sigma0={sig_plateau_sim/1e6:.1f} MPa (theory {sigma0_exact/1e6:.1f} MPa), "
        f"v_int={v_int_sim:.2f} m/s, free-end peak tensile={max_tensile_al/1e6:+.1f} MPa"
    )

    return {
        "c_steel": c1,
        "c_al": c2,
        "Z_ratio": Z2 / Z1,
        "sigma0_mpa": sigma0_exact / 1e6,
        "sigma_sim_mpa": sig_plateau_sim / 1e6,
        "v_int_exact": v_int_exact,
        "t_roundtrip_us": t_roundtrip_steel * 1e6,
        "R_sig": R_sig,
        "T_sig": T_sig,
        "max_tensile_al_mpa": max_tensile_al / 1e6,
        "plot": str(p_axial),
    }


def run_hertzian_beam_impact(out_dir: Path, verifier: WaveVerifier) -> Dict[str, float]:
    """Part 1B: Steel sphere nonlinear Hertzian impact on simply-supported Aluminum beam
    + 2D-FFT (k, f) flexural dispersion verification.
    """
    steel = MATERIALS["steel"]
    alum = MATERIALS["aluminum"]

    # Sphere & Beam geometry
    R_s = 0.015  # 15 mm radius steel ball
    m_s = steel.rho * (4.0 / 3.0) * np.pi * R_s**3
    v0 = 2.0     # 2.0 m/s impact speed

    L_b, b_b, h_b = 0.80, 0.040, 0.010  # 800 x 40 x 10 mm Al6061 beam
    A_b = b_b * h_b
    EI = alum.beam_bending_stiffness(b_b, h_b)
    rhoA = alum.rho * A_b

    # Hertzian contact stiffness
    E_star = steel.hertz_effective_modulus(alum)
    k_H = (4.0 / 3.0) * E_star * np.sqrt(R_s)

    # Symbolic Euler-Bernoulli dispersion verification via SymPy PDE substitution
    x_s, t_s, k_s, w_s, alpha_s = sp.symbols("x t k omega alpha", positive=True)
    # w_tt + alpha^2 * w_xxxx = 0 with w = cos(k*x - omega*t), alpha = sqrt(EI / rhoA)
    w_eb = sp.cos(k_s * x_s - (alpha_s * k_s**2) * t_s)
    eb_res = sp.diff(w_eb, t_s, 2) + alpha_s**2 * sp.diff(w_eb, x_s, 4)
    verifier.check_pde_residual("Euler-Bernoulli Flexural Wave", eb_res, "Dispersion omega = sqrt(EI/rhoA)*k^2")

    # 30 simply-supported flexural modes (odd modes couple to center impact x_c = L/2)
    N_modes = 30
    n_idx = np.arange(1, N_modes + 1, dtype=float)
    kn = n_idx * np.pi / L_b
    alpha = np.sqrt(EI / rhoA)
    wn = alpha * kn**2
    xc = 0.5 * L_b
    phi_c = np.sqrt(2.0 / (rhoA * L_b)) * np.sin(kn * xc)  # mass-normalized mode shapes at x_c

    # State vector y = [w_s, v_s, q_1..q_N, qd_1..qd_N]
    def rhs(_t: float, y: np.ndarray) -> np.ndarray:
        ws, vs = y[0], y[1]
        q = y[2 : 2 + N_modes]
        qd = y[2 + N_modes :]
        w_beam_c = float(np.dot(phi_c, q))
        delta = ws - w_beam_c
        Fc = k_H * (delta**1.5) if delta > 0.0 else 0.0
        dy = np.empty_like(y)
        dy[0] = vs
        dy[1] = -Fc / m_s
        dy[2 : 2 + N_modes] = qd
        dy[2 + N_modes :] = -(wn**2) * q + phi_c * Fc
        return dy

    y0 = np.zeros(2 + 2 * N_modes)
    y0[1] = v0
    t_end = 0.0025  # 2.5 ms
    t_eval = np.linspace(0.0, t_end, 2500)
    sol = solve_ivp(rhs, (0.0, t_end), y0, method="DOP853", t_eval=t_eval, rtol=1e-9, atol=1e-12)
    assert sol.success

    ws = sol.y[0]
    vs = sol.y[1]
    Q = sol.y[2 : 2 + N_modes]       # (N_modes, Nt)
    Qd = sol.y[2 + N_modes :]        # (N_modes, Nt)
    w_beam_c = phi_c @ Q
    delta = ws - w_beam_c
    Fc = np.where(delta > 0.0, k_H * np.maximum(delta, 0.0) ** 1.5, 0.0)

    # Energy audit: Sphere KE + Hertz PE + Beam Modal Energy
    E_sphere = 0.5 * m_s * vs**2
    E_hertz = 0.4 * k_H * np.maximum(delta, 0.0) ** 2.5
    E_beam = 0.5 * np.sum(Qd**2 + (wn[:, None] ** 2) * (Q**2), axis=0)
    E_total = E_sphere + E_hertz + E_beam
    verifier.check_energy_conservation(E_total, tol=1e-6, label="Hertzian Sphere-Beam Impact")

    # Contact metrics & Zener restitution coefficient
    F_max = float(np.max(Fc))
    a_max = float((3.0 * F_max * R_s / (4.0 * E_star)) ** (1.0 / 3.0))
    p0_max = float(3.0 * F_max / (2.0 * np.pi * a_max**2))
    contact_mask = Fc > 1e-3 * F_max
    t_contact = float(np.sum(contact_mask) * (t_eval[1] - t_eval[0]))
    e_zener = float(-vs[-1] / v0)
    wave_energy_frac = float(E_beam[-1] / E_total[0])

    # Reconstruct space-time beam velocity field v_beam(x, t) and compute 2D-FFT f-k dispersion!
    Nx = 200
    x_grid = np.linspace(0.0, L_b, Nx)
    dx_b = float(x_grid[1] - x_grid[0])
    dt_b = float(t_eval[1] - t_eval[0])
    Phi_grid = np.sqrt(2.0 / (rhoA * L_b)) * np.sin(np.outer(x_grid, kn))  # (Nx, N_modes)
    v_xt = Phi_grid @ Qd  # (Nx, Nt)

    k_pos, f_pos, mag_kf = compute_fk_dispersion_2d(v_xt, dx=dx_b, dt=dt_b)

    # Cross-check dominant 2D-FFT dispersion ridge against analytical f = alpha * k^2 / (2*pi)
    f_band_mask = (f_pos >= 1500.0) & (f_pos <= 15000.0)
    sub_mag = mag_kf[:, f_band_mask]
    sub_f = f_pos[f_band_mask]
    peak_k_idx = np.argmax(sub_mag, axis=0)
    peak_strength = np.max(sub_mag, axis=0)
    strong = peak_strength > 0.25 * float(np.max(peak_strength))
    k_meas = k_pos[peak_k_idx[strong]]
    k_theory = np.sqrt(2.0 * np.pi * sub_f[strong] / alpha)
    mean_k_rel_err = float(np.median(np.abs(k_meas - k_theory) / k_theory))
    verifier.check_quantity_match(
        "2D-FFT Flexural Dispersion Ridge vs. Euler-Bernoulli",
        1.0 - mean_k_rel_err,
        1.0,
        rel_tol=0.08,
        unit="(1-err)",
        detail=f"Median wavenumber match error = {mean_k_rel_err*100:.2f}% across 1.5-15 kHz",
    )

    # Plot 2: Hertz Contact Force & Energy Partition + Space-Time Wavefield + 2D-FFT f-k Dispersion!
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.8))

    axes[0].plot(t_eval * 1e3, Fc / 1e3, color="#d62728", lw=1.8, label=f"Hertz $F_c$ (peak {F_max/1e3:.2f} kN)")
    ax0_r = axes[0].twinx()
    ax0_r.plot(t_eval * 1e3, E_sphere / E_total[0] * 100, "--", color="#1f77b4", label="Sphere KE [%]")
    ax0_r.plot(t_eval * 1e3, E_beam / E_total[0] * 100, "-.", color="#2ca02c", label="Beam Wave E [%]")
    axes[0].set_title(f"Hertzian Impact Force & Zener Energy Transfer (e={e_zener:.3f})")
    axes[0].set_xlabel("Time [ms]")
    axes[0].set_ylabel("Contact Force [kN]", color="#d62728")
    ax0_r.set_ylabel("Energy Fraction [%]")
    axes[0].set_xlim(0, 0.8)
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper right", fontsize=8)
    ax0_r.legend(loc="center right", fontsize=8)

    im1 = axes[1].pcolormesh(x_grid * 1e3, t_eval * 1e3, v_xt.T, shading="auto", cmap="seismic", vmin=-1.5, vmax=1.5)
    fig.colorbar(im1, ax=axes[1], label="Beam Velocity $v_w$ [m/s]")
    axes[1].set_title("Flexural Elastic Waves Radiating Along Beam")
    axes[1].set_xlabel("Beam Position x [mm]")
    axes[1].set_ylabel("Time [ms]")

    im2 = axes[2].pcolormesh(k_pos, f_pos / 1e3, 20.0 * np.log10(mag_kf.T + 1e-4), shading="auto", cmap="inferno", vmin=-45, vmax=0)
    k_line = np.linspace(0.0, 140.0, 300)
    f_line_khz = (alpha * k_line**2) / (2.0 * np.pi * 1e3)
    axes[2].plot(k_line, f_line_khz, "c--", lw=1.6, label="Theory: $f = \\frac{1}{2\\pi}\\sqrt{\\frac{EI}{\\rho A}} k^2$")
    fig.colorbar(im2, ax=axes[2], label="2D-FFT [dB]")
    axes[2].set_xlim(0, 130)
    axes[2].set_ylim(0, 22)
    axes[2].set_title("2D-FFT ($k$-$f$) Dispersion Spectrum vs. Theory")
    axes[2].set_xlabel("Wavenumber $k$ [rad/m]")
    axes[2].set_ylabel("Frequency [kHz]")
    axes[2].legend(loc="lower right", fontsize=8)

    fig.tight_layout()
    p_hertz = out_dir / "metal_hertz_beam_dispersion.png"
    fig.savefig(p_hertz, dpi=150)
    plt.close(fig)

    np.savetxt(
        out_dir / "hertz_impact_force.csv",
        np.column_stack([t_eval, Fc, ws, w_beam_c, E_sphere, E_beam, E_total]),
        delimiter=",",
        header="t_s,F_contact_N,w_sphere_m,w_beam_center_m,E_sphere_J,E_beam_J,E_total_J",
        comments="",
    )

    verifier.add_sanity_line(
        f"Part 1B (Steel Ball->Al Beam): F_max={F_max/1e3:.2f} kN, t_c={t_contact*1e6:.0f} us, "
        f"p0={p0_max/1e9:.2f} GPa, Zener e={e_zener:.3f} ({wave_energy_frac*100:.1f}% radiated into flexural waves)"
    )

    return {
        "m_sphere_g": m_s * 1e3,
        "F_max_kn": F_max / 1e3,
        "t_contact_us": t_contact * 1e6,
        "p0_gpa": p0_max / 1e9,
        "e_zener": e_zener,
        "wave_energy_pct": wave_energy_frac * 100.0,
        "plot": str(p_hertz),
    }


def main() -> None:
    out_dir = ROOT / "outputs" / "metal_impact_waves"
    out_dir.mkdir(parents=True, exist_ok=True)
    verifier = WaveVerifier("Two-Metal Impact & Elastic Stress Waves")

    res_a = run_axial_bar_impact(out_dir, verifier)
    res_b = run_hertzian_beam_impact(out_dir, verifier)
    print(verifier.report.summary_text())
    assert verifier.report.passed, "Benchmark 1 (Metal Impact Waves) failed verification!"

    gov_md = r"""
### Part 1A — 1D 축방향 탄성 응력파 (St. Venant & Virieux 엇갈림 격자 FDTD)
$$\rho \frac{\partial^2 u}{\partial t^2} = E \frac{\partial^2 u}{\partial x^2}, \qquad c_i = \sqrt{\frac{E_i}{\rho_i}}, \qquad Z_i = \rho_i c_i A$$
- 충돌 직후 접합면 속도 및 압축응력: $v_{\text{int}} = \frac{Z_1}{Z_1 + Z_2} v_0$, $\sigma_0 = -\frac{Z_1 Z_2}{A(Z_1 + Z_2)} v_0$
- 이종 금속 계면 반사/투과계수: $R_\sigma = \frac{Z_2 - Z_1}{Z_2 + Z_1}$, $T_\sigma = \frac{2 Z_2}{Z_2 + Z_1}$ (에너지 플럭스 보존 $|R_\sigma|^2 + \frac{Z_1}{Z_2}|T_\sigma|^2 = 1$)

### Part 1B — 강철 구체–알루미늄 보 헤르츠 비선형 충돌 & 굽힘파 분산 (Zener 모델)
$$F_c(\delta) = k_H \max(\delta, 0)^{3/2}, \qquad \ddot{q}_n + \omega_n^2 q_n = \phi_n(x_c) F_c(t), \qquad \omega(k) = \sqrt{\frac{EI}{\rho A}}\,k^2$$
"""

    report_path = generate_wave_report(
        title="두 금속 간 충돌 탄성파 해석 (St. Venant 응력파 + 헤르츠 보 충돌)",
        out_dir=out_dir,
        given_summary=(
            "Part 1A: 강철 타격봉($L_1=0.30$ m, $v_0=5.0$ m/s)과 정지한 알루미늄 6061 표적봉($L_2=0.60$ m, 자유단)의 1D 축방향 정면 충돌.\n"
            "Part 1B: 강철 구체($R=15$ mm, $v_0=2.0$ m/s)가 단순지지 알루미늄 보($800\\times 40\\times 10$ mm) 중앙에 충돌하는 비선형 헤르츠 접촉 + 굽힘 탄성파 연성 문제."
        ),
        parameters={
            "Steel (AISI 1045)": "E=207 GPa, rho=7850 kg/m^3, c_bar=5135 m/s",
            "Aluminum (6061-T6)": "E=69 GPa, rho=2700 kg/m^3, c_bar=5055 m/s",
            "Impedance Ratio Z_Al / Z_Steel": f"{res_a['Z_ratio']:.4f}",
            "Part 1A Striker / Target": "L1=0.30 m (v0=5 m/s) -> L2=0.60 m (A=400 mm^2)",
            "Part 1B Sphere / Beam": f"R=15 mm (m={res_b['m_sphere_g']:.1f} g, v0=2 m/s) -> Beam 800x40x10 mm (30 modes)",
        },
        objectives=[
            "강철–알루미늄 충돌 시 초기 압축 응력파 크기·지속시간 및 자유단 인장 반사파(박리 응력) 정량화",
            "강철 구체–보 헤르츠 충돌 시 최대 접촉력 $F_{\\max}$, 접촉시간 $t_c$, 최대 헤르츠 접촉압력 $p_0$ 산출",
            "무감쇠 조건에서도 탄성파 방사로 발생하는 Zener 반발계수 $e$ 및 2D-FFT($k$-$f$) 굽힘파 분산 검증",
        ],
        boundary_and_initial=[
            "Part 1A: 타격봉 좌단 자유($\\sigma=0$), 표적봉 우단 자유($\\sigma=0$), 충돌 계면은 인장 불가 단측 접촉($\\sigma_{\\text{int}} \\le 0$)",
            "Part 1B: 알루미늄 보 양단 단순지지($w=0, w''=0$), 초기 정지 상태의 보 중앙($x_c=0.40$ m)에 구체가 $v_0=2.0$ m/s로 진입",
        ],
        assumptions=[
            "선형 탄성 재료 가정 (소성 항복 및 국부 압흔 잔류변형 미포함; $p_0$로 항복 검토 가능).",
            "Part 1A는 1D 평면파(봉 이론, 포아송 횡관성 무시), Part 1B는 Euler-Bernoulli 굽힘파($N=30$ 모드) 및 준정적 헤르츠 접촉 법칙 적용.",
            "재료 내부 감쇠 $\\eta=0$ 조건에서 순수 탄성파 에너지 전달 및 보존 정합성을 검증함.",
        ],
        governing_equations_md=gov_md,
        verif=verifier.report,
        final_results_table=[
            ("1D 충돌 압축응력 $\\sigma_0$ (FDTD / 이론)", f"{res_a['sigma_sim_mpa']:.2f} / {res_a['sigma0_mpa']:.2f} MPa", "Steel -> Al 임피던스 부정합으로 Steel 단독 대비 완화"),
            ("알루미늄 표적 자유단 최대 인장 반사응력", f"{res_a['max_tensile_al_mpa']:+.2f} MPa", "자유단에서 압축파가 인장파로 반전됨 (박리 검토)"),
            ("계면 응력 반사/투과 계수 ($R_\\sigma, T_\\sigma$)", f"R={res_a['R_sig']:+.3f}, T={res_a['T_sig']:+.3f}", "에너지 플럭스 합 = 1.000000000000"),
            ("헤르츠 최대 접촉력 $F_{\\max}$ / 접촉시간 $t_c$", f"{res_b['F_max_kn']:.2f} kN / {res_b['t_contact_us']:.0f} us", "Explicit FEM 충격 하중 입력 기준값"),
            ("최대 헤르츠 접촉압력 $p_0$", f"{res_b['p0_gpa']:.2f} GPa", "알루미늄 항복강도(~276 MPa) 초과 -> 국부 소성 압흔 발생 예측"),
            ("Zener 반발계수 $e$ / 파동 방사 에너지 비율", f"e={res_b['e_zener']:.3f} / {res_b['wave_energy_pct']:.1f}%", "재료 감쇠 0에서도 운동에너지가 보 굽힘 탄성파로 분산됨"),
        ],
        plot_files=[Path(res_a["plot"]), Path(res_b["plot"])],
        csv_files=[
            ("1D 축방향 충돌 응력 이력", out_dir / "axial_impact_stress.csv"),
            ("헤르츠 접촉력 및 에너지 이력 (FEM 충격 하중 입력용)", out_dir / "hertz_impact_force.csv"),
        ],
    )
    print(f"\nPASS Benchmark 1! Report: {report_path}")


if __name__ == "__main__":
    main()
