"""Parametric 2D cross-section drawings & engineering dashboards (Matplotlib, offline).

Visualizes:
  1. True-scale axisymmetric cross-section of the tapered mandrel & deformable tube,
     updating dynamically with all dimensions and optional deformed stroke state.
  2. Quasi-static characteristics dashboard (F-x curve, alpha trade-off, safety factors).
  3. Dynamic shock response dashboard (base vs mass G, stroke, hysteresis, energy audit).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle
import numpy as np

from crash_pad.core.dynamics import DynamicResult
from crash_pad.core.expansion_tube import ExpansionTubeAbsorber


def _mm(val_m: float) -> float:
    return val_m * 1e3


def plot_cross_section(
    absorber: ExpansionTubeAbsorber,
    stroke: float = 0.0,
    ax: Optional[plt.Axes] = None,
    title: Optional[str] = None,
) -> plt.Axes:
    """Draw a true-proportion 2D axisymmetric cross-section of the expansion crash pad.

    Coordinate convention (in mm):
      - Fixed deformable tube rear flange sits at x = L_tube.
      - Tube initial front tip sits at x = 0.
      - Tapered mandrel advances from left (-x) into the tube (+x) by `stroke`.
        At stroke = 0, the cone start (r = r_i0) touches x = 0.
        At stroke = s > 0, the mandrel shifts right by s, expanding the tube wall
        along x in [0, s].
    """
    if ax is None:
        _, ax = plt.subplots(figsize=(9, 4.2))

    p = absorber.params
    chars = absorber.characteristics()

    r_i0 = _mm(p.r_i0)
    r_o0 = _mm(p.r_o0)
    t0 = _mm(p.thickness)
    r_m = _mm(p.r_m)
    t1 = _mm(chars.t1)
    L_cone = _mm(p.cone_length)
    L_stroke = _mm(p.stroke_length)
    L_tube = _mm(p.effective_tube_length)
    s = max(0.0, min(_mm(stroke), L_tube * 0.98))

    # --- 1. Mandrel geometry (shifted right by stroke s) ---
    nose_len = max(12.0, 0.25 * r_i0)
    body_len = max(L_stroke + 25.0, 60.0)
    flange_w = max(12.0, 0.08 * L_tube)
    flange_r = max(r_m + t1 + 18.0, 1.45 * r_o0)
    r_nose = 0.94 * r_i0

    x_cone_tip = s                  # where r = r_i0
    x_cone_end = s - L_cone         # where r = r_m
    x_body_end = x_cone_end - body_len
    x_nose_end = x_cone_tip + nose_len

    mandrel_pts = [
        (x_body_end, -r_m),
        (x_cone_end, -r_m),
        (x_cone_tip, -r_i0),
        (x_nose_end, -r_nose),
        (x_nose_end, +r_nose),
        (x_cone_tip, +r_i0),
        (x_cone_end, +r_m),
        (x_body_end, +r_m),
    ]
    ax.add_patch(
        Polygon(
            mandrel_pts,
            closed=True,
            facecolor="#94a3b8",
            edgecolor="#1e293b",
            linewidth=1.4,
            hatch="///",
            alpha=0.85,
            label="Rigid Tapered Mandrel",
            zorder=3,
        )
    )
    # Mandrel backing plate
    ax.add_patch(
        Rectangle(
            (x_body_end - flange_w, -flange_r),
            flange_w,
            2.0 * flange_r,
            facecolor="#475569",
            edgecolor="#0f172a",
            linewidth=1.2,
            zorder=3,
        )
    )

    # --- 2. Deformable tube geometry (top & bottom wall cross-sections) ---
    # Tube occupies axial span [0, L_tube] in undeformed coordinates;
    # Material in [0, s] rides up the cone / expanded cylinder.
    def _tube_inner_outer(x_val: float) -> tuple[float, float]:
        if x_val >= x_cone_tip:
            return r_i0, r_o0
        if x_val <= x_cone_end:
            return r_m, r_m + t1
        frac = (x_cone_tip - x_val) / max(L_cone, 1e-6)
        ri = r_i0 + frac * (r_m - r_i0)
        ti = t0 + frac * (t1 - t0)
        return ri, ri + ti

    # Build undeformed portion [s, L_tube] and deformed portion [0, s]
    x_split = min(s, L_tube)
    if x_split < L_tube:
        for sign in (+1, -1):
            pts = [
                (x_split, sign * r_i0),
                (L_tube, sign * r_i0),
                (L_tube, sign * r_o0),
                (x_split, sign * r_o0),
            ]
            ax.add_patch(
                Polygon(
                    pts,
                    closed=True,
                    facecolor="#3b82f6",
                    edgecolor="#1d4ed8",
                    linewidth=1.4,
                    hatch="\\\\\\",
                    alpha=0.75,
                    label="Unexpanded Tube" if sign == 1 else None,
                    zorder=4,
                )
            )

    if x_split > 1e-3:
        xs_def = np.linspace(0.0, x_split, 40)
        inners = [_tube_inner_outer(float(xv))[0] for xv in xs_def]
        outers = [_tube_inner_outer(float(xv))[1] for xv in xs_def]
        for sign in (+1, -1):
            poly = [(float(xv), sign * ri) for xv, ri in zip(xs_def, inners)] + [
                (float(xv), sign * ro) for xv, ro in zip(reversed(xs_def), reversed(outers))
            ]
            ax.add_patch(
                Polygon(
                    poly,
                    closed=True,
                    facecolor="#f97316",
                    edgecolor="#9a3412",
                    linewidth=1.4,
                    alpha=0.85,
                    label="Plastically Expanded Zone" if sign == 1 else None,
                    zorder=5,
                )
            )

    # Rear rigid mounting plate for tube
    ax.add_patch(
        Rectangle(
            (L_tube, -flange_r),
            flange_w,
            2.0 * flange_r,
            facecolor="#334155",
            edgecolor="#0f172a",
            linewidth=1.2,
            zorder=4,
        )
    )

    # --- 3. Centerline & Stroke Limit Marker ---
    x_min_view = x_body_end - flange_w - 20.0
    x_max_view = L_tube + flange_w + 25.0
    ax.axhline(0.0, color="#64748b", linestyle="-.", linewidth=0.9, zorder=1)
    ax.axvline(
        L_stroke,
        color="#dc2626",
        linestyle="--",
        linewidth=1.1,
        alpha=0.8,
        label=f"Stroke Limit ({L_stroke:.0f} mm)",
        zorder=2,
    )

    # --- 4. Dimension annotations ---
    dim_y_top = flange_r + max(18.0, 0.35 * flange_r)
    dim_y_bot = -flange_r - max(18.0, 0.35 * flange_r)

    # D_i0 dimension on unexpanded tube
    x_dim_di = L_tube * 0.72 if L_tube * 0.72 > x_split + 10 else L_tube - 15.0
    ax.annotate(
        "",
        xy=(x_dim_di, r_i0),
        xytext=(x_dim_di, -r_i0),
        arrowprops=dict(arrowstyle="<->", color="#1d4ed8", lw=1.1),
        zorder=6,
    )
    ax.text(
        x_dim_di + 6.0,
        dim_y_top * 0.82,
        f"$D_{{i0}}$={_mm(p.inner_diameter):.1f} mm, $t_0$={t0:.2f} mm",
        fontsize=8.2,
        color="#1e3a8a",
        ha="center",
        va="bottom",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#93c5fd", alpha=0.95),
        zorder=7,
    )

    # D_m dimension on mandrel
    x_dim_dm = x_cone_end - 0.50 * body_len
    ax.annotate(
        "",
        xy=(x_dim_dm, r_m),
        xytext=(x_dim_dm, -r_m),
        arrowprops=dict(arrowstyle="<->", color="#0f172a", lw=1.1),
        zorder=6,
    )
    ax.text(
        x_dim_dm,
        dim_y_top * 0.82,
        f"$D_m$={_mm(p.mandrel_diameter):.1f} mm",
        fontsize=8.2,
        color="#0f172a",
        ha="center",
        va="bottom",
        bbox=dict(boxstyle="round,pad=0.22", fc="white", ec="#cbd5e1", alpha=0.95),
        zorder=7,
    )

    # Cone angle & L_cone callout
    ax.annotate(
        f"$\\alpha$={p.cone_angle_deg:.1f}° ($L_{{cone}}$={L_cone:.1f} mm)",
        xy=(0.5 * (x_cone_end + x_cone_tip), 0.5 * (r_i0 + r_m)),
        xytext=(0.5 * (x_cone_end + x_cone_tip), dim_y_top * 1.15),
        fontsize=8.2,
        color="#0f172a",
        ha="center",
        va="bottom",
        arrowprops=dict(arrowstyle="->", color="#475569", lw=1.0),
        bbox=dict(boxstyle="round,pad=0.22", fc="#f8fafc", ec="#94a3b8"),
        zorder=7,
    )

    # Tube stroke dimension arrow at bottom
    ax.annotate(
        "",
        xy=(0.0, dim_y_bot * 0.88),
        xytext=(L_stroke, dim_y_bot * 0.88),
        arrowprops=dict(arrowstyle="<->", color="#dc2626", lw=1.1),
        zorder=6,
    )
    stroke_txt = (
        f"Usable Stroke = {L_stroke:.0f} mm (Used = {s:.1f} mm)"
        if s > 0
        else f"Usable Stroke = {L_stroke:.0f} mm"
    )
    ax.text(
        0.5 * L_stroke,
        dim_y_bot * 0.96,
        stroke_txt,
        fontsize=8.3,
        color="#991b1b",
        ha="center",
        va="top",
    )

    # Keep clear vertical breathing room so slender tubes stay legible
    span_x = x_max_view - x_min_view
    half_y = max(abs(dim_y_top) * 1.55, span_x * 0.14)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(x_min_view, x_max_view)
    ax.set_ylim(-half_y, half_y)
    ax.set_xlabel("Axial Position [mm]")
    ax.set_ylabel("Radial Position [mm]")
    if title is None:
        state_str = f"Deformed Stroke = {s:.1f} mm" if s > 0 else "Undeformed Initial State"
        title = (
            f"Expansion Tube Cross-Section ({state_str}) | "
            f"$F_{{ss}}$={chars.F_ss/1e3:.1f} kN, Mass={chars.tube_mass:.2f} kg"
        )
    ax.set_title(title, fontsize=10.2, fontweight="bold")
    ax.grid(True, linestyle=":", alpha=0.35)
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.22),
        ncol=4,
        fontsize=8,
        framealpha=0.92,
    )
    return ax


def plot_characteristics_dashboard(
    absorber: ExpansionTubeAbsorber,
    stroke_preview: float = 0.0,
    save_path: Optional[str | Path] = None,
) -> plt.Figure:
    """Create a 4-panel engineering summary of geometry, F-x, alpha trade-off, and safety."""
    chars = absorber.characteristics()
    p = absorber.params

    fig = plt.figure(figsize=(15.5, 9.2), dpi=130)
    gs = fig.add_gridspec(2, 3, height_ratios=[1.15, 1.0], hspace=0.46, wspace=0.36)

    # Panel 1 (full top row): Parametric Cross-Section
    ax1 = fig.add_subplot(gs[0, :])
    plot_cross_section(absorber, stroke=stroke_preview, ax=ax1)

    # Panel 2: Force-Stroke Curve with Decomposition
    ax2 = fig.add_subplot(gs[1, 0])
    xs, fs = absorber.force_stroke_curve(n_points=300, max_stroke=p.stroke_length * 1.03)
    x_mm = xs * 1e3
    f_kn = fs / 1e3
    ax2.plot(x_mm, f_kn, color="#0f172a", lw=2.2, label=f"Total $F(x)$ ($F_{{ss}}$={chars.F_ss/1e3:.1f} kN)")
    ax2.axhline(chars.F_hoop / 1e3, color="#2563eb", ls="--", lw=1.2, label=f"Hoop ({chars.F_hoop/1e3:.1f} kN)")
    ax2.axhline(
        (chars.F_hoop + chars.F_fric) / 1e3,
        color="#f59e0b",
        ls="--",
        lw=1.2,
        label=f"Hoop + Fric ({(chars.F_hoop+chars.F_fric)/1e3:.1f} kN)",
    )
    f_yield_kn = (chars.F_ss * chars.SF_yield) / 1e3
    ax2.axhline(
        f_yield_kn,
        color="#dc2626",
        ls=":",
        lw=1.4,
        label=f"Tube Yield Limit ({f_yield_kn:.1f} kN)",
    )
    ax2.axvline(p.cone_length * 1e3, color="#64748b", ls=":", lw=1.0)
    ax2.axvline(p.stroke_length * 1e3, color="#dc2626", ls="--", lw=1.0)
    ax2.set_xlabel("Axial Stroke $x$ [mm]")
    ax2.set_ylabel("Axial Force $F$ [kN]")
    ax2.set_title(
        f"Force-Stroke Envelope | $E_{{cap}}$={chars.energy_capacity/1e3:.1f} kJ, "
        f"CFE={chars.cfe*100:.1f}%, SEA={chars.sea/1e3:.1f} kJ/kg",
        fontsize=10,
        fontweight="bold",
    )
    ax2.set_ylim(0, max(f_yield_kn * 1.12, chars.F_ss / 1e3 * 1.35))
    ax2.grid(True, linestyle=":", alpha=0.4)
    ax2.legend(fontsize=8, loc="lower right")

    # Panel 3: Cone Angle Trade-Off
    ax3 = fig.add_subplot(gs[1, 1])
    sweep = absorber.cone_angle_sweep()
    ang = sweep["angles_deg"]
    ax3.plot(ang, sweep["F_total"] / 1e3, color="#0f172a", lw=2.2, label="Total $F_{ss}$")
    ax3.plot(ang, sweep["F_hoop"] / 1e3, color="#2563eb", ls="--", lw=1.3, label="Hoop")
    ax3.plot(ang, sweep["F_fric"] / 1e3, color="#f59e0b", ls="--", lw=1.3, label="Friction")
    ax3.plot(ang, sweep["F_bend"] / 1e3, color="#10b981", ls="--", lw=1.3, label="Bending")
    ax3.scatter(
        [p.cone_angle_deg],
        [chars.F_ss / 1e3],
        color="#dc2626",
        s=55,
        zorder=6,
        label=f"Current ({p.cone_angle_deg:.1f}°)",
    )
    ax3.scatter(
        [chars.alpha_opt_deg],
        [chars.F_ss_at_alpha_opt / 1e3],
        color="#16a34a",
        marker="*",
        s=110,
        zorder=6,
        label=f"Opt $\\alpha$ ({chars.alpha_opt_deg:.1f}°)",
    )
    ax3.set_xlabel("Semi-Cone Taper Angle $\\alpha$ [deg]")
    ax3.set_ylabel("Steady-State Force [kN]")
    ax3.set_title("Cone Angle Trade-Off (Friction vs. Bending)", fontsize=10, fontweight="bold")
    ax3.grid(True, linestyle=":", alpha=0.4)
    ax3.legend(fontsize=8, ncol=2)

    # Panel 4: Safety Factors
    ax4 = fig.add_subplot(gs[1, 2])
    labels = ["Tube Axial Yield", "Euler Buckling", "Local Shell Buckle", "Hoop Ductility"]
    vals = [chars.SF_yield, chars.SF_euler, chars.SF_local_buckle, chars.SF_ductility]
    display_vals = [min(v, 5.0) for v in vals]
    colors = ["#16a34a" if v >= 1.2 else ("#f59e0b" if v >= 1.0 else "#dc2626") for v in vals]
    bars = ax4.barh(labels, display_vals, color=colors, edgecolor="#0f172a", height=0.55)
    ax4.axvline(1.0, color="#dc2626", ls="--", lw=1.5, label="Failure Threshold (SF=1.0)")
    ax4.axvline(1.2, color="#16a34a", ls=":", lw=1.2, label="Recommended (SF=1.2)")
    for bar, v in zip(bars, vals):
        ax4.text(
            bar.get_width() + 0.08,
            bar.get_y() + bar.get_height() / 2.0,
            f"{v:.2f}" if v < 50 else ">50",
            va="center",
            fontsize=9,
            fontweight="bold",
        )
    ax4.set_xlim(0, 5.8)
    ax4.set_xlabel("Safety Factor (capped at 5.0 for display)")
    status = "FEASIBLE" if chars.is_feasible else "INFEASIBLE (CHECK LIMITS)"
    ax4.set_title(f"Structural Safety Margins — {status}", fontsize=10, fontweight="bold")
    ax4.grid(True, axis="x", linestyle=":", alpha=0.4)
    ax4.legend(fontsize=8, loc="lower right")

    fig.suptitle(
        f"Expansion-Type Crash Pad Characteristics — {absorber.material.name} "
        f"(n={p.n_parallel}, $\\mu$={p.friction:.2f})",
        fontsize=12.5,
        fontweight="bold",
    )

    if save_path is not None:
        fig.savefig(save_path, bbox_inches="tight")
    return fig


def plot_dynamic_dashboard(
    absorber: ExpansionTubeAbsorber,
    result: DynamicResult,
    target_accel_g: Optional[float] = None,
    save_path: Optional[str | Path] = None,
) -> plt.Figure:
    """Create a 4-panel dynamic shock/impact response dashboard."""
    fig, axes = plt.subplots(2, 2, figsize=(14, 9.0), dpi=130)
    t_ms = result.t * 1e3

    # 1. Acceleration comparison
    ax = axes[0, 0]
    if result.mode == "base_acceleration":
        ax.plot(t_ms, result.input_accel_g, color="#94a3b8", ls="--", lw=1.6, label="Base Input $a_g(t)$")
    ax.plot(
        t_ms,
        result.mass_accel_g,
        color="#2563eb",
        lw=2.1,
        label=f"Protected Mass $a_m(t)$ (Peak {result.peak_mass_accel_g:.2f} g)",
    )
    if target_accel_g is not None:
        ax.axhline(target_accel_g, color="#dc2626", ls=":", lw=1.5, label=f"Target Limit ({target_accel_g:.1f} g)")
    ax.set_xlabel("Time [ms]")
    ax.set_ylabel("Acceleration [g]")
    ax.set_title("Acceleration Attenuation", fontsize=10, fontweight="bold")
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=8.5)

    # 2. Stroke time history
    ax = axes[0, 1]
    ax.plot(t_ms, result.stroke * 1e3, color="#0f172a", lw=2.0, label=f"Total Stroke (Peak {result.peak_stroke*1e3:.1f} mm)")
    ax.plot(t_ms, result.plastic_stroke * 1e3, color="#f97316", ls="--", lw=1.6, label=f"Plastic Stroke ({result.final_plastic_stroke*1e3:.1f} mm)")
    ax.axhline(
        absorber.stroke_limit * 1e3,
        color="#dc2626",
        ls="--",
        lw=1.3,
        label=f"Stroke Limit ({absorber.stroke_limit*1e3:.0f} mm)",
    )
    ax.set_xlabel("Time [ms]")
    ax.set_ylabel("Stroke [mm]")
    bot_tag = " [BOTTOMED OUT!]" if result.bottomed_out else f" ({result.stroke_utilization*100:.1f}% used)"
    ax.set_title(f"Pad Stroke History{bot_tag}", fontsize=10, fontweight="bold")
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=8.5)

    # 3. Hysteresis Loop F(z)
    ax = axes[1, 0]
    ax.plot(result.stroke * 1e3, result.force / 1e3, color="#7c3aed", lw=2.0, label="Dynamic Path $F(z)$")
    xs_env, fs_env = absorber.force_stroke_curve(n_points=200, max_stroke=absorber.stroke_limit)
    ax.plot(xs_env * 1e3, fs_env / 1e3, color="#94a3b8", ls=":", lw=1.3, label="Quasi-Static Envelope")
    ax.set_xlabel("Stroke $z$ [mm]")
    ax.set_ylabel("Pad Force $F$ [kN]")
    ax.set_title(f"Dynamic Force-Stroke Loop (Peak {result.peak_force/1e3:.1f} kN)", fontsize=10, fontweight="bold")
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=8.5)

    # 4. Energy Conservation Check
    ax = axes[1, 1]
    ax.plot(t_ms, result.energy_in / 1e3, color="#0f172a", lw=2.0, label="Total Input Energy $E_{in}$")
    ax.plot(t_ms, result.energy_pad / 1e3, color="#16a34a", lw=1.8, label="Pad Absorbed $E_{pad}$")
    ax.plot(t_ms, result.energy_ke_rel / 1e3, color="#f59e0b", ls="--", lw=1.5, label="Relative KE")
    e_sum = (result.energy_pad + result.energy_ke_rel + result.energy_damp) / 1e3
    ax.plot(t_ms, e_sum, color="#dc2626", ls=":", lw=1.5, label="$E_{pad}+E_{KE}+E_{damp}$")
    ax.set_xlabel("Time [ms]")
    ax.set_ylabel("Energy [kJ]")
    ax.set_title(
        f"Energy Balance Audit (Rel Err = {result.energy_balance_rel_err:.2e})",
        fontsize=10,
        fontweight="bold",
    )
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=8.5)

    fig.suptitle(
        f"Dynamic Shock Response ({result.mode.replace('_', ' ').title()})",
        fontsize=12.5,
        fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.96])

    if save_path is not None:
        fig.savefig(save_path, bbox_inches="tight")
    return fig


def plot_assembly_3d_dashboard(
    assembly,
    result,
    *,
    target_accel_g: Optional[float] = None,
    save_path: Optional[str | Path] = None,
) -> plt.Figure:
    """Create a 4-panel dashboard for Method 1 (3D Orthogonal 6-Pad + Spherical Joints).

    Panels:
      1. XZ Side View schematic (undeformed ghost vs. peak displacement + spherical joint swing)
      2. 3-Axis Mass Acceleration a_x, a_y, a_z vs. Base Input [g]
      3. Per-Pad Stroke & Spherical-Joint Tilt Angle Summary
      4. 3D Energy Conservation Audit
    """
    fig, axes = plt.subplots(2, 2, figsize=(14.5, 9.5), dpi=130)
    t_ms = result.t * 1e3

    # Panel 1: XZ Side View showing payload box, frame, and 4 visible pads (+X, -X, +Z, -Z)
    ax = axes[0, 0]
    u_mag = np.linalg.norm(result.u, axis=1)
    idx_pk = int(np.argmax(u_mag))
    u_pk = result.u[idx_pk] * 1e3  # mm

    Lx = assembly.struts["+X"].pin_length * 1e3
    Lz = assembly.struts["-Z"].pin_length * 1e3
    bw, bh = 220.0, 180.0  # schematic payload box half-sizes [mm]
    fw, fh = bw + Lx, bh + Lz

    # Outer rigid frame
    ax.add_patch(Rectangle((-fw, -fh), 2 * fw, 2 * fh, fill=False, ec="#334155", lw=2.2, ls="-"))
    # Undeformed payload ghost
    ax.add_patch(Rectangle((-bw, -bh), 2 * bw, 2 * bh, fc="#cbd5e1", ec="#64748b", ls="--", alpha=0.35, label="Initial Payload"))
    # Deformed payload at peak displacement
    ax.add_patch(Rectangle((-bw + u_pk[0], -bh + u_pk[2]), 2 * bw, 2 * bh, fc="#3b82f6", ec="#1d4ed8", alpha=0.45, lw=1.8, label="Peak Displaced"))

    # Draw +X, -X, +Z, -Z struts with spherical joints
    strut_draws = [
        ("+X", (+fw, 0.0), (+bw, 0.0)),
        ("-X", (-fw, 0.0), (-bw, 0.0)),
        ("+Z", (0.0, +fh), (0.0, +bh)),
        ("-Z", (0.0, -fh), (0.0, -bh)),
    ]
    for key, (ax_p, az_p), (bx0, bz0) in strut_draws:
        bx_cur, bz_cur = bx0 + u_pk[0], bz0 + u_pk[2]
        pr = result.pads[key]
        col = "#f97316" if pr.stroke[idx_pk] > 1e-4 else "#64748b"
        ax.plot([ax_p, bx_cur], [az_p, bz_cur], color=col, lw=4.0, solid_capstyle="round", zorder=5)
        ax.scatter([ax_p, bx_cur], [az_p, bz_cur], color="white", edgecolors="#0f172a", s=55, linewidths=1.5, zorder=6)
        ax.text(
            0.5 * (ax_p + bx_cur),
            0.5 * (az_p + bz_cur) + 28.0,
            f"{key}\ns={pr.peak_stroke*1e3:.0f}mm\nθ={pr.max_tilt_deg:.1f}°",
            fontsize=8,
            ha="center",
            va="center",
            bbox=dict(boxstyle="round,pad=0.18", fc="white", ec=col, alpha=0.9),
            zorder=7,
        )

    ax.set_aspect("equal", adjustable="box")
    pad_m = max(fw, fh) * 0.14
    ax.set_xlim(-fw - pad_m, fw + pad_m)
    ax.set_ylim(-fh - pad_m, fh + pad_m)
    ax.set_xlabel("X [mm]")
    ax.set_ylabel("Z [mm]")
    ax.set_title(
        f"Method 1 XZ Elevation @ t={t_ms[idx_pk]:.1f} ms (u_x={u_pk[0]:.0f}, u_z={u_pk[2]:.0f} mm)",
        fontsize=10,
        fontweight="bold",
    )
    ax.grid(True, ls=":", alpha=0.35)
    ax.legend(loc="upper right", fontsize=8)

    # Panel 2: 3-Axis Mass Acceleration
    ax = axes[0, 1]
    colors_xyz = ["#2563eb", "#10b981", "#f97316"]
    names_xyz = ["X", "Y", "Z"]
    for idx, (nm, col) in enumerate(zip(names_xyz, colors_xyz)):
        if np.max(np.abs(result.base_accel_g[:, idx])) > 1e-3:
            ax.plot(t_ms, result.base_accel_g[:, idx], color=col, ls=":", lw=1.1, alpha=0.65, label=f"Base a_{nm}")
        ax.plot(
            t_ms,
            result.mass_accel_g[:, idx],
            color=col,
            lw=1.9,
            label=f"Mass a_{nm} (Pk {result.peak_accel_g_xyz[idx]:.2f}g)",
        )
    if target_accel_g is not None:
        ax.axhline(target_accel_g, color="#dc2626", ls="--", lw=1.2)
        ax.axhline(-target_accel_g, color="#dc2626", ls="--", lw=1.2)
    ax.axhline(0.0, color="#64748b", lw=0.8)
    ax.set_xlabel("Time [ms]")
    ax.set_ylabel("Acceleration [g]")
    ax.set_title(
        f"3-Axis Acceleration (Vector Peak = {result.peak_accel_g_mag:.2f} g)",
        fontsize=10,
        fontweight="bold",
    )
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=7.8, ncol=2)

    # Panel 3: Per-Pad Stroke & Joint Tilt Angles
    ax = axes[1, 0]
    keys = ["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
    x_pos = np.arange(len(keys))
    strokes_mm = [result.pads[k].peak_stroke * 1e3 for k in keys]
    tilts_deg = [result.pads[k].max_tilt_deg for k in keys]
    bars = ax.bar(x_pos - 0.18, strokes_mm, width=0.35, color="#3b82f6", label="Peak Stroke [mm]")
    ax.set_xticks(x_pos)
    ax.set_xticklabels(keys)
    ax.set_ylabel("Peak Stroke [mm]", color="#1d4ed8")
    ax2 = ax.twinx()
    ax2.bar(x_pos + 0.18, tilts_deg, width=0.35, color="#f97316", alpha=0.85, label="Max Joint Tilt [deg]")
    ax2.axhline(15.0, color="#dc2626", ls="--", lw=1.2, label="Tilt Limit (15°)")
    ax2.set_ylabel("Spherical Joint Tilt [deg]", color="#c2410c")
    ax.set_title("Per-Pad Stroke Utilization & Spherical-Joint Swing", fontsize=10, fontweight="bold")
    ax.grid(True, axis="y", ls=":", alpha=0.35)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=8, loc="upper right")

    # Panel 4: 3D Energy Audit
    ax = axes[1, 1]
    ax.plot(t_ms, result.energy_in / 1e3, color="#0f172a", lw=2.0, label="3D Input Work + U0")
    ax.plot(t_ms, result.energy_pads / 1e3, color="#16a34a", lw=1.8, label="6-Pad Absorbed Energy")
    ax.plot(t_ms, result.energy_ke / 1e3, color="#f59e0b", ls="--", lw=1.5, label="3D Relative KE")
    ax.plot(t_ms, (result.energy_pads + result.energy_ke) / 1e3, color="#dc2626", ls=":", lw=1.5, label="Pads + KE")
    ax.set_xlabel("Time [ms]")
    ax.set_ylabel("Energy [kJ]")
    ax.set_title(
        f"3D Energy Conservation Audit (Rel Err = {result.energy_balance_rel_err:.2e})",
        fontsize=10,
        fontweight="bold",
    )
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(fontsize=8)

    fig.suptitle(
        "Method 1: 3D Orthogonal 6-Pad Expansion Assembly with Spherical Joints",
        fontsize=12.5,
        fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    if save_path is not None:
        fig.savefig(save_path, bbox_inches="tight")
    return fig
