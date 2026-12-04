"""Stage 1: Single-Part Reduced Beam Builder (STEP -> parametric part JSON, no modal solve).

Workflow Stage 1 builds one component at a time:
1. Slices a 3D STEP/STP part along requested Z planes.
2. Computes exact per-slice Mass, CoG, and 6-component Inertia Tensors.
3. Multi-point scans each slice to infer parametric cross-sections
   (``CTUBE``, ``CSOLID``, ``RECT``, ``HREC``, ``ASEC``) and physical ``[min, max]``
   dimension bounds, flagging small-attachment outlier spikes (lugs/brackets).
4. Saves a portable ``<part>.reduced.json`` ready for Stage 2 multi-part assembly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Sequence

import cadquery as cq

import config
from src.geometry.slicer import export_step, slice_solid_by_z
from src.workflows.z_slice_inertia import (
    InertiaTensor,
    compute_mass_properties,
    kg_m3_to_tonne_mm3,
    load_step_shape,
)
from .extractor import SpineMode, _principal_inertia_and_axes
from .models import LumpedMassSpec, MaterialProps
from .sections import ParametricSectionSpec, SectionType, scan_slice_parametric_section


@dataclass(frozen=True)
class ReducedSliceSpec:
    """One Z-slice inside a reduced part (2 sub-beams + 1 CoG MASS21 + parametric section)."""

    slice_index: int
    label: str
    z_min_mm: float
    z_max_mm: float
    node_bot: int
    node_mid: int
    node_top: int
    section: ParametricSectionSpec
    mass: LumpedMassSpec

    def to_dict(self) -> dict[str, Any]:
        return {
            "slice_index": self.slice_index,
            "label": self.label,
            "z_min_mm": self.z_min_mm,
            "z_max_mm": self.z_max_mm,
            "node_bot": self.node_bot,
            "node_mid": self.node_mid,
            "node_top": self.node_top,
            "section": self.section.to_dict(),
            "mass": {
                "mass_id": self.mass.mass_id,
                "label": self.mass.label,
                "attached_node_id": self.mass.attached_node_id,
                "mass_tonne": self.mass.mass_tonne,
                "cog_mm": list(self.mass.cog_mm),
                "inertia_cog_tonne_mm2": {
                    "Ixx": self.mass.inertia_cog_tonne_mm2.Ixx,
                    "Iyy": self.mass.inertia_cog_tonne_mm2.Iyy,
                    "Izz": self.mass.inertia_cog_tonne_mm2.Izz,
                    "Ixy": self.mass.inertia_cog_tonne_mm2.Ixy,
                    "Ixz": self.mass.inertia_cog_tonne_mm2.Ixz,
                    "Iyz": self.mass.inertia_cog_tonne_mm2.Iyz,
                },
                "principal_inertia_tonne_mm2": list(self.mass.principal_inertia_tonne_mm2),
                "principal_axes_3x3": [list(row) for row in self.mass.principal_axes_3x3],
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReducedSliceSpec":
        md = data["mass"]
        it = md["inertia_cog_tonne_mm2"]
        tensor = InertiaTensor(
            Ixx=float(it["Ixx"]),
            Iyy=float(it["Iyy"]),
            Izz=float(it["Izz"]),
            Ixy=float(it["Ixy"]),
            Ixz=float(it["Ixz"]),
            Iyz=float(it["Iyz"]),
        )
        p_axes = tuple(tuple(float(v) for v in row) for row in md["principal_axes_3x3"])
        p_inert = tuple(float(v) for v in md["principal_inertia_tonne_mm2"])
        mass_spec = LumpedMassSpec(
            mass_id=int(md["mass_id"]),
            label=str(md["label"]),
            attached_node_id=int(md["attached_node_id"]),
            mass_tonne=float(md["mass_tonne"]),
            cog_mm=tuple(float(v) for v in md["cog_mm"]),  # type: ignore[arg-type]
            inertia_cog_tonne_mm2=tensor,
            principal_inertia_tonne_mm2=p_inert,  # type: ignore[arg-type]
            principal_axes_3x3=p_axes,  # type: ignore[arg-type]
        )
        return cls(
            slice_index=int(data["slice_index"]),
            label=str(data["label"]),
            z_min_mm=float(data["z_min_mm"]),
            z_max_mm=float(data["z_max_mm"]),
            node_bot=int(data["node_bot"]),
            node_mid=int(data["node_mid"]),
            node_top=int(data["node_top"]),
            section=ParametricSectionSpec.from_dict(data["section"]),
            mass=mass_spec,
        )


@dataclass(frozen=True)
class ReducedPartSpec:
    """Portable Stage 1 artifact describing one reduced 3D component (before assembly)."""

    part_name: str
    nodes: dict[int, tuple[float, float, float]]
    slices: list[ReducedSliceSpec]
    material: MaterialProps
    beam_density_zero: bool = True
    spine_mode: SpineMode = "global_cog"
    source_step: Path | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def total_mass_tonne(self) -> float:
        return sum(s.mass.mass_tonne for s in self.slices)

    def find_nearest_node_at_z(self, z_mm: float) -> tuple[int, float]:
        """Return ``(local_node_id, abs_z_error_mm)`` closest to elevation ``z_mm``."""
        best_nid = min(self.nodes.keys(), key=lambda nid: abs(self.nodes[nid][2] - z_mm))
        return best_nid, abs(self.nodes[best_nid][2] - z_mm)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "part_name": self.part_name,
            "source_step": str(self.source_step) if self.source_step else None,
            "beam_density_zero": self.beam_density_zero,
            "spine_mode": self.spine_mode,
            "material": {
                "name": self.material.name,
                "youngs_modulus_mpa": self.material.youngs_modulus_mpa,
                "poissons_ratio": self.material.poissons_ratio,
                "density_tonne_mm3": self.material.density_tonne_mm3,
            },
            "nodes": {str(nid): [c[0], c[1], c[2]] for nid, c in sorted(self.nodes.items())},
            "slices": [s.to_dict() for s in self.slices],
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReducedPartSpec":
        mat = data["material"]
        return cls(
            part_name=str(data["part_name"]),
            nodes={int(k): (float(v[0]), float(v[1]), float(v[2])) for k, v in data["nodes"].items()},
            slices=[ReducedSliceSpec.from_dict(s) for s in data["slices"]],
            material=MaterialProps(
                name=str(mat.get("name", "SolidRefMaterial")),
                youngs_modulus_mpa=float(mat["youngs_modulus_mpa"]),
                poissons_ratio=float(mat["poissons_ratio"]),
                density_tonne_mm3=float(mat["density_tonne_mm3"]),
            ),
            beam_density_zero=bool(data.get("beam_density_zero", True)),
            spine_mode=data.get("spine_mode", "global_cog"),
            source_step=Path(data["source_step"]) if data.get("source_step") else None,
            metadata=dict(data.get("metadata", {})),
        )


def build_reduced_part_from_step(
    step_or_shape: Path | str | cq.Workplane | cq.Shape,
    z_planes_mm: Sequence[float],
    *,
    part_name: str,
    density_kg_m3: float = 7850.0,
    youngs_modulus_mpa: float = 210000.0,
    poissons_ratio: float = 0.3,
    beam_density_zero: bool = True,
    section_type: SectionType | Literal["auto"] = "auto",
    n_section_samples: int = 12,
    spine_mode: SpineMode = "global_cog",
    include_shear_deformation: bool = True,
    tol: float = config.GEOM_TOL,
) -> ReducedPartSpec:
    """Execute Stage 1: build a single parametric reduced part from ANY 3D STEP/STP file."""
    source_path: Path | None = None
    if isinstance(step_or_shape, (str, Path)):
        source_path = Path(step_or_shape).resolve()
        shape = load_step_shape(source_path)
    elif isinstance(step_or_shape, cq.Workplane):
        shape = step_or_shape.val()
    else:
        shape = step_or_shape

    density_t_mm3 = kg_m3_to_tonne_mm3(density_kg_m3)
    material = MaterialProps(
        name=f"{part_name}_MAT",
        youngs_modulus_mpa=float(youngs_modulus_mpa),
        poissons_ratio=float(poissons_ratio),
        density_tonne_mm3=density_t_mm3,
    )

    total_props = compute_mass_properties(shape, density_t_mm3, label=f"{part_name}_TOTAL")
    raw_slices = slice_solid_by_z(shape, z_planes_mm, tol=tol)
    if not raw_slices:
        raise RuntimeError(f"Z-slicing produced 0 valid slices for part {part_name!r}.")

    slice_props = [
        compute_mass_properties(
            sr.solid,
            density_t_mm3,
            label=f"SLICE_{idx:02d}",
            z_min_mm=sr.z_min,
            z_max_mm=sr.z_max,
        )
        for idx, sr in enumerate(raw_slices, start=1)
    ]

    def _spine_xy(slice_idx: int) -> tuple[float, float]:
        if spine_mode == "origin":
            return (0.0, 0.0)
        if spine_mode == "slice_cog":
            mp = slice_props[slice_idx]
            return (mp.cog_mm[0], mp.cog_mm[1])
        return (total_props.cog_mm[0], total_props.cog_mm[1])

    nodes: dict[int, tuple[float, float, float]] = {}
    x0, y0 = _spine_xy(0)
    nodes[1] = (x0, y0, float(raw_slices[0].z_min))

    reduced_slices: list[ReducedSliceSpec] = []
    for idx, (sr, mp) in enumerate(zip(raw_slices, slice_props)):
        bot_nid = 2 * idx + 1
        mid_nid = 2 * idx + 2
        top_nid = 2 * idx + 3

        sx, sy = _spine_xy(idx)
        z_mid = float(mp.cog_mm[2])
        margin_z = max((sr.z_max - sr.z_min) * 0.05, 1e-2)
        z_mid = min(max(z_mid, sr.z_min + margin_z), sr.z_max - margin_z)

        nodes[mid_nid] = (sx, sy, z_mid)
        if idx + 1 < len(raw_slices) and spine_mode == "slice_cog":
            nx, ny = _spine_xy(idx + 1)
            nodes[top_nid] = (0.5 * (sx + nx), 0.5 * (sy + ny), float(sr.z_max))
        else:
            nodes[top_nid] = (sx, sy, float(sr.z_max))

        sec_spec = scan_slice_parametric_section(
            sr.solid,
            z_min=sr.z_min,
            z_max=sr.z_max,
            section_type=section_type,
            n_samples=n_section_samples,
            include_shear_deformation=include_shear_deformation,
        )

        principals, axes = _principal_inertia_and_axes(mp.inertia_cog_tonne_mm2)
        mass_spec = LumpedMassSpec(
            mass_id=idx + 1,
            label=f"SLICE_{idx + 1:02d}",
            attached_node_id=mid_nid,
            mass_tonne=mp.mass_tonne,
            cog_mm=mp.cog_mm,
            inertia_cog_tonne_mm2=mp.inertia_cog_tonne_mm2,
            principal_inertia_tonne_mm2=principals,
            principal_axes_3x3=axes,
        )

        reduced_slices.append(
            ReducedSliceSpec(
                slice_index=idx + 1,
                label=f"SLICE_{idx + 1:02d}",
                z_min_mm=float(sr.z_min),
                z_max_mm=float(sr.z_max),
                node_bot=bot_nid,
                node_mid=mid_nid,
                node_top=top_nid,
                section=sec_spec,
                mass=mass_spec,
            )
        )

    return ReducedPartSpec(
        part_name=part_name,
        nodes=nodes,
        slices=reduced_slices,
        material=material,
        beam_density_zero=beam_density_zero,
        spine_mode=spine_mode,
        source_step=source_path,
        metadata={
            "z_planes_mm": [float(z) for z in z_planes_mm],
            "total_mass_kg": round(total_props.mass_kg, 6),
            "total_cog_mm": [round(c, 4) for c in total_props.cog_mm],
        },
    )


def save_reduced_part(part: ReducedPartSpec, output_path: Path | str) -> Path:
    """Save a Stage 1 ``ReducedPartSpec`` to UTF-8 JSON."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(part.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_reduced_part(path: Path | str) -> ReducedPartSpec:
    """Load a Stage 1 ``ReducedPartSpec`` from UTF-8 JSON."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return ReducedPartSpec.from_dict(data)


def build_stepped_cylinder_with_lug_step(
    output_path: Path | str,
    *,
    outer_r_lower: float = 160.0,
    inner_r_lower: float = 130.0,
    outer_r_upper: float = 148.0,
    inner_r_upper: float = 124.0,
    add_small_lug: bool = True,
) -> Path:
    """Build a realistic hollow stepped cylinder (Z=0..800 mm) with an optional small side lug.

    Models a real-world vessel/barrel whose inner/outer radii vary slightly with height
    and includes a tiny lifting lug at Z=320..360 mm that spikes the raw outer radius scan
    — ideal for testing CTUBE bound scanning + outlier flagging + Local LLM bound cleanup.
    """
    lower = (
        cq.Workplane("XY")
        .circle(outer_r_lower)
        .circle(inner_r_lower)
        .extrude(400.0)
    )
    upper = (
        cq.Workplane("XY")
        .workplane(offset=400.0)
        .circle(outer_r_upper)
        .circle(inner_r_upper)
        .extrude(400.0)
    )
    body = lower.union(upper)
    if add_small_lug:
        # Small lifting lug protruding +38 mm radially over a short Z band (320..360 mm)
        lug = (
            cq.Workplane("XY")
            .transformed(offset=(outer_r_lower + 10.0, 0.0, 320.0))
            .box(56.0, 26.0, 40.0, centered=(True, True, False))
        )
        body = body.union(lug)
    return export_step(body, output_path)


def build_inner_barrel_cylinder_step(output_path: Path | str) -> Path:
    """Build a concentric inner hollow cylinder (Z=100..750 mm) for 2-part assembly demos."""
    lower = (
        cq.Workplane("XY")
        .workplane(offset=100.0)
        .circle(96.0)
        .circle(80.0)
        .extrude(300.0)
    )
    upper = (
        cq.Workplane("XY")
        .workplane(offset=400.0)
        .circle(90.0)
        .circle(76.0)
        .extrude(350.0)
    )
    return export_step(lower.union(upper), output_path)
