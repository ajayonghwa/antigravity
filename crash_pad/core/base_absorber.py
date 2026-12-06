"""Abstract base interface for crash energy absorber modules.

Designed so future absorber families (hexagonal honeycomb, axial crushing tube,
wire-rope isolator) plug directly into the same dynamics and optimizer engines.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict


class BaseEnergyAbsorber(ABC):
    """Common constitutive interface for 1D axial crash pads."""

    @property
    @abstractmethod
    def stroke_limit(self) -> float:
        """Maximum usable plastic stroke before bottoming-out [m]."""

    @property
    @abstractmethod
    def elastic_stiffness(self) -> float:
        """Axial elastic loading/unloading stiffness k_e [N/m]."""

    @property
    @abstractmethod
    def bottoming_stiffness(self) -> float:
        """Hard-stop contact stiffness when stroke exceeds stroke_limit [N/m]."""

    @property
    @abstractmethod
    def absorber_mass(self) -> float:
        """Deformable absorber element mass [kg]."""

    @abstractmethod
    def envelope_force(self, stroke: float, velocity: float = 0.0) -> float:
        """Monotonic compressive envelope force F_env(x, v) >= 0 [N] for x >= 0."""

    @abstractmethod
    def safety_factors(self) -> Dict[str, float]:
        """Return named structural/feasibility safety factors (all >= 1.0 feasible)."""

    @abstractmethod
    def steady_state_force(self) -> float:
        """Representative quasi-static steady-state plateau force [N]."""
