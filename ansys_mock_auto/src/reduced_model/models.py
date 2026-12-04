"""Data structures for 3D Solid -> Reduced Beam/MASS21/Spring modal models.

All units strictly follow ``config.UNIT_SYSTEM`` (``mm-tonne-s-N-MPa``):
- Length / coordinates: ``mm``
- Area: ``mm^2``, Second moments of area / torsion constant: ``mm^4``
- Young's modulus ``E`` / Shear modulus ``G``: ``MPa`` (``N/mm^2``)
- Mass: ``tonne`` (``1 tonne = 1000 kg = 1 N*s^2/mm``)
- Mass moment of inertia: ``tonne*mm^2`` (``1 tonne*mm^2 = 1000 kg*mm^2``)
- Translational spring stiffness: ``N/mm``
- Rotational spring stiffness: ``N*mm/rad``
- Frequency: ``Hz``
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from src.workflows.z_slice_inertia import InertiaTensor

DominantDirection = Literal["X", "Y", "Z", "RX", "RY", "RZ", "COUPLED"]


@dataclass(frozen=True)
class MaterialProps:
    """Linear isotropic material properties (mm-tonne-s-N-MPa).

    ``density_tonne_mm3`` is kept as the reference solid density; when
    ``beam_density_zero=True`` (default), beam elements receive ``DENS = 0.0``
    so mass is controlled strictly by ``MASS21`` elements during section tuning.
    """

    name: str = "StructuralSteel"
    youngs_modulus_mpa: float = 210000.0
    poissons_ratio: float = 0.3
    density_tonne_mm3: float = 7.85e-9

    @property
    def shear_modulus_mpa(self) -> float:
        return self.youngs_modulus_mpa / (2.0 * (1.0 + self.poissons_ratio))


@dataclass(frozen=True)
class BeamSectionProps:
    """Beam cross-section stiffness properties in global-aligned bending axes (mm^2, mm^4).

    Convention for a Z-oriented stick beam (beam local ``x`` = global ``+Z``,
    orientation node toward ``+X`` so beam local ``y`` = ``+X``, local ``z`` = ``+Y``):
    - ``area_mm2``: cross-sectional area ``A``
    - ``iyy_mm4``: bending inertia about local ``y`` (global ``X``) axis -> governs global Y-bending
    - ``izz_mm4``: bending inertia about local ``z`` (global ``Y``) axis -> governs global X-bending
    - ``j_mm4``: torsional constant ``J`` about beam axis
    - ``shear_coeff_y``, ``shear_coeff_z``: Timoshenko shear correction factors (``None`` = Euler-Bernoulli)
    """

    area_mm2: float
    iyy_mm4: float
    izz_mm4: float
    j_mm4: float
    iyz_mm4: float = 0.0
    shear_coeff_y: float | None = 5.0 / 6.0
    shear_coeff_z: float | None = 5.0 / 6.0

    def scaled(
        self,
        *,
        scale_iyy: float = 1.0,
        scale_izz: float = 1.0,
        scale_j: float = 1.0,
        scale_a: float = 1.0,
    ) -> "BeamSectionProps":
        return BeamSectionProps(
            area_mm2=self.area_mm2 * scale_a,
            iyy_mm4=self.iyy_mm4 * scale_iyy,
            izz_mm4=self.izz_mm4 * scale_izz,
            j_mm4=self.j_mm4 * scale_j,
            iyz_mm4=self.iyz_mm4 * ((scale_iyy * scale_izz) ** 0.5),
            shear_coeff_y=self.shear_coeff_y,
            shear_coeff_z=self.shear_coeff_z,
        )


@dataclass(frozen=True)
class BeamSegment:
    """One beam element connecting two stick-model spine nodes."""

    segment_id: int
    label: str
    node_i: int
    node_j: int
    section: BeamSectionProps
    z_min_mm: float
    z_max_mm: float


@dataclass(frozen=True)
class LumpedMassSpec:
    """6-DOF MASS21 lumped mass attached to a spine node with exact CoG offset."""

    mass_id: int
    label: str
    attached_node_id: int
    mass_tonne: float
    cog_mm: tuple[float, float, float]
    inertia_cog_tonne_mm2: InertiaTensor
    principal_inertia_tonne_mm2: tuple[float, float, float]
    principal_axes_3x3: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]


@dataclass(frozen=True)
class SpringSpec:
    """Grounded or node-to-node 6-DOF spring (COMBIN14) for base/disk/flange flexibility.

    If ``node_j is None``, the spring connects ``node_i`` to ground.
    Units: ``kx/ky/kz`` in ``N/mm``, ``krx/kry/krz`` in ``N*mm/rad``.
    """

    spring_id: int
    label: str
    node_i: int
    node_j: int | None = None
    kx: float = 0.0
    ky: float = 0.0
    kz: float = 0.0
    krx: float = 0.0
    kry: float = 0.0
    krz: float = 0.0


@dataclass(frozen=True)
class BoundaryConditionSpec:
    """Fixed DOF constraint at a spine node (e.g., base node fixed in all 6 DOFs)."""

    node_id: int
    dofs: tuple[str, ...] = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")


@dataclass(frozen=True)
class StickBeamModel:
    """Complete reduced-order Stick Beam + MASS21 + Spring model definition."""

    name: str
    nodes: dict[int, tuple[float, float, float]]
    segments: list[BeamSegment]
    lumped_masses: list[LumpedMassSpec]
    material: MaterialProps
    beam_density_zero: bool = True
    springs: list[SpringSpec] = field(default_factory=list)
    boundary_conditions: list[BoundaryConditionSpec] = field(default_factory=list)
    source_step: Path | None = None

    @property
    def total_lumped_mass_tonne(self) -> float:
        return sum(m.mass_tonne for m in self.lumped_masses)


@dataclass(frozen=True)
class ModeShapeSummary:
    """Single extracted natural mode with directional effective mass metrics."""

    mode_index: int  # 1-based mode index
    freq_hz: float
    eff_mass_tonne: tuple[float, float, float, float, float, float]  # X, Y, Z, RX, RY, RZ
    eff_mass_ratio: tuple[float, float, float]  # X, Y, Z ratios relative to total mass
    dominant_dir: DominantDirection
    eigenvector: tuple[float, ...] = ()


@dataclass(frozen=True)
class ModalAnalysisResult:
    """Complete modal solution of a ``StickBeamModel``."""

    total_mass_tonne: float
    active_mass_xyz_tonne: tuple[float, float, float]
    modes: list[ModeShapeSummary]
    cumulative_eff_ratio_xyz: tuple[float, float, float]


@dataclass(frozen=True)
class TargetMode:
    """Dominant reference mode from offline 3D solid modal analysis.

    Users supply ``freq_hz`` and directional effective mass ratios (0..1) or
    percentages (automatically normalized if ``> 1.0`` via helper) from their
    offline ANSYS solid modal run.
    """

    target_id: str
    freq_hz: float
    eff_mass_ratio_x: float = 0.0
    eff_mass_ratio_y: float = 0.0
    eff_mass_ratio_z: float = 0.0
    dominant_dir: DominantDirection | None = None
    weight: float = 1.0


@dataclass(frozen=True)
class MatchedModeComparison:
    """Side-by-side comparison between one Target solid mode and its matched Beam mode."""

    target_id: str
    target_freq_hz: float
    matched_beam_mode_index: int
    beam_freq_hz: float
    freq_rel_error_pct: float
    target_eff_ratio_xyz: tuple[float, float, float]
    beam_eff_ratio_xyz: tuple[float, float, float]
    eff_mass_l2_error: float
    beam_dominant_dir: str


@dataclass(frozen=True)
class SectionScaleFactors:
    """Optimized multiplicative scale factors applied to one beam segment's section."""

    segment_id: int
    label: str
    scale_iyy: float
    scale_izz: float
    scale_j: float
    scale_a: float


@dataclass(frozen=True)
class BeamOptimizationResult:
    """End-to-end outcome of beam section stiffness updating against solid target modes."""

    initial_model: StickBeamModel
    optimized_model: StickBeamModel
    initial_modal: ModalAnalysisResult
    optimized_modal: ModalAnalysisResult
    initial_matches: list[MatchedModeComparison]
    optimized_matches: list[MatchedModeComparison]
    section_scales: list[SectionScaleFactors]
    initial_loss: float
    optimized_loss: float
    max_freq_error_before_pct: float
    max_freq_error_after_pct: float
    mean_freq_error_before_pct: float
    mean_freq_error_after_pct: float
    mass_preserved: bool
    optimizer_success: bool
    optimizer_iterations: int
    optimizer_message: str
    apdl_script_path: Path | None = None
    apdl_validation_valid: bool | None = None
    report_json_path: Path | None = None
    report_csv_path: Path | None = None
    snapshot_path: Path | None = None
