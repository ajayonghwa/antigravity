"""Beam cross-section stiffness updater matching offline 3D solid target modes.

Freezes material properties (E, nu) and mass properties (MASS21 mass, CoG,
inertia tensor) while optimizing per-slice beam section stiffness scale factors
(Iyy, Izz, J, A) so the reduced Stick Beam model reproduces the user's offline
3D solid dominant modes (natural frequencies & directional effective masses).
"""

from __future__ import annotations

import csv
import json
import math
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy.optimize import linear_sum_assignment, minimize

from .models import (
    BeamOptimizationResult,
    BeamSegment,
    MatchedModeComparison,
    ModalAnalysisResult,
    ModeShapeSummary,
    SectionScaleFactors,
    StickBeamModel,
    TargetMode,
)
from .solver import solve_stick_modal


def normalize_target_modes(targets: Sequence[TargetMode]) -> list[TargetMode]:
    """Normalize target effective mass ratios (auto-convert percentages > 1.0 to 0..1)."""
    normalized: list[TargetMode] = []
    for t in targets:
        rx, ry, rz = float(t.eff_mass_ratio_x), float(t.eff_mass_ratio_y), float(t.eff_mass_ratio_z)
        if max(rx, ry, rz) > 1.05:
            rx, ry, rz = rx / 100.0, ry / 100.0, rz / 100.0
        dom = t.dominant_dir
        if dom is None:
            ranked = sorted([("X", rx), ("Y", ry), ("Z", rz)], key=lambda x: x[1], reverse=True)
            if ranked[0][1] >= 0.03:
                dom = "COUPLED" if (ranked[1][1] > 0.6 * ranked[0][1] and ranked[1][1] >= 0.05) else ranked[0][0]  # type: ignore[assignment]
            else:
                dom = "RZ"
        normalized.append(
            TargetMode(
                target_id=t.target_id,
                freq_hz=float(t.freq_hz),
                eff_mass_ratio_x=rx,
                eff_mass_ratio_y=ry,
                eff_mass_ratio_z=rz,
                dominant_dir=dom,
                weight=float(t.weight),
            )
        )
    return normalized


def match_target_modes(
    targets: Sequence[TargetMode],
    beam_modes: Sequence[ModeShapeSummary],
) -> list[MatchedModeComparison]:
    """Perform anti-mode-switching 1:1 Hungarian matching between target and beam modes."""
    if not targets:
        raise ValueError("At least one TargetMode is required.")
    if len(beam_modes) < len(targets):
        raise ValueError(
            f"Beam modal result has {len(beam_modes)} modes, fewer than {len(targets)} target modes."
        )

    n_t = len(targets)
    n_b = len(beam_modes)
    cost = np.zeros((n_t, n_b), dtype=float)

    for i, t in enumerate(targets):
        t_vec = np.array([t.eff_mass_ratio_x, t.eff_mass_ratio_y, t.eff_mass_ratio_z], dtype=float)
        t_norm = float(np.linalg.norm(t_vec))
        for j, b in enumerate(beam_modes):
            b_vec = np.array(b.eff_mass_ratio, dtype=float)
            b_norm = float(np.linalg.norm(b_vec))

            # 1) Frequency log-distance (symmetric for over/under estimates)
            f_ratio = max(b.freq_hz, 1e-6) / max(t.freq_hz, 1e-6)
            freq_cost = abs(math.log(f_ratio))

            # 2) Directional effective mass vector L2 + cosine dissimilarity
            eff_l2 = float(np.linalg.norm(b_vec - t_vec))
            if t_norm > 0.02 and b_norm > 0.02:
                cos_sim = float(np.dot(t_vec, b_vec) / (t_norm * b_norm))
                dir_cost = 1.0 - max(min(cos_sim, 1.0), -1.0)
            elif t_norm <= 0.02 and b_norm <= 0.02:
                dir_cost = 0.0  # Both are rotational/torsional modes
            else:
                dir_cost = 1.5  # One is translational, the other is pure rotational

            # 3) Explicit dominant direction mismatch penalty (guards X/Y mode switching)
            dom_penalty = 0.0
            if t.dominant_dir is not None and t.dominant_dir != "COUPLED":
                if b.dominant_dir != t.dominant_dir:
                    dom_penalty = 1.2 if b.dominant_dir != "COUPLED" else 0.4

            cost[i, j] = 1.2 * freq_cost + 2.5 * eff_l2 + 3.0 * dir_cost + dom_penalty

    row_ind, col_ind = linear_sum_assignment(cost)
    comparisons: list[MatchedModeComparison] = []
    for r, c in zip(row_ind, col_ind):
        t = targets[int(r)]
        b = beam_modes[int(c)]
        t_xyz = (t.eff_mass_ratio_x, t.eff_mass_ratio_y, t.eff_mass_ratio_z)
        b_xyz = b.eff_mass_ratio
        rel_err_pct = 100.0 * (b.freq_hz - t.freq_hz) / max(t.freq_hz, 1e-12)
        eff_l2 = float(np.linalg.norm(np.array(b_xyz) - np.array(t_xyz)))
        comparisons.append(
            MatchedModeComparison(
                target_id=t.target_id,
                target_freq_hz=t.freq_hz,
                matched_beam_mode_index=b.mode_index,
                beam_freq_hz=b.freq_hz,
                freq_rel_error_pct=rel_err_pct,
                target_eff_ratio_xyz=t_xyz,
                beam_eff_ratio_xyz=b_xyz,
                eff_mass_l2_error=eff_l2,
                beam_dominant_dir=b.dominant_dir,
            )
        )
    return comparisons


