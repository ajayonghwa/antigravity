"""Stage 2: Multi-Part Reduced Assembly Composer & Central Tuning Variable Sheet (YAML).

Combines multiple Stage 1 ``ReducedPartSpec`` files into one global assembly
with realistic FEA inter-part connections:
- ``CP``: Coupled DOF sets (coincident nodes or selective DOF release, e.g., UX/UY/UZ pinned)
- ``RBE3``: Multi-node interpolation constraint (1 master <-> N slaves)
- ``MPC184``: Rigid beam (KEYOPT(1)=1) for distant rigid connections (CSYS-rotation safe!)
- ``RIGID_BEAM``: High-stiffness, large-diameter massless beam rigid approximation
- ``COMBIN14``: 6-DOF elastic springs (tunable stiffness supported)

Generates a human-editable, commented ``tuning_variables.yaml`` so engineers (or the
local PolyStrata LLM assistant) can inspect, override, bound-clamp, or exclude
(``enabled: false``) any tuning variable in one place before Stage 3 modal updating.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Sequence

from .models import (
    BeamSegment,
    BoundaryConditionSpec,
    LumpedMassSpec,
    MaterialProps,
    SpringSpec,
    StickBeamModel,
)
from .sections import ParametricSectionSpec, validate_parametric_section
from .stage1_part import ReducedPartSpec, ReducedSliceSpec

ConnectionType = Literal["CP", "RBE3", "MPC184", "RIGID_BEAM", "COMBIN14"]
VALID_CONNECTION_TYPES: tuple[str, ...] = ("CP", "RBE3", "MPC184", "RIGID_BEAM", "COMBIN14")


@dataclass(frozen=True)
class NodeRef:
    """Geometry-based reference to a node on a named part (zero hardcoded node IDs)."""

    part_name: str
    z_mm: float
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {"part_name": self.part_name, "z_mm": float(self.z_mm), "weight": float(self.weight)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NodeRef":
        return cls(
            part_name=str(data["part_name"]),
            z_mm=float(data["z_mm"]),
            weight=float(data.get("weight", 1.0)),
        )


@dataclass(frozen=True)
class AssemblyConnectionSpec:
    """Inter-part or grounded connection in a multi-part reduced assembly."""

    connection_id: str
    conn_type: ConnectionType
    node_a: NodeRef
    node_b: NodeRef | None = None
    # For RBE3: multiple slave node references connected to master ``node_a``
    slave_nodes: list[NodeRef] = field(default_factory=list)
    # For CP / RBE3: active coupled DOFs (e.g. ("UX","UY","UZ") for pinned joint, or all 6)
    dofs: tuple[str, ...] = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")
    # For COMBIN14: directional stiffnesses (N/mm and N*mm/rad)
    stiffness: dict[str, float] = field(default_factory=dict)
    # Optional tuning bounds multiplier for COMBIN14 stiffnesses, e.g., (0.2, 5.0)
    tunable_scale_bounds: tuple[float, float] | None = None
    # For RIGID_BEAM: elastic modulus multiplier & radius
    rigid_beam_ex_mpa: float = 2.1e9
    rigid_beam_radius_mm: float = 200.0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "connection_id": self.connection_id,
            "conn_type": self.conn_type,
            "node_a": self.node_a.to_dict(),
            "node_b": self.node_b.to_dict() if self.node_b else None,
            "slave_nodes": [s.to_dict() for s in self.slave_nodes],
            "dofs": list(self.dofs),
            "stiffness": {k: float(v) for k, v in self.stiffness.items()},
            "tunable_scale_bounds": (
                [float(self.tunable_scale_bounds[0]), float(self.tunable_scale_bounds[1])]
                if self.tunable_scale_bounds
                else None
            ),
            "rigid_beam_ex_mpa": float(self.rigid_beam_ex_mpa),
            "rigid_beam_radius_mm": float(self.rigid_beam_radius_mm),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AssemblyConnectionSpec":
        tsb = data.get("tunable_scale_bounds")
        return cls(
            connection_id=str(data["connection_id"]),
            conn_type=data["conn_type"],
            node_a=NodeRef.from_dict(data["node_a"]),
            node_b=NodeRef.from_dict(data["node_b"]) if data.get("node_b") else None,
            slave_nodes=[NodeRef.from_dict(s) for s in data.get("slave_nodes", [])],
            dofs=tuple(str(d).upper() for d in data.get("dofs", ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"))),
            stiffness={k: float(v) for k, v in data.get("stiffness", {}).items()},
            tunable_scale_bounds=(float(tsb[0]), float(tsb[1])) if tsb else None,
            rigid_beam_ex_mpa=float(data.get("rigid_beam_ex_mpa", 2.1e9)),
            rigid_beam_radius_mm=float(data.get("rigid_beam_radius_mm", 200.0)),
            note=str(data.get("note", "")),
        )


@dataclass(frozen=True)
class AssemblyBCSpec:
    """Geometry-based boundary condition attached to a named part & Z elevation."""

    bc_id: str
    target: NodeRef
    dofs: tuple[str, ...] = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bc_id": self.bc_id,
            "target": self.target.to_dict(),
            "dofs": list(self.dofs),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AssemblyBCSpec":
        return cls(
            bc_id=str(data["bc_id"]),
            target=NodeRef.from_dict(data["target"]),
            dofs=tuple(str(d).upper() for d in data.get("dofs", ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"))),
            note=str(data.get("note", "")),
        )


@dataclass(frozen=True)
class ResolvedConnection:
    """Global-node-ID resolved connection ready for solver assembly & APDL generation."""

    connection_id: str
    conn_type: ConnectionType
    node_i: int
    node_j: int | None
    slave_node_ids: list[int]
    slave_weights: list[float]
    dofs: tuple[str, ...]
    stiffness: dict[str, float]
    rigid_beam_ex_mpa: float = 2.1e9
    rigid_beam_radius_mm: float = 200.0
    note: str = ""


@dataclass(frozen=True)
class ReducedAssemblySpec:
    """Stage 2 artifact combining multiple parts, inter-part connections, and BCs."""

    assembly_name: str
    parts: list[ReducedPartSpec]
    connections: list[AssemblyConnectionSpec] = field(default_factory=list)
    boundary_conditions: list[AssemblyBCSpec] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def get_part(self, part_name: str) -> ReducedPartSpec:
        for p in self.parts:
            if p.part_name == part_name:
                return p
        raise KeyError(f"Unknown part {part_name!r}; available: {[p.part_name for p in self.parts]}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "assembly_name": self.assembly_name,
            "parts": [p.to_dict() for p in self.parts],
            "connections": [c.to_dict() for c in self.connections],
            "boundary_conditions": [b.to_dict() for b in self.boundary_conditions],
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReducedAssemblySpec":
        return cls(
            assembly_name=str(data["assembly_name"]),
            parts=[ReducedPartSpec.from_dict(p) for p in data["parts"]],
            connections=[AssemblyConnectionSpec.from_dict(c) for c in data.get("connections", [])],
            boundary_conditions=[AssemblyBCSpec.from_dict(b) for b in data.get("boundary_conditions", [])],
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True)
class CompiledAssembly:
    """Solver- and APDL-ready compiled global assembly with non-overlapping node/section IDs."""

    assembly_name: str
    stick_model: StickBeamModel
    segment_sections: dict[int, ParametricSectionSpec]
    segment_materials: dict[int, MaterialProps]
    segment_part_names: dict[int, str]
    resolved_connections: list[ResolvedConnection]
    part_node_maps: dict[str, dict[int, int]]  # part_name -> {local_nid: global_nid}


@dataclass(frozen=True)
class TuningVariable:
    """Single entry in the central human/LLM-editable ``tuning_variables.yaml`` sheet."""

    var_id: str
    kind: Literal["section_param", "spring_stiffness"]
    part: str
    target_label: str  # slice_label or connection_id
    section_type: str  # CTUBE / CSOLID / RECT / HREC / ASEC / COMBIN14
    param: str  # R_in, R_out, B, H, t, scale_iyy, kx, krx, ...
    unit: str
    value: float
    bounds: tuple[float, float]
    enabled: bool = True
    warning: str = ""
    note: str = ""


@dataclass(frozen=True)
class TuningSheet:
    """Central collection of all tuning variables for an assembly."""

    assembly_name: str
    variables: list[TuningVariable]

    def get(self, var_id: str) -> TuningVariable:
        for v in self.variables:
            if v.var_id == var_id:
                return v
        raise KeyError(f"Unknown tuning variable ID {var_id!r}.")


def compose_reduced_assembly(
    parts: Sequence[ReducedPartSpec],
    *,
    assembly_name: str = "REDUCED_ASSEMBLY",
    connections: Sequence[AssemblyConnectionSpec] = (),
    boundary_conditions: Sequence[AssemblyBCSpec] = (),
) -> ReducedAssemblySpec:
    """Create a validated Stage 2 ``ReducedAssemblySpec`` from multiple Stage 1 parts."""
    names = [p.part_name for p in parts]
    if len(names) != len(set(names)):
        raise ValueError(f"Duplicate part names in assembly: {names}")
    part_set = set(names)
    for conn in connections:
        if conn.conn_type not in VALID_CONNECTION_TYPES:
            raise ValueError(f"Unsupported connection type {conn.conn_type!r}.")
        if conn.node_a.part_name not in part_set:
            raise KeyError(f"Connection {conn.connection_id!r} references unknown part {conn.node_a.part_name!r}.")
        if conn.node_b is not None and conn.node_b.part_name not in part_set:
            raise KeyError(f"Connection {conn.connection_id!r} references unknown part {conn.node_b.part_name!r}.")
        for sl in conn.slave_nodes:
            if sl.part_name not in part_set:
                raise KeyError(f"Connection {conn.connection_id!r} slave references unknown part {sl.part_name!r}.")
    for bc in boundary_conditions:
        if bc.target.part_name not in part_set:
            raise KeyError(f"BC {bc.bc_id!r} references unknown part {bc.target.part_name!r}.")

    return ReducedAssemblySpec(
        assembly_name=assembly_name,
        parts=list(parts),
        connections=list(connections),
        boundary_conditions=list(boundary_conditions),
        metadata={"part_names": names, "total_mass_kg": round(sum(p.total_mass_tonne for p in parts) * 1000.0, 6)},
    )


def save_reduced_assembly(assembly: ReducedAssemblySpec, output_path: Path | str) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(assembly.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_reduced_assembly(path: Path | str) -> ReducedAssemblySpec:
    return ReducedAssemblySpec.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def generate_tuning_sheet(assembly: ReducedAssemblySpec) -> TuningSheet:
    """Collect every part's section parameters & tunable spring stiffnesses into one central sheet."""
    variables: list[TuningVariable] = []

    for part in assembly.parts:
        for sl in part.slices:
            sec = sl.section
            warn_str = " | ".join(sec.outlier_warnings)
            for pname, pval in sec.params.items():
                lo, hi = sec.param_bounds.get(pname, (pval * 0.5, pval * 1.5))
                unit = "ratio" if sec.section_type == "ASEC" else "mm"
                variables.append(
                    TuningVariable(
                        var_id=f"{part.part_name}.{sl.label}.{pname}",
                        kind="section_param",
                        part=part.part_name,
                        target_label=sl.label,
                        section_type=sec.section_type,
                        param=pname,
                        unit=unit,
                        value=round(float(pval), 6),
                        bounds=(round(float(lo), 6), round(float(hi), 6)),
                        enabled=True,
                        warning=warn_str if pname in {"R_out", "R_in", "B", "H"} else "",
                        note=sec.note,
                    )
                )

    for conn in assembly.connections:
        if conn.conn_type == "COMBIN14" and conn.tunable_scale_bounds is not None:
            s_lo, s_hi = conn.tunable_scale_bounds
            for dof_key, kval in conn.stiffness.items():
                if kval <= 0.0:
                    continue
                unit = "N*mm/rad" if dof_key.lower().startswith("kr") else "N/mm"
                variables.append(
                    TuningVariable(
                        var_id=f"CONN.{conn.connection_id}.{dof_key}",
                        kind="spring_stiffness",
                        part="ASSEMBLY_CONNECTIONS",
                        target_label=conn.connection_id,
                        section_type="COMBIN14",
                        param=dof_key,
                        unit=unit,
                        value=float(kval),
                        bounds=(float(kval * s_lo), float(kval * s_hi)),
                        enabled=True,
                        warning="",
                        note=conn.note or f"{conn.node_a.part_name}(Z={conn.node_a.z_mm}) <-> {conn.node_b.part_name if conn.node_b else 'GROUND'}",
                    )
                )

    return TuningSheet(assembly_name=assembly.assembly_name, variables=variables)


