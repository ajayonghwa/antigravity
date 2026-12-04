"""Real-time syntax and API validators backed by official PyMAPDL and v261 Mechanical stubs."""

from __future__ import annotations

import ast
import difflib
import importlib
import inspect
import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

import config

_APDL_CMD_DOC_RE = re.compile(r"Mechanical APDL Command:\s*`([/*A-Za-z0-9_]+)")

# Well-known APDL control/meta keywords not always mapped 1:1 to Mapdl methods
_EXTRA_VALID_APDL_COMMANDS: frozenset[str] = frozenset(
    {
        "/PREP7",
        "/SOLU",
        "/POST1",
        "/POST26",
        "/CLEAR",
        "/TITLE",
        "/UNITS",
        "/EOF",
        "/EXIT",
        "/COM",
        "FINISH",
        "EXIT",
        "SOLVE",
        "ALLSEL",
        "*SET",
        "*GET",
        "*DIM",
        "*DO",
        "*ENDDO",
        "*IF",
        "*ELSE",
        "*ELSEIF",
        "*ENDIF",
        "*CFOPEN",
        "*VWRITE",
        "*CFCLOS",
        "*USE",
        "*AFUN",
    }
)

_FORBIDDEN_TOPO_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Hardcoded .Ids assignment", re.compile(r"\.Ids\s*=")),
    ("Hardcoded .Ids.Add call", re.compile(r"\.Ids\.Add\s*\(")),
    ("Hardcoded GeoEntityIds", re.compile(r"GeoEntityIds\s*=")),
    ("Hardcoded GetGeoBody index", re.compile(r"GetGeoBody\s*\(\s*\d+\s*\)")),
)


