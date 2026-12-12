"""Phase 5: Lightweight 3D Laplace Solver for Finite-Length Axial End-Leakage.

Solves the exact 3D Laplace equation ∇²φ = 0 in cylindrical coordinates for
lateral (m = 1 dipole) vibration φ(r, θ, z) = Φ(r, z) cos(θ):

    (1/r) d/dr (r dΦ/dr) - (1/r²) Φ + d²Φ/dz² = 0

using a bilinear Q1 finite-element solver (`scipy.sparse`) on the meridian
(r, z) fluid domain. Supports:
1. Coaxial open-ended / closed-bottom annulus (exact verification against
   3D Bessel-Fourier analytical series `coaxial_3d_open_ends_correction`).
2. True 3D submerged cantilever / finite cylinder with an open water region
   ABOVE the free tip (z in [L, L + H_top], r in [0, R_outer]) to capture
   actual 3D fluid wrap-around / axial leakage around the cylinder tip!
3. Arbitrary axial velocity profiles v(z): rigid translation (for direct
   comparison with Dong 1978 C_L(L/D)), cantilever 1st bending mode, and
   pinned-pinned 1st bending mode.
"""

from __future__ import annotations

from typing import Callable, Dict, Literal, Optional, Tuple
import numpy as np
from scipy.sparse import lil_matrix
from scipy.sparse.linalg import spsolve

from fsi_ver0.analytical import WATER_20C, fritz_concentric_cylinders


def cantilever_mode1_shape(z: np.ndarray, length: float) -> np.ndarray:
    """Exact Euler-Bernoulli 1st cantilever bending mode shape normalized to tip = 1."""
    bl = 1.87510407
    xi = bl * (z / length)
    sigma = (np.sinh(bl) - np.sin(bl)) / (np.cosh(bl) + np.cos(bl))
    # Wait: standard cantilever ratio sigma = (cos(bl) + cosh(bl)) / (sin(bl) + sinh(bl))
    sigma = (np.cos(bl) + np.cosh(bl)) / (np.sin(bl) + np.sinh(bl))
    psi = (np.cosh(xi) - np.cos(xi)) - sigma * (np.sinh(xi) - np.sin(xi))
    return psi / psi[-1]


def pinned_mode1_shape(z: np.ndarray, length: float) -> np.ndarray:
    """Exact Euler-Bernoulli 1st pinned-pinned bending mode shape normalized to midspan = 1."""
    return np.sin(np.pi * z / length)


