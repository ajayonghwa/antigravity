"""Adversarial Wave Fault-Detection Test Suite.

Deliberately constructs 5 common wave-modeling errors and asserts `core.WaveVerifier` catches EVERY one:
  1. Wrong dispersion relation plugged into Euler-Bernoulli PDE  -> FAIL (Symbolic PDE Residual)
  2. Non-unitary reflection/transmission coefficients            -> FAIL (Energy Flux Unitarity)
  3. CFL stability violation (CFL = 1.25 > 1.0) + coarse PPW     -> FAIL (CFL & PPW)
  4. Passive damped wave with flipped damping sign (energy gain) -> FAIL (Passive Wave Decay)
  5. Unphysical WKB reflection |R| > 1 or negative sound power   -> FAIL (Physical Bounds)
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import WaveVerifier


def main() -> None:
    print("=== Adversarial Wave Fault-Detection Suite ===")

    # 1. Wrong dispersion (non-dispersive omega = alpha*k plugged into 4th-order EB PDE)
    x, t, k, alpha = sp.symbols("x t k alpha", positive=True)
    w_wrong = sp.cos(k * x - alpha * k * t)
    bad_pde_res = sp.diff(w_wrong, t, 2) + alpha**2 * sp.diff(w_wrong, x, 4)
    v1 = WaveVerifier("Fault 1: Wrong Dispersion")
    v1.check_pde_residual("Euler-Bernoulli", bad_pde_res)
    print(f"1. Wrong EB dispersion   -> passed={v1.report.passed} | caught: {[c.name for c in v1.report.checks if not c.passed]}")
    assert not v1.report.passed

    # 2. Non-unitary reflection/transmission (missing factor of 2 in T_sigma)
    v2 = WaveVerifier("Fault 2: Bad Impedance T")
    Z1, Z2 = 40.0e6, 13.6e6
    R_ok = (Z2 - Z1) / (Z2 + Z1)
    T_bad = Z2 / (Z2 + Z1)  # Missing factor 2!
    v2.check_energy_flux_unitarity(R_ok, T_bad, Z1, Z2)
    print(f"2. Bad interface R/T     -> passed={v2.report.passed} | caught: {[c.name for c in v2.report.checks if not c.passed]}")
    assert not v2.report.passed

    # 3. CFL violation (1.25 > 1.0) & too coarse mesh (PPW = 4.0)
    v3 = WaveVerifier("Fault 3: Unstable CFL")
    v3.check_cfl_and_resolution(c_max=5000.0, dt=5.0e-7, dx=2.0e-3, min_wavelength=8.0e-3)
    print(f"3. CFL & PPW violation   -> passed={v3.report.passed} | caught: {[c.name for c in v3.report.checks if not c.passed]}")
    assert not v3.report.passed and len([c for c in v3.report.checks if not c.passed]) == 2

    # 4. Passive damped ABH wave with energy growth (flipped damping sign)
    v4 = WaveVerifier("Fault 4: Energy-Creating Damper")
    e_bad = np.linspace(1.0, 1.25, 100)
    v4.check_passive_damping(e_bad)
    print(f"4. Negative wave damping -> passed={v4.report.passed} | caught: {[c.name for c in v4.report.checks if not c.passed]}")
    assert not v4.report.passed

    # 5. Unphysical |R| > 1 and negative radiated sound power
    v5 = WaveVerifier("Fault 5: Unphysical Bounds")
    v5.check_bounds("WKB |R|", np.array([0.4, 0.8, 1.15]), min_val=0.0, max_val=1.0)
    v5.check_bounds("Sound Power W_rad", np.array([1e-5, -2e-6, 3e-5]), min_val=0.0)
    print(f"5. Unphysical |R| & Wrad -> passed={v5.report.passed} | caught: {[c.name for c in v5.report.checks if not c.passed]}")
    assert not v5.report.passed and len([c for c in v5.report.checks if not c.passed]) == 2

    print("\nALL 5 ADVERSARIAL WAVE FAULT-DETECTION TESTS PASSED!")


if __name__ == "__main__":
    main()