def _yaml_quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def save_tuning_sheet_yaml(sheet: TuningSheet, output_path: Path | str) -> Path:
    """Write a clean, human-editable YAML file with explanatory Korean/English comments."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "# =============================================================================",
        f"# 중앙 튜닝 변수 시트 (Assembly: {sheet.assembly_name})",
        "# -----------------------------------------------------------------------------",
        "# 사용법:",
        "#   - enabled: true  -> Stage 3 자동 최적화 대상에 포함 (bounds 범위 안에서 튜닝)",
        "#   - enabled: false -> 튜닝에서 제외하고 아래 value 값으로 수동 고정",
        "#   - value / bounds -> 직접 숫자를 수정하거나 Local LLM 자연어 명령으로 보정 가능",
        "# =============================================================================",
        f"assembly_name: {_yaml_quote(sheet.assembly_name)}",
        "variables:",
    ]

    current_part = None
    for v in sheet.variables:
        if v.part != current_part:
            current_part = v.part
            lines.append(f"  # --- [{current_part}] ---")
        if v.warning:
            lines.append(f"  # WARNING: {v.warning}")
        lines.extend(
            [
                f"  - id: {_yaml_quote(v.var_id)}",
                f"    kind: {_yaml_quote(v.kind)}",
                f"    part: {_yaml_quote(v.part)}",
                f"    target: {_yaml_quote(v.target_label)}",
                f"    section_type: {_yaml_quote(v.section_type)}",
                f"    param: {_yaml_quote(v.param)}",
                f"    unit: {_yaml_quote(v.unit)}",
                f"    value: {v.value:g}",
                f"    bounds: [{v.bounds[0]:g}, {v.bounds[1]:g}]",
                f"    enabled: {'true' if v.enabled else 'false'}",
                f"    note: {_yaml_quote(v.note)}",
            ]
        )
        if v.warning:
            lines.append(f"    warning: {_yaml_quote(v.warning)}")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _strip_yaml_comment(line: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(line):
        if ch in {'"', "'"}:
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch and (idx == 0 or line[idx - 1] != "\\"):
                in_quote = None
        elif ch == "#" and in_quote is None:
            return line[:idx]
    return line


def _parse_yaml_scalar(raw: str) -> Any:
    s = raw.strip()
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if s.lower() in {"null", "none", "~"}:
        return None
    if s.startswith("[") and s.endswith("]"):
        return ast.literal_eval(s)
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return ast.literal_eval(s)
    try:
        return float(s) if ("." in s or "e" in s.lower()) else int(s)
    except ValueError:
        return s


def load_tuning_sheet_yaml(path: Path | str) -> TuningSheet:
    """Load ``tuning_variables.yaml`` using PyYAML if installed, else zero-dep stdlib parser."""
    text = Path(path).read_text(encoding="utf-8")
    data: dict[str, Any]
    try:
        import yaml  # type: ignore[import-untyped]

        data = yaml.safe_load(text)
    except ImportError:
        # Zero-dependency fallback parser for our structured tuning_variables.yaml format
        assembly_name = "REDUCED_ASSEMBLY"
        items: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for raw_line in text.splitlines():
            clean = _strip_yaml_comment(raw_line).rstrip()
            if not clean.strip():
                continue
            stripped = clean.lstrip()
            if stripped.startswith("assembly_name:"):
                assembly_name = str(_parse_yaml_scalar(stripped.split(":", 1)[1]))
            elif stripped == "variables:":
                continue
            elif stripped.startswith("- "):
                if current is not None:
                    items.append(current)
                current = {}
                kv = stripped[2:].strip()
                if ":" in kv:
                    k, v = kv.split(":", 1)
                    current[k.strip()] = _parse_yaml_scalar(v)
            elif current is not None and ":" in stripped:
                k, v = stripped.split(":", 1)
                current[k.strip()] = _parse_yaml_scalar(v)
        if current is not None:
            items.append(current)
        data = {"assembly_name": assembly_name, "variables": items}

    variables: list[TuningVariable] = []
    for item in data.get("variables", []):
        b = item["bounds"]
        variables.append(
            TuningVariable(
                var_id=str(item["id"]),
                kind=item["kind"],
                part=str(item["part"]),
                target_label=str(item["target"]),
                section_type=str(item["section_type"]),
                param=str(item["param"]),
                unit=str(item.get("unit", "")),
                value=float(item["value"]),
                bounds=(float(b[0]), float(b[1])),
                enabled=bool(item.get("enabled", True)),
                warning=str(item.get("warning", "")),
                note=str(item.get("note", "")),
            )
        )
    return TuningSheet(assembly_name=str(data.get("assembly_name", "REDUCED_ASSEMBLY")), variables=variables)


def apply_tuning_sheet_to_assembly(
    assembly: ReducedAssemblySpec,
    sheet: TuningSheet,
) -> ReducedAssemblySpec:
    """Apply values & bounds from ``TuningSheet`` onto a ``ReducedAssemblySpec`` with validation."""
    sec_updates: dict[tuple[str, str], dict[str, tuple[float, tuple[float, float], str]]] = {}
    conn_updates: dict[str, dict[str, float]] = {}

    for v in sheet.variables:
        if v.bounds[0] > v.bounds[1]:
            raise ValueError(f"Invalid bounds for {v.var_id}: {v.bounds}")
        if v.kind == "section_param":
            sec_updates.setdefault((v.part, v.target_label), {})[v.param] = (v.value, v.bounds, v.note)
        elif v.kind == "spring_stiffness":
            conn_updates.setdefault(v.target_label, {})[v.param] = v.value

    new_parts: list[ReducedPartSpec] = []
    for part in assembly.parts:
        new_slices: list[ReducedSliceSpec] = []
        for sl in part.slices:
            upd = sec_updates.get((part.part_name, sl.label))
            if upd:
                new_p = {k: vals[0] for k, vals in upd.items()}
                new_b = {k: vals[1] for k, vals in upd.items()}
                last_note = next((vals[2] for vals in upd.values() if vals[2]), sl.section.note)
                new_sec = sl.section.with_updated_params(new_p, new_b, note=last_note)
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
            else:
                new_slices.append(sl)
        new_parts.append(
            ReducedPartSpec(
                part_name=part.part_name,
                nodes=dict(part.nodes),
                slices=new_slices,
                material=part.material,
                beam_density_zero=part.beam_density_zero,
                spine_mode=part.spine_mode,
                source_step=part.source_step,
                metadata=dict(part.metadata),
            )
        )

    new_conns: list[AssemblyConnectionSpec] = []
    for conn in assembly.connections:
        cupd = conn_updates.get(conn.connection_id)
        if cupd:
            merged_k = dict(conn.stiffness)
            merged_k.update(cupd)
            new_conns.append(
                AssemblyConnectionSpec(
                    connection_id=conn.connection_id,
                    conn_type=conn.conn_type,
                    node_a=conn.node_a,
                    node_b=conn.node_b,
                    slave_nodes=list(conn.slave_nodes),
                    dofs=conn.dofs,
                    stiffness=merged_k,
                    tunable_scale_bounds=conn.tunable_scale_bounds,
                    rigid_beam_ex_mpa=conn.rigid_beam_ex_mpa,
                    rigid_beam_radius_mm=conn.rigid_beam_radius_mm,
                    note=conn.note,
                )
            )
        else:
            new_conns.append(conn)

    return ReducedAssemblySpec(
        assembly_name=assembly.assembly_name,
        parts=new_parts,
        connections=new_conns,
        boundary_conditions=list(assembly.boundary_conditions),
        metadata=dict(assembly.metadata),
    )


def compile_assembly(assembly: ReducedAssemblySpec) -> CompiledAssembly:
    """Compile a multi-part ``ReducedAssemblySpec`` into global node/element tables."""
    global_nodes: dict[int, tuple[float, float, float]] = {}
    part_node_maps: dict[str, dict[int, int]] = {}
    segments: list[BeamSegment] = []
    lumped_masses: list[LumpedMassSpec] = []
    segment_sections: dict[int, ParametricSectionSpec] = {}
    segment_materials: dict[int, MaterialProps] = {}
    segment_part_names: dict[int, str] = {}

    next_nid = 1
    next_seg_id = 1
    next_mass_id = 1

    for part in assembly.parts:
        nmap: dict[int, int] = {}
        for local_nid in sorted(part.nodes.keys()):
            global_nodes[next_nid] = part.nodes[local_nid]
            nmap[local_nid] = next_nid
            next_nid += 1
        part_node_maps[part.part_name] = nmap

        for sl in part.slices:
            b_props = sl.section.to_beam_section_props(poissons_ratio=part.material.poissons_ratio)
            g_bot = nmap[sl.node_bot]
            g_mid = nmap[sl.node_mid]
            g_top = nmap[sl.node_top]

            # Lower and upper half-segments of slice
            for suffix, ni, nj, z0, z1 in (
                ("LOWER", g_bot, g_mid, sl.z_min_mm, global_nodes[g_mid][2]),
                ("UPPER", g_mid, g_top, global_nodes[g_mid][2], sl.z_max_mm),
            ):
                segments.append(
                    BeamSegment(
                        segment_id=next_seg_id,
                        label=f"{part.part_name}.{sl.label}_{suffix}",
                        node_i=ni,
                        node_j=nj,
                        section=b_props,
                        z_min_mm=z0,
                        z_max_mm=z1,
                    )
                )
                segment_sections[next_seg_id] = sl.section
                segment_materials[next_seg_id] = part.material
                segment_part_names[next_seg_id] = part.part_name
                next_seg_id += 1

            lumped_masses.append(
                LumpedMassSpec(
                    mass_id=next_mass_id,
                    label=f"{part.part_name}.{sl.label}",
                    attached_node_id=nmap[sl.mass.attached_node_id],
                    mass_tonne=sl.mass.mass_tonne,
                    cog_mm=sl.mass.cog_mm,
                    inertia_cog_tonne_mm2=sl.mass.inertia_cog_tonne_mm2,
                    principal_inertia_tonne_mm2=sl.mass.principal_inertia_tonne_mm2,
                    principal_axes_3x3=sl.mass.principal_axes_3x3,
                )
            )
            next_mass_id += 1

    def _resolve_ref(ref: NodeRef) -> int:
        part = assembly.get_part(ref.part_name)
        local_nid, _ = part.find_nearest_node_at_z(ref.z_mm)
        return part_node_maps[ref.part_name][local_nid]

    resolved_conns: list[ResolvedConnection] = []
    springs: list[SpringSpec] = []
    next_spr_id = 1

    for conn in assembly.connections:
        ni = _resolve_ref(conn.node_a)
        nj = _resolve_ref(conn.node_b) if conn.node_b is not None else None
        slaves = [_resolve_ref(s) for s in conn.slave_nodes]
        weights = [float(s.weight) for s in conn.slave_nodes]

        resolved_conns.append(
            ResolvedConnection(
                connection_id=conn.connection_id,
                conn_type=conn.conn_type,
                node_i=ni,
                node_j=nj,
                slave_node_ids=slaves,
                slave_weights=weights,
                dofs=conn.dofs,
                stiffness=dict(conn.stiffness),
                rigid_beam_ex_mpa=conn.rigid_beam_ex_mpa,
                rigid_beam_radius_mm=conn.rigid_beam_radius_mm,
                note=conn.note,
            )
        )
        if conn.conn_type == "COMBIN14":
            springs.append(
                SpringSpec(
                    spring_id=next_spr_id,
                    label=conn.connection_id,
                    node_i=ni,
                    node_j=nj,
                    kx=float(conn.stiffness.get("kx", 0.0)),
                    ky=float(conn.stiffness.get("ky", 0.0)),
                    kz=float(conn.stiffness.get("kz", 0.0)),
                    krx=float(conn.stiffness.get("krx", 0.0)),
                    kry=float(conn.stiffness.get("kry", 0.0)),
                    krz=float(conn.stiffness.get("krz", 0.0)),
                )
            )
            next_spr_id += 1

    bcs = [
        BoundaryConditionSpec(node_id=_resolve_ref(bc.target), dofs=bc.dofs)
        for bc in assembly.boundary_conditions
    ]

    default_mat = assembly.parts[0].material if assembly.parts else MaterialProps()
    all_dens_zero = all(p.beam_density_zero for p in assembly.parts)
    stick = StickBeamModel(
        name=assembly.assembly_name,
        nodes=global_nodes,
        segments=segments,
        lumped_masses=lumped_masses,
        material=default_mat,
        beam_density_zero=all_dens_zero,
        springs=springs,
        boundary_conditions=bcs,
        source_step=assembly.parts[0].source_step if len(assembly.parts) == 1 else None,
    )

    return CompiledAssembly(
        assembly_name=assembly.assembly_name,
        stick_model=stick,
        segment_sections=segment_sections,
        segment_materials=segment_materials,
        segment_part_names=segment_part_names,
        resolved_connections=resolved_conns,
        part_node_maps=part_node_maps,
    )
