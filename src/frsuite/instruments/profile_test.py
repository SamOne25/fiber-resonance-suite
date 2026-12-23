"""Short test of a device profile with the instrument.

:func:`plan_tests` turns a profile into a list of tests:

* **read**: every query with an answer that changes nothing,
* **write**: every ``set_`` action with a read-back. The present value is read and sent again, so
  the setup stays as it is,
* **measure**: one sweep (OSA) or one waveform (oscilloscope),
* **skip**: everything else, with the reason. The generator output is never switched.

:func:`run_test` runs one test and never raises.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from frsuite.core.model import Quantity
from frsuite.instruments.ai_profile import CommandInfo
from frsuite.instruments.errors import InstrumentError
from frsuite.instruments.instrument import Instrument
from frsuite.instruments.procedures import osa_sweep, read_scope
from frsuite.instruments.profile import DeviceProfile
from frsuite.instruments.transport import TransportError

__all__ = ["ProfileTest", "TestResult", "plan_tests", "results_text", "run_test"]

_BY_HAND = "changes the state of the instrument: test it by hand in the SCPI console"
_MEASURE = {
    "osa": ("start_single_sweep", "wait_complete", "read_axis", "read_trace", "clear_status"),
    "scope": (
        "select_channel",
        "read_curve",
        "read_y_multiplier",
        "read_y_zero",
        "read_y_offset",
        "read_x_increment",
    ),
}
_STATUS = ("read_error", "read_event_status")
"""Queries that clear what they read; the other tests use them."""


@dataclass(frozen=True)
class ProfileTest:
    """One test; ``kind`` is ``read``, ``write``, ``measure`` or ``skip``."""

    action: str
    kind: str
    command: str
    reason: str = ""
    channel: str | None = None


@dataclass(frozen=True)
class TestResult:
    """Result of one test; ``ok`` is ``None`` for skipped tests."""

    __test__ = False  # not a pytest class

    test: ProfileTest
    ok: bool | None
    text: str


def plan_tests(
    profile: DeviceProfile, commands: list[CommandInfo] | None = None
) -> list[ProfileTest]:
    """Tests for a profile, reading first.

    Args:
        profile: The profile.
        commands: Commands with remarks from the review; commands with a remark are skipped.
    """
    remarks = {c.where: c.remark for c in commands or [] if c.remark}
    measure = _MEASURE.get(profile.role, ())
    reads, writes, skips = [], [], []
    for name, act in profile.actions.items():
        command = act.write if act.write is not None else str(act.query)
        channel = "CH1" if "{channel}" in command else None

        def test(kind: str, reason: str = "") -> ProfileTest:
            return ProfileTest(name, kind, command, reason, channel)  # noqa: B023 - used at once

        if name in remarks:
            skips.append(test("skip", f"{remarks[name]}: test it by hand"))
        elif name in measure:
            continue
        elif act.query is not None:
            if act.value is not None:
                skips.append(test("skip", "needs a value"))
            else:
                reads.append(test("read"))
        elif name == "set_output":
            skips.append(test("skip", "the output is never switched automatically"))
        elif name.startswith("set_") and act.readback and act.value is not None:
            writes.append(test("write"))
        elif name.startswith("set_"):
            skips.append(test("skip", "no read-back: the present value is not known"))
        else:
            skips.append(test("skip", _BY_HAND))
    out = [*reads, *writes]
    if profile.role in _MEASURE:
        what = "one sweep" if profile.role == "osa" else "one waveform of CH1"
        risky = [a for a in measure if a in remarks]
        kind = "skip" if risky else "measure"
        used = ", ".join(a for a in measure if profile.has(a))
        out.append(
            ProfileTest(what, kind, used, f"{risky[0]}: {remarks[risky[0]]}" if risky else "")
        )
    return out + skips


def run_test(inst: Instrument, test: ProfileTest) -> TestResult:
    """Run one test with a connected instrument (never raises)."""
    if test.kind == "skip":
        return TestResult(test, None, test.reason)
    started = time.monotonic()
    try:
        if test.kind == "read":
            text = _read(inst, test)
        elif test.kind == "write":
            text = _write(inst, test)
        else:
            text = _measure(inst)
    except (InstrumentError, TransportError) as exc:
        text = str(exc)
        if isinstance(exc, InstrumentError) and exc.kind == "limit":  # not a mistake of the profile
            return TestResult(test, None, f"stopped by your generator limits: {text}")
        if test.kind == "read" and test.action not in _STATUS:
            problem = inst.reported_error()
            text += f" - the instrument reports: {problem}" if problem else ""
        return TestResult(test, False, text)
    except Exception as exc:  # a wrong profile can fail in any way
        return TestResult(test, False, f"{type(exc).__name__}: {exc}")
    return TestResult(test, True, f"{text} ({time.monotonic() - started:.1f} s)")


def _shown(value: object, unit: str) -> str:
    if isinstance(value, np.ndarray):
        return f"{value.size} values"
    if isinstance(value, float):
        value = f"{value:.10g}"
    return f"{value} {unit}".strip()[:200]


def _read(inst: Instrument, test: ProfileTest) -> str:
    value = inst.run(test.action, channel=test.channel)
    if isinstance(value, str) and not value.strip():
        raise InstrumentError("parse_error", test.action, "the answer is empty", test.command)
    return _shown(value, inst.action(test.action).unit)


def _write(inst: Instrument, test: ProfileTest) -> str:
    """Send the present value again."""
    act = inst.action(test.action)
    assert act.readback is not None
    present = inst.get(act.readback, channel=test.channel)
    unit = present.unit or None
    back: Quantity = inst.set(test.action, present.value, unit, channel=test.channel)
    problem = inst.reported_error()
    if problem is not None:
        raise InstrumentError(
            "rejected", test.action, f"not accepted by the instrument ({problem})", test.command
        )
    return f"{_shown(present.value, present.unit)} sent, {_shown(back.value, back.unit)} read back"


def _measure(inst: Instrument) -> str:
    if inst.profile.role == "osa":
        table = osa_sweep(inst)
        x, y = table[:, 0], table[:, 1]
        return f"{x.size} points, {x[0]:.6g} to {x[-1]:.6g} nm, {y.min():.4g} to {y.max():.4g} dBm"
    trace = read_scope(inst, ["CH1"])[0]["CH1"]
    t, v = trace.time_s, trace.volts
    if t.size == 0:
        raise InstrumentError("parse_error", "read_curve", "empty waveform")
    span = (t[-1] - t[0]) * 1e9
    return f"{t.size} points, {span:.4g} ns, {v.min():.4g} to {v.max():.4g} V"


def results_text(results: list[TestResult]) -> str:
    """Results as text for the AI (what has to be corrected first) or for a report."""
    failed = [r for r in results if r.ok is False]
    lines = []
    if failed:
        lines.append(
            "I tested the profile with the instrument. These actions failed. Please correct them "
            "with the manual and answer with the complete YAML file:"
        )
        lines += [f"- {r.test.action} ({r.test.command}): {r.text}" for r in failed]
        lines.append("")
    passed = [r.test.action for r in results if r.ok]
    skipped = [r.test.action for r in results if r.ok is None]
    lines.append("Worked: " + (", ".join(passed) or "nothing"))
    if skipped:
        lines.append("Not tested: " + ", ".join(skipped))
    return "\n".join(lines)
