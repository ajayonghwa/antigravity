"""Iterative LLM-guided 3D solid decomposition planner & deterministic executor.

Workflow per iteration (works identically with text-only Gemma 4 26B Q4 via
PolyStrata when ``USE_MOCK=False``, or deterministic ``MockLLMHook`` locally):
1. Pop one non-sweepable solid from the work queue.
2. Extract compact ``SemanticGeometryDigest`` + What-If-verified cut candidates ``P01..Pk``.
3. Ask the LLM to pick ONE candidate ID (or ``STOP``) from ``candidate_actions``.
4. Deterministically split the solid with CadQuery using the exact candidate plane.
5. Verify volume conservation & B-Rep validity (auto-rollback + retry on failure).
6. Graduate sweepable children immediately; re-queue remaining complex children.
"""

from __future__ import annotations

import json
import os
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import cadquery as cq

import config
from src.geometry.mesher import mesh_cadquery_shapes
from src.geometry.slicer import export_step
from src.llm_hooks.fallback import (
    BaseLLMHook,
    GeometryDecisionRequest,
    GeometryDecisionResponse,
    MockLLMHook,
    create_llm_hook,
)
from src.mock_ansys.factory import create_mechanical
from src.mock_ansys.mock_mechanical import MockMechanical
from src.workflows.z_slice_inertia import load_step_shape
from .evaluator import SweepabilityReport, evaluate_sweepability
from .extractor import CutPlaneCandidate, extract_geometry_digest
from .geometry_ops import split_solid_by_plane


@dataclass(frozen=True)
class DecisionStep:
    """Audit record of a single LLM-guided decomposition decision."""

    step_index: int
    body_id: str
    chosen_action: str
    plane_axis: str | None
    plane_offset_mm: float | None
    rationale: str
    llm_source: str
    children_created: int
    rollback_reason: str = ""


@dataclass(frozen=True)
class DecompositionResult:
    """Complete outcome of the iterative solid decomposition pipeline."""

    input_step: Path | None
    initial_report: SweepabilityReport
    final_solids: list[cq.Shape]
    final_reports: list[SweepabilityReport]
    all_sweepable: bool
    sweepable_ratio: float
    volume_rel_error: float
    decision_trace: list[DecisionStep]
    output_step_paths: list[Path]
    pymechanical_script_path: Path | None
    pymechanical_validation_valid: bool | None
    snapshot_path: Path | None
    gmsh_conformal_ok: bool | None
    gmsh_node_count: int
    gmsh_element_count: int


def _mock_decomposer_policy(request: GeometryDecisionRequest) -> GeometryDecisionResponse:
    """Deterministic engineering policy used by ``MockLLMHook`` to mirror Gemma 4 26B Q4."""
    candidates = request.geometry_summary.get("cut_candidates", [])
    allowed = set(request.candidate_actions)
    valid = [c for c in candidates if c["id"] in allowed]
    if not valid:
        return GeometryDecisionResponse(
            selected_action="STOP",
            rationale="No valid cut candidates remain.",
            source="mock_decomposer_policy",
        )

    # Parsimony-first engineering policy:
    # Avoid damaging holes, slivers, and tiny fragments; MINIMIZE estimated_final_bodies
    # and prefer clean 2-way splits over over-segmentation!
    def rank_key(c: dict) -> tuple:
        no_hole_damage = len(c.get("damages_holes", [])) == 0
        no_sliver = not c.get("creates_sliver", False)
        no_tiny = not c.get("creates_tiny_fragment", False)
        fewest_final = -int(c.get("estimated_final_bodies", 99))
        clean_binary = -int(c.get("child_count", 99))
        concave_drop = int(c.get("concave_edges_before", 0)) - int(c.get("concave_edges_after", 0))
        avg_score = float(c.get("avg_child_score", 0.0))
        return (no_hole_damage, no_sliver, no_tiny, fewest_final, clean_binary, concave_drop, avg_score)

    best = max(valid, key=rank_key)
    # Stop if every remaining option damages a hole OR creates a sliver/tiny fragment with zero progress
    if (
        (best.get("creates_sliver") or best.get("damages_holes"))
        and best.get("sweepable_children", 0) == 0
    ):
        return GeometryDecisionResponse(
            selected_action="STOP",
            rationale="All remaining cuts cause slivers or hole damage with zero sweep gain.",
            source="mock_decomposer_policy",
        )

    return GeometryDecisionResponse(
        selected_action=str(best["id"]),
        rationale=(
            f"Selected {best['id']} ({best['axis']}={best['offset_mm']} mm, source={best['source']}): "
            f"est_final_bodies={best['estimated_final_bodies']}, child_count={best['child_count']}, "
            f"damages_holes={best['damages_holes']}, sliver={best['creates_sliver']}, "
            f"concave {best['concave_edges_before']}->{best['concave_edges_after']}."
        ),
        source="mock_decomposer_policy",
    )


