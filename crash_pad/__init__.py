"""Crash Pad Pre-FEM Analytical Design, Dynamics & Optimization Workbench.

Zero-internet-dependency engineering toolkit (NumPy / SciPy / Matplotlib)
for analytical crash energy absorber sizing, parametric cross-section plotting,
impact / base-acceleration dynamic response, and goal-driven optimization.
"""

from crash_pad.core.materials import MaterialModel, MATERIALS, get_material, create_custom_material
from crash_pad.core.expansion_tube import (
    ExpansionTubeParams,
    ExpansionTubeAbsorber,
    ExpansionCharacteristics,
    StaticLoadCheck,
)
from crash_pad.core.dynamics import (
    PulseLobe,
    PulseSpec,
    DynamicConfig,
    DynamicResult,
    simulate_base_acceleration,
    simulate_external_impact,
)
from crash_pad.core.optimizer import (
    DesignGoals,
    DesignBounds,
    SpaceEnvelope,
    OptimizationResult,
    RecommendationBundle,
    optimize_expansion_tube,
    recommend_designs,
)
from crash_pad.core.assembly_3d import (
    BearingRecommendation,
    StrutSpec3D,
    Assembly3DConfig,
    PadResponse3D,
    Assembly3DResult,
    OrthogonalAssembly3D,
    SpaceEnvelope3D,
    Goals3D,
    Optimization3DResult,
    select_spherical_bearing,
    diagnose_3d_relaxations,
    optimize_assembly_3d,
)

__all__ = [
    "MaterialModel",
    "MATERIALS",
    "get_material",
    "create_custom_material",
    "ExpansionTubeParams",
    "ExpansionTubeAbsorber",
    "ExpansionCharacteristics",
    "StaticLoadCheck",
    "PulseLobe",
    "PulseSpec",
    "DynamicConfig",
    "DynamicResult",
    "simulate_base_acceleration",
    "simulate_external_impact",
    "DesignGoals",
    "DesignBounds",
    "SpaceEnvelope",
    "OptimizationResult",
    "RecommendationBundle",
    "optimize_expansion_tube",
    "recommend_designs",
    "BearingRecommendation",
    "StrutSpec3D",
    "Assembly3DConfig",
    "PadResponse3D",
    "Assembly3DResult",
    "OrthogonalAssembly3D",
    "select_spherical_bearing",
]
