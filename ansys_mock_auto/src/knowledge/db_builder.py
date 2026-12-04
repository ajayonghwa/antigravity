"""SQLite FTS5 knowledge base builder from installed PyMAPDL and PyMechanical stubs.

Extracts all official ``ansys.mapdl.core.Mapdl`` command signatures/docstrings
and ``ansys.mechanical.stubs.<version>`` (default: ``v261`` for ANSYS 2026 R1)
classes, methods, properties, and enums into a single portable ``.sqlite`` file.
Uses only Python stdlib ``sqlite3`` so the built DB runs directly on air-gapped
Windows 11 workstations for offline lookup and local Ollama RAG.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import config

_APDL_CMD_DOC_RE = re.compile(r"Mechanical APDL Command:\s*`([/*A-Za-z0-9_]+)")


@dataclass(frozen=True)
class BuildStats:
    """Summary metrics returned after building the SQLite knowledge DB."""

    db_path: Path
    stub_version: str
    mapdl_command_count: int
    mechanical_symbol_count: int
    fts_row_count: int


def _first_line(doc: str | None) -> str:
    if not doc:
        return ""
    for line in doc.strip().splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return ""


def _extract_apdl_command_name(method_name: str, doc: str | None) -> str:
    if doc:
        m = _APDL_CMD_DOC_RE.search(doc)
        if m:
            return m.group(1).upper()
    if method_name.startswith("slash"):
        return "/" + method_name[len("slash") :].upper()
    if method_name.startswith("star"):
        return "*" + method_name[len("star") :].upper()
    return method_name.upper()


def _format_ast_arg(arg: ast.arg) -> str:
    if arg.annotation is not None:
        return f"{arg.arg}: {ast.unparse(arg.annotation)}"
    return arg.arg


def _format_func_signature(node: ast.FunctionDef) -> tuple[str, str]:
    args_parts: list[str] = []
    pos_args = [a for a in node.args.args if a.arg != "self"]
    defaults_offset = len(pos_args) - len(node.args.defaults)
    for idx, arg in enumerate(pos_args):
        text = _format_ast_arg(arg)
        default_idx = idx - defaults_offset
        if default_idx >= 0:
            text += f" = {ast.unparse(node.args.defaults[default_idx])}"
        args_parts.append(text)
    if node.args.vararg is not None:
        args_parts.append("*" + _format_ast_arg(node.args.vararg))
    if node.args.kwarg is not None:
        args_parts.append("**" + _format_ast_arg(node.args.kwarg))
    ret = ast.unparse(node.returns) if node.returns is not None else ""
    sig = f"({', '.join(args_parts)})"
    if ret:
        sig += f" -> {ret}"
    return sig, ret


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS metadata;
        DROP TABLE IF EXISTS mapdl_commands;
        DROP TABLE IF EXISTS mechanical_symbols;
        DROP TABLE IF EXISTS api_fts;

        CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE mapdl_commands (
            method_name TEXT PRIMARY KEY,
            apdl_command TEXT NOT NULL,
            signature TEXT NOT NULL,
            positional_params_json TEXT NOT NULL,
            min_args INTEGER NOT NULL,
            max_args INTEGER NOT NULL,
            accepts_varargs INTEGER NOT NULL,
            summary TEXT NOT NULL,
            docstring TEXT NOT NULL
        );

        CREATE INDEX idx_mapdl_apdl_command ON mapdl_commands(apdl_command);

        CREATE TABLE mechanical_symbols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            module TEXT NOT NULL,
            class_name TEXT NOT NULL,
            member_name TEXT NOT NULL,
            member_kind TEXT NOT NULL,
            bases_json TEXT NOT NULL,
            signature TEXT NOT NULL,
            return_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            docstring TEXT NOT NULL
        );

        CREATE INDEX idx_mech_class ON mechanical_symbols(class_name);
        CREATE INDEX idx_mech_class_member ON mechanical_symbols(class_name, member_name);

        CREATE TABLE IF NOT EXISTS custom_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT ''
        );

        CREATE VIRTUAL TABLE api_fts USING fts5(
            source,
            symbol,
            signature,
            summary,
            content
        );
        """
    )