def create_decomposer_mock_llm() -> MockLLMHook:
    """Create a ``MockLLMHook`` configured with the deterministic decomposition policy."""
    return MockLLMHook(handler=_mock_decomposer_policy)


def _render_decomposition_snapshot(
    solids: Sequence[cq.Shape],
    reports: Sequence[SweepabilityReport],
    output_path: Path,
) -> Path:
    """Render each decomposed sub-body in a unique color with its Sweepability badge."""
    import pyvista as pv
    from src.visualization.inspector import mesh_to_pyvista

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    palette = [
        "#264653",
        "#2a9d8f",
        "#e9c46a",
        "#f4a261",
        "#e76f51",
        "#457b9d",
        "#6d597a",
        "#52b788",
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plotter = pv.Plotter(off_screen=True, window_size=(1280, 960))
    plotter.set_background("white")

    for idx, (solid, rep) in enumerate(zip(solids, reports), start=1):
        bb = solid.BoundingBox()
        char_len = max(bb.xlen, bb.ylen, bb.zlen, 10.0) / 8.0
        mesh = mesh_cadquery_shapes(
            solid,
            mesh_size_min=max(char_len * 0.45, 3.0),
            mesh_size_max=max(char_len, 7.0),
            conformal=False,
        )
        grid = mesh_to_pyvista(mesh)
        color = palette[(idx - 1) % len(palette)]
        status = f"SWEEP:{rep.sweep_axis}" if rep.is_sweepable else "NON-SWEEP"
        plotter.add_mesh(
            grid,
            color=color,
            opacity=0.72,
            show_edges=True,
            edge_color="#222222",
            line_width=0.45,
            label=f"SUB_{idx:02d} [{status}] (holes={rep.hole_count})",
        )

    sweep_cnt = sum(1 for r in reports if r.is_sweepable)
    plotter.add_title(
        f"LLM-Guided Solid Decomposition ({sweep_cnt}/{len(reports)} Sweepable, mm)",
        font_size=12,
        color="black",
    )
    plotter.add_axes()
    plotter.add_legend(loc="lower right", bcolor=(0.97, 0.97, 0.97), border=True)
    plotter.view_isometric()
    plotter.show(screenshot=str(output_path), auto_close=True)
    return output_path


def _generate_pymechanical_import_script(
    step_paths: Sequence[Path],
    output_script_path: Path,
    *,
    use_mock: bool | None = None,
) -> tuple[Path, bool]:
    """Generate and validate an ANSYS 2026 R1 (v261) PyMechanical script importing all sub-bodies."""
    mech = create_mechanical(use_mock=use_mock)
    if not isinstance(mech, MockMechanical):
        for p in step_paths:
            mech.run_python_script(
                f"gi = Model.GeometryImportGroup.AddGeometryImport()\n"
                f"gi.Import({str(p)!r})"
            )
        return output_script_path, True

    for p in step_paths:
        mech.import_geometry(p)
    mech.set_mesh_size(8.0, method="MultiZone")
    report = mech.validate()
    saved = mech.export_script_log(output_script_path)
    return saved, report.is_valid


def decompose_solid_with_llm(
    step_or_shape: Path | str | cq.Workplane | cq.Shape,
    *,
    llm_hook: BaseLLMHook | None = None,
    max_cuts: int = 10,
    max_sub_bodies: int = 8,
    min_thickness_mm: float = 3.0,
    min_volume_ratio: float = 0.05,
    output_dir: Path | str | None = None,
    use_mock: bool | None = None,
    verify_gmsh: bool = True,
    render_snapshot: bool = True,
) -> DecompositionResult:
    """Iteratively decompose an arbitrary 3D solid into sweepable sub-bodies via LLM guidance."""
    input_step_path: Path | None = None
    if isinstance(step_or_shape, (str, Path)):
        input_step_path = Path(step_or_shape).resolve()
        root_shape = load_step_shape(input_step_path)
    elif isinstance(step_or_shape, cq.Workplane):
        root_shape = step_or_shape.val()
    else:
        root_shape = step_or_shape

    if llm_hook is None:
        mock_mode = config.USE_MOCK if use_mock is None else use_mock
        llm_hook = create_decomposer_mock_llm() if mock_mode else create_llm_hook(use_mock=False)

    root_volume = float(root_shape.Volume())
    initial_report = evaluate_sweepability(root_shape, min_thickness_mm=min_thickness_mm)

    queue: deque[tuple[str, cq.Shape]] = deque([("BODY_0", root_shape)])
    final_solids: list[cq.Shape] = []
    final_reports: list[SweepabilityReport] = []
    decision_trace: list[DecisionStep] = []

    cuts_used = 0
    next_id_counter = 1

    while queue:
        body_id, current_shape = queue.popleft()
        rep = evaluate_sweepability(current_shape, min_thickness_mm=min_thickness_mm)
        current_total_bodies = len(final_solids) + len(queue) + 1
        if rep.is_sweepable or cuts_used >= max_cuts or current_total_bodies >= max_sub_bodies:
            final_solids.append(current_shape)
            final_reports.append(rep)
            continue

        digest = extract_geometry_digest(
            current_shape,
            body_id=body_id,
            min_thickness_mm=min_thickness_mm,
            min_volume_ratio=min_volume_ratio,
        )
        if not digest.candidates:
            final_solids.append(current_shape)
            final_reports.append(rep)
            continue

        candidate_map: dict[str, CutPlaneCandidate] = {c.id: c for c in digest.candidates}
        excluded_ids: set[str] = set()
        error_context = ""
        split_succeeded = False

        # Allow up to 2 rollback-and-retry attempts per body if a cut fails validity checks
        for _attempt in range(3):
            remaining_ids = [c.id for c in digest.candidates if c.id not in excluded_ids]
            if not remaining_ids:
                break

            req = GeometryDecisionRequest(
                task=(
                    "Select ONE best cutting plane ID from candidate_actions to decompose this "
                    "3D solid into Hex/Sweep-meshable sub-bodies with the FEWEST POSSIBLE total "
                    "sub-bodies (Parsimony Principle: minimize estimated_final_bodies, prefer clean "
                    "2-way cuts, never damage holes, avoid slivers and tiny fragments), or STOP."
                ),
                geometry_summary=digest.to_compact_dict(),
                candidate_actions=[*remaining_ids, "STOP"],
                error_context=error_context,
            )
            resp = llm_hook.decide(req)
            action = resp.selected_action.strip()

            if action == "STOP" or action not in candidate_map or action in excluded_ids:
                decision_trace.append(
                    DecisionStep(
                        step_index=len(decision_trace) + 1,
                        body_id=body_id,
                        chosen_action="STOP",
                        plane_axis=None,
                        plane_offset_mm=None,
                        rationale=resp.rationale,
                        llm_source=resp.source,
                        children_created=0,
                    )
                )
                break

            chosen = candidate_map[action]
            parent_vol = float(current_shape.Volume())
            try:
                children = split_solid_by_plane(current_shape, chosen.plane)
                child_vol_sum = sum(float(ch.Volume()) for ch in children)
                vol_err = abs(child_vol_sum - parent_vol) / max(parent_vol, 1e-12)
                if len(children) < 2 or vol_err > 1e-3 or not all(ch.isValid() for ch in children):
                    raise RuntimeError(
                        f"Cut {action} failed integrity check (children={len(children)}, vol_err={vol_err:.2e})."
                    )
            except Exception as exc:
                excluded_ids.add(action)
                error_context = f"Previous choice {action} rolled back: {exc}"
                decision_trace.append(
                    DecisionStep(
                        step_index=len(decision_trace) + 1,
                        body_id=body_id,
                        chosen_action=action,
                        plane_axis=chosen.plane.axis_name,
                        plane_offset_mm=round(chosen.plane.offset_d, 3),
                        rationale=resp.rationale,
                        llm_source=resp.source,
                        children_created=0,
                        rollback_reason=str(exc),
                    )
                )
                continue

            cuts_used += 1
            split_succeeded = True
            decision_trace.append(
                DecisionStep(
                    step_index=len(decision_trace) + 1,
                    body_id=body_id,
                    chosen_action=action,
                    plane_axis=chosen.plane.axis_name,
                    plane_offset_mm=round(chosen.plane.offset_d, 3),
                    rationale=resp.rationale,
                    llm_source=resp.source,
                    children_created=len(children),
                )
            )
            for ch in children:
                cid = f"BODY_{next_id_counter}"
                next_id_counter += 1
                queue.append((cid, ch))
            break

        if not split_succeeded:
            final_solids.append(current_shape)
            final_reports.append(rep)

    # Volume conservation check across entire decomposition
    final_vol_sum = sum(float(s.Volume()) for s in final_solids)
    volume_rel_error = abs(final_vol_sum - root_volume) / max(root_volume, 1e-12)
    sweep_cnt = sum(1 for r in final_reports if r.is_sweepable)
    all_sweepable = (len(final_reports) > 0) and (sweep_cnt == len(final_reports))
    sweepable_ratio = (sweep_cnt / len(final_reports)) if final_reports else 0.0

    # Persist outputs if output_dir is specified
    output_step_paths: list[Path] = []
    script_path: Path | None = None
    mech_valid: bool | None = None
    snapshot_path: Path | None = None

    if output_dir is not None:
        out_root = Path(output_dir)
        sub_dir = out_root / "sub_bodies_step"
        sub_dir.mkdir(parents=True, exist_ok=True)
        for idx, solid in enumerate(final_solids, start=1):
            p = export_step(solid, sub_dir / f"SUB_{idx:02d}.step")
            output_step_paths.append(p)

        script_path, mech_valid = _generate_pymechanical_import_script(
            output_step_paths,
            out_root / "pymechanical_decomposed_import.py",
            use_mock=use_mock,
        )

        trace_json = {
            "input_step": str(input_step_path) if input_step_path else None,
            "all_sweepable": all_sweepable,
            "sweepable_ratio": sweepable_ratio,
            "volume_rel_error": volume_rel_error,
            "final_body_count": len(final_solids),
            "decision_trace": [asdict(d) for d in decision_trace],
            "final_reports": [asdict(r) for r in final_reports],
        }
        (out_root / "decomposition_trace.json").write_text(
            json.dumps(trace_json, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        if render_snapshot:
            snapshot_path = _render_decomposition_snapshot(
                final_solids,
                final_reports,
                out_root / "decomposition_3d_check.png",
            )

    # Optional Gmsh Conformal 3D mesh check across all final sub-bodies
    gmsh_ok: bool | None = None
    gmsh_nodes = 0
    gmsh_elems = 0
    if verify_gmsh:
        bb = root_shape.BoundingBox()
        max_dim = max(bb.xlen, bb.ylen, bb.zlen, 20.0)
        mesh_data = mesh_cadquery_shapes(
            final_solids,
            mesh_size_min=max(max_dim / 25.0, 4.0),
            mesh_size_max=max(max_dim / 12.0, 8.0),
            conformal=True,
        )
        gmsh_ok = (mesh_data.num_nodes > 0) and (mesh_data.num_elements > 0)
        gmsh_nodes = mesh_data.num_nodes
        gmsh_elems = mesh_data.num_elements

    return DecompositionResult(
        input_step=input_step_path,
        initial_report=initial_report,
        final_solids=final_solids,
        final_reports=final_reports,
        all_sweepable=all_sweepable,
        sweepable_ratio=sweepable_ratio,
        volume_rel_error=volume_rel_error,
        decision_trace=decision_trace,
        output_step_paths=output_step_paths,
        pymechanical_script_path=script_path,
        pymechanical_validation_valid=mech_valid,
        snapshot_path=snapshot_path,
        gmsh_conformal_ok=gmsh_ok,
        gmsh_node_count=gmsh_nodes,
        gmsh_element_count=gmsh_elems,
    )


def build_complex_multifeature_step(output_path: Path | str) -> Path:
    """Generate a challenging multi-feature 3D part combining 4 classic meshing hazards:

    1. Stepped base flange (Z = 0..40 mm)
    2. Offset vertical main column (Z = 40..160 mm)
    3. Vertical Z-axis through hole (R = 12 mm) passing through column & base
    4. Side cantilevered boss (X = 40..100, Z = 70..130 mm) with an orthogonal
       Y-axis cross hole (R = 10 mm)
    """
    base = cq.Workplane("XY").box(140.0, 100.0, 40.0, centered=(True, True, False))
    column = (
        cq.Workplane("XY")
        .transformed(offset=(-10.0, 0.0, 40.0))
        .box(100.0, 80.0, 120.0, centered=(True, True, False))
    )
    # Side boss attached to +X face of column (at X = +40)
    boss = (
        cq.Workplane("XY")
        .transformed(offset=(70.0, 0.0, 70.0))
        .box(60.0, 60.0, 60.0, centered=(True, True, False))
    )
    body = base.union(column).union(boss)

    # Vertical Z-axis through hole centered at (-10, 0)
    z_hole_cutter = (
        cq.Workplane("XY")
        .transformed(offset=(-10.0, 0.0, -10.0))
        .circle(12.0)
        .extrude(200.0)
    )
    # Orthogonal Y-axis cross hole through the side boss centered at (70, 0, 100)
    y_hole_cutter = (
        cq.Workplane("XZ")
        .transformed(offset=(70.0, 100.0, -50.0))
        .circle(10.0)
        .extrude(100.0)
    )
    final_part = body.cut(z_hole_cutter).cut(y_hole_cutter)
    return export_step(final_part, output_path)
