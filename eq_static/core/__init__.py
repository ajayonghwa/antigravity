"""Core structural statics, mechanics of materials, verification, and 9-section reporting engine."""

from .materials import StructuralMaterial, STRUCTURAL_MATERIALS
from .sections import (
    SectionProps,
    rect_section,
    circle_section,
    hollow_circle_section,
    i_beam_section,
)
from .verifier import StaticCheckResult, StaticVerificationReport, StaticVerifier
from .reporter import generate_static_report

__all__ = [
    "StructuralMaterial",
    "STRUCTURAL_MATERIALS",
    "SectionProps",
    "rect_section",
    "circle_section",
    "hollow_circle_section",
    "i_beam_section",
    "StaticCheckResult",
    "StaticVerificationReport",
    "StaticVerifier",
    "generate_static_report",
]
