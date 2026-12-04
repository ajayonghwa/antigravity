"""Analytical and conservation-law tests for the Z-slice mass/CoG/inertia workflow."""

from __future__ import annotations

from pathlib import Path

import cadquery as cq
import pytest

from src.geometry.slicer import export_step
from src.workflows.z_slice_inertia import (
    build_sample_asymmetric_step,
    compute_mass_properties,
    kg_m3_to_tonne_mm3,
    run_z_slice_inertia_workflow,
)


def test_analytical_offset_box_mass_cog_and_inertia() -> None:
    """Compare B-Rep mass, CoG, CoG-inertia, and Origin-inertia against exact closed-form formulas."""
    # Box dimensions (mm): a=20, b=40, c=60 shifted to CoG=(100, -50, 200)
    a, b, c = 20.0, 40.0, 60.0
    xc, yc, zc = 100.0, -50.0, 200.0
    rho_kg_m3 = 7850.0
    rho_t_mm3 = kg_m3_to_tonne_mm3(rho_kg_m3)

    box = (
        cq.Workplane("XY")
        .transformed(offset=(xc, yc, zc))
        .box(a, b, c, centered=(True, True, True))
        .val()
    )
    mp = compute_mass_properties(box, rho_t_mm3, label="ANALYTICAL_BOX")

    vol = a * b * c
    m_kg = vol * rho_t_mm3 * 1000.0
    assert mp.volume_mm3 == pytest.approx(vol, rel=1e-9)
    assert mp.mass_kg == pytest.approx(m_kg, rel=1e-9)
    assert mp.cog_mm == pytest.approx((xc, yc, zc), abs=1e-9)

    # Exact CoG inertia tensor for axis-aligned box
    ixx_c = m_kg * (b**2 + c**2) / 12.0
    iyy_c = m_kg * (a**2 + c**2) / 12.0
    izz_c = m_kg * (a**2 + b**2) / 12.0
    ic = mp.inertia_cog_kg_mm2
    assert ic.Ixx == pytest.approx(ixx_c, rel=1e-7)
    assert ic.Iyy == pytest.approx(iyy_c, rel=1e-7)
    assert ic.Izz == pytest.approx(izz_c, rel=1e-7)
    assert ic.Ixy == pytest.approx(0.0, abs=1e-7)
    assert ic.Ixz == pytest.approx(0.0, abs=1e-7)
    assert ic.Iyz == pytest.approx(0.0, abs=1e-7)

    # Exact Global Origin inertia via Parallel Axis Theorem (Ixy = -m*xc*yc)
    io = mp.inertia_origin_kg_mm2
    assert io.Ixx == pytest.approx(ixx_c + m_kg * (yc**2 + zc**2), rel=1e-7)
    assert io.Iyy == pytest.approx(iyy_c + m_kg * (xc**2 + zc**2), rel=1e-7)
    assert io.Izz == pytest.approx(izz_c + m_kg * (xc**2 + yc**2), rel=1e-7)
    assert io.Ixy == pytest.approx(-m_kg * xc * yc, rel=1e-7)
    assert io.Ixz == pytest.approx(-m_kg * xc * zc, rel=1e-7)
    assert io.Iyz == pytest.approx(-m_kg * yc * zc, rel=1e-7)


def test_z_slice_50_150_500_700_asymmetric_step_workflow(tmp_path: Path) -> None:
    """Slice an asymmetric 0..900 mm STEP at Z=[50, 150, 500, 700] and verify conservation laws."""
    step_file = build_sample_asymmetric_step(tmp_path / "tower_900mm.step")
    out_dir = tmp_path / "out_50_150_500_700"

    report = run_z_slice_inertia_workflow(
        step_path=step_file,
        z_planes_mm=[50.0, 150.0, 500.0, 700.0],
        density_kg_m3=7850.0,
        output_dir=out_dir,
        use_mock=True,
        render_snapshot=True,
    )

    assert report.applied_z_planes_mm == [50.0, 150.0, 500.0, 700.0]
    assert len(report.slices) == 5

    expected_bounds = [
        (0.0, 50.0),
        (50.0, 150.0),
        (150.0, 500.0),
        (500.0, 700.0),
        (700.0, 900.0),
    ]
    for s, (z0, z1) in zip(report.slices, expected_bounds):
        assert s.z_min_mm == pytest.approx(z0, abs=1e-4)
        assert s.z_max_mm == pytest.approx(z1, abs=1e-4)
        assert s.mass_kg > 0.0
        assert z0 <= s.cog_mm[2] <= z1
        assert s.step_path is not None and s.step_path.exists()

    # Asymmetric slice [150..500] includes the cantilevered boss -> non-zero products of inertia
    mid_slice = report.slices[2]
    assert abs(mid_slice.inertia_cog_kg_mm2.Ixy) > 1.0
    assert abs(mid_slice.inertia_cog_kg_mm2.Ixz) > 1.0
    assert abs(mid_slice.inertia_origin_kg_mm2.Ixz) > 1.0

    # Strict physical conservation: sum(mass), weighted CoG, and sum(I_origin) across all 6 components
    assert report.conservation.passed
    assert report.conservation.mass_rel_error < 1e-6
    assert report.conservation.cog_max_abs_error_mm < 1e-4
    assert report.conservation.origin_inertia_max_rel_error < 1e-6

    # Artifacts & PyMechanical v261 script validation
    assert report.pymechanical_validation_valid is True
    assert report.csv_path is not None and report.csv_path.exists()
    assert report.json_path is not None and report.json_path.exists()
    assert report.pymechanical_script_path is not None and report.pymechanical_script_path.exists()
    assert report.snapshot_path is not None and report.snapshot_path.exists()
    assert report.snapshot_path.stat().st_size > 1000


def test_stp_extension_and_arbitrary_unsorted_z_planes(tmp_path: Path) -> None:
    """Verify .stp extension, unsorted/duplicate/out-of-bounds Z planes, and custom density."""
    step_tmp = build_sample_asymmetric_step(tmp_path / "temp_build.step")
    stp_file = tmp_path / "custom_part.stp"
    stp_file.write_bytes(step_tmp.read_bytes())

    report = run_z_slice_inertia_workflow(
        step_path=stp_file,
        z_planes_mm=[950.0, 200.0, -25.0, 200.0, 600.0],
        density_kg_m3=2700.0,  # Aluminum
        output_dir=tmp_path / "out_stp",
        use_mock=True,
        render_snapshot=False,
    )

    assert report.applied_z_planes_mm == [200.0, 600.0]
    assert len(report.slices) == 3
    assert report.conservation.passed
    assert report.pymechanical_validation_valid is True
