"""Shared pre-flight validation structures for MockMAPDL and MockMechanical."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ValidationReport:
    """Structured pre-flight audit report before deploying to offline ANSYS."""

    target: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def summary(self) -> str:
        status = "PASS" if self.is_valid else "FAIL"
        lines = [
            f"[{self.target}] Pre-flight Validation: {status} "
            f"(errors={len(self.errors)}, warnings={len(self.warnings)})"
        ]
        for err in self.errors:
            lines.append(f"  ERROR: {err}")
        for warn in self.warnings:
            lines.append(f"  WARN:  {warn}")
        return "\n".join(lines)
