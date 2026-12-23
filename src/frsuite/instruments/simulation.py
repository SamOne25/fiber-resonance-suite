"""Simulated instruments for the demo mode and the tests (demo mode level 1).

The simulators work on the SCPI level: they receive exactly the command strings of the shipped
profiles (Anritsu MS9740A, Keysight 33500B, Tektronix DPO7354) and answer like the real
instruments. All three share one :class:`SimLab`, a small physical model of the setup:

* Fiber Bragg gratings with Bragg wavelength λ_B and fundamental frequency f₀ (from their
  distance). A grating lases when the generator frequency is close to a harmonic m·f₀:
  resonance = 1 / (1 + ((f − m·f₀)/δf)²) with δf = 1.5·10⁻⁵ · f (Lorentzian).
* Gain grows linearly above a threshold supply voltage (default 10 V, set by hand).
* OSA: broad ASE hump plus a Gaussian laser line per grating (true width 20 pm, broadened by
  the resolution bandwidth), 2 % noise, values below −120 dBm are returned as −120 dBm.
* Scope: CH2 electrical pulse (generator pulse width), CH3 optical pulse 30 ns later
  (amplitude ∝ lasing strength), CH1/CH4 noise; digitised with 2 bytes like the DPO7354.

Fault injection for tests: ``unsupported`` (command prefixes answered with an error) and
``timeouts`` (command prefixes that time out) and ``ignored`` (command prefixes the instrument
silently ignores like a real one: only ``*ESR?`` and the error queue show it).
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import ClassVar

import numpy as np
import numpy.typing as npt

from frsuite.instruments.transport import TransportError, TransportTimeoutError

__all__ = ["SimGenerator", "SimLab", "SimOSA", "SimScope", "SimulatedGrating"]

FloatArray = npt.NDArray[np.float64]
_CMD_RE = re.compile(r"^\s*([*A-Za-z0-9:]+?)(\?)?(?:\s+(.*))?\s*$")


@dataclass
class SimulatedGrating:
    """One grating of the simulated setup."""

    wavelength_nm: float
    f0_hz: float
    strength: float = 1.0


@dataclass
class SimLab:
    """Shared state of the simulated setup.

    Attributes:
        gratings: Simulated gratings.
        frequency_hz: Generator frequency.
        pulse_width_s: Generator pulse width.
        amplitude_v: Generator amplitude (Vpp).
        offset_v: Generator offset.
        output_on: Generator output.
        burst_on: Burst mode (only stored, the simulated light does not depend on it).
        burst_cycles: Pulses per burst.
        burst_period_s: Time from burst to burst.
        supply_voltage_v: Voltage of the manual power supply (set by hand in the demo).
        threshold_v: Lasing threshold voltage.
        speed: Factor for simulated sweep times (0 = instant, used in tests; 1 = realistic).
        seed: Random seed (reproducible demo data).
    """

    gratings: list[SimulatedGrating] = field(
        default_factory=lambda: [
            SimulatedGrating(1545.2, 2000.10, 0.8),
            SimulatedGrating(1550.1, 2000.32, 1.0),
            SimulatedGrating(1555.0, 2000.54, 0.6),
        ]
    )
    frequency_hz: float = 200032.0
    pulse_width_s: float = 45e-9
    amplitude_v: float = 2.0
    offset_v: float = 1.0
    output_on: bool = True
    burst_on: bool = False
    burst_cycles: int = 1
    burst_period_s: float = 10e-3
    supply_voltage_v: float = 16.0
    threshold_v: float = 10.0
    speed: float = 0.0
    seed: int = 0
    rng: np.random.Generator = field(init=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)

    def resonance(self, grating: SimulatedGrating) -> float:
        """Lorentzian resonance of a grating at the current generator frequency (0…1)."""
        f = self.frequency_hz
        if f <= 0 or not self.output_on:
            return 0.0
        m = max(1, round(f / grating.f0_hz))
        width = 1.5e-5 * f * self.pulse_width_s / 45e-9  # a longer pulse accepts more detuning
        return 1.0 / (1.0 + ((f - m * grating.f0_hz) / width) ** 2)

    def gain(self) -> float:
        """Relative gain above the threshold voltage."""
        return max(0.0, (self.supply_voltage_v - self.threshold_v) / self.threshold_v)

    def lasing(self) -> list[float]:
        """Lasing strength of every grating (0 = off)."""
        g = self.gain()
        return [gr.strength * g * self.resonance(gr) for gr in self.gratings]


class _SimDevice:
    """Base class: command parsing and fault injection."""

    idn = "FRSUITE,SIMULATOR,0,0"

    def __init__(self, lab: SimLab) -> None:
        self.lab = lab
        self.unsupported: set[str] = set()
        self.timeouts: set[str] = set()
        self.ignored: set[str] = set()
        self.esr = 0
        self.history: list[str] = []

    def _split(self, command: str) -> tuple[str, bool, str]:
        self.history.append(command)
        m = _CMD_RE.match(command)
        if m is None:
            raise TransportError(f'-102,"Syntax error" ({command!r})')
        head = m.group(1).upper()
        for prefix in self.timeouts:
            if head.startswith(prefix.upper()):
                raise TransportTimeoutError(f"simulated timeout for {command!r}")
        for prefix in self.unsupported:
            if head.startswith(prefix.upper()):
                raise TransportError(f'-113,"Undefined header" ({command!r})')
        return head, bool(m.group(2)), (m.group(3) or "").strip()

    def write(self, command: str) -> None:
        for part in command.split(";:"):  # several commands in one message
            head, is_query, arg = self._split(part)
            if is_query:
                raise TransportError(f'-410,"Query interrupted" ({command!r} sent as write)')
            if any(head.startswith(p.upper()) for p in self.ignored):
                self.esr |= 32
                continue
            self._write(head, arg)

    def query(self, command: str) -> str:
        head, is_query, arg = self._split(command)
        if not is_query:
            raise TransportTimeoutError(f"no answer to {command!r} (not a query)")
        if head == "*ESR":
            status, self.esr = self.esr, 0
            return str(status)
        return self._query(head, arg)

    def query_binary(self, command: str, datatype: str) -> FloatArray:
        raise TransportError(f'-113,"Undefined header" ({command!r})')

    def _write(self, head: str, arg: str) -> None:
        raise TransportError(f'-113,"Undefined header" ({head})')

    def _query(self, head: str, arg: str) -> str:
        if head == "*IDN":
            return self.idn
        raise TransportError(f'-113,"Undefined header" ({head}?)')


def _number(arg: str) -> float:
    try:
        return float(arg)
    except ValueError as exc:
        raise TransportError(f'-104,"Data type error" ({arg!r})') from exc


class SimOSA(_SimDevice):
    """Simulated Anritsu MS9740A."""

    idn = "ANRITSU,MS9740A,6200000000,1.00.00"
    _VBW: ClassVar[dict[str, float]] = {
        "1MHZ": 1e6,
        "100KHZ": 1e5,
        "10KHZ": 1e4,
        "1KHZ": 1e3,
        "100HZ": 100.0,
        "10HZ": 10.0,
    }
    _RES = (1.0, 0.5, 0.2, 0.1, 0.07, 0.05, 0.03)
    _MPT = (51, 101, 201, 251, 501, 1001, 2001, 5001, 10001, 20001, 50001)

    def __init__(self, lab: SimLab) -> None:
        super().__init__(lab)
        self.center = 1550.0
        self.span = 2.0
        self.res = 0.1
        self.vbw = "1KHZ"
        self.points = 1001
        self.rlv = 0.0
        self.lofs = 0.0
        self.smt = "OFF"
        self.repeat = False
        self.trace: FloatArray | None = None

    def sweep_time_s(self) -> float:
        """Simulated duration of one sweep (about 1.5 s for 1001 points at 1 kHz)."""
        return float(self.points * 1.5e-3 * math.sqrt(1e3 / self._VBW[self.vbw]))

    def spectrum(self) -> tuple[FloatArray, FloatArray]:
        """Compute a trace for the current settings: (wavelength nm, power dBm)."""
        wl = np.linspace(self.center - self.span / 2, self.center + self.span / 2, self.points)
        ase = 10 ** ((-58.0 + self.lofs) / 10) * np.exp(-((wl - 1550.0) ** 2) / (2 * 15.0**2))
        mw = ase * max(self.lab.gain(), 0.05)
        width = math.sqrt(0.02**2 + self.res**2)
        sigma = width / (2 * math.sqrt(2 * math.log(2)))
        for g, s in zip(self.lab.gratings, self.lab.lasing(), strict=True):
            peak_mw = 10 ** ((-35.0 + self.lofs) / 10) * s
            mw = mw + peak_mw * np.exp(-((wl - g.wavelength_nm) ** 2) / (2 * sigma**2))
        mw = mw * (1 + 0.02 * self.lab.rng.standard_normal(wl.size))
        dbm = 10 * np.log10(np.clip(mw, 1e-30, None))
        return wl, np.maximum(dbm, -120.0)

    def _write(self, head: str, arg: str) -> None:
        if head == "*CLS":
            return
        if head == "CNT":
            self.center = _number(arg)
        elif head == "SPN":
            self.span = _number(arg)
        elif head == "RES":
            value = _number(arg)
            if not any(math.isclose(value, r) for r in self._RES):
                raise TransportError(f'-222,"Data out of range" ({arg})')
            self.res = value
        elif head == "VBW":
            if arg.upper() not in self._VBW:
                raise TransportError(f'-224,"Illegal parameter value" ({arg})')
            self.vbw = arg.upper()
        elif head == "MPT":
            value = int(_number(arg))
            if value not in self._MPT:
                raise TransportError(f'-222,"Data out of range" ({arg})')
            self.points = value
        elif head == "RLV":
            self.rlv = _number(arg)
        elif head == "LOFS":
            self.lofs = _number(arg)
        elif head == "SMT":
            self.smt = arg.upper()
        elif head == "SSI":
            self.repeat = False
            if self.lab.speed > 0:
                time.sleep(self.sweep_time_s() * self.lab.speed)
            self.trace = self.spectrum()[1]
        elif head == "SRT":
            self.repeat = True
        elif head == "SST":
            self.repeat = False
        else:
            super()._write(head, arg)

    def _query(self, head: str, arg: str) -> str:
        values = {
            "CNT": f"{self.center:.3f}",
            "SPN": f"{self.span:.1f}",
            "RES": f"{self.res:.2f}",
            "VBW": self.vbw,
            "MPT": str(self.points),
            "RLV": f"{self.rlv:.1f}",
            "LOFS": f"{self.lofs:.2f}",
            "SMT": self.smt,
            "*OPC": "1",
            "ERR": "0",
        }
        if head in values:
            return values[head]
        if head == "DCA":
            return (
                f"{self.center - self.span / 2:.3f},{self.center + self.span / 2:.3f},{self.points}"
            )
        if head == "DMA":
            trace = self.spectrum()[1] if self.repeat or self.trace is None else self.trace
            return "\r\n".join(f"{v:.2f}" for v in trace)
        return super()._query(head, arg)


class SimGenerator(_SimDevice):
    """Simulated Keysight 33500B (channel 1)."""

    idn = "Agilent Technologies,33522B,MY00000000,3.05-1.19-2.00-52-00"

    def _write(self, head: str, arg: str) -> None:
        lab = self.lab
        if head == "SOUR1:FREQ":
            lab.frequency_hz = round(_number(arg), 6)
        elif head == "SOUR1:PULS:WIDT":
            lab.pulse_width_s = _number(arg)
        elif head == "SOUR1:VOLT":
            lab.amplitude_v = _number(arg)
        elif head == "SOUR1:VOLT:OFFS":
            lab.offset_v = _number(arg)
        elif head == "SOUR1:BURS:NCYC":
            lab.burst_cycles = round(_number(arg))
        elif head == "SOUR1:BURS:INT:PER":
            lab.burst_period_s = _number(arg)
        elif head == "SOUR1:BURS:STAT":
            lab.burst_on = arg.upper() in ("ON", "1")
        elif head in ("SOUR1:BURS:MODE", "TRIG1:SOUR"):
            pass  # only the internally triggered mode is simulated
        elif head == "OUTP1":
            lab.output_on = arg.upper() in ("ON", "1")
        else:
            super()._write(head, arg)

    def _query(self, head: str, arg: str) -> str:
        lab = self.lab
        values = {
            "SOUR1:FREQ": lab.frequency_hz,
            "SOUR1:PULS:WIDT": lab.pulse_width_s,
            "SOUR1:VOLT": lab.amplitude_v,
            "SOUR1:VOLT:OFFS": lab.offset_v,
            "SOUR1:BURS:NCYC": float(lab.burst_cycles),
            "SOUR1:BURS:INT:PER": lab.burst_period_s,
        }
        if head in values:
            return f"{values[head]:+.15E}"
        if head == "SOUR1:BURS:STAT":
            return "1" if lab.burst_on else "0"
        if head == "OUTP1":
            return "1" if lab.output_on else "0"
        if head == "SYST:ERR":
            return '+0,"No error"'
        return super()._query(head, arg)


class SimScope(_SimDevice):
    """Simulated Tektronix DPO7354 (2-byte transfer like the real instrument).

    Scales, offset, time base and acquisition state act on the waveform; the other settings
    are only stored. The time per division snaps to 1-2-4-10 steps like an instrument that
    does not accept every value.
    """

    idn = "TEKTRONIX,DPO7354,B000000,CF:91.1CT FV:6.0.0"
    LEVELS_PER_DIV = 6400.0

    def __init__(self, lab: SimLab) -> None:
        super().__init__(lab)
        self.record_length = 5000
        self.x_incr = 1e-10
        self.x_zero = -100e-9
        self.time_scale = 50e-9
        self.scales = {"CH1": 0.5, "CH2": 0.5, "CH3": 0.02, "CH4": 0.5}
        self.source = "CH1"
        self.encoding = "RPBINARY"
        self.start = 1
        self.stop = 5000
        self.running = True
        self.single = False
        self.offsets = dict.fromkeys(self.scales, 0.0)
        self.frozen: dict[str, FloatArray] = {}
        self.stored = {
            "HORIZONTAL:POSITION": "20",
            "TRIGGER:A:EDGE:SOURCE": "CH2",
            "TRIGGER:A:EDGE:SLOPE": "RISE",
            "TRIGGER:A:LEVEL": "8.0E-1",
            "TRIGGER:A:MODE": "AUTO",
            "ACQUIRE:MODE": "SAMPLE",
            "ACQUIRE:NUMAVG": "16",
        }
        for ch in self.scales:
            self.stored |= {
                f"SELECT:{ch}": "1",
                f"{ch}:POSITION": "0.0",
                f"{ch}:COUPLING": "DC",
            }

    def _freeze(self) -> None:
        self.frozen = {ch: self.waveform(ch) for ch in self.scales}
        self.running = False

    def _set_time_scale(self, value: float) -> None:
        if value <= 0:
            raise TransportError(f'-222,"Data out of range" ({value})')
        decade = 10.0 ** math.floor(math.log10(value) + 1e-9)
        step = min((1.0, 2.0, 4.0, 10.0), key=lambda s: abs(s * decade - value))
        if math.isclose(value, 5 * decade):  # 50 ns/div is the setting at the start
            step = 5.0
        self.time_scale = step * decade
        self.x_incr = self.time_scale * 10 / self.record_length
        self.x_zero = -0.2 * self.time_scale * 10

    def _yoff(self) -> float:
        return 32768.0 if self.encoding == "RPBINARY" else 0.0

    def _ymult(self) -> float:
        return self.scales[self.source] / self.LEVELS_PER_DIV

    def waveform(self, channel: str) -> FloatArray:
        """Voltage of a channel (V) on the time axis x_zero + i·x_incr."""
        t = self.x_zero + np.arange(self.record_length) * self.x_incr
        rng = self.lab.rng
        if channel == "CH2":
            pw = self.lab.pulse_width_s if self.lab.output_on else 0.0
            rise = 2e-9
            k = 2 / rise  # logistic edges via tanh (no overflow)
            on = 0.25 * (1 + np.tanh(k * t)) * (1 + np.tanh(-k * (t - pw)))
            return np.asarray(-0.45 + 2.15 * on + 0.005 * rng.standard_normal(t.size), dtype=float)
        if channel == "CH3":
            strength = max(self.lab.lasing(), default=0.0)
            fwhm = min(max(self.lab.pulse_width_s * 0.5, 5e-9), 25e-9)
            sigma = fwhm / 2.354820045
            pulse = 0.05 * strength * np.exp(-((t - 30e-9 - fwhm) ** 2) / (2 * sigma**2))
            return np.asarray(0.0016 + pulse + 0.001 * rng.standard_normal(t.size), dtype=float)
        return np.asarray(0.002 * rng.standard_normal(t.size), dtype=float)

    def _raw(self) -> FloatArray:
        trace = self.waveform(self.source) if self.running else self.frozen[self.source]
        v = trace[self.start - 1 : self.stop] - self.offsets[self.source]
        raw = np.round(v / self._ymult() + self._yoff())
        lo, hi = (0, 65535) if self.encoding == "RPBINARY" else (-32768, 32767)
        return np.clip(raw, lo, hi)

    def _write(self, head: str, arg: str) -> None:
        if head == "HEADER":
            return
        if head == "DATA:SOURCE":
            if arg.upper() not in self.scales:
                raise TransportError(f'-224,"Illegal parameter value" ({arg})')
            self.source = arg.upper()
        elif head == "DATA:ENC":
            self.encoding = arg.upper()
        elif head == "DATA:WIDTH":
            if int(_number(arg)) != 2:
                raise TransportError('-224,"Illegal parameter value" (only width 2 simulated)')
        elif head == "DATA:START":
            self.start = max(1, int(_number(arg)))
        elif head == "DATA:STOP":
            self.stop = min(self.record_length, int(_number(arg)))
        elif head == "ACQUIRE:STATE":
            if arg.upper() in ("RUN", "ON", "1"):
                self.running = True
                if self.single:
                    self._freeze()
            elif self.running:
                self._freeze()
        elif head == "ACQUIRE:STOPAFTER":
            self.single = arg.upper().startswith("SEQ")
        elif head == "HORIZONTAL:MODE:SCALE":
            self._set_time_scale(_number(arg))
        elif head == "TRIGGER" and arg.upper().startswith("FORC"):
            return
        elif m := re.fullmatch(r"(CH[1-4]):(SCALE|OFFSET)", head):
            target = self.scales if m.group(2) == "SCALE" else self.offsets
            target[m.group(1)] = _number(arg)
        elif head in self.stored:
            self.stored[head] = {"ON": "1", "OFF": "0"}.get(arg.upper(), arg.upper())
        else:
            super()._write(head, arg)

    def _query(self, head: str, arg: str) -> str:
        values = {
            "HORIZONTAL:RECORDLENGTH": str(self.record_length),
            "WFMPRE:YMULT": f"{self._ymult():.6E}",
            "WFMPRE:YZERO": f"{self.offsets[self.source]:.6E}",
            "WFMPRE:YOFF": f"{self._yoff():.6E}",
            "WFMPRE:XINCR": f"{self.x_incr:.6E}",
            "WFMPRE:XZERO": f"{self.x_zero + (self.start - 1) * self.x_incr:.6E}",
            "HORIZONTAL:MAIN:SCALE": f"{self.time_scale:.6E}",
            "HORIZONTAL:MODE:SCALE": f"{self.time_scale:.6E}",
            "ACQUIRE:STATE": "1" if self.running else "0",
            **self.stored,
            "ALLEV": '0,"No events to report"',
        }
        if head in values:
            return values[head]
        m = re.fullmatch(r"(CH[1-4]):(SCALE|OFFSET)", head)
        if m:
            source = self.scales if m.group(2) == "SCALE" else self.offsets
            return f"{source[m.group(1)]:.6E}"
        if head == "CURVE":
            if self.encoding != "ASCII":
                raise TransportError('-410,"Query interrupted" (binary data, use a binary read)')
            return ",".join(str(int(v)) for v in self._raw())
        return super()._query(head, arg)

    def query_binary(self, command: str, datatype: str) -> FloatArray:
        """Answer ``CURVE?`` with raw 16-bit values (datatype ``H`` or ``h``)."""
        head, is_query, _ = self._split(command)
        if head != "CURVE" or not is_query:
            raise TransportError(f'-113,"Undefined header" ({command!r})')
        if self.encoding == "ASCII":
            raise TransportError('-410,"Query interrupted" (ASCII encoding selected)')
        raw = self._raw()
        if (datatype == "H") != (self.encoding == "RPBINARY"):
            # wrong signedness: reinterpret the 16-bit words like a real transfer would
            words = (raw.astype(np.int64) & 0xFFFF).astype(np.uint16)
            return np.asarray(words.view(np.int16) if datatype == "h" else words, dtype=float)
        return np.asarray(raw, dtype=float)
