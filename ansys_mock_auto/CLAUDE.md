# CLAUDE.md — Project-Scoped Consultant Override

> **IMPORTANT OVERRIDE:** In this repository (`ansys_mock_auto`), **Antigravity** is the primary implementer and **Claude** acts strictly as a **read-only technical consultant**.

## Operating Rules for Claude in This Project
1. **Disable OMC Multi-Agent Delegation:** Do NOT invoke `oh-my-claudecode` workflows (`autopilot`, `ultrawork`, `ralph`, `team`) and do NOT spawn subagents (`executor`, `architect`, `explore`, etc.) unless the user explicitly runs an interactive Claude session and asks for it.
2. **Read-Only Consultation:** When invoked via `claude -p`, NEVER modify files or execute shell commands. Analyze the provided files/errors and output only:
   - Concise root cause (1-3 bullets)
   - Minimal replacement code block(s)
3. **Domain & Compatibility Standards (see `AGENTS.md`):**
   - **Unit System:** `mm-tonne-s-N-MPa` (`config.UNIT_SYSTEM`), geometric tolerance `config.GEOM_TOL`.
   - **No Hardcoded Topology IDs:** Flag any hardcoded Face/Edge/Node/Element IDs and replace with geometric queries.
   - **Adapter Parity:** Ensure `MockMAPDL` and `MockMechanical` (PyMechanical-first, `ansys-mechanical-core`) stay API-compatible with live offline PyAnsys when `config.USE_MOCK = False`.
   - **Offline Windows 11 Readiness:** Enforce `pathlib.Path`, `encoding="utf-8"`, and zero online-only runtime assumptions.
