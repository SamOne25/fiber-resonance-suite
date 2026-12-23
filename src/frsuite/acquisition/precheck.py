"""Check plans against the generator limits before a measurement starts.

The limits are also checked before every single command (:mod:`frsuite.instruments.limits`). This
check only finds problems early: a scan that would exceed a limit after an hour does not start.
Values the plan does not set are unknown here and are checked while measuring.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from itertools import islice
from typing import Any

from frsuite.acquisition.plan import Plan
from frsuite.core.model import Quantity
from frsuite.core.units import UnitError, convert
from frsuite.instruments.limits import GeneratorLimits

__all__ = ["burst_problem", "check_plans"]

BURST_MARGIN_S = 1e-6
"""Time the generator needs between two bursts."""


def _number(value: Any, unit: str) -> float | None:
    """Setting (number, ``(number, unit)`` or quantity) in the base unit."""
    own = unit
    if isinstance(value, Quantity):
        value, own = value.value, value.unit or unit
    elif isinstance(value, tuple | list) and len(value) == 2:
        value, own = value
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return float(convert(float(value), own or unit, unit))
    except UnitError:
        return None


def burst_problem(generator: Mapping[str, Any]) -> str | None:
    """Why the burst settings do not fit together (``None`` = fine or burst mode not used)."""
    if generator.get("burst") in (None, 0, False, "off"):
        return None
    cycles = _number(generator.get("burst_cycles"), "")
    period = _number(generator.get("burst_period"), "s")
    if cycles is None or period is None:
        return "burst mode needs the number of pulses and the burst period"
    frequency = _number(generator.get("frequency"), "Hz")
    if frequency is not None and frequency > 0:
        length = cycles / frequency
        if length + BURST_MARGIN_S > period:
            return (
                f"{cycles:g} pulses at {frequency:.9g} Hz last {length * 1e3:.4g} ms and do not "
                f"fit into the burst period of {period * 1e3:.4g} ms"
            )
    return None


def check_plans(
    plans: Iterable[Plan], limits: GeneratorLimits, supply_v: float | None = None
) -> tuple[list[str], list[str]]:
    """Problems that prevent the start, and warnings.

    Args:
        plans: Plans in the order they run (the generator keeps its values between them).
        limits: Generator limits.
        supply_v: Supply voltage at the start, if known.
    """
    problems: list[str] = []
    warnings: list[str] = []

    def add(target: list[str], text: str | None) -> None:
        if text is not None and text not in target:
            target.append(text)

    generator: dict[str, Any] = {}
    add(warnings, limits.peak_warning(supply_v))
    for plan in plans:
        plan.reset()
        count = plan.planned_steps
        for step in islice(plan.steps(), 1 if count is None else count):
            values = step.settings.get("generator", {})
            generator.update({k: v for k, v in values.items() if v is not None})
            new_supply = _number(step.manual.get("supply_voltage"), "V")
            if new_supply is not None and new_supply != supply_v:
                supply_v = new_supply
                add(warnings, limits.peak_warning(supply_v))
            elif not values:
                continue
            if values:
                add(problems, burst_problem(generator))
            frequency = _number(generator.get("frequency"), "Hz")
            width = _number(generator.get("pulse_width"), "s")
            for text in limits.violations(frequency, width, supply_v):
                add(problems, f"step {step.index + 1}: {text}")
            if len(problems) >= 3:
                break
        plan.reset()
    return problems, warnings
