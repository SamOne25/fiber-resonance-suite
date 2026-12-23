"""Transports: how command strings reach an instrument.

* :class:`VisaTransport` - real instruments through PyVISA (LAN, USB, GPIB).
* :class:`SimulatedTransport` - simulated instruments (demo mode and tests); the simulator
  receives exactly the same SCPI strings as a real instrument.
* :class:`NullTransport` - for manually operated devices without a connection.

All transports raise :class:`TransportTimeoutError` for timeouts and :class:`TransportError` for
every other communication problem, so the layers above do not depend on PyVISA.
"""

from __future__ import annotations

import contextlib
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

__all__ = [
    "NullTransport",
    "SimulatedTransport",
    "Transport",
    "TransportError",
    "TransportTimeoutError",
    "VisaTransport",
]


class TransportError(RuntimeError):
    """Communication with the instrument failed (error answer, closed connection ...)."""


class TransportTimeoutError(TransportError):
    """The instrument did not answer in time."""


class Transport(Protocol):
    """Minimal interface every transport implements."""

    def write(self, command: str) -> None:
        """Send a command without answer."""

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        """Send a command and return the text answer."""

    def query_binary(
        self, command: str, datatype: str, big_endian: bool, timeout_ms: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Send a command and return an IEEE 488.2 binary block as numbers."""

    def close(self) -> None:
        """Close the connection."""


class VisaTransport:
    """Transport through PyVISA.

    Args:
        resource: VISA resource string, e.g. ``TCPIP0::192.168.1.10::inst0::INSTR``.
        timeout_ms: Default timeout.
        read_termination: Optional read termination.
        write_termination: Optional write termination.
        backend: PyVISA backend (``""`` = default, ``"@py"`` = pyvisa-py).
    """

    def __init__(
        self,
        resource: str,
        timeout_ms: int = 10000,
        read_termination: str | None = None,
        write_termination: str | None = None,
        backend: str = "",
    ) -> None:
        """Open the connection."""
        try:
            import pyvisa
        except ImportError as exc:  # pragma: no cover - dependency missing
            raise ImportError(
                "Real instruments need 'pyvisa' (pip install fiber-resonance-suite[instruments])."
            ) from exc
        self._pyvisa = pyvisa
        try:
            self._rm = pyvisa.ResourceManager(backend)
            res: Any = self._rm.open_resource(resource, timeout=timeout_ms)
        except Exception as exc:
            raise TransportError(f"cannot open '{resource}': {exc}") from exc
        self._res: Any = res
        if read_termination is not None:
            self._res.read_termination = read_termination
        if write_termination is not None:
            self._res.write_termination = write_termination
        self.resource = resource
        self.default_timeout_ms = timeout_ms

    def _call(self, func: Any, *args: Any, timeout_ms: int | None = None, **kwargs: Any) -> Any:
        if timeout_ms is not None:
            self._res.timeout = timeout_ms
        try:
            return func(*args, **kwargs)
        except self._pyvisa.errors.VisaIOError as exc:
            if exc.error_code == self._pyvisa.constants.StatusCode.error_timeout:
                raise TransportTimeoutError(str(exc)) from exc
            raise TransportError(str(exc)) from exc
        except Exception as exc:
            raise TransportError(str(exc)) from exc
        finally:
            if timeout_ms is not None:
                self._res.timeout = self.default_timeout_ms

    def write(self, command: str) -> None:
        """Send a command without answer."""
        self._call(self._res.write, command)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        """Send a command and return the text answer."""
        return str(self._call(self._res.query, command, timeout_ms=timeout_ms))

    def query_binary(
        self, command: str, datatype: str, big_endian: bool, timeout_ms: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Send a command and return a binary block as numbers."""
        data = self._call(
            self._res.query_binary_values,
            command,
            datatype=datatype,
            is_big_endian=big_endian,
            timeout_ms=timeout_ms,
        )
        return np.asarray(data, dtype=float)

    def close(self) -> None:
        """Close the connection (errors are ignored)."""
        with contextlib.suppress(Exception):
            self._res.close()


class SimulatedTransport:
    """Transport to a simulated instrument (an object with ``write``/``query``/``query_binary``)."""

    def __init__(self, device: Any) -> None:
        """Wrap a simulated device from :mod:`frsuite.instruments.simulation`."""
        self.device = device
        self.closed = False

    def _check(self) -> None:
        if self.closed:
            raise TransportError("connection closed")

    def write(self, command: str) -> None:
        """Send a command without answer."""
        self._check()
        self.device.write(command)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        """Send a command and return the text answer."""
        self._check()
        return str(self.device.query(command))

    def query_binary(
        self, command: str, datatype: str, big_endian: bool, timeout_ms: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Send a command and return a binary block as numbers."""
        self._check()
        return np.asarray(self.device.query_binary(command, datatype), dtype=float)

    def close(self) -> None:
        """Close the connection."""
        self.closed = True


class NullTransport:
    """No connection (manually operated devices). Every command fails."""

    def write(self, command: str) -> None:
        """Always fails."""
        raise TransportError("manually operated device: no commands can be sent")

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        """Always fails."""
        raise TransportError("manually operated device: no commands can be sent")

    def query_binary(
        self, command: str, datatype: str, big_endian: bool, timeout_ms: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Always fails."""
        raise TransportError("manually operated device: no commands can be sent")

    def close(self) -> None:
        """Nothing to close."""
