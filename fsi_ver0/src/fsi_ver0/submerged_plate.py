"""Submerged 2D Plate Out-of-Plane Bending Modes (Lindholm / Blevins / Kwak NAVMI).

Computes dry vs wet fundamental natural frequencies for:
1. Circular plates (Clamped or Simply Supported) submerged in water
   using Kwak (1991, ASME J. Appl. Mech.) / Lamb (1921) NAVMI (Non-dimensionalized
   Added Virtual Mass Incremental) factors Gamma:
       f_wet / f_dry = 1 / sqrt(1 + beta_plate),   beta_plate = Gamma * (rho_f * R) / (rho_s * h)
   (multiplied by 2 if wetted on BOTH sides vs 1 side!).
2. Rectangular plates (Clamped or Simply Supported) submerged in water
   using Lindholm et al. (1965) / Blevins (1979) aspect-ratio NAVMI factors.
3. Narrow-gap parallel rigid wall confinement correction (squeeze-flow amplification
   when a plate sits at vertical gap `gap_h` from a parallel rigid wall or second plate).
"""

from __future__ import annotations

from typing import Dict, Literal, Optional
import numpy as np

from fsi_ver0.analytical import WATER_20C


def submerged_circular_plate_mode1(
    radius: float,
    thickness: float,
    bc: Literal["clamped", "simply-supported"] = "clamped",
    wetted_sides: Literal[1, 2] = 2,
    gap_to_wall: Optional[float] = None,
    youngs_modulus: float = 195e9,
    poisson_ratio: float = 0.30,
    plate_density: float = 7900.0,
    fluid_density: float = WATER_20C.density,
) -> Dict[str, float | str]:
    """Fundamental out-of-plane bending frequency (dry vs wet) of a submerged
    circular plate (Lamb 1921; Kwak 1991 ASME J. Appl. Mech.).

    Dry frequency:
        f_dry = (lambda_01^2 / (2*pi*R^2)) * sqrt(D_flex / (rho_s * h))
        where D_flex = E * h^3 / (12 * (1 - nu^2)),
              lambda_01^2 = 10.2158 (clamped), 4.935 (simply-supported, nu=0.3).
    NAVMI factor Gamma (1-sided water):
        - Clamped (Kwak 1991 / Lamb 1921):          Gamma = 0.6538
        - Simply-supported (Kwak 1991, nu=0.3):     Gamma = 0.7850
    For both sides wetted (submerged in infinite water): beta = 2 * Gamma * (rho_f * R) / (rho_s * h).
    If a parallel rigid wall sits at distance `gap_to_wall` on one side (squeeze flow):
        confinement amplification on that side ~ coth(k_eff * gap_to_wall), k_eff ~ 2.405 / R.
    """
    d_flex = youngs_modulus * (thickness**3) / (12.0 * (1.0 - poisson_ratio**2))
    if bc == "clamped":
        lam2 = 10.2158
        gamma_1side = 0.6538
    elif bc == "simply-supported":
        lam2 = 4.935
        gamma_1side = 0.7850
    else:
        raise ValueError("bc must be 'clamped' or 'simply-supported'.")

    f_dry = (lam2 / (2.0 * np.pi * radius**2)) * np.sqrt(d_flex / (plate_density * thickness))

    # Squeeze-flow confinement on one side if parallel wall at gap_to_wall
    if gap_to_wall is not None and gap_to_wall > 0.0:
        k_eff = (3.196 if bc == "clamped" else 2.405) / radius
        coth_factor = 1.0 / np.tanh(min(k_eff * gap_to_wall, 50.0))
        # One side confined by wall, other side open (if wetted_sides == 2)
        side_factor = coth_factor if wetted_sides == 1 else (1.0 + coth_factor)
    else:
        coth_factor = 1.0
        side_factor = float(wetted_sides)

    beta = side_factor * gamma_1side * (fluid_density * radius) / (plate_density * thickness)
    f_wet = f_dry / np.sqrt(1.0 + beta)

    return {
        "geometry": "circular_plate",
        "bc": bc,
        "f_dry_hz": float(f_dry),
        "f_wet_hz": float(f_wet),
        "freq_ratio_wet_over_dry": float(f_wet / f_dry),
        "freq_drop_pct": float(100.0 * (1.0 - f_wet / f_dry)),
        "navmi_gamma_1side": gamma_1side,
        "added_mass_ratio_beta": float(beta),
        "wall_confinement_factor": float(coth_factor),
    }


