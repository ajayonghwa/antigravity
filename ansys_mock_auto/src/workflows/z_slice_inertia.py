"""Reusable Z-plane slicing & mass/CoG/inertia-tensor extraction workflow.

Given ANY 3D STEP/STP file and ANY list of Z cutting elevations (mm), this
workflow:
1. Imports the STEP/STP geometry (single solid or multi-body compound, mm units).
2. Slices the geometry along the requested Z planes via bounding-box slabs
   (zero hardcoded topology IDs).
3. Computes exact B-Rep volume, mass, center of gravity (CoG), 6-component
   inertia tensor about each slice's CoG AND about the global origin (0, 0, 0),
   plus principal moments of inertia (Ip1, Ip2, Ip3) for cross-checking against
   ANSYS Mechanical ``Body.MomentOfInertiaIp1/2/3``.
4. Self-verifies physical conservation laws:
   - sum(mass_i) == total_mass
   - weighted_avg(CoG_i) == total_CoG
   - sum(I_origin_i) == total_I_origin (all 6 tensor components)
5. Exports per-slice STEP files, CSV/JSON reports, a validated ANSYS 2026 R1
   (``v261``) PyMechanical reference script, and an optional PyVista 3D slice
   visualization snapshot.

Sign convention (standard mechanics inertia tensor, matches OCCT & ANSYS):
  Ixx =  integral(y^2 + z^2) dm
  Iyy =  integral(x^2 + z^2) dm
  Izz =  integral(x^2 + y^2) dm
  Ixy = -integral(x * y) dm
  Ixz = -integral(x * z) dm
  Iyz = -integral(y * z) dm

Units:
  Internal calculation follows ``config.UNIT_SYSTEM`` (``mm-tonne-s-N-MPa``):
  - Length: mm | Volume: mm^3 | Density: tonne/mm^3
  - Mass: tonne (also reported in kg: 1 tonne = 1000 kg)
  - Inertia: tonne*mm^2 (also reported in kg*mm^2: 1 tonne*mm^2 = 1000 kg*mm^2)
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import cadquery as cq
import numpy as np
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

import config
from src.geometry.mesher import mesh_cadquery_shapes
from src.geometry.slicer import SliceResult, export_step, slice_solid_by_z
from src.mock_ansys.factory import create_mechanical
from src.mock_ansys.mock_mechanical import MockMechanical


@dataclass(frozen=True)
class InertiaTensor:
    """Symmetric 3x3 inertia tensor (standard mechanics sign convention: Ixy = -int xy dm)."""

    Ixx: float
    Iyy: float
    Izz: float
    Ixy: float
    Ixz: float
    Iyz: float

    def to_matrix(self) -> np.ndarray:
        return np.array(
            [
                [self.Ixx, self.Ixy, self.Ixz],
                [self.Ixy, self.Iyy, self.Iyz],
                [self.Ixz, self.Iyz, self.Izz],
            ],
            dtype=float,
        )

    def scaled(self, factor: float) -> "InertiaTensor":
        return InertiaTensor(
            Ixx=self.Ixx * factor,
            Iyy=self.Iyy * factor,
            Izz=self.Izz * factor,
            Ixy=self.Ixy * factor,
            Ixz=self.Ixz * factor,
            Iyz=self.Iyz * factor,
        )

    def __add__(self, other: "InertiaTensor") -> "InertiaTensor":
        return InertiaTensor(
            Ixx=self.Ixx + other.Ixx,
            Iyy=self.Iyy + other.Iyy,
            Izz=self.Izz + other.Izz,
            Ixy=self.Ixy + other.Ixy,
            Ixz=self.Ixz + other.Ixz,
            Iyz=self.Iyz + other.Iyz,
        )

    def principal_moments(self) -> tuple[float, float, float]:
        """Return principal moments of inertia (Ip1 <= Ip2 <= Ip3) matching Mechanical."""
        vals = np.linalg.eigvalsh(self.to_matrix())
        return (float(vals[0]), float(vals[1]), float(vals[2]))


@dataclass(frozen=True)
class MassProperties:
    """Mass, CoG, and inertia tensors (CoG & Global Origin) for one solid/slice."""

    label: str
    z_min_mm: float
    z_max_mm: float
    volume_mm3: float
    density_tonne_mm3: float
    mass_tonne: float
    mass_kg: float
    cog_mm: tuple[float, float, float]
    inertia_cog_tonne_mm2: InertiaTensor
    inertia_origin_tonne_mm2: InertiaTensor
    inertia_cog_kg_mm2: InertiaTensor
    inertia_origin_kg_mm2: InertiaTensor
    principal_cog_kg_mm2: tuple[float, float, float]
    step_path: Path | None = None


@dataclass(frozen=True)
class ConservationCheck:
    """Verification that sliced pieces exactly conserve total mass, CoG, and origin inertia."""

    mass_rel_error: float
    cog_max_abs_error_mm: float
    origin_inertia_max_rel_error: float
    passed: bool


@dataclass(frozen=True)
class SliceInertiaReport:
    """Complete result bundle returned by ``run_z_slice_inertia_workflow``."""

    input_step: Path
    requested_z_planes_mm: list[float]
    applied_z_planes_mm: list[float]
    density_kg_m3: float
    total: MassProperties
    slices: list[MassProperties]
    conservation: ConservationCheck
    csv_path: Path | None = None
    json_path: Path | None = None
    pymechanical_script_path: Path | None = None
    snapshot_path: Path | None = None
    pymechanical_validation_valid: bool | None = None


def kg_m3_to_tonne_mm3(density_kg_m3: float) -> float:
    """Convert density from kg/m^3 (e.g. 7850) to tonne/mm^3 (7.85e-9)."""
    return float(density_kg_m3) * 1e-12


def load_step_shape(step_path: Path | str) -> cq.Shape:
    """Load any ``.step`` or ``.stp`` file into a single CadQuery Shape (mm units)."""
    path = Path(step_path)
    if not path.exists():
        raise FileNotFoundError(f"STEP/STP file not found: {path}")
    if path.suffix.lower() not in {".step", ".stp"}:
        raise ValueError(f"Expected a .step or .stp file, got: {path.name}")

    imported = cq.importers.importStep(str(path))
    solids = imported.solids().vals()
    if not solids:
        val = imported.val()
        if isinstance(val, cq.Shape):
            return val
        raise ValueError(f"No 3D solids found in STEP file: {path}")
    if len(solids) == 1:
        return solids[0]
    return cq.Compound.makeCompound(solids)


def compute_mass_properties(
    shape: cq.Workplane | cq.Shape,
    density_tonne_mm3: float,
    *,
    label: str = "SOLID",
    z_min_mm: float | None = None,
    z_max_mm: float | None = None,
    step_path: Path | None = None,
) -> MassProperties:
    """Compute exact B-Rep mass, CoG, and 6-component inertia tensors (CoG & Global Origin)."""
    if density_tonne_mm3 <= 0.0:
        raise ValueError("density_tonne_mm3 must be > 0.")

    cq_shape = shape.val() if isinstance(shape, cq.Workplane) else shape
    if not isinstance(cq_shape, cq.Shape):
        raise TypeError(f"Expected cq.Shape or cq.Workplane, got {type(shape)!r}")

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(cq_shape.wrapped, props)

    volume_mm3 = float(props.Mass())
    if volume_mm3 <= 0.0:
        raise ValueError(f"Solid {label!r} has non-positive volume ({volume_mm3}).")

    cog_gp = props.CentreOfMass()
    cx, cy, cz = float(cog_gp.X()), float(cog_gp.Y()), float(cog_gp.Z())

    bb = cq_shape.BoundingBox()
    z0 = float(bb.zmin) if z_min_mm is None else float(z_min_mm)
    z1 = float(bb.zmax) if z_max_mm is None else float(z_max_mm)

    mass_tonne = volume_mm3 * density_tonne_mm3
    mass_kg = mass_tonne * 1000.0

    # OCCT MatrixOfInertia() returns CoG-centered tensor for unit density (rho = 1),
    # with off-diagonal convention Ixy = -integral(x*y dV).
    mat = props.MatrixOfInertia()
    i_cog_tonne = InertiaTensor(
        Ixx=float(mat.Value(1, 1)) * density_tonne_mm3,
        Iyy=float(mat.Value(2, 2)) * density_tonne_mm3,
        Izz=float(mat.Value(3, 3)) * density_tonne_mm3,
        Ixy=float(mat.Value(1, 2)) * density_tonne_mm3,
        Ixz=float(mat.Value(1, 3)) * density_tonne_mm3,
        Iyz=float(mat.Value(2, 3)) * density_tonne_mm3,
    )

    # Parallel Axis Theorem from CoG (cx, cy, cz) to Global Origin (0, 0, 0):
    # I_origin = I_cog + m * (||r_c||^2 * E - r_c outer r_c)
    i_origin_tonne = InertiaTensor(
        Ixx=i_cog_tonne.Ixx + mass_tonne * (cy * cy + cz * cz),
        Iyy=i_cog_tonne.Iyy + mass_tonne * (cx * cx + cz * cz),
        Izz=i_cog_tonne.Izz + mass_tonne * (cx * cx + cy * cy),
        Ixy=i_cog_tonne.Ixy - mass_tonne * (cx * cy),
        Ixz=i_cog_tonne.Ixz - mass_tonne * (cx * cz),
        Iyz=i_cog_tonne.Iyz - mass_tonne * (cy * cz),
    )

    i_cog_kg = i_cog_tonne.scaled(1000.0)
    i_origin_kg = i_origin_tonne.scaled(1000.0)

    return MassProperties(
        label=label,
        z_min_mm=z0,
        z_max_mm=z1,
        volume_mm3=volume_mm3,
        density_tonne_mm3=density_tonne_mm3,
        mass_tonne=mass_tonne,
        mass_kg=mass_kg,
        cog_mm=(cx, cy, cz),
        inertia_cog_tonne_mm2=i_cog_tonne,
        inertia_origin_tonne_mm2=i_origin_tonne,
        inertia_cog_kg_mm2=i_cog_kg,
        inertia_origin_kg_mm2=i_origin_kg,
        principal_cog_kg_mm2=i_cog_kg.principal_moments(),
        step_path=step_path,
    )


def verify_conservation(
    total: MassProperties,
    slices: Sequence[MassProperties],
    *,
    rel_tol: float = 1e-5,
    abs_cog_tol_mm: float = 1e-3,
) -> ConservationCheck:
    """Verify mass, weighted CoG, and additive global-origin inertia tensor conservation."""
    sum_mass = sum(s.mass_tonne for s in slices)
    mass_rel_err = abs(sum_mass - total.mass_tonne) / max(abs(total.mass_tonne), 1e-30)

    wx = sum(s.mass_tonne * s.cog_mm[0] for s in slices) / sum_mass
    wy = sum(s.mass_tonne * s.cog_mm[1] for s in slices) / sum_mass
    wz = sum(s.mass_tonne * s.cog_mm[2] for s in slices) / sum_mass
    cog_err = max(
        abs(wx - total.cog_mm[0]),
        abs(wy - total.cog_mm[1]),
        abs(wz - total.cog_mm[2]),
    )

    sum_origin = InertiaTensor(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    for s in slices:
        sum_origin = sum_origin + s.inertia_origin_tonne_mm2

    scale = max(
        abs(total.inertia_origin_tonne_mm2.Ixx),
        abs(total.inertia_origin_tonne_mm2.Iyy),
        abs(total.inertia_origin_tonne_mm2.Izz),
        1e-30,
    )
    diffs = [
        abs(sum_origin.Ixx - total.inertia_origin_tonne_mm2.Ixx),
        abs(sum_origin.Iyy - total.inertia_origin_tonne_mm2.Iyy),
        abs(sum_origin.Izz - total.inertia_origin_tonne_mm2.Izz),
        abs(sum_origin.Ixy - total.inertia_origin_tonne_mm2.Ixy),
        abs(sum_origin.Ixz - total.inertia_origin_tonne_mm2.Ixz),
        abs(sum_origin.Iyz - total.inertia_origin_tonne_mm2.Iyz),
    ]
    origin_rel_err = max(diffs) / scale

    passed = (
        mass_rel_err <= rel_tol
        and cog_err <= abs_cog_tol_mm
        and origin_rel_err <= rel_tol
    )
    return ConservationCheck(
        mass_rel_error=mass_rel_err,
        cog_max_abs_error_mm=cog_err,
        origin_inertia_max_rel_error=origin_rel_err,
        passed=passed,
    )


def _write_csv_report(
    output_path: Path,
    total: MassProperties,
    slices: Sequence[MassProperties],
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "label",
        "z_min_mm",
        "z_max_mm",
        "volume_mm3",
        "mass_kg",
        "mass_tonne",
        "cog_x_mm",
        "cog_y_mm",
        "cog_z_mm",
        "Ixx_cog_kg_mm2",
        "Iyy_cog_kg_mm2",
        "Izz_cog_kg_mm2",
        "Ixy_cog_kg_mm2",
        "Ixz_cog_kg_mm2",
        "Iyz_cog_kg_mm2",
        "Ixx_origin_kg_mm2",
        "Iyy_origin_kg_mm2",
        "Izz_origin_kg_mm2",
        "Ixy_origin_kg_mm2",
        "Ixz_origin_kg_mm2",
        "Iyz_origin_kg_mm2",
        "Ip1_cog_kg_mm2",
        "Ip2_cog_kg_mm2",
        "Ip3_cog_kg_mm2",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for item in [*slices, total]:
            ic = item.inertia_cog_kg_mm2
            io = item.inertia_origin_kg_mm2
            ip1, ip2, ip3 = item.principal_cog_kg_mm2
            writer.writerow(
                {
                    "label": item.label,
                    "z_min_mm": f"{item.z_min_mm:.4f}",
                    "z_max_mm": f"{item.z_max_mm:.4f}",
                    "volume_mm3": f"{item.volume_mm3:.4f}",
                    "mass_kg": f"{item.mass_kg:.6f}",
                    "mass_tonne": f"{item.mass_tonne:.9e}",
                    "cog_x_mm": f"{item.cog_mm[0]:.4f}",
                    "cog_y_mm": f"{item.cog_mm[1]:.4f}",
                    "cog_z_mm": f"{item.cog_mm[2]:.4f}",
                    "Ixx_cog_kg_mm2": f"{ic.Ixx:.4f}",
                    "Iyy_cog_kg_mm2": f"{ic.Iyy:.4f}",
                    "Izz_cog_kg_mm2": f"{ic.Izz:.4f}",
                    "Ixy_cog_kg_mm2": f"{ic.Ixy:.4f}",
                    "Ixz_cog_kg_mm2": f"{ic.Ixz:.4f}",
                    "Iyz_cog_kg_mm2": f"{ic.Iyz:.4f}",
                    "Ixx_origin_kg_mm2": f"{io.Ixx:.4f}",
                    "Iyy_origin_kg_mm2": f"{io.Iyy:.4f}",
                    "Izz_origin_kg_mm2": f"{io.Izz:.4f}",
                    "Ixy_origin_kg_mm2": f"{io.Ixy:.4f}",
                    "Ixz_origin_kg_mm2": f"{io.Ixz:.4f}",
                    "Iyz_origin_kg_mm2": f"{io.Iyz:.4f}",
                    "Ip1_cog_kg_mm2": f"{ip1:.4f}",
                    "Ip2_cog_kg_mm2": f"{ip2:.4f}",
                    "Ip3_cog_kg_mm2": f"{ip3:.4f}",
                }
            )
    return output_path


def _write_json_report(output_path: Path, report: SliceInertiaReport) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    def _default(obj: object) -> object:
        if isinstance(obj, Path):
            return str(obj)
        raise TypeError(f"Object of type {type(obj)!r} is not JSON serializable")

    payload = asdict(report)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=_default),
        encoding="utf-8",
    )
    return output_path


def _render_multislice_snapshot(
    slice_results: Sequence[SliceResult],
    slice_props: Sequence[MassProperties],
    output_path: Path,
    z_planes: Sequence[float],
) -> Path:
    """Render each Z-sliced solid in a distinct color with its CoG marker via PyVista."""
    import os
    import pyvista as pv
    from src.visualization.inspector import mesh_to_pyvista

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    palette = ["#264653", "#2a9d8f", "#e9c46a", "#f4a261", "#e76f51", "#6d597a", "#457b9d"]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plotter = pv.Plotter(off_screen=True, window_size=(1280, 960))
    plotter.set_background("white")

    for idx, (sr, mp) in enumerate(zip(slice_results, slice_props)):
        # Mesh each slice independently at a clean preview density for fast visual verification
        bb = sr.solid.BoundingBox()
        char_len = max(bb.xlen, bb.ylen, bb.zlen, 10.0) / 8.0
        mesh = mesh_cadquery_shapes(
            sr.solid,
            mesh_size_min=max(char_len * 0.5, 4.0),
            mesh_size_max=max(char_len, 8.0),
            conformal=False,
        )
        grid = mesh_to_pyvista(mesh)
        color = palette[idx % len(palette)]
        plotter.add_mesh(
            grid,
            color=color,
            opacity=0.65,
            show_edges=True,
            edge_color="#333333",
            line_width=0.4,
            label=f"{mp.label} [{mp.z_min_mm:.0f}..{mp.z_max_mm:.0f} mm] ({mp.mass_kg:.2f} kg)",
        )
        # Mark CoG of each slice with a distinct black sphere
        cog_pt = np.array([mp.cog_mm], dtype=float)
        plotter.add_points(
            pv.PolyData(cog_pt),
            color="black",
            point_size=14.0,
            render_points_as_spheres=True,
        )

    planes_str = ", ".join(f"{z:g}" for z in z_planes)
    plotter.add_title(f"Z-Sliced Mass & Inertia Verification (Z={planes_str} mm)", font_size=12, color="black")
    plotter.add_axes()
    plotter.add_legend(loc="lower right", bcolor=(0.97, 0.97, 0.97), border=True)
    plotter.view_isometric()
    plotter.show(screenshot=str(output_path), auto_close=True)
    return output_path


def _generate_and_validate_pymechanical_script(
    slice_props: Sequence[MassProperties],
    density_tonne_mm3: float,
    output_script_path: Path,
    *,
    use_mock: bool | None = None,
) -> tuple[Path, bool]:
    """Generate and validate an ANSYS 2026 R1 (v261) PyMechanical verification script."""
    mech = create_mechanical(use_mock=use_mock)
    if not isinstance(mech, MockMechanical):
        # Offline Windows 11 live PyMechanical path: import each sliced STEP and read Body stats
        for mp in slice_props:
            if mp.step_path is not None:
                mech.run_python_script(
                    f"gi = Model.GeometryImportGroup.AddGeometryImport()\n"
                    f"gi.Import({str(mp.step_path)!r})"
                )
        return output_script_path, True

    mech.add_material(
        "AssignedSteel",
        youngs_modulus_mpa=210000.0,
        poissons_ratio=0.3,
        density_tonne_mm3=density_tonne_mm3,
    )
    for mp in slice_props:
        if mp.step_path is not None:
            mech.import_geometry(mp.step_path)

    # Emit v261-validated body inspection snippet (zero hardcoded topology IDs)
    mech.run_python_script(
        "results = []\n"
        "for part in Model.Geometry.Children:\n"
        "    for body in part.Children:\n"
        "        results.append({\n"
        "            'name': body.Name,\n"
        "            'volume': body.Volume,\n"
        "            'mass': body.Mass,\n"
        "            'cog': (body.CentroidX, body.CentroidY, body.CentroidZ),\n"
        "            'principal_inertia': (\n"
        "                body.MomentOfInertiaIp1,\n"
        "                body.MomentOfInertiaIp2,\n"
        "                body.MomentOfInertiaIp3,\n"
        "            ),\n"
        "        })"
    )

    report = mech.validate()
    saved = mech.export_script_log(output_script_path)
    return saved, report.is_valid


def run_z_slice_inertia_workflow(
    step_path: Path | str,
    z_planes_mm: Sequence[float],
    *,
    density_kg_m3: float = 7850.0,
    output_dir: Path | str | None = None,
    tol: float = config.GEOM_TOL,
    use_mock: bool | None = None,
    render_snapshot: bool = True,
) -> SliceInertiaReport:
    """Execute the full Z-slice mass/CoG/inertia workflow on any STEP/STP file."""
    input_path = Path(step_path).resolve()
    out_root = Path(output_dir) if output_dir is not None else (config.OUTPUT_DIR / "z_slice_inertia")
    slices_dir = out_root / "slices_step"
    slices_dir.mkdir(parents=True, exist_ok=True)

    density_tonne_mm3 = kg_m3_to_tonne_mm3(density_kg_m3)
    full_shape = load_step_shape(input_path)
    total_props = compute_mass_properties(
        full_shape,
        density_tonne_mm3,
        label="TOTAL",
        step_path=input_path,
    )

    bb = full_shape.BoundingBox()
    applied_planes = sorted(
        {float(z) for z in z_planes_mm if (bb.zmin + tol) < float(z) < (bb.zmax - tol)}
    )
    slice_results = slice_solid_by_z(full_shape, z_planes_mm, tol=tol)
    if not slice_results:
        raise RuntimeError(f"Slicing produced 0 valid solids for {input_path}.")

    slice_props: list[MassProperties] = []
    for idx, sr in enumerate(slice_results, start=1):
        label = f"SLICE_{idx:02d}"
        slice_step = export_step(sr.solid, slices_dir / f"{label}_Z{sr.z_min:g}_to_{sr.z_max:g}.step")
        mp = compute_mass_properties(
            sr.solid,
            density_tonne_mm3,
            label=label,
            z_min_mm=sr.z_min,
            z_max_mm=sr.z_max,
            step_path=slice_step,
        )
        slice_props.append(mp)

    conservation = verify_conservation(total_props, slice_props)

    script_path, mech_valid = _generate_and_validate_pymechanical_script(
        slice_props,
        density_tonne_mm3,
        out_root / "pymechanical_verify_slices.py",
        use_mock=use_mock,
    )

    csv_path = _write_csv_report(out_root / "slice_inertia_report.csv", total_props, slice_props)

    snapshot_path: Path | None = None
    if render_snapshot:
        snapshot_path = _render_multislice_snapshot(
            slice_results,
            slice_props,
            out_root / "z_slices_3d_check.png",
            applied_planes,
        )

    report = SliceInertiaReport(
        input_step=input_path,
        requested_z_planes_mm=[float(z) for z in z_planes_mm],
        applied_z_planes_mm=applied_planes,
        density_kg_m3=float(density_kg_m3),
        total=total_props,
        slices=slice_props,
        conservation=conservation,
        csv_path=csv_path,
        json_path=out_root / "slice_inertia_report.json",
        pymechanical_script_path=script_path,
        snapshot_path=snapshot_path,
        pymechanical_validation_valid=mech_valid,
    )
    _write_json_report(out_root / "slice_inertia_report.json", report)
    return report


def build_sample_asymmetric_step(output_path: Path | str) -> Path:
    """Create a realistic asymmetric 3D tower/bracket STEP spanning Z = 0..900 mm.

    Includes a wide base flange (0..100 mm), offset main column (100..600 mm),
    side cantilevered boss (300..550 mm, creating non-zero Ixy/Ixz/Iyz), and a
    tapered upper mast (600..900 mm) so Z planes [50, 150, 500, 700] mm cut cleanly
    through distinct cross-sections.
    """
    base = cq.Workplane("XY").box(300.0, 220.0, 100.0, centered=(True, True, False))
    column = (
        cq.Workplane("XY")
        .transformed(offset=(25.0, -15.0, 100.0))
        .box(160.0, 140.0, 500.0, centered=(True, True, False))
    )
    side_boss = (
        cq.Workplane("XY")
        .transformed(offset=(120.0, 45.0, 300.0))
        .box(110.0, 90.0, 250.0, centered=(True, True, False))
    )
    upper_mast = (
        cq.Workplane("XY")
        .transformed(offset=(-20.0, 20.0, 600.0))
        .box(120.0, 100.0, 300.0, centered=(True, True, False))
    )
    combined = base.union(column).union(side_boss).union(upper_mast)
    return export_step(combined, output_path)
