"""End-to-end demo: 1000 kg mass + 10g 50 ms base step pulse + auto-optimization.

Run from workspace root:
    MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 crash_pad/examples/run_demo_10g_pulse.py
"""

from __future__ import annotations

from pathlib import Path

from crash_pad import (
    DesignBounds,
    DesignGoals,
    DynamicConfig,
    ExpansionTubeAbsorber,
    ExpansionTubeParams,
    PulseSpec,
    optimize_expansion_tube,
    simulate_base_acceleration,
)
from crash_pad.viz import plot_characteristics_dashboard, plot_dynamic_dashboard


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
    cfg = DynamicConfig(mass=1000.0)

    print("=" * 72)
    print("EXPANSION-TYPE CRASH PAD DEMO: 1000 kg Mass | 10g x 50 ms Base Pulse")
    print(f"Base Velocity Change Delta_v = {pulse.velocity_change_mps():.3f} m/s")
    print("=" * 72)

    # 1. Baseline hand-sized design
    baseline_params = ExpansionTubeParams(
        inner_diameter=0.070,
        thickness=0.0025,
        mandrel_diameter=0.082,
        cone_angle_deg=15.0,
        stroke_length=0.45,
        friction=0.12,
    )
    baseline = ExpansionTubeAbsorber(baseline_params, "S235_mild_steel")
    bc = baseline.characteristics()
    bd = simulate_base_acceleration(baseline, pulse, cfg)
    print("\n[1] Baseline Design:")
    print(
        f"  D_i0={baseline_params.inner_diameter*1e3:.1f} mm, t0={baseline_params.thickness*1e3:.2f} mm, "
        f"D_m={baseline_params.mandrel_diameter*1e3:.1f} mm, alpha={baseline_params.cone_angle_deg:.1f} deg"
    )
    print(
        f"  F_ss={bc.F_ss/1e3:.2f} kN (Hoop={bc.F_hoop/1e3:.1f}, Fric={bc.F_fric/1e3:.1f}, Bend={bc.F_bend/1e3:.1f}), "
        f"Mass={bc.tube_mass:.2f} kg, Opt alpha={bc.alpha_opt_deg:.1f} deg"
    )
    print(
        f"  Dynamic Response: Peak Mass Accel={bd.peak_mass_accel_g:.2f} g, "
        f"Peak Stroke={bd.peak_stroke*1e3:.1f} mm ({bd.stroke_utilization*100:.1f}%), "
        f"Energy Err={bd.energy_balance_rel_err:.2e}"
    )

    # 2. Automated Goal-Driven Optimization: Peak <= 3.5g, Stroke <= 450mm (<=90% util), Min Mass
    goals = DesignGoals(
        max_accel_g=3.5,
        max_stroke_m=0.45,
        stroke_margin=0.90,
        min_sf_yield=1.20,
        min_sf_euler=1.50,
        min_sf_local=1.20,
        min_sf_ductility=1.20,
        objective="min_mass",
    )
    bounds = DesignBounds(
        inner_diameter_m=(0.045, 0.140),
        thickness_m=(0.0015, 0.006),
        expansion_ratio=(0.06, 0.24),
        cone_angle_deg=(10.0, 28.0),
    )

    print("\n[2] Running Goal-Driven Optimization (Target: <=3.5g, <=405mm stroke, Min Mass)...")
    opt = optimize_expansion_tube(
        goals=goals,
        dyn_config=cfg,
        pulse=pulse,
        material="S235_mild_steel",
        bounds=bounds,
        friction=0.12,
        maxiter=30,
        popsize=10,
        seed=42,
    )
    op = opt.best_params
    oc = opt.characteristics
    od = opt.dynamic_result
    print(f"  Status: {'FEASIBLE' if opt.feasible else 'INFEASIBLE'} ({opt.n_evaluations} evals)")
    print(
        f"  Optimal Geometry: D_i0={op.inner_diameter*1e3:.2f} mm, t0={op.thickness*1e3:.2f} mm, "
        f"D_m={op.mandrel_diameter*1e3:.2f} mm ({oc.expansion_ratio*100:.1f}% exp), "
        f"alpha={op.cone_angle_deg:.2f} deg"
    )
    print(
        f"  F_ss={oc.F_ss/1e3:.2f} kN | Tube Mass={oc.tube_mass:.2f} kg | SEA={oc.sea/1e3:.2f} kJ/kg | "
        f"SF_yield={oc.SF_yield:.2f}, SF_euler={oc.SF_euler:.2f}, SF_local={oc.SF_local_buckle:.2f}, "
        f"SF_duct={oc.SF_ductility:.2f}"
    )
    print(
        f"  Dynamic Response: Peak Mass Accel={od.peak_mass_accel_g:.2f} g (from 10.0 g -> "
        f"{(1 - od.transmissibility_g)*100:.1f}% reduction!), Peak Force={od.peak_force/1e3:.2f} kN, "
        f"Peak Stroke={od.peak_stroke*1e3:.1f} mm ({od.stroke_utilization*100:.1f}%), "
        f"Absorbed={od.total_energy_absorbed/1e3:.2f} kJ, Energy Err={od.energy_balance_rel_err:.2e}"
    )

    # 3. Save publication-grade PNG dashboards
    opt_absorber = ExpansionTubeAbsorber(op, "S235_mild_steel")
    p_char = out_dir / "optimized_characteristics.png"
    p_dyn = out_dir / "optimized_dynamic_10g.png"
    plot_characteristics_dashboard(opt_absorber, stroke_preview=od.peak_stroke, save_path=p_char)
    plot_dynamic_dashboard(opt_absorber, od, target_accel_g=goals.max_accel_g, save_path=p_dyn)
    print(f"\nSaved plots:\n  - {p_char}\n  - {p_dyn}")


if __name__ == "__main__":
    main()
