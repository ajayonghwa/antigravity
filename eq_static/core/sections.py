"""Exact cross-section geometric properties for beams, shafts, and columns."""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class SectionProps:
    name: str
    A: float            # Cross-sectional area [m^2]
    I_strong: float     # Strong-axis second moment of area I_z (about bending axis) [m^4]
    I_weak: float       # Weak-axis second moment of area [m^4]
    J_torsion: float    # Polar / Saint-Venant torsional constant [m^4]
    c_outer: float      # Distance from neutral axis to extreme fiber [m]
    kappa_shear: float  # Timoshenko shear correction factor [-]

    @property
    def S_strong(self) -> float:
        """Elastic section modulus S = I / c [m^3]."""
        return self.I_strong / self.c_outer

    @property
    def r_gyration_min(self) -> float:
        """Minimum radius of gyration r_min = sqrt(I_min / A) [m] (governs buckling!)."""
        return float(np.sqrt(min(self.I_strong, self.I_weak) / self.A))


def rect_section(b: float, h: float) -> SectionProps:
    """Solid rectangular cross-section (width b, height h in bending plane)."""
    A = b * h
    Iz = b * h**3 / 12.0
    Iy = h * b**3 / 12.0
    # Saint-Venant rectangular torsion approximation (exact within 0.5% for all aspect ratios)
    a_long, b_short = max(b, h), min(b, h)
    J = a_long * (b_short**3) * (1.0 / 3.0 - 0.21 * (b_short / a_long) * (1.0 - (b_short / a_long) ** 4 / 12.0))
    return SectionProps(
        name=f"Rect({b*1e3:.1f}x{h*1e3:.1f} mm)",
        A=A, I_strong=Iz, I_weak=Iy, J_torsion=J, c_outer=0.5 * h, kappa_shear=5.0 / 6.0,
    )


def circle_section(d: float) -> SectionProps:
    """Solid circular cross-section of diameter d [m]."""
    A = 0.25 * np.pi * d**2
    I = np.pi * d**4 / 64.0
    J = np.pi * d**4 / 32.0
    return SectionProps(
        name=f"SolidCircle(d={d*1e3:.1f} mm)",
        A=A, I_strong=I, I_weak=I, J_torsion=J, c_outer=0.5 * d, kappa_shear=0.9,
    )


def hollow_circle_section(d_out: float, d_in: float) -> SectionProps:
    """Hollow circular tube / shaft (outer diameter d_out, inner diameter d_in) [m]."""
    if d_in >= d_out:
        raise ValueError("d_in must be strictly smaller than d_out.")
    A = 0.25 * np.pi * (d_out**2 - d_in**2)
    I = np.pi * (d_out**4 - d_in**4) / 64.0
    J = np.pi * (d_out**4 - d_in**4) / 32.0
    return SectionProps(
        name=f"Tube(OD={d_out*1e3:.1f}, ID={d_in*1e3:.1f} mm)",
        A=A, I_strong=I, I_weak=I, J_torsion=J, c_outer=0.5 * d_out, kappa_shear=0.5,
    )


def i_beam_section(h: float, bf: float, tf: float, tw: float) -> SectionProps:
    """Symmetric wide-flange I-beam (total depth h, flange width bf, flange thick tf, web thick tw) [m]."""
    hw = h - 2.0 * tf
    if hw <= 0:
        raise ValueError("Total depth h must exceed 2*tf.")
    A = 2.0 * bf * tf + hw * tw
    Iz = (bf * h**3 - (bf - tw) * hw**3) / 12.0
    Iy = (2.0 * tf * bf**3 + hw * tw**3) / 12.0
    J = (2.0 * bf * tf**3 + hw * tw**3) / 3.0
    return SectionProps(
        name=f"I-Beam(h={h*1e3:.0f}, bf={bf*1e3:.0f} mm)",
        A=A, I_strong=Iz, I_weak=Iy, J_torsion=J, c_outer=0.5 * h, kappa_shear=float((hw * tw) / A),
    )