def _load_mapdl_catalog_from_sqlite(
    db_path: Path,
) -> tuple[dict[str, inspect.Signature], dict[str, str]]:
    """Fallback loader using portable ``ansys_knowledge_v261.sqlite`` when PyMAPDL isn't installed."""
    method_sigs: dict[str, inspect.Signature] = {}
    apdl_to_method: dict[str, str] = {}
    if not db_path.exists():
        return method_sigs, apdl_to_method

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT method_name, apdl_command, positional_params_json, accepts_varargs FROM mapdl_commands"
        ).fetchall()
        for method_name, apdl_cmd, pos_json, accepts_varargs in rows:
            pos_names = json.loads(pos_json)
            params: list[inspect.Parameter] = [
                inspect.Parameter("self", inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            for pname in pos_names:
                params.append(
                    inspect.Parameter(
                        str(pname),
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        default=None,
                    )
                )
            if accepts_varargs:
                params.append(inspect.Parameter("args", inspect.Parameter.VAR_POSITIONAL))
            params.append(inspect.Parameter("kwargs", inspect.Parameter.VAR_KEYWORD))
            method_sigs[method_name] = inspect.Signature(params)
            apdl_to_method[str(apdl_cmd).upper()] = method_name
            apdl_to_method.setdefault(str(method_name).upper(), method_name)
    finally:
        conn.close()
    return method_sigs, apdl_to_method


@lru_cache(maxsize=1)
def _load_mapdl_catalog() -> tuple[dict[str, inspect.Signature], dict[str, str]]:
    """Inspect ``ansys.mapdl.core.Mapdl`` (or fallback to SQLite DB) and cache catalogs."""
    try:
        from ansys.mapdl.core import Mapdl
    except ImportError:
        return _load_mapdl_catalog_from_sqlite(config.KNOWLEDGE_DB_PATH)

    method_sigs: dict[str, inspect.Signature] = {}
    apdl_to_method: dict[str, str] = {}

    for method_name, func in inspect.getmembers(Mapdl, predicate=inspect.isfunction):
        if method_name.startswith("_"):
            continue
        try:
            sig = inspect.signature(func)
        except (TypeError, ValueError):
            continue
        method_sigs[method_name] = sig

        doc = inspect.getdoc(func) or ""
        m = _APDL_CMD_DOC_RE.search(doc)
        if m:
            apdl_to_method[m.group(1).upper()] = method_name
        apdl_to_method.setdefault(method_name.upper(), method_name)
        if method_name.startswith("slash"):
            apdl_to_method.setdefault("/" + method_name[5:].upper(), method_name)
        elif method_name.startswith("star"):
            apdl_to_method.setdefault("*" + method_name[4:].upper(), method_name)

    return method_sigs, apdl_to_method


class MapdlApiValidator:
    """Validates APDL command strings and PyMAPDL method calls against official ``Mapdl``."""

    def __init__(self) -> None:
        self._method_sigs, self._apdl_to_method = _load_mapdl_catalog()
        self._all_apdl_names = sorted(set(self._apdl_to_method.keys()) | _EXTRA_VALID_APDL_COMMANDS)

    def has_method(self, method_name: str) -> bool:
        return method_name in self._method_sigs

    def suggest_methods(self, name: str) -> list[str]:
        return difflib.get_close_matches(name, list(self._method_sigs.keys()), n=3, cutoff=0.6)

    def validate_method_call(
        self,
        method_name: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> tuple[list[str], list[str]]:
        """Validate a Python call ``mapdl.<method_name>(*args, **kwargs)``."""
        errors: list[str] = []
        warnings: list[str] = []
        sig = self._method_sigs.get(method_name)
        if sig is None:
            hints = self.suggest_methods(method_name)
            hint_str = f" Did you mean: {', '.join(hints)}?" if hints else ""
            errors.append(f"Unknown PyMAPDL method '{method_name}'.{hint_str}")
            return errors, warnings

        try:
            sig.bind(None, *args, **kwargs)
        except TypeError as exc:
            errors.append(f"Invalid arguments for PyMAPDL '{method_name}': {exc}")
        return errors, warnings

    def validate_apdl_line(self, command: str) -> tuple[list[str], list[str]]:
        """Validate a raw APDL command line against official PyMAPDL command signatures."""
        errors: list[str] = []
        warnings: list[str] = []

        # Strip inline APDL comments starting with '!'
        code_part = command.split("!", 1)[0].strip()
        if not code_part:
            return errors, warnings

        # Handle parameter assignment lines such as `X = 10`
        if "=" in code_part and not code_part.startswith(("/", "*")):
            lhs = code_part.split("=", 1)[0].strip()
            if re.match(r"^[A-Za-z][A-Za-z0-9_()]*$", lhs):
                return errors, warnings

        parts = [p.strip() for p in code_part.split(",")]
        verb = parts[0].upper()
        args = parts[1:]
        while args and args[-1] == "":
            args.pop()

        if verb not in self._apdl_to_method and verb not in _EXTRA_VALID_APDL_COMMANDS:
            hints = difflib.get_close_matches(verb, self._all_apdl_names, n=3, cutoff=0.65)
            hint_str = f" Did you mean: {', '.join(hints)}?" if hints else ""
            errors.append(f"Unknown APDL command '{verb}' in '{code_part}'.{hint_str}")
            return errors, warnings

        method_name = self._apdl_to_method.get(verb)
        if method_name is not None:
            sig = self._method_sigs[method_name]
            has_varargs = any(
                p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values()
            )
            pos_params = [
                p
                for name, p in sig.parameters.items()
                if name != "self"
                and p.kind
                in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )
            ]
            if not has_varargs and len(args) > len(pos_params):
                errors.append(
                    f"APDL command '{verb}' received {len(args)} arguments, "
                    f"but official Mapdl.{method_name}{sig} accepts at most {len(pos_params)}."
                )

        return errors, warnings


def _load_mechanical_stub_index_from_sqlite(
    db_path: Path,
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, list[str]]]:
    """Fallback loader using portable ``ansys_knowledge_v261.sqlite`` when stubs aren't installed."""
    class_members: dict[str, set[str]] = {}
    enum_members: dict[str, set[str]] = {}
    class_bases: dict[str, list[str]] = {}
    if not db_path.exists():
        return class_members, enum_members, class_bases

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT class_name, member_name, member_kind, bases_json FROM mechanical_symbols"
        ).fetchall()
        for cname, mname, mkind, bases_json in rows:
            members = class_members.setdefault(cname, set())
            bases = class_bases.setdefault(cname, [])
            for b in json.loads(bases_json):
                short_b = str(b).split(".")[-1]
                if short_b not in bases:
                    bases.append(short_b)
            if mname:
                members.add(mname)
                if mkind == "enum_member" and any("Enum" in b for b in bases):
                    enum_members.setdefault(cname, set()).add(mname)
    finally:
        conn.close()

    dm_members = class_members.get("IDataModelObject", set()) | class_members.get("DataModelObject", set())
    if dm_members:
        for members in class_members.values():
            if "PropertyByName" in members or "DataModelObjectCategory" in members:
                members |= dm_members
    return class_members, enum_members, class_bases


