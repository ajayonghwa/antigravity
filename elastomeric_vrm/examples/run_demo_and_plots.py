"""Generate end-to-end verification & fitting plots for the 3D VRM-MSEM elastomeric isolator.

Run with:
    MPLCONFIGDIR=/tmp/mpl PYTHONPATH=/Users/yonghwaheo/Documents/antigravity \
        /opt/homebrew/bin/python3 elastomeric_vrm/examples/run_demo_and_plots.py
"""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from elastomeric_vrm.config import (
    HorizontalShearParams,
    Isolator3DParams,
    VerticalAsymmetricParams,
)
from elastomeric_vrm.src.apdl_export import save_workbench_snippet
from elastomeric_vrm.src.fitter import (
    fit_horizontal_msem,
    fit_vertical_asymmetric_vrm,
)
from elastomeric_vrm.src.msem_2d import HorizontalMSEM2D
from elastomeric_vrm.src.vrm_1d import asymmetric_vrm_history


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    rng = np.random.default_rng(2026)

    # 1. Ground-truth rubber isolator parameters (mm-tonne-s-N-MPa)
    true_h = HorizontalShearParams(
        kh_b=850.0,
        fh_0=18000.0,
        alpha_h=0.12,
        beta1_h=1200.0,
        beta2_h=0.025,
        n_springs=12,
    )
    true_v = VerticalAsymmetricParams(
        kv_bt=4000.0,
        kv_bc=35000.0,
        gamma_s=1.2,
        u_s=0.3,
        fv_0t=2500.0,
        fv_0c=12000.0,
        alpha_vp=0.45,
        alpha_vm=0.65,
        beta1_vt=300.0,
        beta2_vt=0.15,
        beta1_vc=4500.0,
        beta2_vc=0.22,
    )

    # 2. Generate noisy synthetic experimental cyclic tests & fit
    t_h = np.linspace(0.0, 6.0 * math.pi, 240)
    amp_h = np.where(t_h < 2.0 * math.pi, 35.0, np.where(t_h < 4.0 * math.pi, 70.0, 105.0))
    ux_exp = amp_h * np.sin(t_h)
    fx_clean = HorizontalMSEM2D(true_h).run_history(ux_exp)[0][:, 0]
    fx_exp = fx_clean + rng.normal(0.0, 0.01 * np.max(np.abs(fx_clean)), size=ux_exp.shape)

    t_v = np.linspace(0.0, 4.0 * math.pi, 200)
    amp_v = np.where(t_v < 2.0 * math.pi, 3.0, 6.0)
    uz_exp = amp_v * np.sin(t_v)
    fz_clean, _ = asymmetric_vrm_history(uz_exp, true_v)
    noise_scale_v = np.where(
        uz_exp >= 0.0, 0.012 * np.max(fz_clean), 0.012 * abs(np.min(fz_clean))
    )
    fz_exp = fz_clean + rng.normal(0.0, noise_scale_v)

    print("Fitting horizontal MSEM shear model...")
    h_fit = fit_horizontal_msem(ux_exp, fx_exp, n_springs=12, maxiter_de=50, popsize_de=10, seed=42)
    print(f"  Horizontal NRMSE = {h_fit.diagnostics.nrmse_pct:.3f}%, R2 = {h_fit.diagnostics.r2:.5f}, "
          f"Energy err = {h_fit.diagnostics.energy_err_pct:.2f}%")

    print("Fitting vertical asymmetric VRM tension/compression model...")
    v_fit = fit_vertical_asymmetric_vrm(uz_exp, fz_exp, maxiter_de=60, popsize_de=10, seed=42)
    print(f"  Vertical   NRMSE = {v_fit.diagnostics.nrmse_pct:.3f}%, R2 = {v_fit.diagnostics.r2:.5f}, "
          f"Energy err = {v_fit.diagnostics.energy_err_pct:.2f}%")

    fitted_3d = Isolator3DParams(horizontal=h_fit.params, vertical=v_fit.params)
    snippet_path = save_workbench_snippet(
        fitted_3d, out_dir / "fitted_workbench_snippet.inp", target_cm_name="CM_ISOLATORS"
    )
    print(f"Exported APDL snippet -> {snippet_path}")

    # 3. Biaxial figure-8 orbit demonstration with fitted MSEM
    t_bi = np.linspace(0.0, 4.0 * math.pi, 400)
    ux_bi = 80.0 * np.sin(t_bi)
    uy_bi = 80.0 * np.sin(2.0 * t_bi)
    f_bi, _ = HorizontalMSEM2D(h_fit.params).run_history(ux_bi, uy_bi)

    # Also compare circular orbit force envelope (coupled MSEM vs uncoupled 1D)
    t_c = np.linspace(0.0, 4.0 * math.pi, 360)
    ux_c = 70.0 * np.cos(t_c)
    uy_c = 70.0 * np.sin(t_c)
    f_c, _ = HorizontalMSEM2D(h_fit.params).run_history(ux_c, uy_c)

    # 4. Plot 3-panel engineering verification figure
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.8), dpi=160)

    # Panel A: Vertical Asymmetric Tension/Compression
    ax = axes[0]
    ax.scatter(uz_exp, fz_exp / 1e3, s=10, alpha=0.45, color="#4C78A8", label="Noisy Test Data")
    ax.plot(uz_exp, v_fit.f_pred / 1e3, color="#E45756", lw=1.8, label="Fitted Asymmetric VRM")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title(
        f"Vertical Z: Asymmetric Tension/Comp\n"
        f"NRMSE={v_fit.diagnostics.nrmse_pct:.2f}%, R²={v_fit.diagnostics.r2:.4f}",
        fontsize=10.5,
    )
    ax.set_xlabel("Vertical Displacement $u_z$ (mm)  [+Tension / -Comp]")
    ax.set_ylabel("Vertical Force $F_z$ (kN)")
    ax.legend(fontsize=8.5, loc="upper left")
    ax.grid(True, alpha=0.3)

    # Panel B: Horizontal Cyclic Shear
    ax = axes[1]
    ax.scatter(ux_exp, fx_exp / 1e3, s=10, alpha=0.45, color="#4C78A8", label="Noisy Shear Test")
    ax.plot(ux_exp, h_fit.f_pred / 1e3, color="#F58518", lw=1.8, label="Fitted MSEM (N=12)")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title(
        f"Horizontal Shear: S-Hardening MSEM\n"
        f"NRMSE={h_fit.diagnostics.nrmse_pct:.2f}%, R²={h_fit.diagnostics.r2:.4f}",
        fontsize=10.5,
    )
    ax.set_xlabel("Shear Displacement $u_x$ (mm)")
    ax.set_ylabel("Shear Force $F_x$ (kN)")
    ax.legend(fontsize=8.5, loc="upper left")
    ax.grid(True, alpha=0.3)

    # Panel C: Biaxial Coupled Force Orbits (Figure-8 + Circular)
    ax = axes[2]
    ax.plot(f_bi[:, 0] / 1e3, f_bi[:, 1] / 1e3, color="#54A24B", lw=1.6, label="Figure-8 Orbit (80 mm)")
    ax.plot(f_c[:, 0] / 1e3, f_c[:, 1] / 1e3, color="#B279A2", lw=1.6, ls="--", label="Circular Orbit (R=70 mm)")
    ax.set_aspect("equal", adjustable="box")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title("Horizontal 2D Biaxial Coupled Orbits\n($F_x$ vs $F_y$, Isotropic MSEM)", fontsize=10.5)
    ax.set_xlabel("Shear Force $F_x$ (kN)")
    ax.set_ylabel("Shear Force $F_y$ (kN)")
    ax.legend(fontsize=8.5, loc="upper right")
    ax.grid(True, alpha=0.3)

    fig.tight_layout()
    plot_path = out_dir / "verification_plots.png"
    fig.savefig(plot_path)
    plt.close(fig)
    print(f"Saved verification plots -> {plot_path}")


if __name__ == "__main__":
    main()
