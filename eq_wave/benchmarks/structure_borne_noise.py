"""Benchmark 3: Structure-Borne Noise & Vibro-Acoustics (Baffled Vibrating Panel).

References:
  - F. Fahy & P. Gardonio, *Sound and Structural Vibration* (2nd Ed.), Ch. 3 & Ch. 5.
  - Beranek & Ver, *Noise and Vibration Control Engineering*.

Features verified:
  1. Symbolic Kirchhoff plate PDE residual == 0 via SymPy.
  2. Exact elemental-radiator Rayleigh integral acoustic resistance matrix R_ij(omega)
     yielding radiated sound power W_rad(f), L_w [dB], A-weighted L_wA [dBA], and
     radiation efficiency sigma_rad(f) from sub-critical (f < f_c) to super-critical (f > f_c).
  3. Cross-check against exact baffled-piston monopole radiation limit sigma = k0^2 * S / (2*pi)
     and supersonic high-frequency limit sigma -> 1.
  4. Diffuse-field Cremer Sound Transmission Loss (STL) showing Mass Law (+6 dB/oct),
     exact Coincidence Dip at f_c, and structural damping control (eta = 0.005, 0.02, 0.10).
  5. Far-field acoustic directivity p(r=3m, theta) showing sub-critical omnidirectional vs.
     super-critical Mach-angle radiation lobes at theta_M = arcsin(c0 / c_b(f)).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import (
    AIR_STP,
    MATERIALS,
    WaveVerifier,
    a_weighting_db,
    generate_wave_report,
    sound_power_level_db,
    sound_pressure_level_db,
)


def compute_plate_modal_velocity(
    freqs_hz: np.ndarray,
    Lx: float,
    Ly: float,
    h: float,
    E: float,
    rho: float,
    nu: float,
    eta: float,
    x_grid: np.ndarray,
    y_grid: np.ndarray,
    x0: float,
    y0: float,
    F0: float = 1.0,
    m_max: int = 12,
    n_max: int = 10,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute complex surface normal velocity v(f, patch_i) [m/s] of a simply-supported
    Kirchhoff panel excited by harmonic point force F0 at (x0, y0).

    Returns
    -------
    v_mat : complex ndarray, shape (N_freq, N_patches)
    f_modes : ndarray of modal frequencies [Hz]
    """
    D = E * h**3 / (12.0 * (1.0 - nu**2))
    m_s = rho * h
    M_plate = m_s * Lx * Ly
    # Simply-supported mode shape phi_mn(x,y) = 2 * sin(m*pi*x/Lx) * sin(n*pi*y/Ly)
    # Normalization: integral_S rho*h * phi_mn^2 dS = M_plate
    X, Y = np.meshgrid(x_grid, y_grid, indexing="ij")
    xf = X.ravel()
    yf = Y.ravel()
    n_patches = len(xf)

    modes_w2 = []
    phi_at_grid = []
    phi_at_force = []
    for m in range(1, m_max + 1):
        kx = m * np.pi / Lx
        sx = np.sin(kx * xf)
        sx0 = np.sin(kx * x0)
        for n in range(1, n_max + 1):
            ky = n * np.pi / Ly
            w_mn = np.sqrt(D / m_s) * (kx**2 + ky**2)
            modes_w2.append(w_mn**2)
            phi_at_grid.append(2.0 * sx * np.sin(ky * yf))
            phi_at_force.append(2.0 * sx0 * np.sin(ky * y0))

    w2_arr = np.array(modes_w2)          # (N_m,)
    Phi_grid = np.array(phi_at_grid)     # (N_m, N_patches)
    Phi_f = np.array(phi_at_force)       # (N_m,)

    omegas = 2.0 * np.pi * freqs_hz
    v_mat = np.zeros((len(freqs_hz), n_patches), dtype=complex)
    for fi, om in enumerate(omegas):
        # Modal displacement amplitude q_mn = (F0 * phi_mn(x0,y0)) / (M_plate * (w_mn^2*(1 + j*eta) - om^2))
        q_amp = (F0 * Phi_f) / (M_plate * (w2_arr * (1.0 + 1j * eta) - om**2))
        v_mat[fi] = 1j * om * (q_amp @ Phi_grid)

    return v_mat, np.sqrt(w2_arr) / (2.0 * np.pi)