@lru_cache(maxsize=4)
def _load_mechanical_stub_index(
    stub_version: str,
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, list[str]]]:
    """Parse ``ansys.mechanical.stubs.<stub_version>`` (or fallback to SQLite DB)."""
    try:
        stub_pkg = importlib.import_module(f"ansys.mechanical.stubs.{stub_version}")
    except ImportError:
        return _load_mechanical_stub_index_from_sqlite(config.KNOWLEDGE_DB_PATH)
    stub_root = Path(stub_pkg.__file__).resolve().parent

    class_members: dict[str, set[str]] = {}
    enum_members: dict[str, set[str]] = {}
    class_bases: dict[str, list[str]] = {}

    for py_file in stub_root.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue

        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            cname = node.name
            members = class_members.setdefault(cname, set())
            bases = class_bases.setdefault(cname, [])
            is_enum = False

            for base in node.bases:
                btext = ast.unparse(base)
                short_base = btext.split(".")[-1]
                if short_base not in bases:
                    bases.append(short_base)
                if "Enum" in short_base:
                    is_enum = True

            for item in node.body:
                if isinstance(item, ast.FunctionDef) and not item.name.startswith("__"):
                    members.add(item.name)
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name) and not target.id.startswith("_"):
                            members.add(target.id)
                            if is_enum:
                                enum_members.setdefault(cname, set()).add(target.id)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    if not item.target.id.startswith("_"):
                        members.add(item.target.id)
                        if is_enum:
                            enum_members.setdefault(cname, set()).add(item.target.id)

    # Resolve inherited members across stub class hierarchy
    resolved_cache: dict[str, set[str]] = {}

    def resolve(cname: str, visiting: set[str]) -> set[str]:
        if cname in resolved_cache:
            return resolved_cache[cname]
        if cname in visiting:
            return set()
        visiting.add(cname)
        all_m = set(class_members.get(cname, set()))
        for base in class_bases.get(cname, []):
            if base in class_members:
                all_m |= resolve(base, visiting)
        visiting.remove(cname)
        resolved_cache[cname] = all_m
        return all_m

    resolved = {cname: resolve(cname, set()) for cname in class_members}

    # In v261 stubs, Mechanical tree classes often declare `(object)` instead of
    # `(DataModelObject)` even though they implement `IDataModelObject` at runtime.
    dm_members = resolved.get("IDataModelObject", set()) | resolved.get("DataModelObject", set())
    if dm_members:
        for cname, members in resolved.items():
            if "PropertyByName" in members or "DataModelObjectCategory" in members:
                members |= dm_members

    return resolved, enum_members, class_bases


# Common PyMechanical root objects and factory return types
_ROOT_OBJECT_TYPES: dict[str, str] = {
    "Model": "Model",
    "DataModel": "IDataModel",
    "Tree": "ITree",
    "analysis": "Analysis",
}

_FACTORY_RETURN_TYPES: dict[str, str] = {
    "AddNamedSelection": "NamedSelection",
    "AddFixedSupport": "FixedSupport",
    "AddForce": "Force",
    "AddPressure": "Pressure",
    "AddGeometryImport": "GeometryImport",
    "AddStaticStructuralAnalysis": "Analysis",
}

