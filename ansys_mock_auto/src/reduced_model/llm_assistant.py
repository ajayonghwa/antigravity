"""Local LLM Natural-Language Patch Assistant for Stage 1/2 Tuning & Connections.

Designed specifically for offline quantized local LLMs (**PolyStrata + Gemma 4 26B Q4**):
instead of asking the LLM to generate free-form Python/APDL, the assistant translates
natural-language engineering instructions (Korean or English) into a strictly validated
JSON patch list (``update_variable``, ``change_section_type``, ``add_connection``,
``remove_connection``). Every patch is verified against physical rules (``0 <= R_in < R_out``,
valid part/slice IDs, valid connection types) before mutating the assembly or YAML sheet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Sequence

import config
from src.llm_hooks.fallback import (
    BaseLLMHook,
    GeometryDecisionRequest,
    GeometryDecisionResponse,
    MockLLMHook,
    create_llm_hook,
)
from .sections import ParametricSectionSpec, VALID_SECTION_TYPES, validate_parametric_section
from .stage1_part import ReducedPartSpec, ReducedSliceSpec
from .stage2_assembly import (
    AssemblyConnectionSpec,
    NodeRef,
    ReducedAssemblySpec,
    TuningSheet,
    TuningVariable,
    VALID_CONNECTION_TYPES,
    apply_tuning_sheet_to_assembly,
    generate_tuning_sheet,
)

ALLOWED_PATCH_OPS: list[str] = [
    "APPLY_PATCHES",
    "NO_CHANGE",
]


@dataclass(frozen=True)
class AssistantPatchReport:
    """Audit record returned after applying a natural-language instruction via LLM."""

    instruction: str
    llm_source: str
    rationale: str
    applied_patches: list[dict[str, Any]]
    updated_assembly: ReducedAssemblySpec
    updated_sheet: TuningSheet


def _summarize_assembly_for_llm(
    assembly: ReducedAssemblySpec,
    sheet: TuningSheet,
) -> dict[str, Any]:
    """Build a compact JSON summary that fits cleanly inside Gemma 4 26B Q4 context."""
    return {
        "assembly_name": assembly.assembly_name,
        "parts": [
            {
                "part_name": p.part_name,
                "z_range_mm": [
                    round(min(c[2] for c in p.nodes.values()), 2),
                    round(max(c[2] for c in p.nodes.values()), 2),
                ],
                "slices": [
                    {
                        "label": sl.label,
                        "z_mm": [round(sl.z_min_mm, 2), round(sl.z_max_mm, 2)],
                        "section_type": sl.section.section_type,
                        "params": sl.section.params,
                        "bounds": {k: list(v) for k, v in sl.section.param_bounds.items()},
                        "warnings": sl.section.outlier_warnings,
                    }
                    for sl in p.slices
                ],
            }
            for p in assembly.parts
        ],
        "connections": [c.to_dict() for c in assembly.connections],
        "variables": [
            {
                "id": v.var_id,
                "section_type": v.section_type,
                "param": v.param,
                "value": v.value,
                "bounds": list(v.bounds),
                "enabled": v.enabled,
                "warning": v.warning,
            }
            for v in sheet.variables
        ],
        "allowed_patch_schema": {
            "update_variable": {"op": "update_variable", "id": "PART.SLICE.PARAM", "value": "optional float", "bounds": "[min, max] optional", "enabled": "optional bool", "note": "optional str"},
            "change_section_type": {"op": "change_section_type", "part": "PART", "slice": "SLICE_01", "section_type": list(VALID_SECTION_TYPES), "params": {"param": 100.0}, "param_bounds": {"param": [90.0, 110.0]}, "note": "optional str"},
            "add_connection": {"op": "add_connection", "connection_id": "CONN_01", "conn_type": list(VALID_CONNECTION_TYPES), "part_a": "PART_A", "z_a_mm": 100.0, "part_b": "PART_B or null", "z_b_mm": 100.0, "dofs": ["UX", "UY", "UZ"], "stiffness": {"kx": 5e5}, "tunable_scale_bounds": [0.2, 5.0], "slave_targets": [{"part_name": "P", "z_mm": 100.0}], "note": "optional str"},
            "remove_connection": {"op": "remove_connection", "connection_id": "CONN_01"},
        },
    }


def _mock_nl_patch_handler(request: GeometryDecisionRequest) -> GeometryDecisionResponse:
    """Deterministic Korean/English NL-to-Patch parser used when ``USE_MOCK_LLM=True``."""
    inst = str(request.geometry_summary.get("user_instruction", ""))
    inst_u = inst.upper()
    summary = request.geometry_summary
    variables: list[dict[str, Any]] = summary.get("variables", [])
    parts: list[dict[str, Any]] = summary.get("parts", [])
    part_names = [p["part_name"] for p in parts]

    patches: list[dict[str, Any]] = []

    # Identify mentioned part & slice
    mentioned_parts = [pn for pn in part_names if pn.upper() in inst_u]
    slice_match = re.search(r"SLICE_\d+", inst_u)
    target_slice = slice_match.group(0) if slice_match else None

    # 1) Section type change request (e.g., "RECT로 바꾸고...", "to RECT")
    sec_change = re.search(
        r"(?:TO\s+(CTUBE|CSOLID|RECT|HREC|ASEC)|(CTUBE|CSOLID|RECT|HREC|ASEC)\s*(?:으로|로))",
        inst_u,
    )
    if sec_change and mentioned_parts:
        new_st = sec_change.group(1) or sec_change.group(2)
        part_name = mentioned_parts[0]
        sl_label = target_slice or parts[part_names.index(part_name)]["slices"][0]["label"]
        params: dict[str, float] = {}
        bounds: dict[str, list[float]] = {}
        for pname in ("R_in", "R_out", "B", "H", "t"):
            m = re.search(
                rf"{pname}\s*=\s*([0-9.eE+-]+)(?:\s*\(\s*([0-9.eE+-]+)\s*[~,-]\s*([0-9.eE+-]+)\s*\))?",
                inst,
                re.IGNORECASE,
            )
            if m:
                val = float(m.group(1))
                params[pname] = val
                if m.group(2) and m.group(3):
                    bounds[pname] = [float(m.group(2)), float(m.group(3))]
                else:
                    bounds[pname] = [round(val * 0.85, 3), round(val * 1.15, 3)]
        if new_st == "RECT" and "B" not in params:
            params = {"B": 100.0, "H": 100.0}
            bounds = {"B": [85.0, 115.0], "H": [85.0, 115.0]}
        elif new_st == "CSOLID" and "R_out" not in params:
            params = {"R_out": 80.0}
            bounds = {"R_out": [70.0, 90.0]}
        elif new_st == "CTUBE" and ("R_in" not in params or "R_out" not in params):
            params = {"R_in": 80.0, "R_out": 100.0}
            bounds = {"R_in": [75.0, 85.0], "R_out": [95.0, 105.0]}
        patches.append(
            {
                "op": "change_section_type",
                "part": part_name,
                "slice": sl_label,
                "section_type": new_st,
                "params": params,
                "param_bounds": bounds,
                "note": f"NL 요청으로 {new_st} 단면 전환",
            }
        )

    # 2) Inter-part connection addition (CP / MPC184 / RIGID_BEAM / COMBIN14 / RBE3)
    conn_type_match = re.search(r"\b(CP|MPC184|RIGID_BEAM|COMBIN14|RBE3)\b", inst_u)
    if conn_type_match and len(mentioned_parts) >= 1 and ("연결" in inst or "묶" in inst or "CONNECT" in inst_u or "ADD" in inst_u):
        ctype = conn_type_match.group(1)
        z_matches = [float(z) for z in re.findall(r"Z\s*=\s*([0-9.+-]+)", inst_u)]
        z_a = z_matches[0] if z_matches else 100.0
        z_b = z_matches[1] if len(z_matches) > 1 else z_a
        part_a = mentioned_parts[0]
        part_b = mentioned_parts[1] if len(mentioned_parts) > 1 else None

        # Extract requested DOFs if mentioned
        found_dofs = [d for d in ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ") if re.search(rf"\b{d}\b", inst_u)]
        dofs = found_dofs if found_dofs else ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"]

        # Extract stiffness value for COMBIN14
        stiffness: dict[str, float] = {}
        if ctype == "COMBIN14":
            km = re.search(r"([0-9]+(?:\.[0-9]+)?e[+-]?[0-9]+|[0-9]{4,})", inst, re.IGNORECASE)
            kval = float(km.group(1)) if km else 5.0e5
            if "X/Y" in inst_u or ("X" in inst_u and "Y" in inst_u and "Z" not in inst_u.replace("Z=", "")):
                stiffness = {"kx": kval, "ky": kval}
            else:
                stiffness = {"kx": kval, "ky": kval, "kz": kval}

        tunable_bounds = None
        if "튜닝" in inst or "TUNE" in inst_u:
            tb = re.search(r"([0-9.]+)\s*[~-]\s*([0-9.]+)\s*배", inst)
            tunable_bounds = [float(tb.group(1)), float(tb.group(2))] if tb else [0.2, 5.0]

        conn_id = f"{ctype}_{part_a}_{part_b or 'GND'}_Z{int(round(z_a))}"
        patch_conn: dict[str, Any] = {
            "op": "add_connection",
            "connection_id": conn_id,
            "conn_type": ctype,
            "part_a": part_a,
            "z_a_mm": z_a,
            "part_b": part_b,
            "z_b_mm": z_b,
            "dofs": dofs,
            "stiffness": stiffness,
            "tunable_scale_bounds": tunable_bounds,
            "note": f"NL 지시로 추가된 {ctype} 연결",
        }
        if ctype == "RBE3" and part_b is not None:
            patch_conn["slave_targets"] = [{"part_name": part_b, "z_mm": z_b, "weight": 1.0}]
            patch_conn["part_b"] = None
        patches.append(patch_conn)

    # 3) Upper-bound clamping (e.g., "외반경 상한을 162로", "R_out 상한 165")
    upper_m = re.search(r"(?:상한|MAX|최대)[^\d]{0,12}([0-9]+(?:\.[0-9]+)?)", inst, re.IGNORECASE)
    lower_m = re.search(r"(?:하한|MIN|최소)[^\d]{0,12}([0-9]+(?:\.[0-9]+)?)", inst, re.IGNORECASE)
    if (upper_m or lower_m) and not sec_change:
        target_param = "R_out" if ("외반경" in inst or "외경" in inst or "R_OUT" in inst_u) else (
            "R_in" if ("내반경" in inst or "내경" in inst or "R_IN" in inst_u) else None
        )
        for v in variables:
            if mentioned_parts and v["id"].split(".")[0] not in mentioned_parts:
                continue
            if target_slice and target_slice not in v["id"].upper():
                continue
            if target_param and v["param"] != target_param:
                continue
            lo, hi = float(v["bounds"][0]), float(v["bounds"][1])
            if upper_m:
                hi = float(upper_m.group(1))
            if lower_m:
                lo = float(lower_m.group(1))
            patches.append(
                {
                    "op": "update_variable",
                    "id": v["id"],
                    "bounds": [lo, hi],
                    "note": f"NL 지시로 바운드 보정 [{lo:g}, {hi:g}]",
                }
            )
            break

    # 4) Exclude / freeze variable (e.g., "내경은 튜닝에서 제외", "R_in 고정")
    if any(kw in inst for kw in ("제외", "고정", "끄", "비활성")) or "DISABLE" in inst_u or "FREEZE" in inst_u:
        target_param = "R_in" if ("내반경" in inst or "내경" in inst or "R_IN" in inst_u) else (
            "R_out" if ("외반경" in inst or "외경" in inst or "R_OUT" in inst_u) else None
        )
        for v in variables:
            if mentioned_parts and v["id"].split(".")[0] not in mentioned_parts:
                continue
            if target_slice and target_slice not in v["id"].upper():
                continue
            if target_param and v["param"] != target_param:
                continue
            patches.append(
                {
                    "op": "update_variable",
                    "id": v["id"],
                    "enabled": False,
                    "note": "NL 지시로 튜닝 제외(수동 고정)",
                }
            )
            break

    if not patches:
        return GeometryDecisionResponse(
            selected_action="NO_CHANGE",
            rationale="Mock NL assistant did not detect an actionable patch pattern.",
            parameters={"patches": []},
            source="mock_nl_assistant",
        )

    return GeometryDecisionResponse(
        selected_action="APPLY_PATCHES",
        rationale=f"Translated instruction into {len(patches)} validated patch(es).",
        parameters={"patches": patches},
        source="mock_nl_assistant",
    )


def create_assistant_mock_llm() -> MockLLMHook:
    """Create a deterministic ``MockLLMHook`` for testing NL patch instructions locally."""
    return MockLLMHook(handler=_mock_nl_patch_handler)


def apply_assistant_patches(
    assembly: ReducedAssemblySpec,
    sheet: TuningSheet,
    patches: Sequence[dict[str, Any]],
) -> tuple[ReducedAssemblySpec, TuningSheet]:
    """Validate and atomically apply structured patches to ``(assembly, sheet)``."""
    cur_assembly = assembly
    cur_sheet = sheet

    for patch in patches:
        op = str(patch.get("op", "")).strip()

        if op == "update_variable":
            var_id = str(patch["id"])
            # Verify variable exists
            _ = cur_sheet.get(var_id)
            new_vars: list[TuningVariable] = []
            for v in cur_sheet.variables:
                if v.var_id != var_id:
                    new_vars.append(v)
                    continue
                new_bounds = (
                    (float(patch["bounds"][0]), float(patch["bounds"][1]))
                    if "bounds" in patch and patch["bounds"] is not None
                    else v.bounds
                )
                if new_bounds[0] > new_bounds[1]:
                    raise ValueError(f"Patch produced invalid bounds for {var_id}: {new_bounds}")
                new_val = float(patch["value"]) if "value" in patch and patch["value"] is not None else v.value
                # Clamp value into updated bounds if it falls outside
                new_val = min(max(new_val, new_bounds[0]), new_bounds[1])
                new_enabled = bool(patch["enabled"]) if "enabled" in patch and patch["enabled"] is not None else v.enabled
                new_note = str(patch["note"]) if "note" in patch and patch["note"] is not None else v.note
                new_vars.append(
                    TuningVariable(
                        var_id=v.var_id,
                        kind=v.kind,
                        part=v.part,
                        target_label=v.target_label,
                        section_type=v.section_type,
                        param=v.param,
                        unit=v.unit,
                        value=new_val,
                        bounds=new_bounds,
                        enabled=new_enabled,
                        warning="",  # Cleared once engineer/LLM explicitly reviewed bounds
                        note=new_note,
                    )
                )
            cur_sheet = TuningSheet(assembly_name=cur_sheet.assembly_name, variables=new_vars)
            cur_assembly = apply_tuning_sheet_to_assembly(cur_assembly, cur_sheet)

        elif op == "change_section_type":
            part_name = str(patch["part"])
            slice_label = str(patch["slice"])
            new_st = str(patch["section_type"]).upper()
            new_params = {k: float(val) for k, val in patch["params"].items()}
            raw_b = patch.get("param_bounds", {})
            new_bounds = {
                k: (float(raw_b[k][0]), float(raw_b[k][1])) if k in raw_b else (val * 0.85, val * 1.15)
                for k, val in new_params.items()
            }
            validate_parametric_section(new_st, new_params, new_bounds)

            new_parts: list[ReducedPartSpec] = []
            found = False
            for p in cur_assembly.parts:
                if p.part_name != part_name:
                    new_parts.append(p)
                    continue
                new_slices: list[ReducedSliceSpec] = []
                for sl in p.slices:
                    if sl.label != slice_label:
                        new_slices.append(sl)
                        continue
                    found = True
                    new_sec = ParametricSectionSpec(
                        section_type=new_st,  # type: ignore[arg-type]
                        params=new_params,
                        param_bounds=new_bounds,
                        asec_base=dict(sl.section.asec_base),
                        include_shear_deformation=sl.section.include_shear_deformation,
                        scan_stats=dict(sl.section.scan_stats),
                        outlier_warnings=[],
                        note=str(patch.get("note", f"Section changed to {new_st}")),
                    )
                    new_slices.append(
                        ReducedSliceSpec(
                            slice_index=sl.slice_index,
                            label=sl.label,
                            z_min_mm=sl.z_min_mm,
                            z_max_mm=sl.z_max_mm,
                            node_bot=sl.node_bot,
                            node_mid=sl.node_mid,
                            node_top=sl.node_top,
                            section=new_sec,
                            mass=sl.mass,
                        )
                    )
                new_parts.append(
                    ReducedPartSpec(
                        part_name=p.part_name,
                        nodes=dict(p.nodes),
                        slices=new_slices,
                        material=p.material,
                        beam_density_zero=p.beam_density_zero,
                        spine_mode=p.spine_mode,
                        source_step=p.source_step,
                        metadata=dict(p.metadata),
                    )
                )
            if not found:
                raise KeyError(f"Slice {part_name}.{slice_label} not found.")
            cur_assembly = ReducedAssemblySpec(
                assembly_name=cur_assembly.assembly_name,
                parts=new_parts,
                connections=list(cur_assembly.connections),
                boundary_conditions=list(cur_assembly.boundary_conditions),
                metadata=dict(cur_assembly.metadata),
            )
            # Rebuild sheet while preserving existing enabled flags & notes on untouched variables
            old_map = {v.var_id: v for v in cur_sheet.variables}
            fresh = generate_tuning_sheet(cur_assembly)
            merged_vars = [
                old_map[v.var_id]
                if (v.var_id in old_map and not v.var_id.startswith(f"{part_name}.{slice_label}."))
                else v
                for v in fresh.variables
            ]
            cur_sheet = TuningSheet(assembly_name=fresh.assembly_name, variables=merged_vars)

        elif op == "add_connection":
            ctype = str(patch["conn_type"]).upper()
            if ctype not in VALID_CONNECTION_TYPES:
                raise ValueError(f"Invalid conn_type {ctype!r}.")
            # Validate part references exist
            part_a = str(patch["part_a"])
            _ = cur_assembly.get_part(part_a)
            part_b = patch.get("part_b")
            if part_b is not None:
                _ = cur_assembly.get_part(str(part_b))
            slaves: list[NodeRef] = []
            for sl_raw in patch.get("slave_targets", []):
                _ = cur_assembly.get_part(str(sl_raw["part_name"]))
                slaves.append(NodeRef.from_dict(sl_raw))

            tsb = patch.get("tunable_scale_bounds")
            new_conn = AssemblyConnectionSpec(
                connection_id=str(patch["connection_id"]),
                conn_type=ctype,  # type: ignore[arg-type]
                node_a=NodeRef(part_a, float(patch["z_a_mm"])),
                node_b=NodeRef(str(part_b), float(patch.get("z_b_mm", patch["z_a_mm"]))) if part_b else None,
                slave_nodes=slaves,
                dofs=tuple(str(d).upper() for d in patch.get("dofs", ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"])),
                stiffness={k: float(v) for k, v in patch.get("stiffness", {}).items()},
                tunable_scale_bounds=(float(tsb[0]), float(tsb[1])) if tsb else None,
                note=str(patch.get("note", "")),
            )
            existing = [c for c in cur_assembly.connections if c.connection_id != new_conn.connection_id]
            cur_assembly = ReducedAssemblySpec(
                assembly_name=cur_assembly.assembly_name,
                parts=list(cur_assembly.parts),
                connections=[*existing, new_conn],
                boundary_conditions=list(cur_assembly.boundary_conditions),
                metadata=dict(cur_assembly.metadata),
            )
            # Refresh tuning sheet so new tunable COMBIN14 variables appear automatically
            old_map = {v.var_id: v for v in cur_sheet.variables}
            fresh = generate_tuning_sheet(cur_assembly)
            merged_vars = [old_map.get(v.var_id, v) for v in fresh.variables]
            cur_sheet = TuningSheet(assembly_name=fresh.assembly_name, variables=merged_vars)

        elif op == "remove_connection":
            cid = str(patch["connection_id"])
            cur_assembly = ReducedAssemblySpec(
                assembly_name=cur_assembly.assembly_name,
                parts=list(cur_assembly.parts),
                connections=[c for c in cur_assembly.connections if c.connection_id != cid],
                boundary_conditions=list(cur_assembly.boundary_conditions),
                metadata=dict(cur_assembly.metadata),
            )
            cur_sheet = TuningSheet(
                assembly_name=cur_sheet.assembly_name,
                variables=[v for v in cur_sheet.variables if not v.var_id.startswith(f"CONN.{cid}.")],
            )
        else:
            raise ValueError(f"Unsupported assistant patch op: {op!r}")

    return cur_assembly, cur_sheet


def edit_assembly_with_llm(
    assembly: ReducedAssemblySpec,
    sheet: TuningSheet,
    instruction: str,
    *,
    llm_hook: BaseLLMHook | None = None,
    use_mock_llm: bool | None = None,
) -> AssistantPatchReport:
    """Ask Local LLM (PolyStrata Gemma 4 26B Q4 or Mock) to edit bounds, sections, or connections."""
    if llm_hook is None:
        mock_mode = config.is_mock_llm(use_mock_llm)
        llm_hook = create_assistant_mock_llm() if mock_mode else create_llm_hook(use_mock=False)

    summary = _summarize_assembly_for_llm(assembly, sheet)
    summary["user_instruction"] = instruction

    req = GeometryDecisionRequest(
        task=(
            "Translate the engineer's user_instruction into a JSON object with keys: "
            "selected_action ('APPLY_PATCHES' or 'NO_CHANGE'), rationale, and "
            "parameters={'patches': [...]}. Each patch must strictly follow allowed_patch_schema, "
            "preserve physical validity (0 <= R_in < R_out, min <= max), and use only existing part names."
        ),
        geometry_summary=summary,
        candidate_actions=ALLOWED_PATCH_OPS,
    )
    resp = llm_hook.decide(req)
    patches = list(resp.parameters.get("patches", []))

    if resp.selected_action == "NO_CHANGE" or not patches:
        return AssistantPatchReport(
            instruction=instruction,
            llm_source=resp.source,
            rationale=resp.rationale,
            applied_patches=[],
            updated_assembly=assembly,
            updated_sheet=sheet,
        )

    updated_asm, updated_sheet = apply_assistant_patches(assembly, sheet, patches)
    return AssistantPatchReport(
        instruction=instruction,
        llm_source=resp.source,
        rationale=resp.rationale,
        applied_patches=patches,
        updated_assembly=updated_asm,
        updated_sheet=updated_sheet,
    )
