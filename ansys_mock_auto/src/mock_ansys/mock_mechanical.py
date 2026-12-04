"""Enhanced MockMechanical adapter mirroring PyMechanical (ansys-mechanical-core).

Targets PyMechanical first (rather than legacy IronPython ACT scripts), tracking
geometry imports, geometry-based Named Selections, mesh/material/BC definitions,
and pre-flight validation with optional Gmsh ``MeshData`` binding for real
geometric selection checks on macOS.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from config import ANSYS_STUB_VERSION, GEOM_TOL, OUTPUT_DIR, UNIT_SYSTEM
from src.geometry.mesher import MeshData, filter_nodes_by_geometry
from src.knowledge.validators import MechanicalScriptValidator
from .validation import ValidationReport


class MockMechanical:
    """Drop-in mock for ``ansys.mechanical.core.Mechanical`` with v261 script auditing."""

    def __init__(
        self,
        project_directory: Path | str | None = None,
        stub_version: str = ANSYS_STUB_VERSION,
        validate_scripts: bool = True,
    ) -> None:
        self.project_directory: Path = Path(project_directory or (OUTPUT_DIR / "mechanical"))
        self.unit_system: str = UNIT_SYSTEM
        self.stub_version: str = stub_version
        self.validate_scripts: bool = validate_scripts
        self._script_validator: MechanicalScriptValidator | None = (
            MechanicalScriptValidator(stub_version=stub_version) if validate_scripts else None
        )
        self.script_log: list[str] = []

        self.geometry_files: list[Path] = []
        self._mesh_data: MeshData | None = None
        self.named_selections: dict[str, dict[str, Any]] = {}
        self.named_selection_nodes: dict[str, set[int]] = {}
        self.mesh_settings: dict[str, Any] = {}
        self.materials: dict[str, dict[str, float]] = {}
        self.supports: list[dict[str, Any]] = []
        self.loads: list[dict[str, Any]] = []
        self.solve_count: int = 0

        self._audit_errors: list[str] = []
        self._audit_warnings: list[str] = []
        self.is_exited: bool = False

    # ------------------------------------------------------------------
    # Mesh Binding (enables real geometric Named Selection checks locally)
    # ------------------------------------------------------------------
    def bind_mesh(self, mesh_data: MeshData) -> None:
        """Attach a Gmsh ``MeshData`` to evaluate geometric Named Selections locally."""
        self._mesh_data = mesh_data

    @property
    def mesh_data(self) -> MeshData | None:
        return self._mesh_data

    # ------------------------------------------------------------------
    # Raw Script Execution with Static Topology-ID Audit
    # ------------------------------------------------------------------
    def run_python_script(self, script: str) -> str:
        """Record a PyMechanical Python script and audit syntax, topology rules, and v261 API."""
        cleaned = script.strip()
        if self._script_validator is not None and cleaned:
            errs, warns = self._script_validator.validate_script(cleaned)
            self._audit_errors.extend(errs)
            self._audit_warnings.extend(warns)
        self.script_log.append(cleaned)
        return "MOCK_OK"

    # ------------------------------------------------------------------
    # Structured PyMechanical Workflow Helpers
    # ------------------------------------------------------------------
    def import_geometry(
        self,
        step_path: Path | str,
        mesh_data: MeshData | None = None,
    ) -> Path:
        """Import a CAD geometry file (mm) and log the PyMechanical import step."""
        path = Path(step_path)
        if not path.exists():
            raise FileNotFoundError(f"Geometry file not found: {path}")
        self.geometry_files.append(path)
        if mesh_data is not None:
            self.bind_mesh(mesh_data)
        self.run_python_script(
            f"# Import geometry (unit system: {self.unit_system})\n"
            f"ExtAPI.Application.ActiveUnitSystem = MechanicalUnitSystemEnum.StandardNMM\n"
            f"geometry_import = Model.GeometryImportGroup.AddGeometryImport()\n"
            f"geometry_import.Import({str(path)!r})"
        )
        return path

    def register_geometric_named_selection(
        self,
        name: str,
        criterion: dict[str, Any],
    ) -> set[int]:
        """Register a geometry-based Named Selection (no hardcoded topology IDs)."""
        forbidden_keys = {"face_id", "edge_id", "body_id", "node_id", "element_id", "ids"}
        bad = [k for k in criterion if k.lower() in forbidden_keys]
        if bad:
            raise ValueError(
                f"Topology ID hardcoding is forbidden ({bad}); specify geometric criteria only."
            )

        self.named_selections[name] = dict(criterion)
        matched_nodes: set[int] = set()
        if self._mesh_data is not None:
            matched_nodes = filter_nodes_by_geometry(
                self._mesh_data,
                x_range=criterion.get("x_range"),
                y_range=criterion.get("y_range"),
                z_range=criterion.get("z_range"),
                tol=float(criterion.get("tol", GEOM_TOL)),
            )
            self.named_selection_nodes[name] = matched_nodes
            if not matched_nodes:
                self._audit_errors.append(
                    f"Named Selection {name!r} matched 0 nodes against bound mesh "
                    f"(criterion={criterion})."
                )

        tol = float(criterion.get("tol", GEOM_TOL))
        lines = [
            f"# Geometric Named Selection: {name} (mm)",
            "ns = Model.AddNamedSelection()",
            f"ns.Name = {name!r}",
            "ns.ScopingMethod = GeometryDefineByType.Worksheet",
        ]
        axis_map = [
            ("x_range", "LocationX"),
            ("y_range", "LocationY"),
            ("z_range", "LocationZ"),
        ]
        row_idx = 0
        for key, crit_enum in axis_map:
            if key in criterion and criterion[key] is not None:
                lo, hi = sorted((float(criterion[key][0]), float(criterion[key][1])))
                action = "Add" if row_idx == 0 else "Filter"
                lines.extend(
                    [
                        "ns.GenerationCriteria.Add(None)",
                        f"c = ns.GenerationCriteria[{row_idx}]",
                        f"c.Action = SelectionActionType.{action}",
                        "c.EntityType = SelectionType.GeoFace",
                        f"c.Criterion = SelectionCriterionType.{crit_enum}",
                        "c.Operator = SelectionOperatorType.RangeInclude",
                        f"c.LowerBound = Quantity({lo - tol}, 'mm')",
                        f"c.UpperBound = Quantity({hi + tol}, 'mm')",
                    ]
                )
                row_idx += 1
        lines.append("ns.Generate()")
        self.run_python_script("\n".join(lines))
        return matched_nodes

    def create_named_selection(
        self,
        name: str,
        *,
        x_range: tuple[float, float] | None = None,
        y_range: tuple[float, float] | None = None,
        z_range: tuple[float, float] | None = None,
        normal: tuple[float, float, float] | None = None,
        tol: float = GEOM_TOL,
    ) -> set[int]:
        """Convenience wrapper for creating a geometric Named Selection in mm."""
        criterion: dict[str, Any] = {"tol": tol}
        if x_range is not None:
            criterion["x_range"] = x_range
        if y_range is not None:
            criterion["y_range"] = y_range
        if z_range is not None:
            criterion["z_range"] = z_range
        if normal is not None:
            criterion["normal"] = normal
        return self.register_geometric_named_selection(name, criterion)

    def set_mesh_size(self, element_size_mm: float, method: str = "Tetrahedrons") -> None:
        if element_size_mm <= 0:
            raise ValueError("element_size_mm must be > 0")
        self.mesh_settings = {"element_size_mm": float(element_size_mm), "method": method}
        self.run_python_script(
            f"Model.Mesh.ElementSize = Quantity({float(element_size_mm)}, 'mm')\n"
            f"# Preferred method: {method}\n"
            f"Model.Mesh.GenerateMesh()"
        )

    def add_material(
        self,
        name: str,
        youngs_modulus_mpa: float,
        poissons_ratio: float,
        density_tonne_mm3: float | None = None,
    ) -> None:
        if youngs_modulus_mpa > 1e8:
            self._audit_warnings.append(
                f"Material {name!r}: youngs_modulus_mpa={youngs_modulus_mpa:g} exceeds 1e8; "
                "check if Pa was passed instead of MPa."
            )
        elif 0.0 < youngs_modulus_mpa < 500.0:
            self._audit_warnings.append(
                f"Material {name!r}: youngs_modulus_mpa={youngs_modulus_mpa:g} below 500; "
                "check if GPa was passed instead of MPa."
            )
        if not (-1.0 < poissons_ratio < 0.5):
            self._audit_errors.append(
                f"Material {name!r}: poissons_ratio={poissons_ratio} out of physical range (-1, 0.5)."
            )
        if density_tonne_mm3 is not None and density_tonne_mm3 > 1e-7:
            self._audit_warnings.append(
                f"Material {name!r}: density_tonne_mm3={density_tonne_mm3:g} exceeds 1e-7; "
                "check if kg/m^3 or kg/mm^3 was passed instead of tonne/mm^3."
            )
        entry: dict[str, float] = {
            "youngs_modulus_mpa": float(youngs_modulus_mpa),
            "poissons_ratio": float(poissons_ratio),
        }
        if density_tonne_mm3 is not None:
            entry["density_tonne_mm3"] = float(density_tonne_mm3)
        self.materials[name] = entry
        self.run_python_script(
            f"# Material {name!r}: E={youngs_modulus_mpa} MPa, nu={poissons_ratio}"
        )

    def _require_named_selection(self, name: str, context: str) -> None:
        if name not in self.named_selections:
            raise KeyError(f"{context}: Named Selection {name!r} is not defined.")
        if self._mesh_data is not None and not self.named_selection_nodes.get(name):
            self._audit_errors.append(
                f"{context}: Referenced Named Selection {name!r} has 0 matched nodes."
            )

    def add_fixed_support(self, named_selection: str) -> None:
        self._require_named_selection(named_selection, "add_fixed_support")
        self.supports.append({"type": "FixedSupport", "named_selection": named_selection})
        self.run_python_script(
            f"fixed = analysis.AddFixedSupport()\n"
            f"fixed.Location = DataModel.GetObjectsByName({named_selection!r})[0]"
        )

    def add_force(
        self,
        named_selection: str,
        vector_n: tuple[float, float, float],
    ) -> None:
        self._require_named_selection(named_selection, "add_force")
        fx, fy, fz = (float(v) for v in vector_n)
        self.loads.append(
            {"type": "Force", "named_selection": named_selection, "vector_n": (fx, fy, fz)}
        )
        self.run_python_script(
            f"force = analysis.AddForce()\n"
            f"force.Location = DataModel.GetObjectsByName({named_selection!r})[0]\n"
            f"force.DefineBy = LoadDefineBy.Components\n"
            f"force.XComponent.Output.DiscreteValues = [Quantity({fx}, 'N')]\n"
            f"force.YComponent.Output.DiscreteValues = [Quantity({fy}, 'N')]\n"
            f"force.ZComponent.Output.DiscreteValues = [Quantity({fz}, 'N')]"
        )

    def add_pressure(self, named_selection: str, magnitude_mpa: float) -> None:
        self._require_named_selection(named_selection, "add_pressure")
        self.loads.append(
            {"type": "Pressure", "named_selection": named_selection, "magnitude_mpa": float(magnitude_mpa)}
        )
        self.run_python_script(
            f"pressure = analysis.AddPressure()\n"
            f"pressure.Location = DataModel.GetObjectsByName({named_selection!r})[0]\n"
            f"pressure.Magnitude.Output.DiscreteValues = [Quantity({float(magnitude_mpa)}, 'MPa')]"
        )

    def solve(self) -> str:
        self.solve_count += 1
        return self.run_python_script("analysis.Solve(True)")

    def validate(self) -> ValidationReport:
        """Run pre-flight audit of the mocked PyMechanical workflow."""
        errors = list(self._audit_errors)
        warnings = list(self._audit_warnings)

        if not self.geometry_files:
            warnings.append("No geometry file imported via import_geometry().")
        if self.solve_count > 0:
            if not self.mesh_settings:
                warnings.append("solve() called without explicit set_mesh_size().")
            if not self.materials:
                errors.append("solve() called without any material definitions.")
            if not self.supports:
                errors.append("solve() called without any supports (rigid-body motion risk).")
            if not self.loads:
                warnings.append("solve() called without any loads.")

        return ValidationReport(target="MockMechanical", errors=errors, warnings=warnings)

    def export_script_log(self, output_path: Path | str) -> Path:
        """Write recorded PyMechanical scripts to a UTF-8 Python file."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        header = (
            f"# Generated PyMechanical reference script (unit system: {self.unit_system})\n"
            f"# Target ANSYS version: {self.stub_version} (offline Windows 11 PyMechanical)\n\n"
            "ExtAPI.Application.ActiveUnitSystem = MechanicalUnitSystemEnum.StandardNMM\n"
            "analysis = Model.Analyses[0]\n\n"
        )
        content = header + "\n\n# --- NEXT STEP ---\n\n".join(self.script_log) + "\n"
        path.write_text(content, encoding="utf-8")
        return path

    def exit(self) -> None:
        self.is_exited = True