_PROPERTY_RETURN_TYPES: dict[tuple[str, str], str] = {
    ("Model", "Mesh"): "Mesh",
    ("Model", "Geometry"): "Geometry",
    ("Model", "GeometryImportGroup"): "GeometryImportGroup",
    ("Model", "NamedSelections"): "NamedSelections",
    ("Model", "Connections"): "Connections",
    ("Model", "Materials"): "Materials",
}


class MechanicalScriptValidator:
    """Validates PyMechanical Python scripts using AST + ANSYS ``v261`` official stubs."""

    def __init__(self, stub_version: str | None = None) -> None:
        self.stub_version = stub_version or config.ANSYS_STUB_VERSION
        self._class_members, self._enum_members, _ = _load_mechanical_stub_index(
            self.stub_version
        )

    def has_class(self, class_name: str) -> bool:
        return class_name in self._class_members

    def has_member(self, class_name: str, member_name: str) -> bool:
        return member_name in self._class_members.get(class_name, set())

    def validate_script(self, script: str) -> tuple[list[str], list[str]]:
        """Validate Python syntax, topology-ID rules, and ANSYS v261 API/Enum usage."""
        errors: list[str] = []
        warnings: list[str] = []

        # 1) Topology-ID hardcoding static check (strictly forbidden -> error)
        for label, pattern in _FORBIDDEN_TOPO_PATTERNS:
            if pattern.search(script):
                errors.append(
                    f"PyMechanical script violated topology-ID rule ({label}). "
                    "Use Worksheet / geometric criteria instead."
                )

        # 2) Python syntax verification via ast.parse
        try:
            tree = ast.parse(script)
        except SyntaxError as exc:
            errors.append(
                f"Python SyntaxError in PyMechanical script (line {exc.lineno}, col {exc.offset}): {exc.msg}"
            )
            return errors, warnings

        # 3) Lightweight type tracking for Mechanical roots, factories, and enums
        var_types: dict[str, str] = dict(_ROOT_OBJECT_TYPES)

        def infer_expr_type(expr: ast.AST) -> str | None:
            if isinstance(expr, ast.Name):
                return var_types.get(expr.id)
            if isinstance(expr, ast.Attribute):
                parent_type = infer_expr_type(expr.value)
                if parent_type is not None:
                    return _PROPERTY_RETURN_TYPES.get((parent_type, expr.attr))
            if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
                return _FACTORY_RETURN_TYPES.get(expr.func.attr)
            return None

        # First pass: record simple variable assignments from known Mechanical factories
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name):
                    inferred = infer_expr_type(node.value)
                    if inferred is not None:
                        var_types[target.id] = inferred

        # Second pass: verify Enum members and tracked Mechanical object attributes/methods
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue

            # Case A: Known ANSYS v261 Enum access (e.g. GeometryDefineByType.Worksheet)
            if isinstance(node.value, ast.Name) and node.value.id in self._enum_members:
                enum_name = node.value.id
                valid_members = self._enum_members[enum_name]
                if node.attr not in valid_members:
                    hints = difflib.get_close_matches(node.attr, sorted(valid_members), n=3, cutoff=0.6)
                    hint_str = f" Did you mean: {', '.join(hints)}?" if hints else ""
                    errors.append(
                        f"Unknown ANSYS {self.stub_version} enum member "
                        f"'{enum_name}.{node.attr}'.{hint_str}"
                    )
                continue

            # Case B: Tracked Mechanical class attribute/method access
            owner_type = infer_expr_type(node.value)
            if owner_type is not None and owner_type in self._class_members:
                valid_members = self._class_members[owner_type]
                if node.attr not in valid_members:
                    hints = difflib.get_close_matches(node.attr, sorted(valid_members), n=3, cutoff=0.6)
                    hint_str = f" Did you mean: {', '.join(hints)}?" if hints else ""
                    errors.append(
                        f"Unknown ANSYS {self.stub_version} API member "
                        f"'{owner_type}.{node.attr}'.{hint_str}"
                    )

        return errors, warnings
