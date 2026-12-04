"""Analytical, physical-conservation, and model-updating tests for src/reduced_model."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.reduced_model import (
    BeamSectionProps,
    BeamSegment,
    BoundaryConditionSpec,
    LumpedMassSpec,
    MaterialProps,
    SpringSpec,
    StickBeamModel,
    TargetMode,
    apply_section_scales,
    build_beam_modal_apdl,
    build_stick_beam_model_from_step,
    optimize_beam_sections_for_modes,
    solve_stick_modal,
)
from src.workflows.z_slice_inertia import InertiaTensor, build_sample_asymmetric_step


def test_analytical_cantilever_tip_mass_natural_frequency_and_eff_mass() -> None:
    """Verify 3D beam solver against closed-form cantilever + tip mass formulas (X, Y, Z, Torsion)."""
    L = 1000.0  # mm
    E = 210000.0  # MPa
    nu = 0.3
    G = E / (2.0 * (1.0 + nu))
    A = 4000.0  # mm^2
    Iyy = 1.2e6  # mm^4 -> governs global Y-bending (rot about X)
    Izz = 2.4e6  # mm^4 -> governs global X-bending (rot about Y)
    J = 1.8e6  # mm^4 -> governs global Z-torsion
    m_tip = 0.05  # tonne (= 50 kg)
    izz_rot = 50.0  # tonne*mm^2 (tiny rotary inertia to check torsion cleanly)

    sec = BeamSectionProps(
        area_mm2=A,
        iyy_mm4=Iyy,
        izz_mm4=Izz,
        j_mm4=J,
        shear_coeff_y=None,  # Pure Euler-Bernoulli for exact closed-form check
        shear_coeff_z=None,
    )
    mat = MaterialProps(youngs_modulus_mpa=E, poissons_ratio=nu, density_tonne_mm3=7.85e-9)
    model = StickBeamModel(
        name="ANALYTICAL_CANTILEVER",
        nodes={1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, L)},
        segments=[BeamSegment(1, "SEG_1", 1, 2, sec, 0.0, L)],
        lumped_masses=[
            LumpedMassSpec(
                mass_id=1,
                label="TIP_MASS",
                attached_node_id=2,
                mass_tonne=m_tip,
                cog_mm=(0.0, 0.0, L),
                inertia_cog_tonne_mm2=InertiaTensor(1e-3, 1e-3, izz_rot, 0.0, 0.0, 0.0),
                principal_inertia_tonne_mm2=(1e-3, 1e-3, izz_rot),
                principal_axes_3x3=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            )
        ],
        material=mat,
        beam_density_zero=True,
        boundary_conditions=[BoundaryConditionSpec(node_id=1)],
    )

    modal = solve_stick_modal(model, num_modes=6)
    # Exact closed-form frequencies for massless cantilever with tip point mass:
    # f_y = (1 / 2pi) * sqrt(3 * E * Iyy / (m * L^3))
    # f_x = (1 / 2pi) * sqrt(3 * E * Izz / (m * L^3))
    # f_z = (1 / 2pi) * sqrt(E * A / (m * L))
    # f_t = (1 / 2pi) * sqrt(G * J / (Izz_rot * L))
    f_y_exact = math.sqrt(3.0 * E * Iyy / (m_tip * L**3)) / (2.0 * math.pi)
    f_x_exact = math.sqrt(3.0 * E * Izz / (m_tip * L**3)) / (2.0 * math.pi)
    f_z_exact = math.sqrt(E * A / (m_tip * L)) / (2.0 * math.pi)
    f_t_exact = math.sqrt(G * J / (izz_rot * L)) / (2.0 * math.pi)

    by_dir = {m.dominant_dir: m for m in modal.modes}
    assert by_dir["Y"].freq_hz == pytest.approx(f_y_exact, rel=1e-4)
    assert by_dir["X"].freq_hz == pytest.approx(f_x_exact, rel=1e-4)
    assert by_dir["Z"].freq_hz == pytest.approx(f_z_exact, rel=1e-4)
    assert by_dir["RZ"].freq_hz == pytest.approx(f_t_exact, rel=1e-4)

    # Effective mass conservation across all extracted modes (single active mass -> 100% in X, Y, Z)
    assert modal.cumulative_eff_ratio_xyz == pytest.approx((1.0, 1.0, 1.0), abs=1e-6)


def test_beam_density_zero_vs_nonzero_toggle(tmp_path: Path) -> None:
    """Verify DENS=0 freezes total mass under section scaling, while DENS>0 adds beam mass."""
    step_file = build_sample_asymmetric_step(tmp_path / "tower.step")

    m_zero = build_stick_beam_model_from_step(
        step_file, [50.0, 150.0, 500.0, 700.0], beam_density_zero=True
    )
    m_with_dens = build_stick_beam_model_from_step(
        step_file, [50.0, 150.0, 500.0, 700.0], beam_density_zero=False
    )

    res_zero = solve_stick_modal(m_zero, num_modes=30)
    res_with_dens = solve_stick_modal(m_with_dens, num_modes=30)

    # With DENS=0, all mass comes strictly from MASS21 slices and stays invariant when scaling sections
    scaled_zero = apply_section_scales(m_zero, [(2.0, 0.5, 1.5, 3.0)] * len(m_zero.segments))
    res_scaled = solve_stick_modal(scaled_zero, num_modes=12)
    assert res_scaled.total_mass_tonne == pytest.approx(res_zero.total_mass_tonne, rel=1e-12)
    assert res_zero.cumulative_eff_ratio_xyz == pytest.approx((1.0, 1.0, 1.0), abs=1e-5)

    # With beam_density_zero=False, beam element self-mass is added on top
    assert res_with_dens.total_mass_tonne > res_zero.total_mass_tonne


def test_e2e_beam_section_updating_with_mode_switching_and_apdl_validation(
    tmp_path: Path,
) -> None:
    """Tune a DENS=0 Stick Beam model against shifted solid target modes with mode-switching."""
    step_file = build_sample_asymmetric_step(tmp_path / "tower_900mm.step")
    init_model = build_stick_beam_model_from_step(
        step_file,
        [50.0, 150.0, 500.0, 700.0],
        density_kg_m3=7850.0,
        youngs_modulus_mpa=210000.0,
        beam_density_zero=True,
    )

    # Create challenging target modes by applying asymmetric stiffness factors that
    # significantly shift frequencies AND swap X/Y stiffness order relative to the initial guess
    true_scales = []
    for seg in init_model.segments:
        if seg.z_max_mm <= 160.0:
            true_scales.append((1.45, 0.65, 0.85, 1.10))
        elif seg.z_max_mm <= 520.0:
            true_scales.append((1.30, 0.72, 0.90, 0.95))
        else:
            true_scales.append((1.15, 0.80, 0.85, 1.00))

    target_ref_model = apply_section_scales(init_model, true_scales)
    target_modal = solve_stick_modal(target_ref_model, num_modes=12)

    # Supply only dominant solid modes (freq_hz + directional effective mass ratios)
    targets = [
        TargetMode(
            target_id=f"SOLID_M{idx + 1}_{m.dominant_dir}",
            freq_hz=m.freq_hz,
            eff_mass_ratio_x=m.eff_mass_ratio[0],
            eff_mass_ratio_y=m.eff_mass_ratio[1],
            eff_mass_ratio_z=m.eff_mass_ratio[2],
            dominant_dir=m.dominant_dir,
        )
        for idx, m in enumerate(
            [m for m in target_modal.modes if max(m.eff_mass_ratio) >= 0.05][:5]
        )
    ]
    assert len(targets) >= 3

    out_dir = tmp_path / "beam_update_out"
    result = optimize_beam_sections_for_modes(
        init_model,
        targets,
        output_dir=out_dir,
        use_mock=True,
        render_snapshot=True,
    )

    # 1) Material & Mass strictly preserved
    assert result.mass_preserved is True
    assert result.optimized_model.material == init_model.material
    assert result.optimized_model.lumped_masses == init_model.lumped_masses

    # 2) Dramatic reduction in frequency error across ALL dominant modes (< 1.5% max error)
    assert result.max_freq_error_before_pct > 5.0
    assert result.max_freq_error_after_pct < 1.5
    assert result.optimized_loss < result.initial_loss * 0.05

    # 3) Directional effective mass ratios match closely
    for m in result.optimized_matches:
        assert m.eff_mass_l2_error < 0.05

    # 4) APDL script passes MockMAPDL validation with 0 errors and 0 warnings
    assert result.apdl_validation_valid is True
    assert result.apdl_script_path is not None and result.apdl_script_path.exists()
    apdl_text = result.apdl_script_path.read_text(encoding="utf-8")
    assert "ET,1,BEAM188" in apdl_text
    assert "ET,2,MASS21" in apdl_text
    assert "MP,DENS,1,0.0" in apdl_text
    assert "SECTYPE," in apdl_text
    assert "SECDATA," in apdl_text
    assert "CERIG," in apdl_text
    assert "ANTYPE,MODAL" in apdl_text
    assert "MODOPT,LANB," in apdl_text
    # Ensure global-CSYS node selection precedes LOCAL before NROTAT (prevents empty NSEL in live ANSYS)
    if "LOCAL,11," in apdl_text:
        assert apdl_text.index("CM,MNODE_") < apdl_text.index("LOCAL,11,") < apdl_text.index("NROTAT,ALL")

    # 5) Reports and 3D PyVista visual snapshot generated
    assert result.report_csv_path is not None and result.report_csv_path.exists()
    assert result.report_json_path is not None and result.report_json_path.exists()
    assert result.snapshot_path is not None and result.snapshot_path.exists()
    assert result.snapshot_path.stat().st_size > 1000


def test_spring_supported_disk_or_base_flexibility_and_apdl(tmp_path: Path) -> None:
    """Verify optional COMBIN14 springs lower frequencies physically and pass APDL validation."""
    step_file = build_sample_asymmetric_step(tmp_path / "tower_spring.step")
    rigid_base = build_stick_beam_model_from_step(
        step_file, [150.0, 500.0], fix_base=True
    )
    spring_base = build_stick_beam_model_from_step(
        step_file,
        [150.0, 500.0],
        fix_base=False,
        extra_springs=[
            SpringSpec(
                spring_id=1,
                label="BASE_FLEX_SPRINGS",
                node_i=1,
                node_j=None,
                kx=5e5,
                ky=5e5,
                kz=2e6,
                krx=1e10,
                kry=1e10,
                krz=1e10,
            )
        ],
    )

    m_rigid = solve_stick_modal(rigid_base, num_modes=6)
    m_spring = solve_stick_modal(spring_base, num_modes=6)
    # Adding base flexibility must strictly lower the fundamental natural frequency
    assert 0.0 < m_spring.modes[0].freq_hz < m_rigid.modes[0].freq_hz

    inp_path, report = build_beam_modal_apdl(
        spring_base,
        num_modes=6,
        use_mock=True,
        output_inp_path=tmp_path / "spring_beam.inp",
    )
    assert report is not None and report.is_valid, report.summary()
    assert inp_path is not None and "COMBIN14" in inp_path.read_text(encoding="utf-8")
