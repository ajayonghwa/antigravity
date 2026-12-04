"""Enhanced MockMAPDL adapter with command logging, FEA state, and pre-flight validation.

Tracks APDL commands, processor state, node/element tables, material/element
definitions, boundary conditions (D/F/SF), and active NSEL/ESEL/CM/CMSEL/ALLSEL
selection sets using geometric conditions (mm-tonne-s-N-MPa unit system).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from config import GEOM_TOL
from src.knowledge.validators import MapdlApiValidator
from .validation import ValidationReport

_AXIS_INDEX: dict[str, int] = {"X": 0, "Y": 1, "Z": 2}
_CM_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
_APDL_DEFAULT_SELTOL: float = 1e-8


def _parse_float(value: Any, default: float = 0.0) -> float | None:
    """Parse numeric APDL value; return None if it is a symbolic parameter like '%LOAD%'."""
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt_arg(value: Any) -> str:
    if value is None or value == "":
        return ""
    return str(value)


def _format_apdl(cmd: str, *args: Any) -> str:
    formatted = [_fmt_arg(a) for a in args]
    while formatted and formatted[-1] == "":
        formatted.pop()
    if not formatted:
        return cmd.upper()
    return f"{cmd.upper()},{','.join(formatted)}"


class MockMAPDL:
    """Drop-in mock for ``ansys.mapdl.core.Mapdl`` with pre-flight FEA diagnostics."""

    def __init__(self, tol: float = _APDL_DEFAULT_SELTOL, validate_api: bool = True) -> None:
        self.tol: float = tol
        self.validate_api: bool = validate_api
        self._api_validator: MapdlApiValidator | None = (
            MapdlApiValidator() if validate_api else None
        )
        self.processor: str = "BEGIN"
        self.command_log: list[str] = []

        self._nodes: dict[int, tuple[float, float, float]] = {}
        self._elements: dict[int, tuple[int, ...]] = {}
        self._element_types: dict[int, str] = {}
        self._selected_nodes: set[int] = set()
        self._selected_elements: set[int] = set()
        self._components: dict[str, tuple[str, set[int]]] = {}

        # FEA setup state
        self.et_definitions: dict[int, str] = {}
        self.materials: dict[int, dict[str, float]] = {}
        self.constraints: list[dict[str, Any]] = []
        self.nodal_loads: list[dict[str, Any]] = []
        self.surface_loads: list[dict[str, Any]] = []
        self.solve_count: int = 0

        # Pre-flight audit buffers
        self._audit_errors: list[str] = []
        self._audit_warnings: list[str] = []
        self.is_exited: bool = False

    # ------------------------------------------------------------------
    # Inspection Properties
    # ------------------------------------------------------------------
    @property
    def nodes(self) -> dict[int, tuple[float, float, float]]:
        return dict(self._nodes)

    @property
    def elements(self) -> dict[int, tuple[int, ...]]:
        return dict(self._elements)

    @property
    def element_types(self) -> dict[int, str]:
        return dict(self._element_types)

    @property
    def selected_nodes(self) -> set[int]:
        return set(self._selected_nodes)

    @property
    def selected_elements(self) -> set[int]:
        return set(self._selected_elements)

    @property
    def components(self) -> dict[str, tuple[str, set[int]]]:
        return {k: (etype, set(ids)) for k, (etype, ids) in self._components.items()}

    # ------------------------------------------------------------------
    # Data Seeding Helpers (Gmsh / MeshData bridge)
    # ------------------------------------------------------------------
    def load_nodes(self, nodes: Mapping[int, tuple[float, float, float]]) -> None:
        """Bulk-register node coordinates (mm) and mark them selected."""
        for nid, coords in nodes.items():
            x, y, z = float(coords[0]), float(coords[1]), float(coords[2])
            self._nodes[int(nid)] = (x, y, z)
            self._selected_nodes.add(int(nid))

    def load_elements(
        self,
        elements: Mapping[int, Iterable[int]],
        element_types: Mapping[int, str] | None = None,
    ) -> None:
        """Bulk-register element connectivity and mark them selected."""
        for eid, conn in elements.items():
            eid_int = int(eid)
            self._elements[eid_int] = tuple(int(n) for n in conn)
            self._selected_elements.add(eid_int)
            if element_types and eid_int in element_types:
                self._element_types[eid_int] = str(element_types[eid_int])

    def load_mesh(self, mesh_data: Any) -> None:
        """Load a ``MeshData`` instance (from ``src.geometry.mesher``) directly."""
        self.load_nodes(mesh_data.nodes)
        self.load_elements(mesh_data.elements, getattr(mesh_data, "element_types", None))

    def _record(self, cmd_str: str) -> str:
        self.command_log.append(cmd_str)
        return cmd_str

    # ------------------------------------------------------------------
    # Processor Navigation
    # ------------------------------------------------------------------
    def prep7(self) -> str:
        self.processor = "PREP7"
        return self._record("/PREP7")

    def solu(self) -> str:
        self.processor = "SOLU"
        return self._record("/SOLU")

    def post1(self) -> str:
        self.processor = "POST1"
        return self._record("/POST1")

    def finish(self) -> str:
        self.processor = "BEGIN"
        return self._record("FINISH")

    # ------------------------------------------------------------------
    # Mesh, Element Type & Material Commands
    # ------------------------------------------------------------------
    def n(
        self,
        node: int | str = "",
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
    ) -> int:
        if node == "" or node is None:
            nid = (max(self._nodes) + 1) if self._nodes else 1
        else:
            nid = int(node)
        self._nodes[nid] = (float(x), float(y), float(z))
        self._selected_nodes.add(nid)
        self._record(_format_apdl("N", nid, x, y, z))
        return nid

    def e(self, *node_ids: int) -> int:
        eid = (max(self._elements) + 1) if self._elements else 1
        self._elements[eid] = tuple(int(n) for n in node_ids)
        self._selected_elements.add(eid)
        self._record(_format_apdl("E", *node_ids))
        return eid

    def et(self, itype: int = 1, ename: str = "SOLID187", *extra: Any, **kwargs: Any) -> str:
        """Define an APDL element type."""
        self.et_definitions[int(itype)] = str(ename).upper()
        extra_args = list(extra) + [v for v in kwargs.values() if v not in ("", None)]
        return self._record(_format_apdl("ET", itype, ename, *extra_args))

    def mp(self, lab: str, mat: int = 1, c0: Any = 0.0, *extra: Any, **kwargs: Any) -> str:
        """Define linear material properties with mm-tonne-s-N-MPa unit checks."""
        lab_u = lab.strip().upper()
        mat_id = int(float(mat)) if str(mat).strip() != "" else 1
        val = _parse_float(c0, default=0.0)
        if val is not None:
            self.materials.setdefault(mat_id, {})[lab_u] = val

            # Unit sanity checks for mm-tonne-s-N-MPa system
            if lab_u == "EX":
                if val > 1e8:
                    self._audit_warnings.append(
                        f"MP,EX,{mat_id},{val:g}: Elastic modulus exceeds 1e8; "
                        "possible Pa value used instead of MPa (mm-tonne-s-N-MPa)."
                    )
                elif 0.0 < val < 500.0:
                    self._audit_warnings.append(
                        f"MP,EX,{mat_id},{val:g}: Elastic modulus below 500; "
                        "possible GPa value used instead of MPa (mm-tonne-s-N-MPa)."
                    )
            elif lab_u == "DENS" and val > 1e-7:
                self._audit_warnings.append(
                    f"MP,DENS,{mat_id},{val:g}: Density exceeds 1e-7; "
                    "possible kg/m^3 or kg/mm^3 value used instead of tonne/mm^3 (mm-tonne-s-N-MPa)."
                )
            elif lab_u in {"PRXY", "NUXY"} and not (-1.0 < val < 0.5):
                self._audit_errors.append(
                    f"MP,{lab_u},{mat_id},{val:g}: Poisson's ratio out of physical range (-1, 0.5)."
                )

        extra_args = list(extra) + [v for v in kwargs.values() if v not in ("", None)]
        return self._record(_format_apdl("MP", lab_u, mat_id, c0, *extra_args))

    # ------------------------------------------------------------------
    # Selection & Component Commands
    # ------------------------------------------------------------------
    def _apply_set_op(
        self,
        op: str,
        current: set[int],
        universe: set[int],
        matched: set[int],
    ) -> set[int]:
        if op == "S":
            return set(matched)
        if op == "R":
            return current & matched
        if op == "A":
            return current | matched
        if op == "U":
            return current - matched
        raise ValueError(f"Unsupported APDL selection type: {op!r}")

    def _parse_bounds(self, vmin: Any, vmax: Any) -> tuple[float, float]:
        low = float(vmin)
        high = low if (vmax == "" or vmax is None) else float(vmax)
        if low > high:
            low, high = high, low
        return low - self.tol, high + self.tol

    def nsel(
        self,
        type_: str = "S",
        item: str = "",
        comp: str = "",
        vmin: Any = "",
        vmax: Any = "",
        vinc: Any = "",
        kabs: Any = "",
    ) -> str:
        """Simulate APDL NSEL command with geometric coordinate filtering."""
        op = type_.strip().upper()
        item_u = item.strip().upper()
        comp_u = comp.strip().upper()
        cmd = self._record(_format_apdl("NSEL", op, item_u, comp_u, vmin, vmax, vinc, kabs))

        universe = set(self._nodes.keys())
        if op == "ALL":
            self._selected_nodes = set(universe)
            return cmd
        if op == "NONE":
            self._selected_nodes = set()
            return cmd
        if op == "INVE":
            self._selected_nodes = universe - self._selected_nodes
            return cmd

        if item_u == "NODE":
            self._audit_warnings.append(
                f"{cmd}: Hardcoded NODE ID selection detected; prefer geometric LOC selection."
            )
            low_id = int(float(vmin))
            high_id = low_id if (vmax == "" or vmax is None) else int(float(vmax))
            matched = {nid for nid in universe if low_id <= nid <= high_id}
            self._selected_nodes = self._apply_set_op(
                op, self._selected_nodes, universe, matched
            )
            if not self._selected_nodes:
                self._audit_warnings.append(f"{cmd} matched 0 nodes.")
            return cmd

        if item_u == "LOC":
            if comp_u not in _AXIS_INDEX:
                raise ValueError(f"Invalid NSEL LOC component: {comp!r}")
            axis = _AXIS_INDEX[comp_u]
            low, high = self._parse_bounds(vmin, vmax)
            matched = {
                nid for nid, coords in self._nodes.items() if low <= coords[axis] <= high
            }
            self._selected_nodes = self._apply_set_op(
                op, self._selected_nodes, universe, matched
            )
            if self._nodes and not self._selected_nodes:
                self._audit_warnings.append(f"{cmd} resulted in an empty node selection (0 nodes).")
            return cmd

        if item_u == "" and comp_u == "":
            return cmd

        raise NotImplementedError(
            f"MockMAPDL.nsel does not yet implement item={item_u!r}, comp={comp_u!r}. "
            "Prefer geometric LOC selections."
        )

    def esel(
        self,
        type_: str = "S",
        item: str = "",
        comp: str = "",
        vmin: Any = "",
        vmax: Any = "",
        vinc: Any = "",
        kabs: Any = "",
    ) -> str:
        """Simulate APDL ESEL command using element centroids for LOC queries."""
        op = type_.strip().upper()
        item_u = item.strip().upper()
        comp_u = comp.strip().upper()
        cmd = self._record(_format_apdl("ESEL", op, item_u, comp_u, vmin, vmax, vinc, kabs))

        universe = set(self._elements.keys())
        if op == "ALL":
            self._selected_elements = set(universe)
            return cmd
        if op == "NONE":
            self._selected_elements = set()
            return cmd
        if op == "INVE":
            self._selected_elements = universe - self._selected_elements
            return cmd

        if item_u == "ELEM":
            self._audit_warnings.append(
                f"{cmd}: Hardcoded ELEM ID selection detected; prefer geometric LOC selection."
            )
            low_id = int(float(vmin))
            high_id = low_id if (vmax == "" or vmax is None) else int(float(vmax))
            matched = {eid for eid in universe if low_id <= eid <= high_id}
            self._selected_elements = self._apply_set_op(
                op, self._selected_elements, universe, matched
            )
            if not self._selected_elements:
                self._audit_warnings.append(f"{cmd} matched 0 elements.")
            return cmd

        if item_u == "LOC":
            if comp_u not in _AXIS_INDEX:
                raise ValueError(f"Invalid ESEL LOC component: {comp!r}")
            axis = _AXIS_INDEX[comp_u]
            low, high = self._parse_bounds(vmin, vmax)
            matched: set[int] = set()
            for eid, conn in self._elements.items():
                coords = [self._nodes[n][axis] for n in conn if n in self._nodes]
                if coords:
                    centroid = sum(coords) / len(coords)
                    if low <= centroid <= high:
                        matched.add(eid)
            self._selected_elements = self._apply_set_op(
                op, self._selected_elements, universe, matched
            )
            if self._elements and not self._selected_elements:
                self._audit_warnings.append(
                    f"{cmd} resulted in an empty element selection (0 elements)."
                )
            return cmd

        if item_u == "" and comp_u == "":
            return cmd

        raise NotImplementedError(
            f"MockMAPDL.esel does not yet implement item={item_u!r}, comp={comp_u!r}."
        )

    def cm(self, cname: str, entity: str = "NODE") -> str:
        """Save the currently selected entity set as a named APDL component."""
        name = cname.strip()
        if not _CM_NAME_PATTERN.match(name):
            raise ValueError(
                f"Invalid APDL component name {cname!r}: must start with a letter, "
                "use [A-Za-z0-9_], and be <= 32 characters."
            )
        etype = entity.strip().upper()
        if etype == "NODE":
            members = set(self._selected_nodes)
        elif etype == "ELEM":
            members = set(self._selected_elements)
        else:
            raise ValueError(f"Unsupported CM entity type: {entity!r}")

        if not members:
            self._audit_errors.append(
                f"CM,{name},{etype} created an EMPTY component (0 {etype}s selected)."
            )

        self._components[name.upper()] = (etype, members)
        return self._record(_format_apdl("CM", name, etype))

    def cmsel(self, type_: str = "S", name: str = "", entity: str = "") -> str:
        """Select a subset of entities from a previously defined CM component."""
        op = type_.strip().upper()
        key = name.strip().upper()
        cmd = self._record(_format_apdl("CMSEL", op, name.strip(), entity.strip().upper()))

        if op == "ALL":
            self._selected_nodes = set(self._nodes.keys())
            self._selected_elements = set(self._elements.keys())
            return cmd
        if op == "NONE":
            self._selected_nodes = set()
            self._selected_elements = set()
            return cmd

        if key not in self._components:
            raise KeyError(f"APDL component {name!r} is not defined.")

        etype, members = self._components[key]
        if etype == "NODE":
            self._selected_nodes = self._apply_set_op(
                op, self._selected_nodes, set(self._nodes.keys()), members
            )
        elif etype == "ELEM":
            self._selected_elements = self._apply_set_op(
                op, self._selected_elements, set(self._elements.keys()), members
            )
        return cmd

    def allsel(self, labt: str = "ALL", entity: str = "ALL") -> str:
        """Restore full selection across all tracked entities."""
        self._selected_nodes = set(self._nodes.keys())
        self._selected_elements = set(self._elements.keys())
        return self._record(_format_apdl("ALLSEL", labt, entity))

    # ------------------------------------------------------------------
    # Boundary Conditions, Loads, and Solve
    # ------------------------------------------------------------------
    def _resolve_node_target(self, target: Any, cmd_label: str) -> set[int]:
        if isinstance(target, str):
            raw = target.strip()
            if raw.lstrip("-").isdigit():
                nid = int(raw)
                self._audit_errors.append(
                    f"{cmd_label} used hardcoded node ID {nid}; prefer 'ALL' after geometric NSEL or a CM name."
                )
                return {nid}
            key = raw.upper()
            if key == "ALL":
                if not self._selected_nodes:
                    self._audit_errors.append(
                        f"{cmd_label} targeted 'ALL' with 0 selected nodes."
                    )
                return set(self._selected_nodes)
            if key in self._components and self._components[key][0] == "NODE":
                members = set(self._components[key][1])
                if not members:
                    self._audit_errors.append(
                        f"{cmd_label} targeted empty component {target!r}."
                    )
                return members
            raise KeyError(f"{cmd_label}: Unknown node target or component {target!r}.")
        nid = int(target)
        self._audit_errors.append(
            f"{cmd_label} used hardcoded node ID {nid}; prefer 'ALL' after geometric NSEL or a CM name."
        )
        return {nid}

    def d(
        self,
        node: int | str = "ALL",
        lab: str = "ALL",
        value: Any = 0.0,
        *extra: Any,
        **kwargs: Any,
    ) -> str:
        """Apply DOF constraint (e.g., D,ALL,ALL,0)."""
        lab_u = lab.strip().upper()
        extra_args = list(extra) + [v for v in kwargs.values() if v not in ("", None)]
        cmd = self._record(_format_apdl("D", node, lab_u, value, *extra_args))
        target_nodes = self._resolve_node_target(node, cmd)
        self.constraints.append(
            {
                "target": node,
                "lab": lab_u,
                "value": _parse_float(value, default=0.0),
                "raw_value": value,
                "node_count": len(target_nodes),
            }
        )
        return cmd

    def f(
        self,
        node: int | str = "ALL",
        lab: str = "FZ",
        value: Any = 0.0,
        *extra: Any,
        **kwargs: Any,
    ) -> str:
        """Apply nodal force load in N (e.g., F,ALL,FZ,-100)."""
        lab_u = lab.strip().upper()
        extra_args = list(extra) + [v for v in kwargs.values() if v not in ("", None)]
        cmd = self._record(_format_apdl("F", node, lab_u, value, *extra_args))
        target_nodes = self._resolve_node_target(node, cmd)
        self.nodal_loads.append(
            {
                "target": node,
                "lab": lab_u,
                "value": _parse_float(value, default=0.0),
                "raw_value": value,
                "node_count": len(target_nodes),
            }
        )
        return cmd

    def sf(
        self,
        nlist: int | str = "ALL",
        lab: str = "PRES",
        value: Any = 0.0,
        *extra: Any,
        **kwargs: Any,
    ) -> str:
        """Apply surface load in MPa (e.g., SF,ALL,PRES,1.5)."""
        lab_u = lab.strip().upper()
        extra_args = list(extra) + [v for v in kwargs.values() if v not in ("", None)]
        cmd = self._record(_format_apdl("SF", nlist, lab_u, value, *extra_args))
        target_nodes = self._resolve_node_target(nlist, cmd)
        self.surface_loads.append(
            {
                "target": nlist,
                "lab": lab_u,
                "value": _parse_float(value, default=0.0),
                "raw_value": value,
                "node_count": len(target_nodes),
            }
        )
        return cmd

    def solve(self) -> str:
        """Record SOLVE and check for common pre-solve APDL bugs (processor & selection leaks)."""
        cmd = self._record("SOLVE")
        self.solve_count += 1

        if self.processor != "SOLU":
            self._audit_errors.append(
                f"SOLVE executed in processor {self.processor!r} instead of 'SOLU'."
            )
        if self._nodes and self._selected_nodes != set(self._nodes.keys()):
            self._audit_errors.append(
                f"Selection leak before SOLVE: only {len(self._selected_nodes)}/{len(self._nodes)} "
                "nodes selected. Call ALLSEL before SOLVE."
            )
        if self._elements and self._selected_elements != set(self._elements.keys()):
            self._audit_errors.append(
                f"Selection leak before SOLVE: only {len(self._selected_elements)}/{len(self._elements)} "
                "elements selected. Call ALLSEL before SOLVE."
            )
        return cmd

    def validate(self) -> ValidationReport:
        """Run pre-flight consistency checks for offline ANSYS deployment."""
        errors = list(self._audit_errors)
        warnings = list(self._audit_warnings)

        if not self._nodes:
            warnings.append("No nodes loaded into MockMAPDL; geometric selections were not exercised.")
        if self.solve_count > 0:
            if not self.materials:
                errors.append("SOLVE called without any MP material definitions.")
            if not self.constraints:
                errors.append("SOLVE called without any D displacement constraints (rigid-body motion risk).")
            is_modal = any(
                cmd.upper().startswith("ANTYPE,MODAL") or cmd.upper().startswith("ANTYPE,2")
                for cmd in self.command_log
            )
            if not is_modal and not self.nodal_loads and not self.surface_loads:
                warnings.append("SOLVE called without any F or SF loads.")

        return ValidationReport(target="MockMAPDL", errors=errors, warnings=warnings)

    def run(self, command: str) -> str:
        """Record, validate against official PyMAPDL signatures, and dispatch APDL commands."""
        line = command.strip()
        if not line:
            return ""
        if self._api_validator is not None:
            errs, warns = self._api_validator.validate_apdl_line(line)
            self._audit_errors.extend(errs)
            self._audit_warnings.extend(warns)
            if errs:
                return self._record(line)

        # Strip inline comment before dispatch
        code_part = line.split("!", 1)[0].strip()
        if not code_part:
            return self._record(line)

        parts = [p.strip() for p in code_part.split(",")]
        verb = parts[0].upper()
        args = parts[1:]

        if verb == "/PREP7":
            return self.prep7()
        if verb == "/SOLU":
            return self.solu()
        if verb == "/POST1":
            return self.post1()
        if verb == "FINISH":
            return self.finish()
        if verb == "ET":
            return self.et(*args)
        if verb == "MP":
            return self.mp(*args)
        if verb == "NSEL":
            return self.nsel(*args)
        if verb == "ESEL":
            return self.esel(*args)
        if verb == "CM":
            return self.cm(*args)
        if verb == "CMSEL":
            return self.cmsel(*args)
        if verb == "ALLSEL":
            return self.allsel(*args)
        if verb == "D":
            return self.d(*args)
        if verb == "F":
            return self.f(*args)
        if verb == "SF":
            return self.sf(*args)
        if verb == "SOLVE":
            return self.solve()
        return self._record(line)

    def __getattr__(self, name: str) -> Any:
        """Dynamic fallback supporting all 1,495 official PyMAPDL methods with signature checks."""
        if name.startswith("_") or self._api_validator is None:
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")
        if not self._api_validator.has_method(name):
            hints = self._api_validator.suggest_methods(name)
            hint_str = f" Did you mean: {', '.join(hints)}?" if hints else ""
            raise AttributeError(
                f"Unknown PyMAPDL method '{name}' on MockMAPDL.{hint_str}"
            )

        def _dynamic_apdl_proxy(*args: Any, **kwargs: Any) -> str:
            errs, warns = self._api_validator.validate_method_call(name, args, kwargs)
            self._audit_errors.extend(errs)
            self._audit_warnings.extend(warns)
            all_vals = list(args) + [f"{k}={v}" for k, v in kwargs.items()]
            return self._record(_format_apdl(name, *all_vals))

        return _dynamic_apdl_proxy

    def export_apdl_script(self, output_path: Path | str) -> Path:
        """Write recorded APDL commands to a UTF-8 script file."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(self.command_log) + "\n", encoding="utf-8")
        return path

    def exit(self) -> None:
        self.is_exited = True
        self._record("EXIT")


# ----------------------------------------------------------------------
# Geometry-Based Selection Wrappers (Shared by MockMAPDL and Real PyMAPDL)
# ----------------------------------------------------------------------
def select_nodes_by_z(
    mapdl: Any,
    z_min: float,
    z_max: float | None = None,
    component_name: str | None = None,
    tol: float = GEOM_TOL,
) -> None:
    """Select nodes within a Z-coordinate range (mm) without hardcoded IDs."""
    low = z_min - tol
    high = (z_min if z_max is None else z_max) + tol
    mapdl.nsel("S", "LOC", "Z", low, high)
    if component_name:
        mapdl.cm(component_name, "NODE")


def select_nodes_by_bbox(
    mapdl: Any,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    zmin: float,
    zmax: float,
    component_name: str | None = None,
    tol: float = GEOM_TOL,
) -> None:
    """Select nodes inside an axis-aligned bounding box (mm)."""
    mapdl.nsel("S", "LOC", "X", xmin - tol, xmax + tol)
    mapdl.nsel("R", "LOC", "Y", ymin - tol, ymax + tol)
    mapdl.nsel("R", "LOC", "Z", zmin - tol, zmax + tol)
    if component_name:
        mapdl.cm(component_name, "NODE")
