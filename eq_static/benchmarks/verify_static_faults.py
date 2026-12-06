"""Adversarial Static Fault-Detection Suite.

Deliberately constructs 5 broken structural static models and asserts that
`StaticVerifier` catches EVERY SINGLE ONE as `FAIL` on the targeted check:

  1. Unbalanced reactions (sum Fy != 0 or sum Mz != 0)
     -> FAIL on `Static Equilibrium`
  2. Wrong beam deflection polynomial plugged into EI*w'''' - q = 0
     -> FAIL on `Symbolic BVP Residual`
  3. Unconstrained rigid-body mechanism (singular / indefinite K)
     -> FAIL on `Stiffness Matrix Positive Definite`
  4. Violated Clapeyron work-energy identity (U_strain != 0.5 * f^T u)
     -> FAIL on `Strain Energy = External Work`
  5. Violated boundary condition (w(0) != 0)
     -> FAIL on `Boundary Conditions`
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import sympy as sp

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.verifier import StaticVerifier


def _assert_fault_caught(
    verif: StaticVerifier,
    expected_check_prefix: str,
    fault_label: str,
) -> None:
    """Assert overall report failed AND the specific target check has severity == FAIL."""
    rep = verif.report
    matching = [c for c in rep.checks if c.name.startswith(expected_check_prefix)]
    assert matching, (
        f"[{fault_label}] Expected check starting with '{expected_check_prefix}', "
        f"found: {[c.name for c in rep.checks]}"
    )
    target = matching[0]
    assert not rep.passed, f"[{fault_label}] Verifier unexpectedly PASSED a broken model!"
    assert target.severity == "FAIL" and not target.passed, (
        f"[{fault_label}] Target check '{target.name}' was {target.severity}, expected FAIL!"
    )


def fault_1_unbalanced_reactions() -> StaticVerifier:
    """Fault 1: Simply-supported beam with missing/wrong-sign vertical reaction."""
    # Beam L = 2.0 m, point load P = 10 kN downward at midspan (x = 1.0 m).
    # True reactions: R_A = +5 kN, R_B = +5 kN.
    # Deliberate bug: R_B has wrong sign (-5 kN), violating both sum Fy = 0 and sum Mz = 0!
    L = 2.0
    P = 10_000.0
    R_A = +5_000.0
    R_B = -5_000.0  # BUG: wrong sign!

    sum_Fx = 0.0
    sum_Fy = R_A + R_B - P            # -10,000 N != 0
    sum_Mz = R_B * L - P * (0.5 * L)  # -20,000 N*m != 0

    verif = StaticVerifier("Fault 1: Unbalanced Beam Reactions")
    verif.check_global_equilibrium(
        sum_Fx=sum_Fx,
        sum_Fy=sum_Fy,
        sum_Mz=sum_Mz,
        force_scale=P,
        moment_scale=P * L,
        tol=1e-8,
        label="Simply-Supported Beam",
    )
    _assert_fault_caught(verif, "Static Equilibrium", "Fault 1")
    return verif


def fault_2_wrong_bvp_polynomial() -> StaticVerifier:
    """Fault 2: Cubic beam deflection polynomial plugged into uniformly-loaded EI*w'''' - q = 0."""
    x, L, q, EI = sp.symbols("x L q EI", positive=True, real=True)
    # Uniformly loaded beam requires a 4th-degree polynomial so EI*w'''' = q.
    # Deliberate bug: cubic polynomial (whose 4th derivative is 0, leaving residual = -q != 0).
    w_wrong = (q * L / (24 * EI)) * (x**3 - 2 * L * x**2 + L**2 * x)
    bvp_residual = EI * sp.diff(w_wrong, x, 4) - q

    verif = StaticVerifier("Fault 2: Wrong Deflection Polynomial in Euler-Bernoulli ODE")
    verif.check_bvp_residual(
        name="Euler-Bernoulli Uniform Load",
        residual_expr=bvp_residual,
        detail="Deliberately wrong cubic deflection tested against EI*w'''' - q = 0",
    )
    _assert_fault_caught(verif, "Symbolic BVP Residual", "Fault 2")
    return verif