def submerged_rectangular_plate_mode1(
    length_a: float,
    width_b: float,
    thickness: float,
    bc: Literal["simply-supported", "clamped"] = "simply-supported",
    wetted_sides: Literal[1, 2] = 2,
    gap_to_wall: Optional[float] = None,
    youngs_modulus: float = 195e9,
    poisson_ratio: float = 0.30,
    plate_density: float = 7900.0,
    fluid_density: float = WATER_20C.density,
) -> Dict[str, float | str]:
    """Fundamental out-of-plane bending frequency (dry vs wet) of a submerged
    rectangular plate of sides a x b (Lindholm et al. 1965; Blevins 1979; Kwak 1996).

    For simply-supported (SSSS):
        f_dry = (pi / 2) * (1/a^2 + 1/b^2) * sqrt(D_flex / (rho_s * h))
        Added fluid mass per unit area (1-sided) from Fourier wavenumber k = pi * sqrt(1/a^2 + 1/b^2):
            m_a,1side = rho_f / k  (exact infinite-baffle / periodic radiation impedance!),
        refined by Lindholm/Kwak finite-plate factor (~0.90 for baffled/unbaffled average).
    For all-clamped (CCCC):
        f_dry = (lambda_cc / (2*pi*a^2)) * sqrt(D_flex / (rho_s * h)) via Leissa (1969) table.
    """
    a = min(length_a, width_b)
    b = max(length_a, width_b)
    ar = b / a  # aspect ratio >= 1
    d_flex = youngs_modulus * (thickness**3) / (12.0 * (1.0 - poisson_ratio**2))

    if bc == "simply-supported":
        f_dry = (0.5 * np.pi) * (1.0 / a**2 + 1.0 / b**2) * np.sqrt(d_flex / (plate_density * thickness))
        k_eff = np.pi * np.sqrt(1.0 / a**2 + 1.0 / b**2)
        baffle_corr = 0.92  # Kwak (1996) / Lindholm finite-plate reduction vs infinite baffle
    elif bc == "clamped":
        # Leissa (1969) fundamental frequency parameter lambda_11 for CCCC rectangular plate:
        # b/a: 1.0 -> 35.99, 1.5 -> 27.01, 2.0 -> 24.57, 3.0 -> 23.19, inf -> 22.373
        ar_tab = np.array([1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 5.0, 20.0])
        lam_tab = np.array([35.99, 29.88, 27.01, 24.57, 23.62, 23.19, 22.63, 22.38])
        lam = float(np.interp(min(ar, 20.0), ar_tab, lam_tab))
        f_dry = (lam / (2.0 * np.pi * a**2)) * np.sqrt(d_flex / (plate_density * thickness))
        # Effective wavenumber for clamped plate (~1.25 * pi / a for 1D clamped)
        k_eff = 1.25 * np.pi * np.sqrt(1.0 / a**2 + 1.0 / b**2)
        baffle_corr = 0.88
    else:
        raise ValueError("bc must be 'simply-supported' or 'clamped'.")

    if gap_to_wall is not None and gap_to_wall > 0.0:
        coth_factor = 1.0 / np.tanh(min(k_eff * gap_to_wall, 50.0))
        side_factor = coth_factor if wetted_sides == 1 else (1.0 + coth_factor)
    else:
        coth_factor = 1.0
        side_factor = float(wetted_sides)

    m_a_per_area = side_factor * baffle_corr * (fluid_density / k_eff)
    beta = m_a_per_area / (plate_density * thickness)
    f_wet = f_dry / np.sqrt(1.0 + beta)

    return {
        "geometry": "rectangular_plate",
        "bc": bc,
        "aspect_ratio_b_over_a": float(ar),
        "f_dry_hz": float(f_dry),
        "f_wet_hz": float(f_wet),
        "freq_ratio_wet_over_dry": float(f_wet / f_dry),
        "freq_drop_pct": float(100.0 * (1.0 - f_wet / f_dry)),
        "added_mass_ratio_beta": float(beta),
        "wall_confinement_factor": float(coth_factor),
    }
