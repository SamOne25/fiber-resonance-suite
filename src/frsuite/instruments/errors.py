"""Error of an instrument action."""

from __future__ import annotations

from frsuite.core.model import Quantity

__all__ = ["InstrumentError"]


class InstrumentError(RuntimeError):
    """An action failed; ``kind`` says how (see :mod:`~frsuite.instruments.instrument`)."""

    def __init__(
        self,
        kind: str,
        action: str,
        message: str,
        command: str | None = None,
        actual: Quantity | None = None,
    ) -> None:
        """Create the error (``actual``: value in effect for ``verify_failed``)."""
        self.kind = kind
        self.action = action
        self.command = command
        self.actual = actual
        super().__init__(f"{action}: {message}" + (f" (command: {command})" if command else ""))