def fault_3_unconstrained_mechanism() -> StaticVerifier:
    """Fault 3: Unconstrained 2-node Euler-Bernoulli beam element (singular K with rigid-body modes)."""
    E = 207.0e9
    I = 1.0e-6
    L = 1.0
    k = E * I / (L**3)
    # Standard 4x4 unconstrained Euler-Bernoulli beam element stiffness matrix (rank 2, 2 zero eigenvalues!)
    K_unconstrained = k * np.array(
        [
            [12.0, 6.0 * L, -12.0, 6.0 * L],
            [6.0 * L, 4.0 * L**2, -6.0 * L, 2.0 * L**2],
            [-12.0, -6.0 * L, 12.0, -6.0 * L],
            [6.0 * L, 2.0 * L**2, -6.0 * L, 4.0 * L**2],
        ],
        dtype=float,
    )

    verif = StaticVerifier("Fault 3: Unconstrained Rigid-Body Mechanism")
    verif.check_stiffness_matrix(K_unconstrained, label="Unconstrained 2-Node Beam")
    _assert_fault_caught(verif, "Stiffness Matrix Positive Definite", "Fault 3")
    return verif


def fault_4_violated_clapeyron_energy() -> StaticVerifier:
    """Fault 4: Inconsistent stiffness/displacement violating Clapeyron U_strain == 0.5 * f^T u."""
    # 2-DOF axial bar system, but displacement vector is corrupted by a spurious factor of 1.35
    K = np.array([[2.0e6, -1.0e6], [-1.0e6, 1.0e6]], dtype=float)
    f = np.array([0.0, 1000.0], dtype=float)
    u_true = np.linalg.solve(K, f)
    u_corrupted = 1.35 * u_true  # BUG: violates K*u = f, so U_strain != W_ext!

    U_strain = 0.5 * float(u_corrupted @ K @ u_corrupted)
    W_ext_half = 0.5 * float(f @ u_corrupted)

    verif = StaticVerifier("Fault 4: Violated Clapeyron Work-Energy Identity")
    verif.check_clapeyron_energy(
        U_strain=U_strain,
        W_ext_half=W_ext_half,
        tol=1e-6,
        label="Corrupted Axial Bar Solution",
    )
    _assert_fault_caught(verif, "Strain Energy = External Work", "Fault 4")
    return verif


def fault_5_violated_boundary_condition() -> StaticVerifier:
    """Fault 5: Cantilever beam deflection with non-zero clamped-end displacement w(0) != 0."""
    # True cantilever under tip load P: w(x) = P*x^2*(3L - x)/(6*E*I) -> w(0) = 0, w'(0) = 0.
    # Deliberate bug: missing integration constant leaves rigid offset w(0) = +2.5 mm != 0!
    P = 5000.0
    L = 1.5
    EI = 207.0e9 * 1.2e-6
    rigid_offset = 2.5e-3  # BUG: 2.5 mm support slip!

    w_fn = lambda x: P * x**2 * (3.0 * L - x) / (6.0 * EI) + rigid_offset
    dw_fn = lambda x: P * x * (2.0 * L - x) / (2.0 * EI)

    verif = StaticVerifier("Fault 5: Violated Cantilever Support Boundary Condition")
    verif.check_boundary_conditions(
        name="Cantilever Clamped End",
        bc_residuals={
            "w(0) [m]": w_fn(0.0),
            "w'(0) [rad]": dw_fn(0.0),
        },
        tol=1e-8,
    )
    _assert_fault_caught(verif, "Boundary Conditions", "Fault 5")
    return verif


def main() -> None:
    tests = [
        ("1. Unbalanced Reactions", "Static Equilibrium", fault_1_unbalanced_reactions),
        ("2. Wrong Beam Deflection Polynomial", "Symbolic BVP Residual", fault_2_wrong_bvp_polynomial),
        ("3. Unconstrained Mechanism (Singular K)", "Stiffness Matrix Positive Definite", fault_3_unconstrained_mechanism),
        ("4. Violated Clapeyron Work-Energy", "Strain Energy = External Work", fault_4_violated_clapeyron_energy),
        ("5. Violated Boundary Condition w(0)!=0", "Boundary Conditions", fault_5_violated_boundary_condition),
    ]

    print("=" * 78)
    print("ADVERSARIAL STATIC FAULT-DETECTION SUITE (5/5 FAULTS MUST TRIGGER FAIL)")
    print("=" * 78)

    caught = 0
    for label, target_prefix, fn in tests:
        verif = fn()
        caught += 1
        target_check = next(c for c in verif.report.checks if c.name.startswith(target_prefix))
        print(f"[CAUGHT {caught}/5] {label}")
        print(f"    Target Check : {target_check.name}")
        print(f"    Severity     : {target_check.severity} (passed={target_check.passed})")
        print(f"    Measured     : {target_check.value} | Limit: {target_check.threshold}")
        print(f"    Detail       : {target_check.detail}")

    print("=" * 78)
    print(f"RESULT: {caught}/{len(tests)} adversarial static faults reliably caught as FAIL.")
    print("=" * 78)


if __name__ == "__main__":
    main()
