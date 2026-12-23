"""Create instruments: real (VISA), simulated (demo mode) or manual (no connection)."""

from __future__ import annotations

from pathlib import Path

from frsuite.instruments.instrument import Instrument, LogCallback
from frsuite.instruments.limits import GeneratorGuard
from frsuite.instruments.profile import DeviceProfile, load_profile
from frsuite.instruments.simulation import SimGenerator, SimLab, SimOSA, SimScope
from frsuite.instruments.transport import (
    NullTransport,
    SimulatedTransport,
    Transport,
    VisaTransport,
)

__all__ = ["open_instrument", "simulated_device"]

_SIMULATORS: dict[str, type[SimOSA | SimGenerator | SimScope]] = {
    "osa": SimOSA,
    "generator": SimGenerator,
    "scope": SimScope,
}


def simulated_device(profile: DeviceProfile, lab: SimLab) -> SimOSA | SimGenerator | SimScope:
    """Return the simulator for the role of a profile.

    The simulators understand the commands of the shipped profiles. Own profiles with other
    commands get "Undefined header" errors in the demo mode, which is a useful test, too.
    """
    try:
        cls = _SIMULATORS[profile.role]
    except KeyError as exc:
        raise ValueError(f"no simulator for role '{profile.role}'") from exc
    return cls(lab)


def open_instrument(
    profile: DeviceProfile | str | Path,
    address: str | None = None,
    *,
    lab: SimLab | None = None,
    log: LogCallback | None = None,
    timing: dict[str, float] | None = None,
    backend: str = "",
    connect: bool = True,
    guard: GeneratorGuard | None = None,
) -> Instrument:
    """Open an instrument.

    Args:
        profile: Device profile, profile id or path to a profile file.
        address: IP address/host or full VISA resource string (real instruments).
        lab: Simulated setup; when given, the instrument is simulated (demo mode).
        log: Event log callback.
        timing: Timing overrides from the settings.
        backend: PyVISA backend (``""`` = default, ``"@py"`` = pyvisa-py).
        connect: Send the init commands and read ``*IDN?`` right away.
        guard: Limits of the function generator (ignored for other roles).

    Raises:
        ValueError: Real instrument without address.
        TransportError: The connection cannot be opened.
        InstrumentError: The identification fails.
    """
    prof = profile if isinstance(profile, DeviceProfile) else load_profile(profile)
    simulated = lab is not None
    transport: Transport
    if prof.role == "manual":
        transport = NullTransport()
    elif lab is not None:
        transport = SimulatedTransport(simulated_device(prof, lab))
        address = address or "SIMULATED"
    else:
        if not address:
            raise ValueError(f"{prof.label}: an address is required")
        conn = prof.connection
        transport = VisaTransport(
            prof.resource(address),
            timeout_ms=int(conn.get("timeout_ms", 10000)),
            read_termination=conn.get("read_termination"),
            write_termination=conn.get("write_termination"),
            backend=backend,
        )
    inst = Instrument(
        prof,
        transport,
        log=log,
        timing=timing,
        address=address,
        simulated=simulated,
        guard=guard,
    )
    if connect:
        inst.connect()
    return inst
