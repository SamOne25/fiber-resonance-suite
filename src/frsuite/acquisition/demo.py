"""Demo mode: all instruments simulated (decision F2)."""

from __future__ import annotations

from frsuite.acquisition.engine import InstrumentSet
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import LogCallback
from frsuite.instruments.profile import load_profile
from frsuite.instruments.simulation import SimLab

__all__ = ["demo_instruments"]


def demo_instruments(lab: SimLab | None = None, *, log: LogCallback | None = None) -> InstrumentSet:
    """Simulated OSA, generator, scope and manual power supply sharing one :class:`SimLab`.

    Manual supply voltages entered during a parameter scan change the simulated setup, so
    the lasing threshold can be explored like in the lab.
    """
    lab = lab or SimLab()

    def hook(key: str, value: float) -> None:
        if key == "supply_voltage":
            lab.supply_voltage_v = value

    return InstrumentSet(
        osa=open_instrument("anritsu-ms9740a", lab=lab, log=log),
        generator=open_instrument("keysight-33500b", lab=lab, log=log),
        scope=open_instrument("tektronix-dpo7354", lab=lab, log=log),
        manual=load_profile("manual-power-supply"),
        manual_hook=hook,
    )