def _index_mapdl_commands(conn: sqlite3.Connection) -> int:
    from ansys.mapdl.core import Mapdl

    rows: list[tuple] = []
    fts_rows: list[tuple[str, str, str, str, str]] = []

    for method_name, func in inspect.getmembers(Mapdl, predicate=inspect.isfunction):
        if method_name.startswith("_"):
            continue
        doc = inspect.getdoc(func) or ""
        summary = _first_line(doc)
        apdl_cmd = _extract_apdl_command_name(method_name, doc)

        try:
            sig = inspect.signature(func)
        except (TypeError, ValueError):
            continue

        pos_params: list[str] = []
        min_args = 0
        accepts_varargs = 0
        for pname, param in sig.parameters.items():
            if pname == "self":
                continue
            if param.kind == inspect.Parameter.VAR_POSITIONAL:
                accepts_varargs = 1
            elif param.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                pos_params.append(pname)
                if param.default is inspect.Parameter.empty:
                    min_args += 1

        max_args = -1 if accepts_varargs else len(pos_params)
        sig_str = str(sig)
        rows.append(
            (
                method_name,
                apdl_cmd,
                sig_str,
                json.dumps(pos_params),
                min_args,
                max_args,
                accepts_varargs,
                summary,
                doc,
            )
        )
        fts_rows.append(
            (
                "mapdl",
                f"{apdl_cmd} ({method_name})",
                sig_str,
                summary,
                doc[:4000],
            )
        )

    conn.executemany(
        """
        INSERT OR REPLACE INTO mapdl_commands (
            method_name, apdl_command, signature, positional_params_json,
            min_args, max_args, accepts_varargs, summary, docstring
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.executemany(
        "INSERT INTO api_fts (source, symbol, signature, summary, content) VALUES (?, ?, ?, ?, ?)",
        fts_rows,
    )
    return len(rows)


def _index_mechanical_stubs(conn: sqlite3.Connection, stub_version: str) -> int:
    stub_pkg = importlib.import_module(f"ansys.mechanical.stubs.{stub_version}")
    stub_root = Path(stub_pkg.__file__).resolve().parent

    symbol_rows: list[tuple] = []
    fts_rows: list[tuple[str, str, str, str, str]] = []

    for py_file in sorted(stub_root.rglob("*.py")):
        rel = py_file.relative_to(stub_root)
        module_parts = list(rel.parts[:-1])
        if rel.stem != "__init__":
            module_parts.append(rel.stem)
        module_name = ".".join(module_parts) if module_parts else stub_version

        source_text = py_file.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(source_text)
        except SyntaxError:
            continue

        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            class_name = node.name
            bases = [ast.unparse(b) for b in node.bases]
            bases_json = json.dumps(bases)
            class_doc = ast.get_docstring(node) or ""
            class_summary = _first_line(class_doc)

            symbol_rows.append(
                (
                    module_name,
                    class_name,
                    "",
                    "class",
                    bases_json,
                    "",
                    "",
                    class_summary,
                    class_doc,
                )
            )
            fts_rows.append(
                (
                    f"mechanical:{stub_version}",
                    f"{module_name}.{class_name}",
                    "",
                    class_summary,
                    class_doc[:2000],
                )
            )

            seen_members: set[str] = set()
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    if item.name.startswith("__") and item.name.endswith("__"):
                        continue
                    if item.name in seen_members:
                        continue
                    seen_members.add(item.name)
                    is_prop = any(
                        isinstance(d, ast.Name) and d.id == "property"
                        for d in item.decorator_list
                    )
                    kind = "property" if is_prop else "method"
                    sig_str, ret_type = _format_func_signature(item)
                    mdoc = ast.get_docstring(item) or ""
                    msum = _first_line(mdoc)
                    symbol_rows.append(
                        (
                            module_name,
                            class_name,
                            item.name,
                            kind,
                            bases_json,
                            sig_str,
                            ret_type,
                            msum,
                            mdoc,
                        )
                    )
                    fts_rows.append(
                        (
                            f"mechanical:{stub_version}",
                            f"{class_name}.{item.name}",
                            sig_str,
                            msum,
                            f"{module_name}.{class_name}.{item.name} {mdoc[:1500]}",
                        )
                    )
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name) and not target.id.startswith("_"):
                            if target.id in seen_members:
                                continue
                            seen_members.add(target.id)
                            val_repr = ast.unparse(item.value)
                            symbol_rows.append(
                                (
                                    module_name,
                                    class_name,
                                    target.id,
                                    "enum_member",
                                    bases_json,
                                    f"= {val_repr}",
                                    class_name,
                                    f"Enum/constant member {class_name}.{target.id}",
                                    "",
                                )
                            )
                            fts_rows.append(
                                (
                                    f"mechanical:{stub_version}",
                                    f"{class_name}.{target.id}",
                                    f"= {val_repr}",
                                    f"Enum/constant member {class_name}.{target.id}",
                                    f"{module_name}.{class_name}.{target.id}",
                                )
                            )
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    mname = item.target.id
                    if mname.startswith("_") or mname in seen_members:
                        continue
                    seen_members.add(mname)
                    ann = ast.unparse(item.annotation)
                    symbol_rows.append(
                        (
                            module_name,
                            class_name,
                            mname,
                            "enum_member",
                            bases_json,
                            f": {ann}",
                            ann,
                            f"Field/member {class_name}.{mname}",
                            "",
                        )
                    )
                    fts_rows.append(
                        (
                            f"mechanical:{stub_version}",
                            f"{class_name}.{mname}",
                            f": {ann}",
                            f"Field/member {class_name}.{mname}",
                            f"{module_name}.{class_name}.{mname}",
                        )
                    )

    conn.executemany(
        """
        INSERT INTO mechanical_symbols (
            module, class_name, member_name, member_kind, bases_json,
            signature, return_type, summary, docstring
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        symbol_rows,
    )
    conn.executemany(
        "INSERT INTO api_fts (source, symbol, signature, summary, content) VALUES (?, ?, ?, ?, ?)",
        fts_rows,
    )
    return len(symbol_rows)


def build_knowledge_db(
    db_path: Path | str | None = None,
    stub_version: str | None = None,
) -> BuildStats:
    """Build or rebuild the SQLite FTS5 ANSYS reference DB from installed packages."""
    target_path = Path(db_path or config.KNOWLEDGE_DB_PATH)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    version = stub_version or config.ANSYS_STUB_VERSION

    import ansys.mapdl.core as mapdl_pkg

    conn = sqlite3.connect(str(target_path))
    try:
        _init_schema(conn)
        mapdl_count = _index_mapdl_commands(conn)
        mech_count = _index_mechanical_stubs(conn, version)

        # Re-index any persisted custom_notes into api_fts
        cur = conn.execute("SELECT category, title, content, tags FROM custom_notes")
        custom_fts = [
            (f"custom:{cat}", title, tags, _first_line(content), content)
            for cat, title, content, tags in cur.fetchall()
        ]
        if custom_fts:
            conn.executemany(
                "INSERT INTO api_fts (source, symbol, signature, summary, content) VALUES (?, ?, ?, ?, ?)",
                custom_fts,
            )

        meta = [
            ("ansys_version", config.ANSYS_VERSION),
            ("stub_version", version),
            ("mapdl_core_version", getattr(mapdl_pkg, "__version__", "unknown")),
            ("built_at_utc", datetime.now(timezone.utc).isoformat()),
        ]
        conn.executemany("INSERT INTO metadata (key, value) VALUES (?, ?)", meta)

        fts_total = int(conn.execute("SELECT COUNT(*) FROM api_fts").fetchone()[0])
        conn.commit()
    finally:
        conn.close()

    return BuildStats(
        db_path=target_path,
        stub_version=version,
        mapdl_command_count=mapdl_count,
        mechanical_symbol_count=mech_count,
        fts_row_count=fts_total,
    )


if __name__ == "__main__":
    stats = build_knowledge_db()
    print(
        f"Built ANSYS knowledge DB at {stats.db_path}\n"
        f"  Stub version:       {stats.stub_version}\n"
        f"  MAPDL commands:     {stats.mapdl_command_count}\n"
        f"  Mechanical symbols: {stats.mechanical_symbol_count}\n"
        f"  Total FTS5 rows:    {stats.fts_row_count}"
    )