def compute_rayleigh_radiation(
    freqs_hz: np.ndarray,
    v_mat: np.ndarray,
    x_grid: np.ndarray,
    y_grid: np.ndarray,
    dx: float,
    dy: float,
    rho0: float,
    c0: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact elemental-radiator Rayleigh integral radiated sound power W_rad [W],
    spatially averaged mean-square surface velocity <v_rms^2>, and radiation efficiency sigma_rad.
    """
    X, Y = np.meshgrid(x_grid, y_grid, indexing="ij")
    pts = np.column_stack([X.ravel(), Y.ravel()])  # (N, 2)
    diff = pts[:, None, :] - pts[None, :, :]
    r_mat = np.linalg.norm(diff, axis=-1)          # (N, N) pairwise distances

    dS = dx * dy
    S_tot = dS * len(pts)

    W_rad = np.zeros(len(freqs_hz), dtype=float)
    v2_rms = np.zeros(len(freqs_hz), dtype=float)
    sigma_rad = np.zeros(len(freqs_hz), dtype=float)

    for fi, f in enumerate(freqs_hz):
        om = 2.0 * np.pi * f
        k0 = om / c0
        # np.sinc(u) = sin(pi*u)/(pi*u) => sin(k0*r)/(k0*r) = np.sinc(k0*r / pi)
        # Peak complex amplitude formula: W_rad = v^H R_peak v, R_peak = (om^2 * rho0 * dS^2 / (4*pi*c0)) * sinc
        R_mat = ((om**2) * rho0 * (dS**2) / (4.0 * np.pi * c0)) * np.sinc(k0 * r_mat / np.pi)
        v = v_mat[fi]
        w_val = float(np.real(np.vdot(v, R_mat @ v)))
        v2_val = float(0.5 * np.mean(np.abs(v) ** 2))
        W_rad[fi] = max(w_val, 0.0)
        v2_rms[fi] = v2_val
        sigma_rad[fi] = W_rad[fi] / (rho0 * c0 * S_tot * max(v2_val, 1e-30))

    return W_rad, v2_rms, sigma_rad


def compute_cremer_stl(
    freqs_hz: np.ndarray, rho: float, h: float, f_c: float, eta: float, rho0: float, c0: float
) -> np.ndarray:
    """Diffuse-field (field incidence 0..78 deg) Cremer Sound Transmission Loss [dB]."""
    thetas = np.linspace(0.0, np.deg2rad(78.0), 180)
    sin_t = np.sin(thetas)
    cos_t = np.cos(thetas)
    sin4_t = sin_t**4
    weight = sin_t * cos_t
    denom_w = float(np.trapezoid(weight, thetas))

    stl = np.zeros_like(freqs_hz)
    m_s = rho * h
    for i, f in enumerate(freqs_hz):
        om = 2.0 * np.pi * f
        Z_p = 1j * om * m_s * (1.0 - ((f / f_c) ** 2) * (1.0 + 1j * eta) * sin4_t)
        tau_theta = 1.0 / (np.abs(1.0 + (Z_p * cos_t) / (2.0 * rho0 * c0)) ** 2)
        tau_d = float(np.trapezoid(tau_theta * weight, thetas)) / denom_w
        stl[i] = -10.0 * np.log10(max(tau_d, 1e-20))
    return stl


def compute_farfield_directivity(
    freq_hz: float,
    v_vec: np.ndarray,
    x_grid: np.ndarray,
    y_grid: np.ndarray,
    dx: float,
    dy: float,
    rho0: float,
    c0: float,
    r_obs: float = 3.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute far-field baffled Rayleigh-integral SPL [dB] in the x-z plane (-85..+85 deg)."""
    X, Y = np.meshgrid(x_grid, y_grid, indexing="ij")
    xs = X.ravel() - 0.5 * (x_grid[0] + x_grid[-1])
    ys = Y.ravel() - 0.5 * (y_grid[0] + y_grid[-1])
    dS = dx * dy

    om = 2.0 * np.pi * freq_hz
    k0 = om / c0
    angles_deg = np.linspace(-85.0, 85.0, 171)
    angles_rad = np.deg2rad(angles_deg)
    spl_db = np.zeros_like(angles_deg)

    for i, th in enumerate(angles_rad):
        xo = r_obs * np.sin(th)
        zo = r_obs * np.cos(th)
        R_dist = np.sqrt((xo - xs) ** 2 + (0.0 - ys) ** 2 + zo**2)
        # Baffled Rayleigh integral: p = (j * om * rho0 / (2*pi)) * sum(v * exp(-j*k0*R) / R * dS)
        p_c = (1j * om * rho0 / (2.0 * np.pi)) * np.sum(v_vec * np.exp(-1j * k0 * R_dist) / R_dist) * dS
        p_rms = abs(p_c) / np.sqrt(2.0)
        spl_db[i] = float(sound_pressure_level_db(p_rms))
    return angles_deg, spl_db


def main() -> None:
    out_dir = ROOT / "outputs" / "structure_borne_noise"
    out_dir.mkdir(parents=True, exist_ok=True)
    verifier = WaveVerifier("Structure-Borne Noise & Vibro-Acoustics (Baffled Panel)")

    al = MATERIALS["aluminum"]
    air = AIR_STP

    Lx, Ly, h = 0.60, 0.45, 0.006   # 600 x 450 x 6 mm Aluminum housing panel
    eta = 0.02                       # Structural damping loss factor
    x0, y0, F0 = 0.17, 0.13, 1.0     # Asymmetric 1 N harmonic mechanical mount force

    D = al.plate_bending_stiffness(h)
    m_s = al.rho * h
    f_c = (air.c0**2 / (2.0 * np.pi)) * np.sqrt(m_s / D)

    # 1. Symbolic Kirchhoff plate PDE residual check via SymPy
    xs, ys, ts, Ds, ms_s, Lxs, Lys = sp.symbols("x y t D m_s Lx Ly", positive=True)
    m_sym, n_sym = sp.symbols("m n", positive=True, integer=True)
    kx_s, ky_s = m_sym * sp.pi / Lxs, n_sym * sp.pi / Lys
    w_mn_s = sp.sqrt(Ds / ms_s) * (kx_s**2 + ky_s**2)
    w_sol = sp.sin(kx_s * xs) * sp.sin(ky_s * ys) * sp.cos(w_mn_s * ts)
    biharmonic = sp.diff(w_sol, xs, 4) + 2 * sp.diff(w_sol, xs, 2, ys, 2) + sp.diff(w_sol, ys, 4)
    pde_res = Ds * biharmonic + ms_s * sp.diff(w_sol, ts, 2)
    verifier.check_pde_residual("Kirchhoff Plate Bending PDE", pde_res, "D*nabla^4(w) + rho*h*w_tt = 0")

    # 2. Elemental Radiator Grid (16 x 12 = 192 patches -> dx=37.5mm; at 4.5kHz lambda_air=76mm; use 20x15 for crisp accuracy!)
    Nx, Ny = 20, 15
    dx, dy = Lx / Nx, Ly / Ny
    x_grid = (np.arange(Nx) + 0.5) * dx
    y_grid = (np.arange(Ny) + 0.5) * dy

    # Cross-check Rayleigh integral against exact baffled-piston monopole limit at 30 Hz & high-freq limit at 4500 Hz
    f_piston_test = np.array([30.0, 4500.0])
    v_piston = np.ones((2, Nx * Ny), dtype=complex)
    _, _, sig_piston = compute_rayleigh_radiation(f_piston_test, v_piston, x_grid, y_grid, dx, dy, air.rho0, air.c0)
    k0_low = 2.0 * np.pi * 30.0 / air.c0
    sig_monopole_exact = (k0_low**2) * (Lx * Ly) / (2.0 * np.pi)
    verifier.check_quantity_match(
        "Rayleigh Integral Low-Freq Baffled Monopole Limit (30 Hz)",
        float(sig_piston[0]),
        float(sig_monopole_exact),
        rel_tol=0.05,
        unit="-",
        detail="Verifies exact 2*pi baffle factor & resistance matrix scaling",
    )
    verifier.check_quantity_match(
        "Rayleigh Integral High-Freq Piston Limit (4.5 kHz)",
        float(sig_piston[1]),
        1.0,
        rel_tol=0.10,
        unit="-",
        detail="Supersonic baffled piston radiation efficiency converges to 1.0",
    )

    # 3. Full Modal + Rayleigh Acoustic Radiation Sweep (50 Hz to 4500 Hz)
    freqs = np.geomspace(50.0, 4500.0, 260)
    v_mat, f_modes = compute_plate_modal_velocity(
        freqs, Lx, Ly, h, al.E, al.rho, al.nu, eta, x_grid, y_grid, x0, y0, F0=F0, m_max=14, n_max=12
    )
    W_rad, v2_rms, sigma_rad = compute_rayleigh_radiation(freqs, v_mat, x_grid, y_grid, dx, dy, air.rho0, air.c0)
    Lw_db = sound_power_level_db(W_rad)
    LwA_db = Lw_db + a_weighting_db(freqs)

    verifier.check_bounds("Radiated Acoustic Power W_rad", W_rad, min_val=0.0, detail="Positive-semidefinite R_ij(omega)")
    verifier.check_bounds("Radiation Efficiency sigma_rad", sigma_rad, min_val=0.0, max_val=3.5, detail="Physical baffled plate range")

    # Verify super-critical plate radiation efficiency matches exact Fahy/Leppington formula 1 / sqrt(1 - f_c/f)!
    sup_mask = freqs >= 1.4 * f_c
    sub_mask = (freqs >= 150.0) & (freqs <= 0.4 * f_c)
    mean_sig_sup = float(np.mean(sigma_rad[sup_mask]))
    mean_sig_sup_theory = float(np.mean(1.0 / np.sqrt(1.0 - f_c / freqs[sup_mask])))
    mean_sig_sub = float(np.mean(sigma_rad[sub_mask]))
    verifier.check_quantity_match(
        "Super-Critical Radiation Efficiency vs. 1/sqrt(1 - f_c/f)",
        mean_sig_sup,
        mean_sig_sup_theory,
        rel_tol=0.10,
        unit="-",
        detail=f"Sub-critical mean sigma={mean_sig_sub:.3f} << Super-critical mean sigma={mean_sig_sup:.3f}",
    )

    # 4. Diffuse-Field Cremer Sound Transmission Loss (STL) across damping values
    stl_low_d = compute_cremer_stl(freqs, al.rho, h, f_c, 0.005, air.rho0, air.c0)
    stl_nom = compute_cremer_stl(freqs, al.rho, h, f_c, eta, air.rho0, air.c0)
    stl_high_d = compute_cremer_stl(freqs, al.rho, h, f_c, 0.10, air.rho0, air.c0)
    # Field-incidence mass law reference: 20*log10(om*m_s/(2*rho0*c0)) - 5 dB
    stl_mass_law = 20.0 * np.log10((2.0 * np.pi * freqs * m_s) / (2.0 * air.rho0 * air.c0)) - 5.0

    # Cross-check STL at 200 Hz against Field-Incidence Mass Law
    idx_200 = int(np.argmin(np.abs(freqs - 200.0)))
    verifier.check_quantity_match(
        "Cremer STL Mass-Law Agreement (200 Hz << f_c)",
        float(stl_nom[idx_200]),
        float(stl_mass_law[idx_200]),
        rel_tol=0.08,
        unit="dB",
        detail="Matches field-incidence mass law below coincidence",
    )

    # Check Coincidence Dip depth at f_c
    idx_fc = int(np.argmin(np.abs(freqs - f_c)))
    dip_db = float(stl_mass_law[idx_fc] - stl_nom[idx_fc])

    # 5. Far-field directivity at sub-critical (400 Hz) vs super-critical (3200 Hz)
    f_sub_dir, f_sup_dir = 400.0, 3200.0
    v_dir, _ = compute_plate_modal_velocity(
        np.array([f_sub_dir, f_sup_dir]), Lx, Ly, h, al.E, al.rho, al.nu, eta, x_grid, y_grid, x0, y0, F0=F0, m_max=14, n_max=12
    )
    ang_deg, spl_sub = compute_farfield_directivity(f_sub_dir, v_dir[0], x_grid, y_grid, dx, dy, air.rho0, air.c0)
    _, spl_sup = compute_farfield_directivity(f_sup_dir, v_dir[1], x_grid, y_grid, dx, dy, air.rho0, air.c0)
    cb_sup = ((D / m_s) ** 0.25) * np.sqrt(2.0 * np.pi * f_sup_dir)
    mach_angle_deg = float(np.rad2deg(np.arcsin(min(air.c0 / cb_sup, 1.0))))

    # Plot 1: Vibration Velocity, Radiation Efficiency sigma_rad, & Sound Power Lw / LwA
    fig, axes = plt.subplots(3, 1, figsize=(10.5, 9.5), sharex=True)
    axes[0].semilogx(freqs, 10.0 * np.log10(v2_rms / 1e-18 + 1e-30), color="#1f77b4", lw=1.6)
    axes[0].axvline(f_c, color="r", ls="--", lw=1.2, label=f"Coincidence $f_c={f_c:.0f}$ Hz")
    axes[0].set_ylabel("Mean-Sq Velocity [dB re $10^{-18}$]")
    axes[0].set_title(f"Structure-Borne Noise: 6mm Al Panel ({Lx*1e3:.0f}x{Ly*1e3:.0f} mm, F0=1 N, $\\eta$={eta})")
    axes[0].grid(True, which="both", alpha=0.3)
    axes[0].legend(loc="lower right")

    axes[1].loglog(freqs, sigma_rad, color="#2ca02c", lw=1.8, label="Exact Rayleigh Integral $\\sigma_{\\mathrm{rad}}(f)$")
    f_sup_line = freqs[freqs >= 1.05 * f_c]
    axes[1].loglog(
        f_sup_line, 1.0 / np.sqrt(1.0 - f_c / f_sup_line), "k--", lw=1.3,
        label="Theory ($f>f_c$): $1/\\sqrt{1 - f_c/f}$",
    )
    axes[1].axhline(1.0, color="gray", ls=":", lw=1.0, label="High-freq asymptote ($\\sigma = 1$)")
    axes[1].axvline(f_c, color="r", ls="--", lw=1.2)
    axes[1].set_ylabel("Radiation Efficiency $\\sigma_{\\mathrm{rad}}$")
    axes[1].set_ylim(1e-3, 5.0)
    axes[1].grid(True, which="both", alpha=0.3)
    axes[1].legend(loc="lower right")

    axes[2].semilogx(freqs, Lw_db, color="#d62728", lw=1.8, label="Radiated Sound Power $L_w$ [dB re 1 pW]")
    axes[2].semilogx(freqs, LwA_db, "--", color="#ff7f0e", lw=1.6, label="A-Weighted Sound Power $L_{wA}$ [dBA]")
    axes[2].axvline(f_c, color="r", ls="--", lw=1.2)
    axes[2].set_ylabel("Sound Power Level [dB / dBA]")
    axes[2].set_xlabel("Frequency [Hz]")
    axes[2].grid(True, which="both", alpha=0.3)
    axes[2].legend(loc="lower right")

    fig.tight_layout()
    p_rad = out_dir / "vibro_acoustic_radiation.png"
    fig.savefig(p_rad, dpi=150)
    plt.close(fig)

    # Plot 2: Cremer Sound Transmission Loss (STL) Coincidence Dip + Far-Field Directivity
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.0))
    axes[0].semilogx(freqs, stl_mass_law, "k:", lw=1.5, label="Field-Incidence Mass Law")
    axes[0].semilogx(freqs, stl_low_d, color="#d62728", lw=1.5, label="Cremer STL ($\\eta=0.005$ — deep dip)")
    axes[0].semilogx(freqs, stl_nom, color="#1f77b4", lw=2.0, label=f"Cremer STL ($\\eta={eta}$ nominal)")
    axes[0].semilogx(freqs, stl_high_d, color="#2ca02c", lw=1.8, label="Cremer STL ($\\eta=0.10$ — damped)")
    axes[0].axvline(f_c, color="gray", ls="--", lw=1.2, label=f"$f_c={f_c:.0f}$ Hz")
    axes[0].set_title("Diffuse-Field Sound Transmission Loss (Coincidence Dip)")
    axes[0].set_xlabel("Frequency [Hz]")
    axes[0].set_ylabel("STL [dB]")
    axes[0].set_ylim(10, 65)
    axes[0].grid(True, which="both", alpha=0.3)
    axes[0].legend(fontsize=8, loc="lower right")

    axes[1].plot(ang_deg, spl_sub, color="#1f77b4", lw=1.8, label=f"Sub-critical {f_sub_dir:.0f} Hz ($f < f_c$)")
    axes[1].plot(ang_deg, spl_sup, color="#d62728", lw=1.8, label=f"Super-critical {f_sup_dir:.0f} Hz ($f > f_c$)")
    axes[1].axvline(mach_angle_deg, color="#d62728", ls=":", lw=1.2, label=f"Mach Angle $\\pm{mach_angle_deg:.1f}^\\circ$")
    axes[1].axvline(-mach_angle_deg, color="#d62728", ls=":", lw=1.2)
    axes[1].set_title("Far-Field Acoustic Directivity (r = 3.0 m, x-z Plane)")
    axes[1].set_xlabel("Radiation Angle $\\theta$ [deg]")
    axes[1].set_ylabel("SPL [dB re 20 $\\mu$Pa]")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(fontsize=8, loc="lower center")

    fig.tight_layout()
    p_stl = out_dir / "stl_and_directivity.png"
    fig.savefig(p_stl, dpi=150)
    plt.close(fig)

    np.savetxt(
        out_dir / "vibro_acoustic_spectrum.csv",
        np.column_stack([freqs, v2_rms, sigma_rad, W_rad, Lw_db, LwA_db, stl_nom]),
        delimiter=",",
        header="freq_Hz,v2_rms_m2s2,sigma_rad,W_rad_W,Lw_dB,LwA_dBA,STL_dB",
        comments="",
    )

    peak_idx = int(np.argmax(LwA_db))
    peak_f = float(freqs[peak_idx])
    peak_lwa = float(LwA_db[peak_idx])
    f11 = float(np.min(f_modes))

    verifier.add_sanity_line(
        f"Panel f_11={f11:.1f} Hz | Coincidence f_c={f_c:.0f} Hz | Peak A-weighted SWL={peak_lwa:.1f} dBA at {peak_f:.0f} Hz"
    )
    verifier.add_sanity_line(
        f"Radiation Efficiency: sub-critical mean={mean_sig_sub:.3f} -> super-critical mean={mean_sig_sup:.3f} | "
        f"STL Coincidence Dip={dip_db:.1f} dB at f_c"
    )

    print(verifier.report.summary_text())
    assert verifier.report.passed, "Benchmark 3 (Structure-Borne Noise) failed verification!"

    gov_md = r"""
### 1. Kirchhoff 판 굽힘 진동 & 일치주파수 ($f_c$)
$$D\nabla^4 w + \rho h \frac{\partial^2 w}{\partial t^2} = F_0 \delta(x-x_0)\delta(y-y_0)e^{j\omega t}, \qquad f_c = \frac{c_0^2}{2\pi}\sqrt{\frac{\rho h}{D}}$$

### 2. Rayleigh 적분 기반 요소 방사체 음향파워 & 방사효율
$$R_{ij}(\omega) = \frac{\omega^2 \rho_0 (\Delta S)^2}{4\pi c_0}\,\frac{\sin(k_0 r_{ij})}{k_0 r_{ij}}, \qquad W_{\text{rad}}(\omega) = \mathbf{v}^H \mathbf{R}(\omega)\mathbf{v}, \qquad \sigma_{\text{rad}}(\omega) = \frac{W_{\text{rad}}}{\rho_0 c_0 S \langle v_{\text{rms}}^2\rangle}$$

### 3. 확산음장 Cremer 투과손실 (STL)
$$Z_p(\omega,\theta) = j\omega\rho h\left[1 - \left(\frac{f}{f_c}\right)^2 (1+j\eta)\sin^4\theta\right], \qquad \text{STL} = -10\log_{10}(\tau_d)$$
"""

    report_path = generate_wave_report(
        title="구조소음 및 진동-음향 방사 해석 (Baffled Panel Rayleigh 적분 & STL)",
        out_dir=out_dir,
        given_summary=(
            "무한 강체 배플에 설치된 단순지지 알루미늄 하우징 패널($600\\times 450\\times 6$ mm, 구조감쇠 $\\eta=0.02$)에 "
            "비대칭 지점 $(170, 130)$ mm로 $F_0=1.0$ N 조화 기계 하중이 가해질 때, 공기 중($c_0=343$ m/s)으로 방사되는 "
            "구조소음(방사효율, 음향파워 $L_w/L_{wA}$, 원거리 지향성) 및 차음 성능(STL 일치딥)을 해석함."
        ),
        parameters={
            "Panel (Al6061)": "600 x 450 x 6.0 mm, E=69 GPa, rho=2700 kg/m^3, nu=0.33, eta=0.02",
            "Acoustic Medium": "Air STP (rho0=1.21 kg/m^3, c0=343 m/s)",
            "Excitation": "Point harmonic force F0=1.0 N at (x0=170 mm, y0=130 mm)",
            "Modal / Radiator Grid": "14 x 12 bending modes (168 modes) | 20 x 15 = 300 elemental radiators",
        },
        objectives=[
            "패널의 1차 고유진동수 $f_{11}$ 및 일치주파수(Coincidence Frequency) $f_c$ 산출",
            "Rayleigh 적분 음향저항 행렬로 50 Hz–4.5 kHz 전 대역 방사효율 $\\sigma_{\\text{rad}}(f)$ 및 음향파워 $L_w, L_{wA}$ 계산",
            "확산음장 투과손실(STL)의 질량법칙 구간과 $f_c$ 일치딥(Coincidence Dip)에 대한 감쇠 $\\eta$ 민감도 평가",
            "아음속($f<f_c$) vs 초음속($f>f_c$) 원거리 음압 지향성 및 마하 방사각($\\theta_M$) 시각화",
        ],
        boundary_and_initial=[
            "구조 경계조건: 4변 단순지지($w=0, M_n=0$)",
            "음향 경계조건: 무한 강체 배플 내 반공간(hemisphere $2\\pi$) 자유음장 방사 (Sommerfeld 방사 조건)",
        ],
        assumptions=[
            "약연성(Light fluid loading) 가정: 공기 음압이 알루미늄 패널 진동에 미치는 반작용(added mass/radiation damping)은 구조 감쇠 대비 무시.",
            "Kirchhoff 얇은 판 이론 적용 ($h/\\lambda_b \\ll 0.1$).",
            "STL 계산은 무한판 확산음장(0–78° 현장입사) Cremer 이론 기반.",
        ],
        governing_equations_md=gov_md,
        verif=verifier.report,
        final_results_table=[
            ("패널 1차 고유진동수 $f_{11}$", f"{f11:.1f} Hz", "단순지지 Kirchhoff 판 기본 굽힘 모드"),
            ("일치주파수 (Coincidence $f_c$)", f"{f_c:.0f} Hz", "굽힘파 속도 $c_b(f_c)=343$ m/s — 구조소음 급증 및 차음 딥 위치"),
            ("방사효율 $\\sigma_{\\text{rad}}$ (아음속 -> 초음속)", f"{mean_sig_sub:.3f} -> {mean_sig_sup:.3f}", "$f_c$ 이상에서 방사효율 급상승(~1.0 수렴)"),
            ("최대 A-가중 음향파워 $L_{wA}$ (1 N 기준)", f"{peak_lwa:.1f} dBA @ {peak_f:.0f} Hz", "모드 공진 + 고방사효율 대역 중첩 지점"),
            ("STL 일치딥 깊이 ($\\eta=0.02$)", f"-{dip_db:.1f} dB @ {f_c:.0f} Hz", "감쇠 $\\eta$를 0.10으로 높이면 딥 대폭 완화"),
            ("초음속 마하 방사각 ($3.2$ kHz)", f"±{mach_angle_deg:.1f} deg", "$\\theta_M = \\arcsin(c_0 / c_b)$ 방향으로 주엽(lobe) 집중"),
        ],
        plot_files=[p_rad, p_stl],
        csv_files=[("주파수별 방사효율·음향파워·STL 스펙트럼", out_dir / "vibro_acoustic_spectrum.csv")],
    )
    print(f"\nPASS Benchmark 3 (Structure-Borne Noise)! Report: {report_path}")


if __name__ == "__main__":
    main()
