"""Elastoplastic, work-hardening, and strain-rate-sensitive material models.

All internal quantities use SI units (Pa, kg/m^3, s^-1, dimensionless).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class MaterialModel:
    """Isotropic power-law hardening material with optional Cowper-Symonds rate effect.

    Flow curve:
        sigma(eps) = sigma_y + K_hard * eps**n_hard
    Average flow stress over [0, eps_p]:
        sigma_0(eps_p) = sigma_y + (K_hard / (n_hard + 1)) * eps_p**n_hard
    Dynamic amplification factor (Cowper-Symonds):
        DAF(eps_dot) = 1 + (eps_dot / cs_D)**(1 / cs_q)
    """

    name: str
    E: float                  # Young's modulus [Pa]
    nu: float                 # Poisson's ratio [-]
    rho: float                # Density [kg/m^3]
    sigma_y: float            # Initial yield strength [Pa]
    sigma_u: float            # Ultimate tensile strength [Pa]
    K_hard: float = 0.0       # Ludwik hardening coefficient [Pa]
    n_hard: float = 0.25      # Ludwik hardening exponent [-]
    eps_fracture: float = 0.25  # Effective hoop fracture true strain limit [-]
    cs_D: float = 40.4        # Cowper-Symonds D [s^-1]
    cs_q: float = 5.0         # Cowper-Symonds q [-]
    rate_sensitive: bool = True

    def __post_init__(self) -> None:
        if self.E <= 0:
            raise ValueError(f"Young's modulus E must be positive, got {self.E}")
        if not (0.0 < self.nu < 0.5):
            raise ValueError(f"Poisson's ratio nu must be in (0, 0.5), got {self.nu}")
        if self.rho <= 0:
            raise ValueError(f"Density rho must be positive, got {self.rho}")
        if self.sigma_y <= 0:
            raise ValueError(f"Yield strength sigma_y must be positive, got {self.sigma_y}")
        if self.K_hard < 0:
            raise ValueError(f"Hardening K_hard must be >= 0, got {self.K_hard}")
        if self.n_hard <= 0:
            raise ValueError(f"Hardening exponent n_hard must be > 0, got {self.n_hard}")
        if self.eps_fracture <= 0:
            raise ValueError(f"Fracture strain must be > 0, got {self.eps_fracture}")
        if self.cs_D <= 0 or self.cs_q <= 0:
            raise ValueError("Cowper-Symonds parameters D and q must be positive")

    def flow_stress(self, eps_p: float) -> float:
        """Instantaneous quasi-static flow stress sigma(eps_p) [Pa]."""
        eps_eff = max(float(eps_p), 0.0)
        if self.K_hard == 0.0 or eps_eff == 0.0:
            return self.sigma_y
        return self.sigma_y + self.K_hard * (eps_eff ** self.n_hard)

    def average_flow_stress(self, eps_p: float) -> float:
        """Strain-averaged flow stress (1/eps_p) * int_0^{eps_p} sigma(e) de [Pa]."""
        eps_eff = max(float(eps_p), 0.0)
        if self.K_hard == 0.0 or eps_eff == 0.0:
            return self.sigma_y
        return self.sigma_y + (self.K_hard / (self.n_hard + 1.0)) * (eps_eff ** self.n_hard)

    def dynamic_amplification(self, eps_dot: float, enabled: bool = True) -> float:
        """Cowper-Symonds dynamic amplification factor DAF >= 1.0."""
        if not (enabled and self.rate_sensitive):
            return 1.0
        ed = max(float(eps_dot), 0.0)
        if ed <= 0.0:
            return 1.0
        return 1.0 + (ed / self.cs_D) ** (1.0 / self.cs_q)


MATERIALS: Dict[str, MaterialModel] = {
    "S235_mild_steel": MaterialModel(
        name="S235 / Q235 Mild Steel",
        E=205e9,
        nu=0.30,
        rho=7850.0,
        sigma_y=235e6,
        sigma_u=400e6,
        K_hard=320e6,
        n_hard=0.28,
        eps_fracture=0.30,
        cs_D=40.4,
        cs_q=5.0,
        rate_sensitive=True,
    ),
    "S355_structural_steel": MaterialModel(
        name="S355 Structural Steel",
        E=210e9,
        nu=0.30,
        rho=7850.0,
        sigma_y=355e6,
        sigma_u=510e6,
        K_hard=350e6,
        n_hard=0.25,
        eps_fracture=0.25,
        cs_D=40.4,
        cs_q=5.0,
        rate_sensitive=True,
    ),
    "STS304_stainless": MaterialModel(
        name="STS304 / AISI 304 Stainless",
        E=193e9,
        nu=0.29,
        rho=8000.0,
        sigma_y=240e6,
        sigma_u=580e6,
        K_hard=780e6,
        n_hard=0.45,
        eps_fracture=0.40,
        cs_D=100.0,
        cs_q=10.0,
        rate_sensitive=True,
    ),
    "Al6061_T6": MaterialModel(
        name="Aluminum 6061-T6",
        E=69e9,
        nu=0.33,
        rho=2700.0,
        sigma_y=275e6,
        sigma_u=310e6,
        K_hard=120e6,
        n_hard=0.20,
        eps_fracture=0.14,
        cs_D=6500.0,
        cs_q=4.0,
        rate_sensitive=True,
    ),
    "Al6063_T5": MaterialModel(
        name="Aluminum 6063-T5",
        E=69e9,
        nu=0.33,
        rho=2700.0,
        sigma_y=165e6,
        sigma_u=215e6,
        K_hard=110e6,
        n_hard=0.22,
        eps_fracture=0.18,
        cs_D=6500.0,
        cs_q=4.0,
        rate_sensitive=True,
    ),
}


def get_material(key: str) -> MaterialModel:
    """Return a preset MaterialModel by key."""
    if key not in MATERIALS:
        available = ", ".join(sorted(MATERIALS.keys()))
        raise KeyError(f"Unknown material '{key}'. Available: {available}")
    return MATERIALS[key]


def create_custom_material(
    name: str,
    *,
    E_GPa: float,
    nu: float,
    rho: float,
    sigma_y_MPa: float,
    eps_fracture: float,
    sigma_u_MPa: float | None = None,
    K_hard_MPa: float = 0.0,
    n_hard: float = 0.25,
    cs_D: float = 40.4,
    cs_q: float = 5.0,
    rate_sensitive: bool = False,
) -> MaterialModel:
    """Create a custom MaterialModel from engineering units (GPa, MPa, kg/m^3).

    Required 5 core properties:
      - E_GPa: Young's modulus [GPa] (buckling & elastic stiffness)
      - nu: Poisson's ratio [-] (local shell buckling)
      - rho: Density [kg/m^3] (tube mass & SEA)
      - sigma_y_MPa: Initial yield stress [MPa]
      - eps_fracture: Hoop true fracture strain limit [-] (ductility margin)

    Optional advanced plasticity properties:
      - K_hard_MPa, n_hard: Ludwik power-law work hardening (default K=0 -> elastic-perfectly-plastic)
      - cs_D, cs_q, rate_sensitive: Cowper-Symonds dynamic strain-rate hardening
    """
    su = sigma_u_MPa if sigma_u_MPa is not None else sigma_y_MPa
    return MaterialModel(
        name=name,
        E=E_GPa * 1e9,
        nu=nu,
        rho=rho,
        sigma_y=sigma_y_MPa * 1e6,
        sigma_u=su * 1e6,
        K_hard=K_hard_MPa * 1e6,
        n_hard=n_hard,
        eps_fracture=eps_fracture,
        cs_D=cs_D,
        cs_q=cs_q,
        rate_sensitive=rate_sensitive,
    )

