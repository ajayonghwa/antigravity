"""End-to-end demo of Method 1: 3D Orthogonal 6-Pad Assembly with Spherical Joints.

Simulates simultaneous 3-axis shock (X: 8g double-triangle, Y: 5g half-sine, Z: 10g 50ms rect)
on a 1000 kg payload with gravity, reporting per-pad strokes, joint tilt angles, ISO GE
spherical bearing recommendations, and exact 3D energy conservation.
"""

from __future__ import annotations

from pathlib import Path

from crash_pad import (
    Assembly3DConfig,
    ExpansionTubeParams,
    OrthogonalAssembly3D,
    PulseLobe,
    PulseSpec,
)
from crash_pad.viz import plot_assembly_3d_dashboard


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Horizontal (X, Y) pads & Vertical (Z) pads (each with pin-to-pin length >= 600 mm for <=15 deg tilt)
    params_xy = ExpansionTubeParams(
        inner_diameter=0.045,
        thickness=0.0015,
        mandrel_diameter=0.0505,
        cone_angle_deg=24.0,
        stroke_length=0.35,
        friction=0.12,
    )
    params_z = ExpansionTubeParams(
        inner_diameter=0.048,
        thickness=0.0018,
        mandrel_diameter=0.0545,
        cone_angle_deg=24.0,
        stroke_length=0.40,
        friction=0.12,
    )

    asm = OrthogonalAssembly3D.from_params(
        params_x=params_xy,
        params_y=params_xy,
        params_z=params_z,
        material="S235_mild_steel",
        pin_length_x=1.25,
        pin_length_y=1.25,
        pin_length_z=0.90,
    )

    # Simultaneous 3-axis base shock!
    pulse_x = PulseSpec(
        pulse_type="double_triangle",
        lobes=(PulseLobe(8.0, 0.025, 0.45), PulseLobe(-6.0, 0.030, 0.50)),
    )
    pulse_y = PulseSpec(pulse_type="half_sine", amplitude_g=5.0, duration=0.040)
    pulse_z = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)

    res = asm.simulate_3d_base_shock(
        pulse_x=pulse_x,
        pulse_y=pulse_y,
        pulse_z=pulse_z,
        config=Assembly3DConfig(mass=1000.0, include_gravity=True),
    )

    print("=" * 74)
    print("METHOD 1: 3D ORTHOGONAL 6-PAD ASSEMBLY WITH SPHERICAL JOINTS")
    print("=" * 74)
    print(f"Total Deformable Tube Mass (6 pads): {asm.total_tube_mass():.2f} kg")
    print(
        f"Static 1g Z-Support: {'PASS' if res.static_z_check.is_safe else 'FAIL'} "
        f"(SF_trigger={res.static_z_check.SF_static_trigger:.2f}x, "
        f"defl={res.static_z_check.elastic_deflection_m*1e3:.3f} mm)"
    )
    print(
        f"Peak Mass Accel [g]: X={res.peak_accel_g_xyz[0]:.2f}, "
        f"Y={res.peak_accel_g_xyz[1]:.2f}, Z={res.peak_accel_g_xyz[2]:.2f} "
        f"(3D Vector Mag = {res.peak_accel_g_mag:.2f} g)"
    )
    print(
        f"3D Energy Conservation Rel Err: {res.energy_balance_rel_err:.2e} | "
        f"All Joint Tilts OK: {res.all_tilts_ok} | Any Bottomed Out: {res.any_bottomed_out}"
    )
    print("\nPer-Pad Summary & ISO Spherical Plain Bearing Recommendation:")
    for key, pr in res.pads.items():
        b = pr.bearing
        sf_str = f"{b.load_safety_factor:.1f}x" if pr.peak_force > 1.0 else "unloaded"
        print(
            f"  Pad {key:>2s}: Stroke={pr.peak_stroke*1e3:5.1f} mm ({pr.stroke_utilization*100:4.1f}%), "
            f"PeakF={pr.peak_force/1e3:5.1f} kN, Tilt={pr.max_tilt_deg:4.1f} deg -> "
            f"{b.designation} (C0={b.C0_static_kN:.0f} kN, SF={sf_str}, "
            f"AllowTilt={b.tilt_allow_deg:.0f} deg)"
        )

    out_png = out_dir / "method1_3d_assembly.png"
    plot_assembly_3d_dashboard(asm, res, target_accel_g=4.0, save_path=out_png)
    print(f"\nSaved 3D dashboard: {out_png}")


if __name__ == "__main__":
    main()
