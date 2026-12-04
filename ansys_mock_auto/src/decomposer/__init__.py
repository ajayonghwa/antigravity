"""Universal LLM-guided 3D solid decomposer for Hex/Sweep meshability."""

from .evaluator import SweepabilityReport, evaluate_sweepability
from .extractor import CutPlaneCandidate, SemanticGeometryDigest, extract_geometry_digest
from .geometry_ops import (
    ConcaveEdgeFeature,
    HoleFeature,
    PlaneSpec,
    detect_concave_edges,
    detect_holes,
    split_solid_by_plane,
)
from .planner import (
    DecisionStep,
    DecompositionResult,
    build_complex_multifeature_step,
    create_decomposer_mock_llm,
    decompose_solid_with_llm,
)

__all__ = [
    "ConcaveEdgeFeature",
    "CutPlaneCandidate",
    "DecisionStep",
    "DecompositionResult",
    "HoleFeature",
    "PlaneSpec",
    "SemanticGeometryDigest",
    "SweepabilityReport",
    "build_complex_multifeature_step",
    "create_decomposer_mock_llm",
    "decompose_solid_with_llm",
    "detect_concave_edges",
    "detect_holes",
    "evaluate_sweepability",
    "extract_geometry_digest",
    "split_solid_by_plane",
]
