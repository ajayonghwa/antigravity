"""Standard engineering elastic metals, viscoelastic polymers, and acoustic fluids."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class ElasticMaterial:
    """Isotropic linear elastic solid (optional hysteretic loss factor eta)."""

    name: str
    E: float       # Young's modulus [Pa]
    rho: float     # Density [kg/m^3]
    nu: float      # Poisson's ratio [-]
    eta: float = 0.002  # Structural loss factor [-]

    @property
    def G(self) -> float:
        """Shear modulus [Pa]."""
        return self.E / (2.0 * (1.0 + self.nu))

    @property
    def c_bar(self) -> float:
        """1D thin-bar longitudinal wave speed sqrt(E / rho) [m/s]."""
        return float(np.sqrt(self.E / self.rho))

    @property
    def c_p(self) -> float:
        """3D dilatational (P-wave) speed [m/s]."""
        return float(np.sqrt(self.E * (1.0 - self.nu) / (self.rho * (1.0 + self.nu) * (1.0 - 2.0 * self.nu))))

    @property
    def c_s(self) -> float:
        """Shear (S-wave) speed sqrt(G / rho) [m/s]."""
        return float(np.sqrt(self.G / self.rho))

    @property
    def c_rayleigh(self) -> float:
        """Approximate Rayleigh surface wave speed (Bergmann formula) [m/s]."""
        return float(self.c_s * (0.87 + 1.12 * self.nu) / (1.0 + self.nu))

    @property
    def z_bar(self) -> float:
        """Specific 1D longitudinal acoustic impedance rho * c_bar [Pa*s/m]."""
        return float(self.rho * self.c_bar)

    def plate_bending_stiffness(self, h: float) -> float:
        """Kirchhoff plate flexural rigidity D = E*h^3 / (12*(1 - nu^2)) [N*m]."""
        return float(self.E * h**3 / (12.0 * (1.0 - self.nu**2)))

    def beam_bending_stiffness(self, b: float, h: float) -> float:
        """Rectangular beam EI = E * b * h^3 / 12 [N*m^2]."""
        return float(self.E * b * h**3 / 12.0)

    def hertz_effective_modulus(self, other: "ElasticMaterial") -> float:
        """Combined Hertzian contact modulus E* [Pa]."""
        return float(1.0 / ((1.0 - self.nu**2) / self.E + (1.0 - other.nu**2) / other.E))


@dataclass(frozen=True)
class AcousticMedium:
    """Linear acoustic fluid medium."""

    name: str
    rho0: float  # Ambient density [kg/m^3]
    c0: float    # Speed of sound [m/s]

    @property
    def z0(self) -> float:
        """Characteristic specific acoustic impedance rho0 * c0 [Rayl = Pa*s/m]."""
        return float(self.rho0 * self.c0)


MATERIALS = {
    "steel": ElasticMaterial("Carbon Steel (AISI 1045)", E=207e9, rho=7850.0, nu=0.29, eta=0.002),
    "aluminum": ElasticMaterial("Aluminum 6061-T6", E=69e9, rho=2700.0, nu=0.33, eta=0.003),
    "titanium": ElasticMaterial("Titanium Ti-6Al-4V", E=114e9, rho=4430.0, nu=0.34, eta=0.002),
    "brass": ElasticMaterial("Cartridge Brass (C260)", E=110e9, rho=8530.0, nu=0.34, eta=0.003),
    "copper": ElasticMaterial("Copper (C110)", E=117e9, rho=8960.0, nu=0.34, eta=0.004),
    "butyl_rubber": ElasticMaterial("Viscoelastic Damping Layer (Butyl)", E=1.5e9, rho=1150.0, nu=0.45, eta=0.35),
}

AIR_STP = AcousticMedium("Air (20 C, 1 atm)", rho0=1.21, c0=343.0)
