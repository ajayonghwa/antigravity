"""Run the full Split Tension/Compression Hysteresis Research Study.

Experiments:
    1. Model Comparison & Unseen Cross-Zero Seismic Extrapolation (pause = 20 s):
         Baseline Asymmetric VRM vs Leaf-Shaped Asymmetric VRM vs Song & Der Kiureghian (2006)
    2. Pause-Duration / Non-Zero Initial Force Robustness (pause = 0 s, 30 s, 300 s):
         All-Cycles Loss vs Stabilized-Cycles Loss (simulate from (u[0], F[0]), score Cycles 2-3)

Outputs (saved under elastomeric_split_research/results/):
    - benchmark_summary.json
    - fig1_model_comparison_extrapolation.png
    - fig2_pause_robustness.png
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from elastomeric_split_research.joint_fitter import (
    evaluate_curve_metrics,
    fit_split_sdk_bw,
    fit_split_vrm,
)
from elastomeric_split_research.models import sdk_bw_history, vrm_leaf_history
from elastomeric_split_research.virtual_rig import generate_split_lab_dataset


def main() -> None:
    t0 = time.perf_counter()
    res_dir = Path(__file__).resolve().parent / "results"
    res_dir.mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # EXPERIMENT 1: Model Comparison on Case-1 Split Tests -> Unseen Seismic
    # =========================================================================
    print("=== Experiment 1: Split Tension/Compression -> Unseen Cross-Zero Seismic ===")
    data = generate_split_lab_dataset(pause_sec=20.0, noise_rel=0.006, seed=2026)
    ppc = int(data["pts_per_cycle"][0])
    seis_stab_idx = int(data["seis_eval_start"][0])  # Stationary cycles 5-6 of unseen seismic waveform

    ut, ft, ft_clean = data["u_tens"], data["f_tens"], data["f_tens_clean"]
    uc, fc, fc_clean = data["u_comp"], data["f_comp"], data["f_comp_clean"]
    us, fs = data["u_seismic"], data["f_seismic"]

    print(
        f"  Virtual Rig initial forces after 20 s pause: "
        f"Tension F0 = {ft_clean[0]/1e3:+.2f} kN (before pause {data['f_tens_before_pause'][0]/1e3:+.2f} kN), "
        f"Comp F0 = {fc_clean[0]/1e3:+.2f} kN (before pause {data['f_comp_before_pause'][0]/1e3:+.2f} kN)"
    )

    print("  [1/3] Fitting Baseline Asymmetric VRM (constant h)...")
    p_base = fit_split_vrm(
        ut, ft, uc, fc, allow_leaf=False, loss_mode="stabilized", skip_first_pts=ppc,
        maxiter_de=70, popsize_de=12, seed=42
    )
    ft_base, _ = vrm_leaf_history(ut, p_base, u0=float(ut[0]), f0_init=float(ft[0]))
    fc_base, _ = vrm_leaf_history(uc, p_base, u0=float(uc[0]), f0_init=float(fc[0]))
    fs_base, _ = vrm_leaf_history(us, p_base, u0=0.0, f0_init=0.0)

    print("  [2/3] Fitting Extended Leaf-Shaped VRM (f0 + eta*|u|)...")
    p_leaf = fit_split_vrm(
        ut, ft, uc, fc, allow_leaf=True, loss_mode="stabilized", skip_first_pts=ppc,
        maxiter_de=80, popsize_de=12, seed=42
    )
    ft_leaf, _ = vrm_leaf_history(ut, p_leaf, u0=float(ut[0]), f0_init=float(ft[0]))
    fc_leaf, _ = vrm_leaf_history(uc, p_leaf, u0=float(uc[0]), f0_init=float(fc[0]))
    fs_leaf, _ = vrm_leaf_history(us, p_leaf, u0=0.0, f0_init=0.0)

    print("  [3/4] Fitting Song & Der Kiureghian (2006) Original Generalized Bouc-Wen...")
    p_sdk = fit_split_sdk_bw(
        ut, ft, uc, fc, asymmetric_backbone=False, loss_mode="stabilized", skip_first_pts=ppc,
        maxiter_de=70, popsize_de=12, seed=42
    )
    ft_sdk, div_t = sdk_bw_history(ut, p_sdk, u0=float(ut[0]), f0_init=float(ft[0]))
    fc_sdk, div_c = sdk_bw_history(uc, p_sdk, u0=float(uc[0]), f0_init=float(fc[0]))
    fs_sdk, div_s = sdk_bw_history(us, p_sdk, u0=0.0, f0_init=0.0)

    print("  [4/4] Fitting Fair SDK+ (Asymmetric Backbone + Song & Der Kiureghian 2006 Hysteresis)...")
    p_sdk_plus = fit_split_sdk_bw(
        ut, ft, uc, fc, asymmetric_backbone=True, loss_mode="stabilized", skip_first_pts=ppc,
        maxiter_de=75, popsize_de=12, seed=42
    )
    ft_sdkp, div_tp = sdk_bw_history(ut, p_sdk_plus, u0=float(ut[0]), f0_init=float(ft[0]))
    fc_sdkp, div_cp = sdk_bw_history(uc, p_sdk_plus, u0=float(uc[0]), f0_init=float(fc[0]))
    fs_sdkp, div_sp = sdk_bw_history(us, p_sdk_plus, u0=0.0, f0_init=0.0)

    exp1_metrics = {
        "vrm_base": {
            "tension": asdict(evaluate_curve_metrics(ut, ft_clean, ft_base, start_idx=ppc)),
            "compression": asdict(evaluate_curve_metrics(uc, fc_clean, fc_base, start_idx=ppc)),
            "unseen_seismic": asdict(evaluate_curve_metrics(us, fs, fs_base, start_idx=seis_stab_idx)),
            "params": asdict(p_base),
            "monotonicity_margin": p_base.monotonicity_margin(),
            "band_invariance_margin": p_base.band_invariance_margin(),
        },
        "vrm_leaf": {
            "tension": asdict(evaluate_curve_metrics(ut, ft_clean, ft_leaf, start_idx=ppc)),
            "compression": asdict(evaluate_curve_metrics(uc, fc_clean, fc_leaf, start_idx=ppc)),
            "unseen_seismic": asdict(evaluate_curve_metrics(us, fs, fs_leaf, start_idx=seis_stab_idx)),
            "params": asdict(p_leaf),
            "monotonicity_margin": p_leaf.monotonicity_margin(),
            "band_invariance_margin": p_leaf.band_invariance_margin(),
        },
        "sdk_2006_orig": {
            "tension": asdict(evaluate_curve_metrics(ut, ft_clean, ft_sdk, start_idx=ppc, diverged=div_t)),
            "compression": asdict(evaluate_curve_metrics(uc, fc_clean, fc_sdk, start_idx=ppc, diverged=div_c)),
            "unseen_seismic": asdict(evaluate_curve_metrics(us, fs, fs_sdk, start_idx=seis_stab_idx, diverged=div_s)),
            "params": asdict(p_sdk),
        },
        "sdk_2006_plus": {
            "tension": asdict(evaluate_curve_metrics(ut, ft_clean, ft_sdkp, start_idx=ppc, diverged=div_tp)),
            "compression": asdict(evaluate_curve_metrics(uc, fc_clean, fc_sdkp, start_idx=ppc, diverged=div_cp)),
            "unseen_seismic": asdict(evaluate_curve_metrics(us, fs, fs_sdkp, start_idx=seis_stab_idx, diverged=div_sp)),
            "params": asdict(p_sdk_plus),
        },
    }

    for name, m in exp1_metrics.items():
        print(
            f"  -> {name:12s} | Tens NRMSE={m['tension']['nrmse_pct']:5.2f}% (E={m['tension']['energy_err_pct']:5.1f}%) "
            f"| Comp NRMSE={m['compression']['nrmse_pct']:5.2f}% (E={m['compression']['energy_err_pct']:5.1f}%) "
            f"| UNSEEN Seismic NRMSE={m['unseen_seismic']['nrmse_pct']:5.2f}% (E={m['unseen_seismic']['energy_err_pct']:5.1f}%, div={m['unseen_seismic']['diverged']})"
        )

    # --- Plot Figure 1: 3-Panel Model Comparison ---
    fig, axes = plt.subplots(1, 3, figsize=(16.5, 5.0), dpi=160)

    # Panel 1: Split Tension-Only (Cycles 2-3)
    ax = axes[0]
    ax.scatter(ut[ppc:], ft[ppc:] / 1e3, s=11, alpha=0.45, color="#4C78A8", label="Virtual Lab (Tension Only)")
    ax.plot(ut[ppc:], ft_base[ppc:] / 1e3, color="#F58518", lw=1.6, ls="--",
            label=f"Base VRM (NRMSE={exp1_metrics['vrm_base']['tension']['nrmse_pct']:.2f}%)")
    ax.plot(ut[ppc:], ft_leaf[ppc:] / 1e3, color="#E45756", lw=2.0,
            label=f"Leaf-VRM (NRMSE={exp1_metrics['vrm_leaf']['tension']['nrmse_pct']:.2f}%)")
    if not div_tp:
        ax.plot(ut[ppc:], ft_sdkp[ppc:] / 1e3, color="#54A24B", lw=1.5, ls=":",
                label=f"Fair SDK+ (NRMSE={exp1_metrics['sdk_2006_plus']['tension']['nrmse_pct']:.2f}%)")
    if not div_t:
        ax.plot(ut[ppc:], ft_sdk[ppc:] / 1e3, color="#B279A2", lw=1.2, ls="-.",
                label=f"Orig SDK (NRMSE={exp1_metrics['sdk_2006_orig']['tension']['nrmse_pct']:.2f}%)")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title("1. Training: Tension-Only Cyclic (Cycles 2–3)", fontsize=10.5)
    ax.set_xlabel("Displacement $u_z$ (mm)")
    ax.set_ylabel("Axial Force $F_z$ (kN)")
    ax.legend(fontsize=8.2, loc="upper left")
    ax.grid(True, alpha=0.3)

    # Panel 2: Split Compression-Only (Cycles 2-3)
    ax = axes[1]
    ax.scatter(uc[ppc:], fc[ppc:] / 1e3, s=11, alpha=0.45, color="#4C78A8", label="Virtual Lab (Comp Only)")
    ax.plot(uc[ppc:], fc_base[ppc:] / 1e3, color="#F58518", lw=1.6, ls="--",
            label=f"Base VRM (NRMSE={exp1_metrics['vrm_base']['compression']['nrmse_pct']:.2f}%)")
    ax.plot(uc[ppc:], fc_leaf[ppc:] / 1e3, color="#E45756", lw=2.0,
            label=f"Leaf-VRM (NRMSE={exp1_metrics['vrm_leaf']['compression']['nrmse_pct']:.2f}%)")
    if not div_cp:
        ax.plot(uc[ppc:], fc_sdkp[ppc:] / 1e3, color="#54A24B", lw=1.5, ls=":",
                label=f"Fair SDK+ (NRMSE={exp1_metrics['sdk_2006_plus']['compression']['nrmse_pct']:.2f}%)")
    if not div_c:
        ax.plot(uc[ppc:], fc_sdk[ppc:] / 1e3, color="#B279A2", lw=1.2, ls="-.",
                label=f"Orig SDK (NRMSE={exp1_metrics['sdk_2006_orig']['compression']['nrmse_pct']:.2f}%)")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title("2. Training: Compression-Only Cyclic (Cycles 2–3)", fontsize=10.5)
    ax.set_xlabel("Displacement $u_z$ (mm)")
    ax.set_ylabel("Axial Force $F_z$ (kN)")
    ax.legend(fontsize=8.2, loc="upper left")
    ax.grid(True, alpha=0.3)

    # Panel 3: UNSEEN Cross-Zero Seismic Extrapolation
    ax = axes[2]
    ax.plot(us[seis_stab_idx:], fs[seis_stab_idx:] / 1e3, color="#222222", lw=2.4, alpha=0.75,
            label="Ground Truth (Unseen Seismic)")
    ax.plot(us[seis_stab_idx:], fs_base[seis_stab_idx:] / 1e3, color="#F58518", lw=1.6, ls="--",
            label=f"Base VRM (NRMSE={exp1_metrics['vrm_base']['unseen_seismic']['nrmse_pct']:.2f}%)")
    ax.plot(us[seis_stab_idx:], fs_leaf[seis_stab_idx:] / 1e3, color="#E45756", lw=2.0,
            label=f"Leaf-VRM (NRMSE={exp1_metrics['vrm_leaf']['unseen_seismic']['nrmse_pct']:.2f}%)")
    if not div_sp and np.max(np.abs(fs_sdkp[seis_stab_idx:])) < 3.0 * np.max(np.abs(fs)):
        ax.plot(us[seis_stab_idx:], fs_sdkp[seis_stab_idx:] / 1e3, color="#54A24B", lw=1.6, ls=":",
                label=f"Fair SDK+ (NRMSE={exp1_metrics['sdk_2006_plus']['unseen_seismic']['nrmse_pct']:.2f}%)")
    else:
        ax.plot([], [], color="#54A24B", ls=":", label="Fair SDK+ (Diverged on cross-zero!)")
    if not div_s and np.max(np.abs(fs_sdk[seis_stab_idx:])) < 3.0 * np.max(np.abs(fs)):
        ax.plot(us[seis_stab_idx:], fs_sdk[seis_stab_idx:] / 1e3, color="#B279A2", lw=1.2, ls="-.",
                label=f"Orig SDK (NRMSE={exp1_metrics['sdk_2006_orig']['unseen_seismic']['nrmse_pct']:.2f}%)")
    else:
        ax.plot([], [], color="#B279A2", ls="-.", label="Orig SDK (Diverged on cross-zero!)")
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title("3. UNSEEN Validation: Cross-Zero Seismic Cycle", fontsize=10.5)
    ax.set_xlabel("Displacement $u_z$ (mm)")
    ax.set_ylabel("Axial Force $F_z$ (kN)")
    ax.legend(fontsize=8.2, loc="upper left")
    ax.grid(True, alpha=0.3)

    fig.tight_layout()
    fig1_path = res_dir / "fig1_model_comparison_extrapolation.png"
    fig.savefig(fig1_path)
    plt.close(fig)
    print(f"  Saved {fig1_path}")

    # =========================================================================
    # EXPERIMENT 2: Pause-Time Robustness (0 s, 30 s, 300 s) — All vs Stabilized
    # =========================================================================
    print("\n=== Experiment 2: Pause-Time Robustness (All-Cycles vs Stabilized-Cycles) ===")
    pauses = [0.0, 30.0, 300.0]
    exp2_results: dict[str, dict] = {"all": {}, "stabilized": {}}
    pause_datasets: dict[float, dict[str, np.ndarray]] = {}

    for pause_s in pauses:
        d = generate_split_lab_dataset(pause_sec=pause_s, noise_rel=0.006, seed=2026)
        pause_datasets[pause_s] = d
        ut_p, ft_p = d["u_tens"], d["f_tens"]
        uc_p, fc_p = d["u_comp"], d["f_comp"]
        us_p, fs_p = d["u_seismic"], d["f_seismic"]

        for mode in ("all", "stabilized"):
            p_fit = fit_split_vrm(
                ut_p, ft_p, uc_p, fc_p,
                allow_leaf=True,
                loss_mode=mode,
                skip_first_pts=ppc,
                maxiter_de=65,
                popsize_de=10,
                seed=42,
            )
            fs_pred, _ = vrm_leaf_history(us_p, p_fit, u0=0.0, f0_init=0.0)
            m_seis = evaluate_curve_metrics(us_p, fs_p, fs_pred, start_idx=seis_stab_idx)
            exp2_results[mode][f"{int(pause_s)}s"] = {
                "f0_tens_kN": float(d["f_tens_clean"][0] / 1e3),
                "f0_comp_kN": float(d["f_comp_clean"][0] / 1e3),
                "kv_bt": p_fit.kv_bt,
                "kv_bc": p_fit.kv_bc,
                "eta_t": p_fit.eta_t,
                "eta_c": p_fit.eta_c,
                "unseen_seismic": asdict(m_seis),
            }
            print(
                f"  pause={int(pause_s):3d}s | mode={mode:10s} | "
                f"F0_t={d['f_tens_clean'][0]/1e3:+.2f} kN, F0_c={d['f_comp_clean'][0]/1e3:+.2f} kN | "
                f"Seismic NRMSE={m_seis.nrmse_pct:.2f}%, E_err={m_seis.energy_err_pct:.2f}%"
            )

    # --- Plot Figure 2: Viscoelastic Pause Relaxation & All vs Stabilized Robustness ---
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 4.8), dpi=160)

    # Panel A: Tension startup difference at pause = 0s, 30s, 300s (zoomed near origin / Cycle 1 vs 3)
    ax = axes[0]
    colors = {0.0: "#E45756", 30.0: "#F58518", 300.0: "#4C78A8"}
    for pause_s in pauses:
        d = pause_datasets[pause_s]
        ax.plot(
            d["u_tens"][:ppc],
            d["f_tens_clean"][:ppc] / 1e3,
            color=colors[pause_s],
            lw=1.8,
            label=f"Cycle 1 (pause={int(pause_s)}s, $F_0$={d['f_tens_clean'][0]/1e3:+.2f} kN)",
        )
    # Stabilized Cycle 3 (identical across pauses!)
    d300 = pause_datasets[300.0]
    ax.plot(
        d300["u_tens"][2 * ppc :],
        d300["f_tens_clean"][2 * ppc :] / 1e3,
        color="#222222",
        lw=2.0,
        ls="--",
        label="Cycle 3 Stabilized (all pauses converge)",
    )
    ax.axhline(0, color="gray", lw=0.6, ls="--")
    ax.axvline(0, color="gray", lw=0.6, ls="--")
    ax.set_title("Effect of Pre-Test Pause on Cycle 1 vs Cycle 3\n(Viscoelastic Relaxation & Fading Memory)", fontsize=10.5)
    ax.set_xlabel("Tension Displacement $u_z$ (mm)")
    ax.set_ylabel("Axial Force $F_z$ (kN)")
    ax.legend(fontsize=8.2, loc="upper left")
    ax.grid(True, alpha=0.3)

    # Panel B: Bar comparison of Unseen Seismic NRMSE & Energy Error (All vs Stabilized)
    ax = axes[1]
    x = np.arange(len(pauses))
    w = 0.34
    nrmse_all = [exp2_results["all"][f"{int(p)}s"]["unseen_seismic"]["nrmse_pct"] for p in pauses]
    nrmse_stab = [exp2_results["stabilized"][f"{int(p)}s"]["unseen_seismic"]["nrmse_pct"] for p in pauses]
    e_all = [exp2_results["all"][f"{int(p)}s"]["unseen_seismic"]["energy_err_pct"] for p in pauses]
    e_stab = [exp2_results["stabilized"][f"{int(p)}s"]["unseen_seismic"]["energy_err_pct"] for p in pauses]

    b1 = ax.bar(x - w / 2, nrmse_all, width=w, color="#F58518", alpha=0.85, label="All-Cycles Fit (NRMSE %)")
    b2 = ax.bar(x + w / 2, nrmse_stab, width=w, color="#4C78A8", alpha=0.90, label="Stabilized-Cycles Fit (NRMSE %)")
    for rect, ev in zip(b1, e_all):
        ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + 0.08,
                f"{rect.get_height():.2f}%\n(E:{ev:.1f}%)", ha="center", va="bottom", fontsize=7.8)
    for rect, ev in zip(b2, e_stab):
        ax.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + 0.08,
                f"{rect.get_height():.2f}%\n(E:{ev:.1f}%)", ha="center", va="bottom", fontsize=7.8)

    ax.set_xticks(x)
    ax.set_xticklabels([f"Pause {int(p)} s" for p in pauses])
    ax.set_ylabel("Unseen Cross-Zero Seismic NRMSE (%)")
    ax.set_ylim(0, max(max(nrmse_all), max(nrmse_stab)) * 1.45)
    ax.set_title("Pause-Time Robustness: All-Cycles vs Stabilized-Cycles\n(Lower = Better Unseen Seismic Accuracy)", fontsize=10.5)
    ax.legend(fontsize=8.5, loc="upper right")
    ax.grid(True, axis="y", alpha=0.3)

    fig.tight_layout()
    fig2_path = res_dir / "fig2_pause_robustness.png"
    fig.savefig(fig2_path)
    plt.close(fig)
    print(f"  Saved {fig2_path}")

    summary = {
        "runtime_sec": round(time.perf_counter() - t0, 2),
        "experiment_1_model_comparison": exp1_metrics,
        "experiment_2_pause_robustness": exp2_results,
    }
    json_path = res_dir / "benchmark_summary.json"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nDone in {summary['runtime_sec']} s -> {json_path}")


if __name__ == "__main__":
    main()
