"""Extract a reduced Stick Beam + MASS21 model from ANY 3D STEP/STP solid.

Reuses ``src/workflows/z_slice_inertia.py`` to compute exact B-Rep mass, CoG, and
6-component inertia tensors per Z-slice, and extracts initial cross-section
stiffness properties (A, Iyy, Izz, J, Iyz) from thin B-Rep cross-section slabs
at each slice mid-height.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal, Sequence

import cadquery as cq
import numpy as np
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

import config
from src.geometry.slicer import slice_solid_by_z
from src.workflows.z_slice_inertia import (
    InertiaTensor,
    compute_mass_properties,
    kg_m3_to_tonne_mm3,
    load_step_shape,
)
from .models import (
    BeamSectionProps,
    BeamSegment,
    BoundaryConditionSpec,
    LumpedMassSpec,
    MaterialProps,
    SpringSpec,
    StickBeamModel,
)

SpineMode = Literal["global_cog", "origin", "slice_cog"]


def _principal_inertia_and_axes(
    tensor: InertiaTensor,
) -> tuple[
    tuple[float, float, float],
    tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
]:
    """Eigen-decompose a 3x3 symmetric inertia tensor into right-handed principal axes."""
    mat = tensor.to_matrix()
    vals, vecs = np.linalg.eigh(mat)
    # Enforce right-handed coordinate frame (det(V) = +1) for ANSYS LOCAL alignment
    if float(np.linalg.det(vecs)) < 0.0:
        vecs[:, 2] = -vecs[:, 2]
    vals = np.maximum(vals, 0.0)
    principals = (float(vals[0]), float(vals[1]), float(vals[2]))
    axes = (
        (float(vecs[0, 0]), float(vecs[0, 1]), float(vecs[0, 2])),
        (float(vecs[1, 0]), float(vecs[1, 1]), float(vecs[1, 2])),
        (float(vecs[2, 0]), float(vecs[2, 1]), float(vecs[2, 2])),
    )
    return principals, axes


def estimate_z_cross_section_props(
    slice_solid: cq.Shape,
    *,
    z_min: float,
    z_max: float,
    include_shear_deformation: bool = True,
) -> BeamSectionProps:
    """Estimate cross-section (A, Iyy, Izz, J, Iyz) of a Z-slice from its mid-height B-Rep cut.

    Axis convention (beam local x = +Z, local y = +X, local z = +Y):
    - ``iyy_mm4`` = integral(y_global^2 dA)  (governs bending about X / deflection in Y)
    - ``izz_mm4`` = integral(x_global^2 dA)  (governs bending about Y / deflection in X)
    - ``j_mm4``   = Saint-Venant torsion constant estimate ``A^4 / (4 * pi^2 * (Iyy + Izz))``
    """
    bb = slice_solid.BoundingBox()
    height = max(z_max - z_min, 1e-3)
    slab_t = max(min(height * 0.04, 1.0), 0.1)
    z_mid = 0.5 * (z_min + z_max)

    margin = max(bb.xlen, bb.ylen, 10.0) * 0.5 + 10.0
    cx = 0.5 * (bb.xmin + bb.xmax)
    cy = 0.5 * (bb.ymin + bb.ymax)

    slab = (
        cq.Workplane("XY")
        .transformed(offset=(cx, cy, z_mid))
        .box(bb.xlen + 2.0 * margin, bb.ylen + 2.0 * margin, slab_t, centered=(True, True, True))
        .val()
    )
    cut = slice_solid.intersect(slab)

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(cut.wrapped, props)
    vol_slab = float(props.Mass())

    if vol_slab <= 1e-9:
        # Fallback to slice average cross-section from full slice volume & bounding box
        area = max(float(slice_solid.Volume()) / height, 1.0)
        aspect = max(bb.xlen, 1.0) / max(bb.ylen, 1.0)
        b_eff = math.sqrt(area * aspect)
        h_eff = area / max(b_eff, 1e-6)
        iyy = b_eff * (h_eff**3) / 12.0
        izz = h_eff * (b_eff**3) / 12.0
        iyz = 0.0
    else:
        area = vol_slab / slab_t
        mat = props.MatrixOfInertia()
        # Unit-density volume inertia of thin slab of thickness slab_t:
        # Ixx_vol = slab_t * int(y^2 dA) + (slab_t^3 / 12) * A
        # Iyy_vol = slab_t * int(x^2 dA) + (slab_t^3 / 12) * A
        # Ixy_vol = -slab_t * int(x*y dA)
        t2_term = (slab_t**2) * area / 12.0
        iyy = max(float(mat.Value(1, 1)) / slab_t - t2_term, 1e-3)
        izz = max(float(mat.Value(2, 2)) / slab_t - t2_term, 1e-3)
        iyz = float(mat.Value(1, 2)) / slab_t

    ip = iyy + izz
    # Saint-Venant compact solid torsion constant approximation (exact for circles, ~8% for squares)
    j_est = min(ip, (area**4) / max(4.0 * (math.pi**2) * ip, 1e-12))
    j_est = max(j_est, 1e-3)

    kappa = (5.0 / 6.0) if include_shear_deformation else None
    return BeamSectionProps(
        area_mm2=area,
        iyy_mm4=iyy,
        izz_mm4=izz,
        j_mm4=j_est,
        iyz_mm4=iyz,
        shear_coeff_y=kappa,
        shear_coeff_z=kappa,
    )


def build_stick_beam_model_from_step(
    step_or_shape: Path | str | cq.Workplane | cq.Shape,
    z_planes_mm: Sequence[float],
    *,
    density_kg_m3: float = 7850.0,
    youngs_modulus_mpa: float = 210000.0,
    poissons_ratio: float = 0.3,
    beam_density_zero: bool = True,
    spine_mode: SpineMode = "global_cog",
    fix_base: bool = True,
    include_shear_deformation: bool = True,
    extra_springs: Sequence[SpringSpec] | None = None,
    name: str = "REDUCED_STICK_BEAM",
    tol: float = config.GEOM_TOL,
) -> StickBeamModel:
    """Slice a 3D STEP/STP solid along Z planes and build a Stick Beam + MASS21 model.

    Each Z-slice ``[z_a, z_b]`` is represented by:
    - Two beam sub-segments (``z_a -> z_mid`` and ``z_mid -> z_b``) sharing the
      slice's cross-section properties, OR a boundary-to-mid-to-boundary spine
      where the slice's exact ``MASS21`` (mass, CoG offset, 6-component inertia)
      is attached to the slice's mid-elevation free node so 100% of total mass
      remains dynamically active (no dead mass trapped at fixed base nodes).
    """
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
        name="SolidRefMaterial",
        youngs_modulus_mpa=float(youngs_modulus_mpa),
        poissons_ratio=float(poissons_ratio),
        density_tonne_mm3=density_t_mm3,
    )

    total_props = compute_mass_properties(shape, density_t_mm3, label="TOTAL")
    slices = slice_solid_by_z(shape, z_planes_mm, tol=tol)
    if not slices:
        raise RuntimeError("Z-slicing produced 0 valid slices.")

    slice_props = [
        compute_mass_properties(
            sr.solid,
            density_t_mm3,
            label=f"SLICE_{idx:02d}",
            z_min_mm=sr.z_min,
            z_max_mm=sr.z_max,
        )
        for idx, sr in enumerate(slices, start=1)
    ]

    # Determine spine X/Y coordinates at each slice boundary and midpoint
    def _spine_xy(slice_idx: int) -> tuple[float, float]:
        if spine_mode == "origin":
            return (0.0, 0.0)
        if spine_mode == "slice_cog":
            mp = slice_props[slice_idx]
            return (mp.cog_mm[0], mp.cog_mm[1])
        return (total_props.cog_mm[0], total_props.cog_mm[1])

    nodes: dict[int, tuple[float, float, float]] = {}
    segments: list[BeamSegment] = []
    lumped_masses: list[LumpedMassSpec] = []

    # Node numbering:
    # For N slices:
    #   Boundary nodes: 1, 3, 5, ..., 2*N + 1
    #   Midpoint nodes: 2, 4, 6, ..., 2*N  (MASS21 attached here!)
    # Base node is always node 1 (at z_min of slice 0).
    x0, y0 = _spine_xy(0)
    nodes[1] = (x0, y0, float(slices[0].z_min))

    seg_counter = 1
    for idx, (sr, mp) in enumerate(zip(slices, slice_props)):
        bot_nid = 2 * idx + 1
        mid_nid = 2 * idx + 2
        top_nid = 2 * idx + 3

        sx, sy = _spine_xy(idx)
        z_mid = float(mp.cog_mm[2])
        # Clamp z_mid slightly inside (z_min, z_max) to guarantee positive beam lengths
        margin_z = max((sr.z_max - sr.z_min) * 0.05, 1e-2)
        z_mid = min(max(z_mid, sr.z_min + margin_z), sr.z_max - margin_z)

        nodes[mid_nid] = (sx, sy, z_mid)
        if idx + 1 < len(slices) and spine_mode == "slice_cog":
            nx, ny = _spine_xy(idx + 1)
            nodes[top_nid] = (0.5 * (sx + nx), 0.5 * (sy + ny), float(sr.z_max))
        else:
            nodes[top_nid] = (sx, sy, float(sr.z_max))

        sec = estimate_z_cross_section_props(
            sr.solid,
            z_min=sr.z_min,
            z_max=sr.z_max,
            include_shear_deformation=include_shear_deformation,
        )

        # Two sub-beams share the slice label prefix so optimizer can tune per-slice cleanly
        segments.append(
            BeamSegment(
                segment_id=seg_counter,
                label=f"SLICE_{idx + 1:02d}_LOWER",
                node_i=bot_nid,
                node_j=mid_nid,
                section=sec,
                z_min_mm=float(sr.z_min),
                z_max_mm=z_mid,
            )
        )
        seg_counter += 1
        segments.append(
            BeamSegment(
                segment_id=seg_counter,
                label=f"SLICE_{idx + 1:02d}_UPPER",
                node_i=mid_nid,
                node_j=top_nid,
                section=sec,
                z_min_mm=z_mid,
                z_max_mm=float(sr.z_max),
            )
        )
        seg_counter += 1

        principals, axes = _principal_inertia_and_axes(mp.inertia_cog_tonne_mm2)
        lumped_masses.append(
            LumpedMassSpec(
                mass_id=idx + 1,
                label=mp.label,
                attached_node_id=mid_nid,
                mass_tonne=mp.mass_tonne,
                cog_mm=mp.cog_mm,
                inertia_cog_tonne_mm2=mp.inertia_cog_tonne_mm2,
                principal_inertia_tonne_mm2=principals,
                principal_axes_3x3=axes,
            )
        )

    bcs: list[BoundaryConditionSpec] = []
    if fix_base:
        bcs.append(BoundaryConditionSpec(node_id=1))

    return StickBeamModel(
        name=name,
        nodes=nodes,
        segments=segments,
        lumped_masses=lumped_masses,
        material=material,
        beam_density_zero=beam_density_zero,
        springs=list(extra_springs) if extra_springs else [],
        boundary_conditions=bcs,
        source_step=source_path,
    )
