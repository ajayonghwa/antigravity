"""Standard engineering structural materials with yield, ultimate, and fatigue strengths."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np


@dataclass(frozen=True)
class StructuralMaterial:
    """Isotropic linear elastic-plastic strength metadata for structural static analysis."""

    name: str
    E: float        # Young's modulus [Pa]
    nu: float       # Poisson's ratio [-]
    rho: float      # Density [kg/m^3]
    sigma_y: float  # Tensile yield strength [Pa]
    sigma_u: float  # Ultimate tensile strength [Pa]
    sigma_e: float  # Uncorrected rotating-beam endurance / fatigue strength [Pa]

    @property
    def G(self) -> float:
        """Shear modulus [Pa]."""
        return self.E / (2.0 * (1.0 + self.nu))

    def hertz_effective_modulus(self, other: "StructuralMaterial") -> float:
        """Combined Hertzian contact modulus E* [Pa]."""
        return float(1.0 / ((1.0 - self.nu**2) / self.E + (1.0 - other.nu**2) / other.E))

    @staticmethod
    def principal_stresses_3d(
        sx: float, sy: float, sz: float, txy: float = 0.0, tyz: float = 0.0, tzx: float = 0.0
    ) -> Tuple[float, float, float]:
        """Return ordered 3D principal stresses (s1 >= s2 >= s3) [Pa]."""
        tensor = np.array(
            [
                [sx, txy, tzx],
                [txy, sy, tyz],
                [tzx, tyz, sz],
            ],
            dtype=float,
        )
        eigs = np.sort(np.linalg.eigvalsh(tensor))[::-1]
        return float(eigs[0]), float(eigs[1]), float(eigs[2])

    @staticmethod
    def von_mises_3d(
        sx: float, sy: float, sz: float, txy: float = 0.0, tyz: float = 0.0, tzx: float = 0.0
    ) -> float:
        """3D von Mises equivalent stress [Pa]."""
        val = 0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3.0 * (
            txy**2 + tyz**2 + tzx**2
        )
        return float(np.sqrt(max(val, 0.0)))

    def safety_factor_vm(self, sigma_vm: float) -> float:
        """Static yield safety factor SF_vm = sigma_y / sigma_vm."""
        return float(self.sigma_y / max(abs(sigma_vm), 1e-12))

    def safety_factor_tresca(self, s1: float, s3: float) -> float:
        """Conservative Tresca (max shear) yield safety factor SF_tresca = sigma_y / (s1 - s3)."""
        return float(self.sigma_y / max(abs(s1 - s3), 1e-12))


STRUCTURAL_MATERIALS = {
    "steel_1045": StructuralMaterial(
        "Carbon Steel AISI 1045 (CD)", E=207e9, nu=0.29, rho=7850.0,
        sigma_y=530e6, sigma_u=625e6, sigma_e=310e6,
    ),
    "steel_4140": StructuralMaterial(
        "Alloy Steel AISI 4140 (QT)", E=207e9, nu=0.29, rho=7850.0,
        sigma_y=655e6, sigma_u=850e6, sigma_e=425e6,
    ),
    "steel_ss304": StructuralMaterial(
        "Stainless Steel 304", E=193e9, nu=0.29, rho=8000.0,
        sigma_y=215e6, sigma_u=505e6, sigma_e=240e6,
    ),
    "aluminum_6061": StructuralMaterial(
        "Aluminum 6061-T6", E=69e9, nu=0.33, rho=2700.0,
        sigma_y=276e6, sigma_u=310e6, sigma_e=96.5e6,
    ),
    "aluminum_7075": StructuralMaterial(
        "Aluminum 7075-T6", E=71.7e9, nu=0.33, rho=2810.0,
        sigma_y=503e6, sigma_u=572e6, sigma_e=159e6,
    ),
    "titanium_64": StructuralMaterial(
        "Titanium Ti-6Al-4V", E=114e9, nu=0.34, rho=4430.0,
        sigma_y=880e6, sigma_u=950e6, sigma_e=450e6,
    ),
    "brass_c260": StructuralMaterial(
        "Cartridge Brass C260", E=110e9, nu=0.34, rho=8530.0,
        sigma_y=275e6, sigma_u=365e6, sigma_e=150e6,
    ),
}
