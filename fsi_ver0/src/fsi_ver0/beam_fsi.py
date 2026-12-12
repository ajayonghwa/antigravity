"""Phase 3: Multi-Tube Euler-Bernoulli Beam Modal & Global-Local Dynamic FSI Solver.

Models slender tubes (single tube or coupled multi-tube bundle) with arbitrary
support conditions ('cantilever', 'pinned-pinned', 'fixed-fixed') submerged in
quiescent water using 2D Strip Theory added mass matrices (from Phase 1 or Phase 2):

1. Dry vs Wet modal analysis (eigenfrequencies & cluster mode shapes).
2. Global-Local coupled transient dynamic analysis via unconditionally stable
   Newmark-beta (average acceleration) time integration, comparing:
   - Dry (no FSI)
   - Wet self/bundle added mass only (omitting -M_a,sL * u_ddot_L)
   - Full Global-Local FSI (including -M_a,sL * u_ddot_L from surrounding heavy structure)
3. Computes bending moments & maximum outer-fiber bending stresses [MPa]
   relevant to ASME Sec. III structural evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple
import numpy as np
from scipy.linalg import eigh


BoundaryCondition = Literal["cantilever", "pinned-pinned", "fixed-fixed"]


@dataclass(frozen=True)
class TubeProperties:
    """Geometric and material properties of a circular tube."""

    outer_diameter: float       # D_o [m]
    wall_thickness: float       # t [m]
    length: float               # L [m]
    youngs_modulus: float = 195e9   # E [Pa] (e.g., 304/316 stainless steel)
    steel_density: float = 7900.0   # rho_s [kg/m^3]
    internal_fluid_density: float = 998.2  # rho_f inside hollow tube [kg/m^3]

    @property
    def r_outer(self) -> float:
        return 0.5 * self.outer_diameter

    @property
    def r_inner(self) -> float:
        r_in = self.r_outer - self.wall_thickness
        if r_in < 0.0:
            raise ValueError("Wall thickness exceeds outer radius.")
        return r_in

    @property
    def area_metal(self) -> float:
        return float(np.pi * (self.r_outer**2 - self.r_inner**2))

    @property
    def area_internal_fluid(self) -> float:
        return float(np.pi * self.r_inner**2)

    @property
    def moment_of_inertia(self) -> float:
        return float(0.25 * np.pi * (self.r_outer**4 - self.r_inner**4))

    @property
    def dry_mass_per_length(self) -> float:
        """Structural mass + internal water mass per unit length [kg/m]."""
        return self.steel_density * self.area_metal + self.internal_fluid_density * self.area_internal_fluid


def analytical_beam_freq_hz(
    tube: TubeProperties,
    bc: BoundaryCondition,
    mode_number: int = 1,
    extra_mass_per_length: float = 0.0,
) -> float:
    """Exact Euler-Bernoulli beam natural frequency [Hz] for verification."""
    beta_l_table = {
        "cantilever": [1.87510407, 4.69409113, 7.85475744, 10.99554073],
        "pinned-pinned": [np.pi, 2.0 * np.pi, 3.0 * np.pi, 4.0 * np.pi],
        "fixed-fixed": [4.73004074, 7.85320462, 10.99560784, 14.13716549],
    }
    beta_l = beta_l_table[bc][mode_number - 1]
    ei = tube.youngs_modulus * tube.moment_of_inertia
    m_tot = tube.dry_mass_per_length + extra_mass_per_length
    omega = (beta_l**2) * np.sqrt(ei / (m_tot * tube.length**4))
    return float(omega / (2.0 * np.pi))


def _beam_element_matrices_1plane(ei: float, m_per_len: float, le: float) -> Tuple[np.ndarray, np.ndarray]:
    """2-node Euler-Bernoulli beam element K_e and consistent M_e (4x4: [w1, th1, w2, th2])."""
    k_e = (ei / le**3) * np.array(
        [
            [12.0, 6.0 * le, -12.0, 6.0 * le],
            [6.0 * le, 4.0 * le**2, -6.0 * le, 2.0 * le**2],
            [-12.0, -6.0 * le, 12.0, -6.0 * le],
            [6.0 * le, 2.0 * le**2, -6.0 * le, 4.0 * le**2],
        ],
        dtype=float,
    )
    m_e = (m_per_len * le / 420.0) * np.array(
        [
            [156.0, 22.0 * le, 54.0, -13.0 * le],
            [22.0 * le, 4.0 * le**2, 13.0 * le, -3.0 * le**2],
            [54.0, 13.0 * le, 156.0, -22.0 * le],
            [-13.0 * le, -3.0 * le**2, -22.0 * le, 4.0 * le**2],
        ],
        dtype=float,
    )
    return k_e, m_e


class MultiTubeBeamFSI:
    """Multi-tube 2D-plane (x, y) Euler-Bernoulli beam FEM model with fluid added mass.

    DOF layout per axial station i = 0..n_nodes-1, tube t = 0..n_tubes-1:
        4 DOFs per (station, tube): [u_x, theta_y, u_y, theta_x]
    Global index: idx(station, tube, local_dof) = (station * n_tubes + tube) * 4 + local_dof
    """

    def __init__(
        self,
        tube: TubeProperties,
        n_tubes: int = 1,
        n_elem: int = 16,
        bc: BoundaryCondition = "cantilever",
        ma_ss_per_length: Optional[np.ndarray] = None,
        length_correction_3d: float = 1.0,
    ) -> None:
        self.tube = tube
        self.n_tubes = int(n_tubes)
        self.n_elem = int(n_elem)
        self.n_nodes = self.n_elem + 1
        self.bc: BoundaryCondition = bc
        self.z_nodes = np.linspace(0.0, tube.length, self.n_nodes)
        self.le = tube.length / self.n_elem
        self.n_dof_total = self.n_nodes * self.n_tubes * 4

        # Tributary length per axial node for 2D Strip Theory integration
        self.dz_weights = np.full(self.n_nodes, self.le, dtype=float)
        self.dz_weights[0] = 0.5 * self.le
        self.dz_weights[-1] = 0.5 * self.le

        if ma_ss_per_length is None:
            self.ma_ss_per_length = np.zeros((2 * self.n_tubes, 2 * self.n_tubes), dtype=float)
        else:
            arr = np.asarray(ma_ss_per_length, dtype=float)
            if arr.shape != (2 * self.n_tubes, 2 * self.n_tubes):
                raise ValueError(
                    f"ma_ss_per_length must have shape ({2*self.n_tubes}, {2*self.n_tubes})."
                )
            self.ma_ss_per_length = arr * float(length_correction_3d)

        self.K_full, self.M_dry_full = self._assemble_structural()
        self.M_added_full = self._assemble_added_mass()
        self.M_wet_full = self.M_dry_full + self.M_added_full
        self.free_dofs, self.fixed_dofs = self._partition_dofs()

    def dof_index(self, node: int, tube_idx: int, local_dof: int) -> int:
        return (node * self.n_tubes + tube_idx) * 4 + local_dof

    def _assemble_structural(self) -> Tuple[np.ndarray, np.ndarray]:
        ei = self.tube.youngs_modulus * self.tube.moment_of_inertia
        m_lin = self.tube.dry_mass_per_length
        k_e, m_e = _beam_element_matrices_1plane(ei, m_lin, self.le)

        K = np.zeros((self.n_dof_total, self.n_dof_total), dtype=float)
        M = np.zeros((self.n_dof_total, self.n_dof_total), dtype=float)

        for e in range(self.n_elem):
            n0, n1 = e, e + 1
            for t in range(self.n_tubes):
                # x-z bending plane: [u_x(n0), th_y(n0), u_x(n1), th_y(n1)]
                idx_x = [
                    self.dof_index(n0, t, 0),
                    self.dof_index(n0, t, 1),
                    self.dof_index(n1, t, 0),
                    self.dof_index(n1, t, 1),
                ]
                K[np.ix_(idx_x, idx_x)] += k_e
                M[np.ix_(idx_x, idx_x)] += m_e

                # y-z bending plane: [u_y(n0), th_x(n0), u_y(n1), th_x(n1)]
                idx_y = [
                    self.dof_index(n0, t, 2),
                    self.dof_index(n0, t, 3),
                    self.dof_index(n1, t, 2),
                    self.dof_index(n1, t, 3),
                ]
                K[np.ix_(idx_y, idx_y)] += k_e
                M[np.ix_(idx_y, idx_y)] += m_e

        return K, M

    def _assemble_added_mass(self) -> np.ndarray:
        """Assemble Strip-Theory hydrodynamic added mass matrix onto translational (u_x, u_y) DOFs."""
        M_a = np.zeros((self.n_dof_total, self.n_dof_total), dtype=float)
        for i in range(self.n_nodes):
            dz = self.dz_weights[i]
            trans_dofs = []
            for t in range(self.n_tubes):
                trans_dofs.append(self.dof_index(i, t, 0))  # u_x
                trans_dofs.append(self.dof_index(i, t, 2))  # u_y
            M_a[np.ix_(trans_dofs, trans_dofs)] += dz * self.ma_ss_per_length
        return M_a

    def _partition_dofs(self) -> Tuple[np.ndarray, np.ndarray]:
        fixed: List[int] = []
        for t in range(self.n_tubes):
            if self.bc == "cantilever":
                # Fixed at z = 0: u_x, th_y, u_y, th_x = 0
                fixed.extend([self.dof_index(0, t, d) for d in range(4)])
            elif self.bc == "pinned-pinned":
                # Pinned at z = 0 and z = L: u_x, u_y = 0
                fixed.extend([self.dof_index(0, t, 0), self.dof_index(0, t, 2)])
                fixed.extend([self.dof_index(self.n_nodes - 1, t, 0), self.dof_index(self.n_nodes - 1, t, 2)])
            elif self.bc == "fixed-fixed":
                fixed.extend([self.dof_index(0, t, d) for d in range(4)])
                fixed.extend([self.dof_index(self.n_nodes - 1, t, d) for d in range(4)])
            else:
                raise ValueError(f"Unsupported boundary condition: {self.bc}")
        fixed_arr = np.array(sorted(set(fixed)), dtype=int)
        all_dofs = np.arange(self.n_dof_total, dtype=int)
        free_arr = np.setdiff1d(all_dofs, fixed_arr)
        return free_arr, fixed_arr

    def solve_modal(self, wet: bool = True, n_modes: int = 8) -> Dict[str, np.ndarray]:
        """Solve generalized symmetric eigenvalue problem for Dry or Wet modes."""
        K_ff = self.K_full[np.ix_(self.free_dofs, self.free_dofs)]
        M_src = self.M_wet_full if wet else self.M_dry_full
        M_ff = M_src[np.ix_(self.free_dofs, self.free_dofs)]

        n_req = min(n_modes, len(self.free_dofs))
        eigvals, eigvecs_f = eigh(K_ff, M_ff, subset_by_index=[0, n_req - 1])
        eigvals = np.maximum(eigvals, 0.0)
        freqs_hz = np.sqrt(eigvals) / (2.0 * np.pi)

        modes_full = np.zeros((self.n_dof_total, n_req), dtype=float)
        modes_full[self.free_dofs, :] = eigvecs_f
        return {"freqs_hz": freqs_hz, "modes_full": modes_full}

    def solve_transient_global_local(
        self,
        t: np.ndarray,
        base_accel_xy: np.ndarray,
        surrounding_accel_xy_z: Optional[np.ndarray] = None,
        ma_sL_per_length: Optional[np.ndarray] = None,
        wet: bool = True,
        include_fluid_cross_load: bool = True,
        damping_ratio: float = 0.02,
    ) -> Dict[str, np.ndarray | float]:
        """Solve global-local transient dynamic response in relative coordinates
        (relative to rigid base motion `base_accel_xy`) using Newmark-beta
        (gamma=0.5, beta=0.25, unconditionally stable).

        Equation of motion in relative coordinates u_rel = u_s - u_base:
            (M_ss + M_a,ss) u_ddot_rel + C u_dot_rel + K u_rel
                = -(M_ss + M_a,ss) r * a_base(t) - M_a,sL * a_L(z, t)
        where:
            - `base_accel_xy`: shape (n_steps, 2) base/support acceleration [m/s^2] in (x, y)
            - `surrounding_accel_xy_z`: shape (n_steps, n_nodes, n_L_dofs) acceleration of
              surrounding heavy structure(s) at each axial station z_i [m/s^2]
            - `ma_sL_per_length`: shape (2*n_tubes, n_L_dofs) cross-added mass per unit length
              between small tubes and surrounding structure(s) [kg/m].
        """
        t = np.asarray(t, dtype=float)
        n_steps = len(t)
        dt = float(t[1] - t[0])

        K_ff = self.K_full[np.ix_(self.free_dofs, self.free_dofs)]
        M_src = self.M_wet_full if wet else self.M_dry_full
        M_ff = M_src[np.ix_(self.free_dofs, self.free_dofs)]

        # Rayleigh damping calibrated to `damping_ratio` at 1st and 2nd distinct modes
        modal = self.solve_modal(wet=wet, n_modes=min(6, len(self.free_dofs)))
        w_modes = 2.0 * np.pi * modal["freqs_hz"]
        w1 = max(float(w_modes[0]), 1e-3)
        # Pick second frequency meaningfully above w1 (skip degenerate x/y twin)
        w2_candidates = w_modes[w_modes > 1.2 * w1]
        w2 = float(w2_candidates[0]) if len(w2_candidates) > 0 else 3.0 * w1
        alpha_r = 2.0 * damping_ratio * w1 * w2 / (w1 + w2)
        beta_r = 2.0 * damping_ratio / (w1 + w2)
        C_ff = alpha_r * M_ff + beta_r * K_ff

        # Build influence vectors r_x, r_y for rigid base translation
        r_x = np.zeros(self.n_dof_total, dtype=float)
        r_y = np.zeros(self.n_dof_total, dtype=float)
        for i in range(self.n_nodes):
            for tb in range(self.n_tubes):
                r_x[self.dof_index(i, tb, 0)] = 1.0
                r_y[self.dof_index(i, tb, 2)] = 1.0

        # Assemble force time history F_full(t) on free DOFs
        # Base inertial force: -M_src @ (r_x * ax(t) + r_y * ay(t))
        mr_x = M_src[self.free_dofs, :] @ r_x
        mr_y = M_src[self.free_dofs, :] @ r_y
        F_ff = -(
            np.outer(mr_x, base_accel_xy[:, 0]) + np.outer(mr_y, base_accel_xy[:, 1])
        )  # shape (n_free, n_steps)

        # Add hydrodynamic cross-coupling load: -M_a,sL * a_L(z_i, t)
        if wet and include_fluid_cross_load and surrounding_accel_xy_z is not None and ma_sL_per_length is not None:
            ma_sL = np.asarray(ma_sL_per_length, dtype=float)  # (2*n_tubes, n_L)
            # Note: In relative coords, if surrounding structure accelerates at a_L(z,t)
            # (absolute acceleration), total fluid force is -M_a,ss*a_base - M_a,sL*a_L.
            F_fluid_full = np.zeros((self.n_dof_total, n_steps), dtype=float)
            for i in range(self.n_nodes):
                dz = self.dz_weights[i]
                trans_dofs = []
                for tb in range(self.n_tubes):
                    trans_dofs.append(self.dof_index(i, tb, 0))
                    trans_dofs.append(self.dof_index(i, tb, 2))
                # a_L at station i: shape (n_steps, n_L) -> transpose (n_L, n_steps)
                a_L_i = surrounding_accel_xy_z[:, i, :].T
                F_fluid_full[trans_dofs, :] += -(dz * ma_sL) @ a_L_i
            F_ff += F_fluid_full[self.free_dofs, :]

        # Newmark-beta average acceleration (gamma=0.5, beta=0.25)
        gamma, beta = 0.5, 0.25
        a0 = 1.0 / (beta * dt**2)
        a1 = gamma / (beta * dt)
        a2 = 1.0 / (beta * dt)
        a3 = 1.0 / (2.0 * beta) - 1.0
        a4 = gamma / beta - 1.0
        a5 = 0.5 * dt * (gamma / beta - 2.0)

        K_eff = K_ff + a0 * M_ff + a1 * C_ff
        # Pre-factorize K_eff via Cholesky / LU (solve using np.linalg.solve / lu)
        from scipy.linalg import lu_factor, lu_solve
        lu_piv = lu_factor(K_eff)

        n_free = len(self.free_dofs)
        u = np.zeros((n_free, n_steps), dtype=float)
        v = np.zeros((n_free, n_steps), dtype=float)
        a = np.zeros((n_free, n_steps), dtype=float)
        a[:, 0] = np.linalg.solve(M_ff, F_ff[:, 0])

        for n in range(n_steps - 1):
            rhs = (
                F_ff[:, n + 1]
                + M_ff @ (a0 * u[:, n] + a2 * v[:, n] + a3 * a[:, n])
                + C_ff @ (a1 * u[:, n] + a4 * v[:, n] + a5 * a[:, n])
            )
            u[:, n + 1] = lu_solve(lu_piv, rhs)
            a[:, n + 1] = a0 * (u[:, n + 1] - u[:, n]) - a2 * v[:, n] - a3 * a[:, n]
            v[:, n + 1] = v[:, n] + dt * ((1.0 - gamma) * a[:, n] + gamma * a[:, n + 1])

        u_full = np.zeros((self.n_dof_total, n_steps), dtype=float)
        u_full[self.free_dofs, :] = u

        # Compute max displacement & max outer-fiber bending stress [MPa] across all tubes/stations
        stress_mpa_by_tube = np.zeros((self.n_tubes, n_steps), dtype=float)
        disp_x_monitor = np.zeros((self.n_tubes, n_steps), dtype=float)
        monitor_node = self.n_nodes - 1 if self.bc == "cantilever" else self.n_nodes // 2

        ei = self.tube.youngs_modulus * self.tube.moment_of_inertia
        r_o = self.tube.r_outer
        i_sec = self.tube.moment_of_inertia
        le = self.le

        # Element curvature at left/right ends of each beam element:
        # w''(0) = (-6 w1 - 4 le th1 + 6 w2 - 2 le th2) / le^2
        # w''(le) = (6 w1 + 2 le th1 - 6 w2 + 4 le th2) / le^2
        c0 = np.array([-6.0, -4.0 * le, 6.0, -2.0 * le]) / (le**2)
        c1 = np.array([6.0, 2.0 * le, -6.0, 4.0 * le]) / (le**2)

        for tb in range(self.n_tubes):
            disp_x_monitor[tb, :] = u_full[self.dof_index(monitor_node, tb, 0), :]
            max_m_t = np.zeros(n_steps, dtype=float)
            for e in range(self.n_elem):
                n0, n1 = e, e + 1
                ix = [self.dof_index(n0, tb, 0), self.dof_index(n0, tb, 1),
                      self.dof_index(n1, tb, 0), self.dof_index(n1, tb, 1)]
                iy = [self.dof_index(n0, tb, 2), self.dof_index(n0, tb, 3),
                      self.dof_index(n1, tb, 2), self.dof_index(n1, tb, 3)]
                mx0 = ei * (c0 @ u_full[ix, :])
                mx1 = ei * (c1 @ u_full[ix, :])
                my0 = ei * (c0 @ u_full[iy, :])
                my1 = ei * (c1 @ u_full[iy, :])
                m_res = np.maximum(np.hypot(mx0, my0), np.hypot(mx1, my1))
                max_m_t = np.maximum(max_m_t, m_res)
            stress_mpa_by_tube[tb, :] = (max_m_t * r_o / i_sec) * 1e-6

        return {
            "t": t,
            "u_full": u_full,
            "disp_x_monitor_m": disp_x_monitor,
            "stress_mpa_by_tube": stress_mpa_by_tube,
            "peak_disp_mm": float(np.max(np.abs(disp_x_monitor)) * 1e3),
            "peak_stress_mpa": float(np.max(stress_mpa_by_tube)),
            "monitor_node": monitor_node,
        }