def _build_segment_groups(
    segments: Sequence[BeamSegment],
    *,
    group_by_slice: bool = True,
) -> list[tuple[str, list[int]]]:
    """Group beam segments that share section tuning parameters."""
    if not group_by_slice:
        return [(s.label, [idx]) for idx, s in enumerate(segments)]

    groups: OrderedDict[str, list[int]] = OrderedDict()
    for idx, seg in enumerate(segments):
        # Merge SLICE_01_LOWER and SLICE_01_UPPER -> SLICE_01
        key = seg.label
        for suffix in ("_LOWER", "_UPPER"):
            if key.endswith(suffix):
                key = key[: -len(suffix)]
                break
        groups.setdefault(key, []).append(idx)
    return list(groups.items())


def apply_section_scales(
    model: StickBeamModel,
    scales_by_segment: Sequence[tuple[float, float, float, float]],
) -> StickBeamModel:
    """Return a new StickBeamModel with scaled beam sections (mass & material frozen!)."""
    new_segments: list[BeamSegment] = []
    for seg, (s_iyy, s_izz, s_j, s_a) in zip(model.segments, scales_by_segment):
        new_segments.append(
            BeamSegment(
                segment_id=seg.segment_id,
                label=seg.label,
                node_i=seg.node_i,
                node_j=seg.node_j,
                section=seg.section.scaled(
                    scale_iyy=s_iyy,
                    scale_izz=s_izz,
                    scale_j=s_j,
                    scale_a=s_a,
                ),
                z_min_mm=seg.z_min_mm,
                z_max_mm=seg.z_max_mm,
            )
        )
    return StickBeamModel(
        name=model.name,
        nodes=dict(model.nodes),
        segments=new_segments,
        lumped_masses=list(model.lumped_masses),
        material=model.material,
        beam_density_zero=model.beam_density_zero,
        springs=list(model.springs),
        boundary_conditions=list(model.boundary_conditions),
        source_step=model.source_step,
    )


def _compute_loss(
    targets: Sequence[TargetMode],
    comparisons: Sequence[MatchedModeComparison],
    log_vars: np.ndarray,
    *,
    freq_weight: float,
    eff_mass_weight: float,
    reg_weight: float,
) -> float:
    loss = 0.0
    for t, comp in zip(targets, comparisons):
        f_rel = (comp.beam_freq_hz - t.freq_hz) / max(t.freq_hz, 1e-12)
        loss += t.weight * (
            freq_weight * (f_rel**2) + eff_mass_weight * (comp.eff_mass_l2_error**2)
        )
    # Mild Tikhonov regularization in log-scale keeps section adjustments minimal & physical
    loss += reg_weight * float(np.mean(log_vars**2)) if len(log_vars) else 0.0
    return float(loss)


