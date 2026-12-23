"""Instrument layer: device profiles, transports, simulated instruments and procedures.

Instruments are not hard-coded. Each instrument is described by a device profile (YAML,
validated against a versioned JSON schema) that maps the actions the program needs to SCPI
commands; see ``docs/device_profiles.md``.

Modules:

* :mod:`~frsuite.instruments.profile` - load and validate profiles, role coverage.
* :mod:`~frsuite.instruments.roles` - the actions every role needs (OSA, generator, scope).
* :mod:`~frsuite.instruments.transport` - VISA, simulated and null transports.
* :mod:`~frsuite.instruments.instrument` - run actions, unit conversion, read-back checks.
* :mod:`~frsuite.instruments.simulation` - simulated setup for the demo mode and the tests.
* :mod:`~frsuite.instruments.procedures` - OSA sweep, scope read-out, settings.
* :mod:`~frsuite.instruments.factory` - :func:`open_instrument`.
* :mod:`~frsuite.instruments.console` - SCPI console.
"""

from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.profile import DeviceProfile, ProfileError, coverage, load_profile
from frsuite.instruments.simulation import SimLab

__all__ = [
    "DeviceProfile",
    "Instrument",
    "InstrumentError",
    "ProfileError",
    "SimLab",
    "coverage",
    "load_profile",
    "open_instrument",
]
