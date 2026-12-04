"""SQLite FTS5 query interface for local verification and offline Ollama RAG."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


@dataclass(frozen=True)
class SearchHit:
    """Single full-text search hit from the ANSYS SQLite knowledge DB."""

    source: str
    symbol: str
    signature: str
    summary: str
    snippet: str


def _build_fts_query(raw_query: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(raw_query)
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"' for t in tokens)


class AnsysKnowledgeBase:
    """Read/write wrapper around the portable SQLite FTS5 ANSYS reference DB."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path or config.KNOWLEDGE_DB_PATH)
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"ANSYS knowledge DB not found at {self.db_path}. "
                "Run `build_knowledge_db()` first."
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def get_metadata(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM metadata").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def search(
        self,
        query: str,
        *,
        source: str | None = None,
        limit: int = 10,
    ) -> list[SearchHit]:
        """Full-text search across MAPDL commands, Mechanical v261 API, and custom notes."""
        fts_query = _build_fts_query(query)
        if not fts_query:
            return []

        sql = (
            "SELECT source, symbol, signature, summary, "
            "snippet(api_fts, 4, '[', ']', '...', 18) AS snip "
            "FROM api_fts WHERE api_fts MATCH ? "
        )
        params: list[Any] = [fts_query]
        if source is not None:
            sql += "AND source LIKE ? "
            params.append(f"{source}%")
        sql += "ORDER BY bm25(api_fts) LIMIT ?"
        params.append(int(limit))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [
                SearchHit(
                    source=r["source"],
                    symbol=r["symbol"],
                    signature=r["signature"],
                    summary=r["summary"],
                    snippet=r["snip"],
                )
                for r in rows
            ]

    def get_mapdl_command(self, name: str) -> dict[str, Any] | None:
        """Look up an exact MAPDL command (e.g., 'NSEL', '/PREP7') or method name."""
        raw = name.strip()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM mapdl_commands
                WHERE lower(method_name) = lower(?) OR upper(apdl_command) = upper(?)
                LIMIT 1
                """,
                (raw, raw),
            ).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["positional_params"] = json.loads(data.pop("positional_params_json"))
            return data

    def get_mechanical_class_members(self, class_name: str) -> list[dict[str, Any]]:
        """List all indexed methods, properties, and enum members for a Mechanical class."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT module, class_name, member_name, member_kind, signature, return_type, summary
                FROM mechanical_symbols
                WHERE class_name = ? AND member_name != ''
                ORDER BY member_kind, member_name
                """,
                (class_name,),
            ).fetchall()
            return [dict(r) for r in rows]

    def has_mechanical_member(self, class_name: str, member_name: str) -> bool:
        """Return True if ``class_name.member_name`` exists in the indexed Mechanical stubs."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM mechanical_symbols
                WHERE class_name = ? AND member_name = ?
                LIMIT 1
                """,
                (class_name, member_name),
            ).fetchone()
            return row is not None

    def add_custom_note(
        self,
        category: str,
        title: str,
        content: str,
        tags: str = "",
    ) -> int:
        """Persist an internal ANSYS rule/workaround note into the SQLite DB and FTS index."""
        summary = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO custom_notes (category, title, content, tags) VALUES (?, ?, ?, ?)",
                (category, title, content, tags),
            )
            note_id = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO api_fts (source, symbol, signature, summary, content) VALUES (?, ?, ?, ?, ?)",
                (f"custom:{category}", title, tags, summary, content),
            )
            conn.commit()
            return note_id

    def format_context_for_llm(
        self,
        query: str,
        *,
        source: str | None = None,
        limit: int = 5,
    ) -> str:
        """Format top FTS5 matches as compact grounding context for offline Ollama prompts."""
        hits = self.search(query, source=source, limit=limit)
        if not hits:
            return f"No ANSYS reference entries found for query: {query!r}"
        lines = [f"ANSYS Reference Matches for {query!r}:"]
        for i, h in enumerate(hits, start=1):
            sig = f" {h.signature}" if h.signature else ""
            lines.append(f"{i}. [{h.source}] {h.symbol}{sig} — {h.summary}")
        return "\n".join(lines)
