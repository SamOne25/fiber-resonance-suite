"""Processing log: records how a result was calculated ("how was this calculated").

Every analysis function returns a :class:`ProcessingLog` with the method, all parameters,
the intermediate values and warnings. The GUI shows it next to the result and exports
include it, so every number can be traced back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = ["ProcessingLog"]


@dataclass
class ProcessingLog:
    """How a result was obtained.

    Attributes:
        method: Name of the method, e.g. ``"gaussian fit (log-parabola)"``.
        formula: The formula used, as readable text.
        params: Parameters used (name → value).
        steps: Intermediate values as (name, value, unit).
        warnings: Limitations of this particular result.
    """

    method: str
    formula: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    steps: list[tuple[str, Any, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def step(self, name: str, value: Any, unit: str = "") -> None:
        """Record one intermediate value."""
        self.steps.append((name, value, unit))

    def warn(self, text: str) -> None:
        """Record a limitation of the result."""
        self.warnings.append(text)

    def to_dict(self) -> dict[str, Any]:
        """Convert to a JSON-compatible dictionary."""
        return {
            "method": self.method,
            "formula": self.formula,
            "params": dict(self.params),
            "steps": [{"name": n, "value": v, "unit": u} for n, v, u in self.steps],
            "warnings": list(self.warnings),
        }

    def to_text(self) -> str:
        """Readable multi-line description."""
        lines = [f"Method: {self.method}"]
        if self.formula:
            lines.append(f"Formula: {self.formula}")
        lines += [f"  {k} = {v}" for k, v in self.params.items()]
        lines += [f"  {n} = {v} {u}".rstrip() for n, v, u in self.steps]
        lines += [f"  warning: {w}" for w in self.warnings]
        return "\n".join(lines)