def solve_3d_axisymmetric_laplace(
    r_inner: float,
    r_outer: float,
    length: float,
    mode_profile: Literal["rigid", "cantilever", "pinned-pinned"] = "rigid",
    top_bc: Literal["open_pressure_zero", "fluid_cap", "closed_lid"] = "fluid_cap",
    bottom_bc: Literal["closed_lid", "open_pressure_zero"] = "closed_lid",
    rho: float = WATER_20C.density,
    nr_annulus: int = 24,
    nz_tube: int = 48,
    top_clearance_ratio: float = 1.0,
) -> Dict[str, np.ndarray | float]:
    """Solve 3D lateral-dipole Laplace equation on the meridian (r, z) fluid domain.

    Parameters
    ----------
    r_inner : float
        Cylinder outer radius R1 [m].
    r_outer : float
        Outer vessel / fluid tank radius R2 [m].
    length : float
        Cylinder submerged length L [m].
    mode_profile : {'rigid', 'cantilever', 'pinned-pinned'}
        Prescribed lateral velocity profile v(z) on the cylinder surface r = R1.
    top_bc : {'open_pressure_zero', 'fluid_cap', 'closed_lid'}
        - 'open_pressure_zero': phi = 0 at z = L (open end of annulus, no fluid cap).
        - 'fluid_cap': includes open 3D water region above tip (z in [L, L + H_top],
          r in [0, R2]) so fluid wraps over the free tip!
        - 'closed_lid': dphi/dz = 0 at z = L (recovers exact 2D Fritz limit for rigid mode!).
    bottom_bc : {'closed_lid', 'open_pressure_zero'}
        Boundary condition at z = 0 (cylinder base).
    """
    if r_outer <= r_inner or length <= 0:
        raise ValueError("Require r_outer > r_inner and length > 0.")

    include_cap = top_bc == "fluid_cap"
    h_top = max(top_clearance_ratio * (2.0 * r_inner), 0.5 * (r_outer - r_inner)) if include_cap else 0.0

    # Build graded radial grid:
    # - Inside r in [0, R1] (used only if include_cap): nr_core elements
    # - Annulus r in [R1, R2]: nr_annulus elements (clustered slightly near R1)
    if include_cap:
        nr_core = max(8, nr_annulus // 3)
        r_core = np.linspace(0.0, r_inner, nr_core + 1)
    else:
        nr_core = 0
        r_core = np.array([r_inner])

    # Mild quadratic clustering near R1 for accurate radial gradient
    s_r = np.linspace(0.0, 1.0, nr_annulus + 1)
    s_r_graded = 0.4 * s_r + 0.6 * (s_r**1.5)
    r_ann = r_inner + (r_outer - r_inner) * s_r_graded

    if include_cap:
        r_grid = np.concatenate([r_core[:-1], r_ann])
        i_r1 = nr_core  # index of r = R1
    else:
        r_grid = r_ann
        i_r1 = 0

    # Build axial grid:
    # - Tube span z in [0, L]: nz_tube elements
    # - Fluid cap z in [L, L + h_top]: nz_cap elements
    z_tube = np.linspace(0.0, length, nz_tube + 1)
    if include_cap:
        nz_cap = max(12, nz_tube // 2)
        s_z = np.linspace(0.0, 1.0, nz_cap + 1)
        z_cap = length + h_top * (0.4 * s_z + 0.6 * (s_z**1.6))
        z_grid = np.concatenate([z_tube[:-1], z_cap])
        j_L = nz_tube
    else:
        z_grid = z_tube
        j_L = nz_tube

    nr = len(r_grid)
    nz = len(z_grid)

    # Identify active fluid cells (element (i, j) spans [r_grid[i], r_grid[i+1]] x [z_grid[j], z_grid[j+1]])
    # Solid cylinder occupies i < i_r1 and j < j_L (excluded from fluid domain!)
    cell_active = np.ones((nr - 1, nz - 1), dtype=bool)
    if include_cap:
        cell_active[:i_r1, :j_L] = False

    # Assign global node indices only to nodes touching at least one active fluid cell
    node_map = np.full((nr, nz), -1, dtype=int)
    for i in range(nr - 1):
        for j in range(nz - 1):
            if cell_active[i, j]:
                node_map[i, j] = 0
                node_map[i + 1, j] = 0
                node_map[i, j + 1] = 0
                node_map[i + 1, j + 1] = 0

    active_ij = np.argwhere(node_map == 0)
    n_dof = len(active_ij)
    for idx, (i, j) in enumerate(active_ij):
        node_map[i, j] = idx

    # Assemble Q1 bilinear stiffness matrix using 2x2 Gauss quadrature:
    #   a(Phi, w) = int ( r dPhi/dr dw/dr + (1/r) Phi w + r dPhi/dz dw/dz ) dr dz
    gp = np.array([-1.0 / np.sqrt(3.0), 1.0 / np.sqrt(3.0)])
    K = lil_matrix((n_dof, n_dof), dtype=float)

    for i in range(nr - 1):
        r0, r1_e = r_grid[i], r_grid[i + 1]
        dr = r1_e - r0
        for j in range(nz - 1):
            if not cell_active[i, j]:
                continue
            z0, z1_e = z_grid[j], z_grid[j + 1]
            dz = z1_e - z0

            loc_nodes = [
                node_map[i, j],
                node_map[i + 1, j],
                node_map[i + 1, j + 1],
                node_map[i, j + 1],
            ]
            ke = np.zeros((4, 4), dtype=float)
            detJ = 0.25 * dr * dz

            for xi in gp:
                r_q = 0.5 * (r0 + r1_e) + 0.5 * dr * xi
                for eta in gp:
                    # Q1 shape functions on [-1, 1]^2: (00, 10, 11, 01)
                    N = 0.25 * np.array(
                        [
                            (1.0 - xi) * (1.0 - eta),
                            (1.0 + xi) * (1.0 - eta),
                            (1.0 + xi) * (1.0 + eta),
                            (1.0 - xi) * (1.0 + eta),
                        ]
                    )
                    dN_dr = (0.5 / dr) * np.array(
                        [-(1.0 - eta), +(1.0 - eta), +(1.0 + eta), -(1.0 + eta)]
                    )
                    dN_dz = (0.5 / dz) * np.array(
                        [-(1.0 - xi), -(1.0 + xi), +(1.0 + xi), +(1.0 - xi)]
                    )
                    ke += detJ * (
                        r_q * np.outer(dN_dr, dN_dr)
                        + (1.0 / r_q) * np.outer(N, N)
                        + r_q * np.outer(dN_dz, dN_dz)
                    )

            for a in range(4):
                na = loc_nodes[a]
                for b in range(4):
                    K[na, loc_nodes[b]] += ke[a, b]

    # Assemble Neumann RHS on cylinder lateral wall r = R1, z in [0, L]:
    # Outward fluid normal on r = R1 is -e_r, so dPhi/dn_fluid = -dPhi/dr = -v(z)!
    # Wait: let's check sign carefully!
    # Weak form: int_Omega grad(Phi).grad(w) r dr dz + int (Phi w / r) dr dz = int_Gamma r w (dPhi/dn_fluid) ds
    # On cylinder r = R1: radial velocity is dPhi/dr = +v(z) => dPhi/dn_fluid = -dPhi/dr = -v(z)!
    # Check 2D limit (d/dz = 0, closed top/bottom, infinite R2):
    #   Phi(r) = -R1^2 / r * v  => Phi(R1) = -R1 * v < 0!
    #   Check weak form sign: a(Phi, Phi) > 0, RHS = int r_1 Phi(R1) (-v) dz = -R1 * (-R1 v) * v * L = +R1^2 v^2 L > 0!
    #   And generalized added mass:
    #     M_a,3D = -rho * pi * R1 * int_0^L Phi(R1, z) * v(z) dz = +rho * pi * R1^2 * L * v^2 > 0! EXACT!
    if mode_profile == "rigid":
        v_tube = np.ones_like(z_tube)
    elif mode_profile == "cantilever":
        v_tube = cantilever_mode1_shape(z_tube, length)
    elif mode_profile == "pinned-pinned":
        v_tube = pinned_mode1_shape(z_tube, length)
    else:
        raise ValueError(f"Unknown mode_profile: {mode_profile}")

    rhs = np.zeros(n_dof, dtype=float)
    for j in range(j_L):
        z0, z1_e = z_grid[j], z_grid[j + 1]
        dz = z1_e - z0
        v0, v1 = v_tube[j], v_tube[j + 1]
        n0 = node_map[i_r1, j]
        n1 = node_map[i_r1, j + 1]
        # Exact 1D linear-element integral of (-r_inner * v(z) * N_a(z))
        rhs[n0] += -r_inner * dz * (2.0 * v0 + v1) / 6.0
        rhs[n1] += -r_inner * dz * (v0 + 2.0 * v1) / 6.0

    # Apply Dirichlet BCs:
    # 1) Symmetry axis r = 0 (when fluid_cap included): Phi(0, z) = 0 for m=1 dipole
    dirichlet_nodes = []
    if include_cap:
        for j in range(j_L, nz):
            if node_map[0, j] >= 0:
                dirichlet_nodes.append(node_map[0, j])
    # 2) Open pressure-zero ends if requested
    if top_bc == "open_pressure_zero":
        for i in range(i_r1, nr):
            if node_map[i, j_L] >= 0:
                dirichlet_nodes.append(node_map[i, j_L])
    if bottom_bc == "open_pressure_zero":
        for i in range(i_r1, nr):
            if node_map[i, 0] >= 0:
                dirichlet_nodes.append(node_map[i, 0])

    # Apply homogeneous Dirichlet BCs (Phi = 0) cleanly
    dirichlet_set = sorted(set(dirichlet_nodes))
    K_csr = K.tocsr()
    if dirichlet_set:
        K_lil = K_csr.tolil()
        for dn in dirichlet_set:
            K_lil.rows[dn] = [dn]
            K_lil.data[dn] = [1.0]
            rhs[dn] = 0.0
        K_csr = K_lil.tocsr()

    phi_vec = spsolve(K_csr, rhs)

    # Extract Phi(R1, z) along the cylinder wall z in [0, L]
    phi_wall = np.array([phi_vec[node_map[i_r1, j]] for j in range(j_L + 1)], dtype=float)

    # Generalized 3D added mass: M_a,3D = -rho * pi * R1 * int_0^L Phi(R1, z) * v(z) dz
    m_a_3d_gen = float(-rho * np.pi * r_inner * np.trapezoid(phi_wall * v_tube, z_tube))

    # 2D Strip-Theory reference (exact Fritz 1972 confinement for same R1, R2):
    m_a_2d_per_len = float(fritz_concentric_cylinders(r_inner, r_outer, rho)["M11"])
    v_sq_int = float(np.trapezoid(v_tube**2, z_tube))
    m_a_2d_gen = m_a_2d_per_len * v_sq_int

    c_l_3d = m_a_3d_gen / m_a_2d_gen
    # Local axial added-mass distribution along z: m_a(z) / m_a,2D = (-rho*pi*R1*Phi(R1,z)) / (m_a,2D * v(z))
    local_ratio = np.full_like(v_tube, np.nan, dtype=float)
    valid_v = np.abs(v_tube) > 1e-6
    np.divide(
        -rho * np.pi * r_inner * phi_wall,
        m_a_2d_per_len * v_tube,
        out=local_ratio,
        where=valid_v,
    )

    return {
        "C_L_3D": float(c_l_3d),
        "M_a_3D_gen_kg": m_a_3d_gen,
        "M_a_2D_gen_kg": m_a_2d_gen,
        "z_tube": z_tube,
        "v_tube": v_tube,
        "phi_wall": phi_wall,
        "local_added_mass_ratio": local_ratio,
        "n_dofs": n_dof,
    }
