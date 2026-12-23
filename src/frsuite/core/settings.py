"""Program settings (decision A7: JSON) with two levels (decision B1).

Every setting is declared once in :data:`DEFINITIONS` with its type, default, level
(``basic`` = "Settings", ``advanced`` = "Advanced settings"), group and help text. The GUI builds
its settings dialog from these definitions, so a new setting only needs one entry here.

Settings are stored in ``settings.json`` in the user configuration folder (see
:func:`config_dir`). Unknown keys in the file are kept (newer versions), invalid values fall
back to the default with a warning instead of stopping the program.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "DEFINITIONS",
    "SettingDef",
    "Settings",
    "adopt_old_config",
    "config_dir",
    "default_data_dir",
]

log = logging.getLogger(__name__)

SETTINGS_VERSION = 1


def config_dir() -> Path:
    """User configuration folder (settings, layouts, own profiles, logs).

    ``FRSUITE_CONFIG_DIR`` overrides the location (tests, portable installations).
    """
    env = os.environ.get("FRSUITE_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "Fiber Resonance Suite"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Fiber Resonance Suite"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "frsuite"


def adopt_old_config() -> Path | None:
    """Copy the configuration of the former *FBG Suite* once, if there is none yet.

    The old folder is not changed; its log files are not copied.

    Returns:
        The old folder if it was copied, otherwise ``None``.
    """
    new = config_dir()
    if os.environ.get("FRSUITE_CONFIG_DIR") or new.exists():
        return None
    old = new.with_name("fbgsuite" if new.name == "frsuite" else "FBG Suite")
    if not old.is_dir():
        return None
    try:
        shutil.copytree(old, new, ignore=shutil.ignore_patterns("logs"))
    except OSError as exc:
        log.warning("Settings of FBG Suite could not be copied completely: %s", exc)
    return old


def default_data_dir() -> Path:
    """Default base folder for measurements (decision D5: freely selectable).

    A folder that already exists from the former *FBG Suite* stays in use.
    """
    documents = Path.home() / "Documents"
    new = documents / "Fiber Resonance Suite" / "Measurements"
    old = documents / "FBG Suite" / "Measurements"
    return old if old.is_dir() and not new.exists() else new


@dataclass(frozen=True)
class SettingDef:
    """Declaration of one setting.

    Attributes:
        key: Dotted key, e.g. ``"export.decimal"``.
        label: Text in the settings dialog.
        kind: ``bool``, ``int``, ``float``, ``optional`` (number or ``None``), ``str``, ``choice``
            or ``path``.
        default: Default value.
        level: ``basic`` or ``advanced``.
        group: Group (box) in the settings dialog.
        help: Tooltip / explanation.
        choices: For ``choice``: (value, label) pairs.
        minimum: Lower limit for numbers.
        maximum: Upper limit for numbers.
        unit: Unit shown next to numbers.
        warn_when_off: For ``bool``: warning shown when the user switches it off.
    """

    key: str
    label: str
    kind: str
    default: Any
    level: str = "basic"
    group: str = "General"
    help: str = ""
    choices: tuple[tuple[Any, str], ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    unit: str = ""
    warn_when_off: str = ""

    def validate(self, value: Any) -> Any:
        """Return the value converted to the declared type.

        Raises:
            ValueError: If the value is not valid.
        """
        if self.kind == "bool":
            if isinstance(value, bool):
                return value
            raise ValueError(f"{self.key}: expected true/false, got {value!r}")
        if self.kind == "optional" and value is None:
            return None
        if self.kind in ("int", "float", "optional"):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"{self.key}: expected a number, got {value!r}")
            v: float | int = int(value) if self.kind == "int" else float(value)
            if self.minimum is not None and v < self.minimum:
                raise ValueError(f"{self.key}: {v} is below {self.minimum}")
            if self.maximum is not None and v > self.maximum:
                raise ValueError(f"{self.key}: {v} is above {self.maximum}")
            return v
        if self.kind == "choice":
            allowed = [c for c, _ in self.choices]
            if value not in allowed:
                raise ValueError(f"{self.key}: {value!r} is not one of {allowed}")
            return value
        if self.kind in ("str", "path"):
            if not isinstance(value, str):
                raise ValueError(f"{self.key}: expected text, got {value!r}")
            return value
        raise ValueError(f"{self.key}: unknown kind {self.kind}")


_CRASH_SAFE_WARNING = (
    "Without crash-safe saving a power failure or crash during a measurement loses all sweeps "
    "measured so far, and an interrupted measurement cannot be resumed."
)

DEFINITIONS: tuple[SettingDef, ...] = (
    # ---------------------------------------------------------------- basic
    SettingDef(
        "general.data_dir",
        "Base folder for measurements",
        "path",
        str(default_data_dir()),
        group="General",
        help="Measurements are saved as <base>/YYYYMMDD/<mode>/NNNN_<mode>_HHMMSS.",
    ),
    SettingDef(
        "general.note_before_save",
        "Ask for a note before saving",
        "bool",
        True,
        group="General",
        help="Shows a short note dialog before a measurement is saved (decision D6).",
    ),
    SettingDef(
        "general.start_choice",
        "At start",
        "choice",
        "ask",
        group="General",
        help="What 'frsuite' without an application opens. 'Ask' shows the start dialog "
        "(measurement, analysis or both; demo mode).",
        choices=(
            ("ask", "Ask (start dialog)"),
            ("suite", "Measurement and analysis"),
            ("measure", "Measurement only"),
            ("analyze", "Analysis only"),
        ),
    ),
    SettingDef(
        "general.theme",
        "Colour theme",
        "choice",
        "system",
        group="Appearance",
        choices=(("system", "Like the operating system"), ("light", "Light"), ("dark", "Dark")),
    ),
    SettingDef(
        "general.performance_mode",
        "Performance mode",
        "bool",
        False,
        group="Appearance",
        help="Reduces the load of the user interface (plot refresh, decimation, overlays, "
        "antialiasing). Measuring and saving are not affected.",
    ),
    SettingDef(
        "help.extended_tooltips",
        "Extended tooltips",
        "bool",
        True,
        group="Help",
        help="Tooltips also explain in detail what the program does: commands sent to the "
        "instruments, formulas, assumptions and limits. Short tooltips are always shown; "
        "holding Shift shows the extended text once. Also in the Help menu.",
    ),
    SettingDef(
        "analysis.group_index",
        "Group index n_g",
        "float",
        1.468,
        group="Analysis",
        minimum=1.0,
        maximum=2.0,
        help="Used for the length L = c0 / (k n_g f) (decision E8).",
    ),
    SettingDef(
        "analysis.resonator_type",
        "Resonator type",
        "choice",
        "linear",
        group="Analysis",
        choices=(
            ("linear", "Linear (round trip, k = 2)"),
            ("ring", "Ring (k = 1)"),
            ("single_pass", "Single pass (k = 1)"),
        ),
        help="Used for the length L = c0 / (k n_g f) (decision E7).",
    ),
    SettingDef(
        "measure.live_evaluation",
        "Live evaluation in the spectrum",
        "bool",
        True,
        group="Measurement",
        help="Peak fit, line width and baseline of every new sweep are drawn in the spectrum "
        "and shown in the tiles. Off in performance mode.",
    ),
    SettingDef(
        "measure.live_interval_s",
        "Minimum time between live sweeps",
        "float",
        0.2,
        group="Measurement",
        minimum=0.0,
        maximum=60.0,
        unit="s",
    ),
    SettingDef(
        "export.decimal",
        "Decimal separator in CSV exports",
        "choice",
        ",",
        group="Export",
        choices=((",", "Comma (1549,123) - German Excel"), (".", "Point (1549.123)")),
        help="The field separator is always a semicolon.",
    ),
    SettingDef(
        "export.metadata",
        "Metadata in raw data exports",
        "choice",
        "header",
        group="Export",
        choices=(
            ("header", "Above the data"),
            ("file", "Separate file (..._metadata.csv)"),
            ("none", "None"),
        ),
    ),
    SettingDef(
        "export.scope",
        "Export scope traces with the raw data",
        "bool",
        True,
        group="Export",
    ),
    SettingDef(
        "limits.max_frequency_hz",
        "Maximum frequency",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="Hz",
        help="The program refuses every higher generator frequency.",
    ),
    SettingDef(
        "limits.max_duty_percent",
        "Maximum duty cycle",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="%",
        help="Frequency times pulse width. Refused before anything is sent.",
    ),
    SettingDef(
        "limits.max_mean_current_ma",
        "Maximum mean current",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="mA",
        help="Peak current times duty cycle; needs supply voltage and series resistance.",
    ),
    SettingDef(
        "limits.max_peak_current_ma",
        "Warn above peak current",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="mA",
        help="Warning only: the generator does not set the peak current.",
    ),
    SettingDef(
        "limits.supply_voltage_v",
        "Supply voltage",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="V",
        help="For the computed current. A voltage entered for the measurement is used instead.",
    ),
    SettingDef(
        "limits.series_resistance_ohm",
        "Series resistance",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="ohm",
        help="Resistance that limits the current through the light source.",
    ),
    SettingDef(
        "limits.voltage_drop_v",
        "Voltage drop",
        "optional",
        None,
        group="Generator limits (empty = no limit)",
        minimum=0.0,
        unit="V",
        help="Voltage lost at the light source and the driver. Empty = 0 (highest current).",
    ),
    SettingDef(
        "simulation.folder",
        "Program folder",
        "path",
        "",
        group="Pulse simulation (separate program)",
        help="Folder that contains the package 'pulssim'. The button 'Pulse simulation' only "
        "appears when a folder is set. The simulation is not part of this program.",
    ),
    SettingDef(
        "simulation.environment",
        "Python environment",
        "path",
        "",
        group="Pulse simulation (separate program)",
        help="Folder of the environment the simulation is installed in, for example a conda "
        "environment. Empty = the environment of this program.",
    ),
    # ---------------------------------------------------------------- advanced
    SettingDef(
        "saving.crash_safe",
        "Crash-safe saving and resume",
        "bool",
        True,
        level="advanced",
        group="Saving",
        help="Every sweep is written to a journal folder before the next one starts "
        "(decision B10).",
        warn_when_off=_CRASH_SAFE_WARNING,
    ),
    SettingDef(
        "timing.settling_time_s",
        "Settling time after a frequency change",
        "float",
        0.2,
        level="advanced",
        group="Instrument timing",
        minimum=0.0,
        maximum=60.0,
        unit="s",
        help="Waiting time after the generator frequency changed (decisions B7, C2).",
    ),
    SettingDef(
        "timing.command_delay_s",
        "Delay between commands",
        "float",
        0.0,
        level="advanced",
        group="Instrument timing",
        minimum=0.0,
        maximum=10.0,
        unit="s",
    ),
    SettingDef(
        "timing.readback_delay_s",
        "Delay before read-back",
        "float",
        0.0,
        level="advanced",
        group="Instrument timing",
        minimum=0.0,
        maximum=10.0,
        unit="s",
    ),
    SettingDef(
        "instruments.visa_backend",
        "PyVISA backend",
        "choice",
        "",
        level="advanced",
        group="Instruments",
        choices=(("", "Default (NI-VISA / Keysight VISA)"), ("@py", "pyvisa-py (no driver)")),
    ),
    SettingDef(
        "instruments.generator_off_after_abort",
        "Switch the generator output off after an abort or error",
        "bool",
        False,
        level="advanced",
        group="Instruments",
        help="Decision C7.",
    ),
    SettingDef(
        "measure.scope_poll_s",
        "Refresh interval of the scope view outside measurements",
        "float",
        1.0,
        level="advanced",
        group="Instrument timing",
        minimum=0.2,
        maximum=60.0,
        unit="s",
    ),
    SettingDef(
        "analysis.detection_limit_dbm",
        "OSA detection limit",
        "float",
        -120.0,
        level="advanced",
        group="Analysis",
        unit="dBm",
        minimum=-200.0,
        maximum=0.0,
        help="Values at the limit are excluded from baseline, SNR and fits (decision E10).",
    ),
    SettingDef(
        "logging.max_file_mb",
        "Maximum size of a log file",
        "float",
        5.0,
        level="advanced",
        group="Logging",
        minimum=0.1,
        maximum=1000.0,
        unit="MB",
    ),
    SettingDef(
        "logging.backups",
        "Number of old log files kept",
        "int",
        5,
        level="advanced",
        group="Logging",
        minimum=0,
        maximum=100,
    ),
)

_BY_KEY = {d.key: d for d in DEFINITIONS}


@dataclass
class Settings:
    """Current settings with persistence.

    Attributes:
        path: JSON file the settings are read from and written to (``None`` = memory only).
        values: Values differing from the defaults are stored; others come from the defaults.
        hidden_hints: Ids of hints the user disabled with "Don't show again" (decision B2).
        extra: Unknown keys from the file, kept unchanged.
    """

    path: Path | None = None
    values: dict[str, Any] = field(default_factory=dict)
    hidden_hints: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------ access
    @staticmethod
    def definition(key: str) -> SettingDef:
        """Declaration of a setting.

        Raises:
            KeyError: For an unknown key.
        """
        return _BY_KEY[key]

    def get(self, key: str) -> Any:
        """Current value of a setting (the default if not set)."""
        d = _BY_KEY[key]
        return self.values.get(key, d.default)

    def set(self, key: str, value: Any) -> None:
        """Change a setting (validated; a value equal to the default is not stored)."""
        d = _BY_KEY[key]
        v = d.validate(value)
        if v == d.default:
            self.values.pop(key, None)
        else:
            self.values[key] = v

    def reset(self, level: str | None = None) -> None:
        """Reset all settings (or those of one level) to the defaults."""
        if level is None:
            self.values.clear()
            return
        for key in [k for k in self.values if k in _BY_KEY and _BY_KEY[k].level == level]:
            del self.values[key]

    def __iter__(self) -> Iterator[tuple[SettingDef, Any]]:
        for d in DEFINITIONS:
            yield d, self.get(d.key)

    # ------------------------------------------------------------------ hints
    def hint_hidden(self, hint_id: str) -> bool:
        """True if the user chose "Don't show again" for this hint."""
        return hint_id in self.hidden_hints

    def hide_hint(self, hint_id: str, title: str) -> None:
        """Remember "Don't show again" for a hint (the title is shown in the settings)."""
        self.hidden_hints[hint_id] = title

    def show_hint_again(self, hint_id: str | None = None) -> None:
        """Re-enable one hint, or all hints when ``hint_id`` is ``None``."""
        if hint_id is None:
            self.hidden_hints.clear()
        else:
            self.hidden_hints.pop(hint_id, None)

    # ------------------------------------------------------------------ files
    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        """Read the settings file; a missing or damaged file gives the defaults."""
        path = path or (config_dir() / "settings.json")
        s = cls(path=path)
        if not path.exists():
            return s
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            s.warnings.append(f"Settings file cannot be read ({exc}); defaults are used.")
            return s
        if not isinstance(data, dict):
            s.warnings.append("Settings file has an unexpected structure; defaults are used.")
            return s
        for key, value in (data.get("values") or {}).items():
            if key not in _BY_KEY:
                s.extra[key] = value
                continue
            try:
                s.set(key, value)
            except ValueError as exc:
                s.warnings.append(f"{exc}; the default is used.")
        hints = data.get("hidden_hints") or {}
        if isinstance(hints, dict):
            s.hidden_hints = {str(k): str(v) for k, v in hints.items()}
        return s

    def save(self) -> None:
        """Write the settings file atomically (no-op without a path)."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": SETTINGS_VERSION,
            "values": {**self.extra, **self.values},
            "hidden_hints": self.hidden_hints,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