def _write_optimization_reports(
    output_dir: Path,
    result: BeamOptimizationResult,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1) CSV comparison table (easy to inspect in Excel)
    csv_path = output_dir / "beam_optimization_report.csv"
    fieldnames = [
        "target_id",
        "target_freq_hz",
        "init_beam_mode",
        "init_beam_freq_hz",
        "init_freq_err_pct",
        "opt_beam_mode",
        "opt_beam_freq_hz",
        "opt_freq_err_pct",
        "target_eff_x",
        "target_eff_y",
        "target_eff_z",
        "opt_eff_x",
        "opt_eff_y",
        "opt_eff_z",
        "opt_eff_l2_err",
        "opt_dominant_dir",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for m0, m1 in zip(result.initial_matches, result.optimized_matches):
            writer.writerow(
                {
                    "target_id": m1.target_id,
                    "target_freq_hz": f"{m1.target_freq_hz:.4f}",
                    "init_beam_mode": m0.matched_beam_mode_index,
                    "init_beam_freq_hz": f"{m0.beam_freq_hz:.4f}",
                    "init_freq_err_pct": f"{m0.freq_rel_error_pct:+.3f}",
                    "opt_beam_mode": m1.matched_beam_mode_index,
                    "opt_beam_freq_hz": f"{m1.beam_freq_hz:.4f}",
                    "opt_freq_err_pct": f"{m1.freq_rel_error_pct:+.3f}",
                    "target_eff_x": f"{m1.target_eff_ratio_xyz[0]:.4f}",
                    "target_eff_y": f"{m1.target_eff_ratio_xyz[1]:.4f}",
                    "target_eff_z": f"{m1.target_eff_ratio_xyz[2]:.4f}",
                    "opt_eff_x": f"{m1.beam_eff_ratio_xyz[0]:.4f}",
                    "opt_eff_y": f"{m1.beam_eff_ratio_xyz[1]:.4f}",
                    "opt_eff_z": f"{m1.beam_eff_ratio_xyz[2]:.4f}",
                    "opt_eff_l2_err": f"{m1.eff_mass_l2_error:.4f}",
                    "opt_dominant_dir": m1.beam_dominant_dir,
                }
            )

    # 2) Full structured JSON report
    json_path = output_dir / "beam_optimization_report.json"
    payload = {
        "model_name": result.optimized_model.name,
        "beam_density_zero": result.optimized_model.beam_density_zero,
        "total_mass_tonne": result.optimized_modal.total_mass_tonne,
        "total_mass_kg": result.optimized_modal.total_mass_tonne * 1000.0,
        "mass_preserved": result.mass_preserved,
        "optimizer_success": result.optimizer_success,
        "optimizer_iterations": result.optimizer_iterations,
        "optimizer_message": result.optimizer_message,
        "initial_loss": result.initial_loss,
        "optimized_loss": result.optimized_loss,
        "max_freq_error_before_pct": result.max_freq_error_before_pct,
        "max_freq_error_after_pct": result.max_freq_error_after_pct,
        "mean_freq_error_before_pct": result.mean_freq_error_before_pct,
        "mean_freq_error_after_pct": result.mean_freq_error_after_pct,
        "initial_matches": [asdict(m) for m in result.initial_matches],
        "optimized_matches": [asdict(m) for m in result.optimized_matches],
        "section_scales": [asdict(s) for s in result.section_scales],
        "apdl_script_path": str(result.apdl_script_path) if result.apdl_script_path else None,
        "apdl_validation_valid": result.apdl_validation_valid,
        "snapshot_path": str(result.snapshot_path) if result.snapshot_path else None,
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return json_path, csv_path


def optimize_beam_sections_for_modes(
    initial_model: StickBeamModel,
    target_modes: Sequence[TargetMode],
    *,
    num_modes_extract: int = 12,
    scale_bounds: tuple[float, float] = (0.15, 5.0),
    group_by_slice: bool = True,
    couple_xy_bending: bool = False,
    tune_torsion: bool = True,
    tune_axial: bool = True,
    freq_weight: float = 1.0,
    eff_mass_weight: float = 0.6,
    reg_weight: float = 1e-4,
    maxiter: int = 150,
    output_dir: Path | str | None = None,
    use_mock: bool | None = None,
    render_snapshot: bool = True,
) -> BeamOptimizationResult:
    """Tune beam cross-section stiffness scales (mass & material frozen) to match target modes."""
    targets = normalize_target_modes(target_modes)
    n_extract = max(int(num_modes_extract), len(targets) + 6)

    groups = _build_segment_groups(initial_model.segments, group_by_slice=group_by_slice)
    n_groups = len(groups)

    # Determine active parameter layout per group
    # Bending: either 1 coupled var (Iyy=Izz) or 2 independent vars (Iyy, Izz)
    # Torsion: optional 1 var (J)
    # Axial:   optional 1 var (A)
    def unpack_scales(log_x: np.ndarray) -> list[tuple[float, float, float, float]]:
        seg_scales: list[tuple[float, float, float, float]] = [(1.0, 1.0, 1.0, 1.0)] * len(
            initial_model.segments
        )
        pos = 0
        for _gname, seg_indices in groups:
            if couple_xy_bending:
                s_b = float(math.exp(log_x[pos]))
                s_iyy, s_izz = s_b, s_b
                pos += 1
            else:
                s_iyy = float(math.exp(log_x[pos]))
                s_izz = float(math.exp(log_x[pos + 1]))
                pos += 2
            if tune_torsion:
                s_j = float(math.exp(log_x[pos]))
                pos += 1
            else:
                s_j = 1.0
            if tune_axial:
                s_a = float(math.exp(log_x[pos]))
                pos += 1
            else:
                s_a = 1.0
            for idx in seg_indices:
                seg_scales[idx] = (s_iyy, s_izz, s_j, s_a)
        return seg_scales

    vars_per_group = (1 if couple_xy_bending else 2) + (1 if tune_torsion else 0) + (1 if tune_axial else 0)
    n_vars = n_groups * vars_per_group

    lo_log = math.log(max(scale_bounds[0], 1e-4))
    hi_log = math.log(max(scale_bounds[1], scale_bounds[0] + 1e-3))
    bounds = [(lo_log, hi_log)] * n_vars

    # Baseline evaluation (scales = 1.0)
    x0 = np.zeros(n_vars, dtype=float)
    initial_modal = solve_stick_modal(initial_model, num_modes=n_extract)
    initial_matches = match_target_modes(targets, initial_modal.modes)
    initial_loss = _compute_loss(
        targets,
        initial_matches,
        x0,
        freq_weight=freq_weight,
        eff_mass_weight=eff_mass_weight,
        reg_weight=reg_weight,
    )

    # Smart warm-start: uniform stiffness shift based on median target/initial frequency ratio^2
    freq_ratios = [m.target_freq_hz / max(m.beam_freq_hz, 1e-6) for m in initial_matches]
    median_stiff_ratio = float(np.median(freq_ratios)) ** 2
    warm_val = float(np.clip(math.log(max(median_stiff_ratio, 1e-4)), lo_log, hi_log))
    x_start = np.full(n_vars, warm_val, dtype=float)

    def objective(log_x: np.ndarray) -> float:
        clipped = np.clip(log_x, lo_log, hi_log)
        cand_model = apply_section_scales(initial_model, unpack_scales(clipped))
        modal = solve_stick_modal(cand_model, num_modes=n_extract)
        matches = match_target_modes(targets, modal.modes)
        return _compute_loss(
            targets,
            matches,
            clipped,
            freq_weight=freq_weight,
            eff_mass_weight=eff_mass_weight,
            reg_weight=reg_weight,
        )

    # Stage 1: Derivative-free Powell handles discrete Hungarian mode-matching transitions robustly
    res1 = minimize(
        objective,
        x_start if objective(x_start) < initial_loss else x0,
        method="Powell",
        bounds=bounds,
        options={"maxiter": max(25, maxiter // 2), "ftol": 1e-7, "xtol": 1e-4},
    )
    # Stage 2: Smooth L-BFGS-B local polish
    res2 = minimize(
        objective,
        np.clip(res1.x, lo_log, hi_log),
        method="L-BFGS-B",
        bounds=bounds,
        options={"maxiter": maxiter, "ftol": 1e-10},
    )

    best_x = np.clip(res2.x if res2.fun <= res1.fun else res1.x, lo_log, hi_log)
    best_scales = unpack_scales(best_x)
    optimized_model = apply_section_scales(initial_model, best_scales)
    optimized_modal = solve_stick_modal(optimized_model, num_modes=n_extract)
    optimized_matches = match_target_modes(targets, optimized_modal.modes)
    optimized_loss = _compute_loss(
        targets,
        optimized_matches,
        best_x,
        freq_weight=freq_weight,
        eff_mass_weight=eff_mass_weight,
        reg_weight=reg_weight,
    )

    # Verify strict mass conservation (when beam_density_zero=True, mass must be bit-for-bit identical)
    mass_rel_diff = abs(optimized_modal.total_mass_tonne - initial_modal.total_mass_tonne) / max(
        initial_modal.total_mass_tonne, 1e-30
    )
    mass_preserved = mass_rel_diff < 1e-10

    section_scales = [
        SectionScaleFactors(
            segment_id=seg.segment_id,
            label=seg.label,
            scale_iyy=round(s_iyy, 5),
            scale_izz=round(s_izz, 5),
            scale_j=round(s_j, 5),
            scale_a=round(s_a, 5),
        )
        for seg, (s_iyy, s_izz, s_j, s_a) in zip(initial_model.segments, best_scales)
    ]

    errs_before = [abs(m.freq_rel_error_pct) for m in initial_matches]
    errs_after = [abs(m.freq_rel_error_pct) for m in optimized_matches]

    apdl_path: Path | None = None
    apdl_valid: bool | None = None
    snap_path: Path | None = None
    json_path: Path | None = None
    csv_path: Path | None = None

    if output_dir is not None:
        from .apdl_builder import build_beam_modal_apdl, render_stick_beam_snapshot

        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        apdl_path, apdl_report = build_beam_modal_apdl(
            optimized_model,
            num_modes=n_extract,
            use_mock=use_mock,
            output_inp_path=out_root / "reduced_beam_modal.inp",
        )
        apdl_valid = apdl_report.is_valid if apdl_report is not None else True

        if render_snapshot:
            snap_path = render_stick_beam_snapshot(
                optimized_model,
                out_root / "beam_stick_3d_check.png",
                source_step=optimized_model.source_step,
            )

    result = BeamOptimizationResult(
        initial_model=initial_model,
        optimized_model=optimized_model,
        initial_modal=initial_modal,
        optimized_modal=optimized_modal,
        initial_matches=initial_matches,
        optimized_matches=optimized_matches,
        section_scales=section_scales,
        initial_loss=initial_loss,
        optimized_loss=optimized_loss,
        max_freq_error_before_pct=max(errs_before),
        max_freq_error_after_pct=max(errs_after),
        mean_freq_error_before_pct=float(np.mean(errs_before)),
        mean_freq_error_after_pct=float(np.mean(errs_after)),
        mass_preserved=mass_preserved,
        optimizer_success=bool(res2.success or res1.success),
        optimizer_iterations=int(getattr(res1, "nit", 0) + getattr(res2, "nit", 0)),
        optimizer_message=str(res2.message if res2.fun <= res1.fun else res1.message),
        apdl_script_path=apdl_path,
        apdl_validation_valid=apdl_valid,
        snapshot_path=snap_path,
    )

    if output_dir is not None:
        json_path, csv_path = _write_optimization_reports(Path(output_dir), result)
        result = BeamOptimizationResult(
            **{
                **result.__dict__,
                "report_json_path": json_path,
                "report_csv_path": csv_path,
            }
        )

    return result
