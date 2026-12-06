"""Universal symbolic dynamics model contract shared by benchmarks and LLM-generated scripts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import sympy as sp
from sympy.physics.mechanics import KanesMethod, LagrangesMethod, dynamicsymbols


@dataclass
class DynamicsModel:
    """Standard container for an analytical mechanics model built in SymPy.

    A model author (human or local LLM) only needs to build the symbolic physics
    and return this dataclass. Simulation, acceleration extraction, reaction-force
    evaluation, modal linearization, physics verification, and report generation
    are handled automatically by `core`.
    """

    name: str
    description: str
    method: str  # "kane" or "lagrange"

    # Generalized coordinates q and speeds u (independent first, dependent second if constrained)
    q: List[Any]
    u: List[Any]
    q_dep: List[Any] = field(default_factory=list)
    u_dep: List[Any] = field(default_factory=list)

    # SymPy mechanics formulation object (exactly one of kane or lagrange should be provided)
    kane: Optional[KanesMethod] = None
    lagrange: Optional[LagrangesMethod] = None

    # Physical parameters (symbolic -> numeric default) and initial state (q, u -> numeric default)
    params: Dict[sp.Symbol, float] = field(default_factory=dict)
    y0: Dict[Any, float] = field(default_factory=dict)

    # Energies & non-conservative power for verification and diagnostics
    kinetic_energy: Optional[sp.Expr] = None
    potential_energy: Optional[sp.Expr] = None
    is_conservative: bool = True
    has_external_forcing: bool = False
    nonconservative_power: Optional[sp.Expr] = None

    # Explicit constraint expressions (= 0) for residual verification & Baumgarte stabilization
    holonomic_constraints: List[sp.Expr] = field(default_factory=list)
    nonholonomic_constraints: List[sp.Expr] = field(default_factory=list)

    # Reaction force/torque symbolic expressions (may depend on q, u, u_dot, params)
    # Alternatively, provide `auxiliary_symbols` if reactions come from KanesMethod.auxiliary_eqs
    reactions: Dict[str, sp.Expr] = field(default_factory=dict)
    auxiliary_symbols: List[sp.Symbol] = field(default_factory=list)

    # Additional kinematic/dynamic quantities to track (e.g., CoM position, contact point, slip ratio)
    observables: Dict[str, sp.Expr] = field(default_factory=dict)

    # Default simulation settings
    t_span: Tuple[float, float] = (0.0, 5.0)
    num_points: int = 1000
    rtol: float = 1e-9
    atol: float = 1e-11
    integrator: str = "DOP853"

    # Optional Baumgarte stabilization gains (alpha, beta) for closed-loop holonomic systems
    baumgarte_alpha: float = 0.0
    baumgarte_beta: float = 0.0

    # Optional equilibrium state dict for modal linearization {q_i: val, u_i: 0.0}
    equilibrium: Optional[Dict[Any, float]] = None

    # Optional custom plotter hook: fn(model, sim_result, out_dir) -> list[path]
    custom_plotter: Optional[Callable[..., List[str]]] = None

    # Optional reference metadata (textbook / benchmark notes)
    notes: str = ""

    @property
    def t(self) -> sp.Symbol:
        return dynamicsymbols._t

    @property
    def q_ind(self) -> List[Any]:
        dep_set = set(self.q_dep)
        return [qi for qi in self.q if qi not in dep_set]

    @property
    def u_ind(self) -> List[Any]:
        dep_set = set(self.u_dep)
        return [ui for ui in self.u if ui not in dep_set]

    @property
    def state_symbols(self) -> List[Any]:
        """Full first-order state vector x = [q..., u...]."""
        return list(self.q) + list(self.u)

    def get_full_system_matrices(self) -> Tuple[sp.Matrix, sp.Matrix]:
        """Return (M_full, F_full) for M_full * d/dt([q, u]) = F_full."""
        if self.method == "kane" and self.kane is not None:
            return self.kane.mass_matrix_full, self.kane.forcing_full
        if self.method == "lagrange" and self.lagrange is not None:
            return self.lagrange.mass_matrix_full, self.lagrange.forcing_full
        raise ValueError("DynamicsModel must provide either `kane` or `lagrange` formulation.")

    def get_dynamic_matrices(self) -> Tuple[sp.Matrix, sp.Matrix]:
        """Return dynamic-only (M, F) for M * u_dot = F (for symmetry/PD checks)."""
        if self.method == "kane" and self.kane is not None:
            return self.kane.mass_matrix, self.kane.forcing
        if self.method == "lagrange" and self.lagrange is not None:
            return self.lagrange.mass_matrix, self.lagrange.forcing
        raise ValueError("DynamicsModel must provide either `kane` or `lagrange` formulation.")

    def get_auxiliary_linear_system(self) -> Optional[Tuple[sp.Matrix, sp.Matrix]]:
        """Extract linear system A_aux * r = b_aux from Kane auxiliary_eqs = 0.

        Returns (A_aux, b_aux) where r = self.auxiliary_symbols, or None if not used.
        """
        if self.kane is None or not self.auxiliary_symbols:
            return None
        aux_eqs = self.kane.auxiliary_eqs
        if aux_eqs is None or len(aux_eqs) == 0:
            return None
        A_aux, b_aux = sp.linear_eq_to_matrix(list(aux_eqs), self.auxiliary_symbols)
        return A_aux, b_aux
