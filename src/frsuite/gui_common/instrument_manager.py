"""Instrument manager: choose profile and address per role, connect, see units (B3/B4).

One row per role (OSA, generator, oscilloscope, manual power supply). Connecting runs in a
worker thread so the window never freezes. In demo mode all instruments share one simulated
setup (:class:`~frsuite.instruments.simulation.SimLab`). The choice is saved in
``instruments.json`` in the configuration folder.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip
from frsuite.gui_common.worker import run_async
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument
from frsuite.instruments.limits import GeneratorGuard, GeneratorLimits
from frsuite.instruments.profile import DeviceProfile, list_shipped_profiles, load_profile
from frsuite.instruments.simulation import SimLab

__all__ = ["ROLES", "InstrumentManager", "InstrumentPanel", "RoleConfig"]

log = logging.getLogger(__name__)

ROLES: dict[str, str] = {
    "osa": "Optical spectrum analyzer",
    "generator": "Function generator",
    "scope": "Oscilloscope",
    "manual": "Power supply (manual)",
}


@dataclass
class RoleConfig:
    """Configuration of one role."""

    profile: str = ""
    address: str = ""
    demo: bool = True
    instrument: Instrument | None = field(default=None, repr=False)
    status: str = "not connected"


class InstrumentManager(QObject):
    """Holds the instruments of the setup (no widgets; shared by panels and console)."""

    changed = Signal(str)
    """Emitted with the role when its state changed."""

    connection_failed = Signal(str, str)
    """``(role, error text)`` when an instrument could not be connected."""

    warning = Signal(str)
    """Text for the notification bar (e.g. a generator limit is exceeded after connecting)."""

    limits_changed = Signal()
    """The generator limits or the supply voltage used for them changed."""

    profiles_changed = Signal()
    """An own profile was added or read again."""

    def __init__(self, config_file: Path | None = None, parent: QObject | None = None) -> None:
        """Create the manager and read the saved configuration."""
        super().__init__(parent)
        self.config_file = config_file
        self.lab = SimLab()
        self.guard = GeneratorGuard()
        self.profiles: dict[str, DeviceProfile] = {}
        for pid in list_shipped_profiles():
            try:
                self.profiles[pid] = load_profile(pid)
            except (ValueError, OSError) as exc:  # a broken shipped profile must not stop us
                log.error("Shipped profile %s cannot be loaded: %s", pid, exc)
        if config_file is not None:
            for path in sorted((config_file.parent / "profiles").glob("*.y*ml")):
                try:
                    self.profiles[str(path)] = load_profile(path)
                except (ValueError, OSError) as exc:
                    log.warning("Own profile %s cannot be loaded: %s", path, exc)
        self.roles: dict[str, RoleConfig] = {r: RoleConfig() for r in ROLES}
        for role, cfg in self.roles.items():
            ids = self.profile_ids(role)
            cfg.profile = ids[0] if ids else ""
        self._load()

    # ------------------------------------------------------------------ profiles
    def profile_ids(self, role: str) -> list[str]:
        """Ids of the known profiles for a role."""
        return [pid for pid, p in self.profiles.items() if p.role == role]

    def add_profile_file(self, path: Path) -> str:
        """Register an own profile file; returns its id."""
        prof = load_profile(path)
        self.profiles[str(path)] = prof
        self.profiles_changed.emit()
        return str(path)

    def choose(self, role: str, profile: str, address: str, demo: bool) -> None:
        """Use a profile and address for a role (disconnects the instrument used before)."""
        self.disconnect_role(role)
        cfg = self.roles[role]
        cfg.profile, cfg.address, cfg.demo = profile, address, demo
        self.save()
        self.profiles_changed.emit()
        self.changed.emit(role)

    # ------------------------------------------------------------------ generator limits
    def set_limits(self, limits: GeneratorLimits) -> None:
        """Use new generator limits (also for a connected generator)."""
        self.guard.limits = limits
        self.limits_changed.emit()

    def set_supply_voltage(self, volts: float | None) -> None:
        """Supply voltage entered for the measurement (``None`` = the one of the limits)."""
        if volts != self.guard.supply_voltage_v:
            self.guard.supply_voltage_v = volts
            self.limits_changed.emit()

    # ------------------------------------------------------------------ connection
    def connect_role(self, role: str) -> None:
        """Connect the instrument of a role (in a worker thread)."""
        cfg = self.roles[role]
        if not cfg.profile:
            cfg.status = "no profile chosen"
            self.changed.emit(role)
            return
        self.disconnect_role(role)
        cfg.status = "connecting ..."
        self.changed.emit(role)
        profile = self.profiles.get(cfg.profile) or cfg.profile
        lab = self.lab if cfg.demo else None
        address = cfg.address or None

        guard = self.guard if role == "generator" else None

        def work() -> tuple[Instrument, list[str]]:
            inst = open_instrument(profile, address, lab=lab, log=_instrument_log, guard=guard)
            return inst, guard.problems(inst) if guard is not None else []

        def done(result: Any) -> None:
            inst, problems = result
            cfg.instrument = inst
            info = inst.info
            cfg.status = "connected" + (" (demo)" if cfg.demo else "")
            if info.idn_raw:
                cfg.status += f": {info.idn_raw}"
            log.info("%s connected: %s", ROLES[role], cfg.status)
            self.changed.emit(role)
            for text in problems:
                self.warning.emit(f"{ROLES[role]}: {text} (nothing was changed)")

        def failed(exc: BaseException, _tb: str) -> None:
            cfg.instrument = None
            cfg.status = f"error: {exc}"
            log.error("%s: connection failed: %s", ROLES[role], exc)
            self.changed.emit(role)
            self.connection_failed.emit(role, str(exc))

        run_async(work, done, failed)

    def disconnect_role(self, role: str) -> None:
        """Close the instrument of a role."""
        cfg = self.roles[role]
        if cfg.instrument is not None:
            try:
                cfg.instrument.close()
            except Exception as exc:  # closing must never fail the GUI
                log.warning("%s: closing failed: %s", ROLES[role], exc)
            cfg.instrument = None
            cfg.status = "not connected"
            self.changed.emit(role)

    def disconnect_all(self) -> None:
        """Close all instruments."""
        for role in self.roles:
            self.disconnect_role(role)

    def connected(self) -> dict[str, Instrument]:
        """Connected instruments by role."""
        return {r: c.instrument for r, c in self.roles.items() if c.instrument is not None}

    # ------------------------------------------------------------------ persistence
    def _load(self) -> None:
        if self.config_file is None or not self.config_file.exists():
            return
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("instruments.json cannot be read: %s", exc)
            return
        for role, entry in (data.get("roles") or {}).items():
            if role not in self.roles or not isinstance(entry, dict):
                continue
            cfg = self.roles[role]
            prof = str(entry.get("profile", cfg.profile))
            if prof not in self.profiles and Path(prof).suffix.lower() in (".yaml", ".yml"):
                try:
                    self.add_profile_file(Path(prof))
                except (ValueError, OSError) as exc:
                    log.warning("Own profile %s cannot be loaded: %s", prof, exc)
                    prof = cfg.profile
            cfg.profile = prof
            cfg.address = str(entry.get("address", ""))
            cfg.demo = bool(entry.get("demo", True))

    def save(self) -> None:
        """Write the configuration."""
        if self.config_file is None:
            return
        data = {
            "roles": {
                r: {"profile": c.profile, "address": c.address, "demo": c.demo}
                for r, c in self.roles.items()
            }
        }
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _instrument_log(level: str, source: str, message: str) -> None:
    lv = {"debug": logging.DEBUG, "warning": logging.WARNING, "error": logging.ERROR}.get(
        level, logging.INFO
    )
    logging.getLogger("frsuite.instruments").log(lv, "%s: %s", source, message)


class InstrumentPanel(QWidget):
    """Widget for the instrument manager."""

    new_requested = Signal()
    """The assistant for a new device profile should open."""

    def __init__(self, manager: InstrumentManager, parent: QWidget | None = None) -> None:
        """Create the panel."""
        super().__init__(parent)
        self.setObjectName("InstrumentPanel")
        self.manager = manager
        self.rows: dict[str, dict[str, Any]] = {}
        box = QGroupBox("Instruments of the setup")
        grid = QGridLayout(box)
        for col, text in enumerate(("Role", "Profile", "Address", "Demo", "", "Status")):
            grid.addWidget(QLabel(f"<b>{text}</b>"), 0, col)
        for i, (role, label) in enumerate(ROLES.items(), start=1):
            cfg = manager.roles[role]
            combo = QComboBox()
            addr = QLineEdit(cfg.address)
            addr.setPlaceholderText("IP address or VISA resource")
            addr.setMinimumWidth(170)
            addr.setEnabled(role != "manual")
            demo = QCheckBox()
            demo.setChecked(cfg.demo)
            set_tip(demo, "inst.demo")
            demo.setEnabled(role != "manual")
            btn = QPushButton("Connect")
            set_tip(combo, "inst.profile")
            set_tip(addr, "inst.address")
            set_tip(btn, "inst.connect")
            status = QLabel(cfg.status)
            status.setWordWrap(True)
            for col, w in enumerate((QLabel(label), combo, addr, demo, btn, status)):
                grid.addWidget(w, i, col)
            self.rows[role] = {
                "combo": combo,
                "addr": addr,
                "demo": demo,
                "btn": btn,
                "status": status,
            }
            self._fill_row(role)
            combo.currentIndexChanged.connect(lambda _i, r=role: self._edited(r))
            addr.editingFinished.connect(lambda r=role: self._edited(r))
            demo.toggled.connect(lambda _c, r=role: self._edited(r))
            btn.clicked.connect(lambda _c=False, r=role: self._toggle(r))
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(5, 2)

        all_row = QHBoxLayout()
        self.new_btn = QPushButton("New instrument (AI) ...")
        set_tip(self.new_btn, "inst.new")
        self.new_btn.clicked.connect(self.new_requested)
        all_row.addWidget(self.new_btn)
        connect_all = QPushButton("Connect all")
        disconnect_all = QPushButton("Disconnect all")
        set_tip(connect_all, "inst.connect_all")
        set_tip(disconnect_all, "inst.disconnect_all")
        connect_all.clicked.connect(self._connect_all)
        disconnect_all.clicked.connect(manager.disconnect_all)
        all_row.addStretch(1)
        all_row.addWidget(connect_all)
        all_row.addWidget(disconnect_all)

        self.units = QTableWidget(0, 4)
        self.units.setHorizontalHeaderLabels(["Action", "Kind", "Unit", "Command"])
        self.units.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.units.verticalHeader().setVisible(False)
        self.unit_role = QComboBox()
        for role, label in ROLES.items():
            self.unit_role.addItem(label, role)
        set_tip(self.unit_role, "inst.unit_role")
        self.unit_role.currentIndexChanged.connect(self._fill_units)
        ubox = QGroupBox("Units the instrument expects and returns (from the profile)")
        ul = QVBoxLayout(ubox)
        ul.addWidget(self.unit_role)
        ul.addWidget(self.units)

        lay = QVBoxLayout(self)
        lay.addWidget(box)
        lay.addLayout(all_row)
        lay.addWidget(ubox, 1)
        manager.changed.connect(self._update_role)
        manager.profiles_changed.connect(self._profiles_changed)
        self._fill_units()

    def _fill_row(self, role: str) -> None:
        """Show profile, address and demo of a role without sending edits back."""
        row, cfg = self.rows[role], self.manager.roles[role]
        combo = row["combo"]
        for w in (combo, row["addr"], row["demo"]):
            w.blockSignals(True)
        combo.clear()
        for pid in self.manager.profile_ids(role):
            own = Path(pid).suffix.lower() in (".yaml", ".yml")
            combo.addItem(self.manager.profiles[pid].label + (" (own)" if own else ""), pid)
        combo.setCurrentIndex(max(combo.findData(cfg.profile), 0))
        row["addr"].setText(cfg.address)
        row["demo"].setChecked(cfg.demo)
        for w in (combo, row["addr"], row["demo"]):
            w.blockSignals(False)

    def _profiles_changed(self) -> None:
        for role in ROLES:
            self._fill_row(role)
        self._fill_units()

    def _edited(self, role: str) -> None:
        row = self.rows[role]
        cfg = self.manager.roles[role]
        cfg.profile = str(row["combo"].currentData() or "")
        cfg.address = row["addr"].text().strip()
        cfg.demo = bool(row["demo"].isChecked())
        self.manager.save()
        if self.unit_role.currentData() == role:
            self._fill_units()

    def _toggle(self, role: str) -> None:
        if self.manager.roles[role].instrument is not None:
            self.manager.disconnect_role(role)
        else:
            self._edited(role)
            self.manager.connect_role(role)

    def _connect_all(self) -> None:
        for role in ROLES:
            if self.manager.roles[role].instrument is None:
                self._edited(role)
                self.manager.connect_role(role)

    def _update_role(self, role: str) -> None:
        cfg = self.manager.roles[role]
        row = self.rows[role]
        row["status"].setText(cfg.status)
        row["btn"].setText("Disconnect" if cfg.instrument is not None else "Connect")
        color = "#a00000" if cfg.status.startswith("error") else ""
        row["status"].setStyleSheet(f"color: {color};" if color else "")

    def _fill_units(self) -> None:
        role = str(self.unit_role.currentData())
        pid = self.manager.roles[role].profile
        prof = self.manager.profiles.get(pid)
        self.units.setRowCount(0)
        if prof is None:
            return
        for name, action in sorted(prof.actions.items()):
            r = self.units.rowCount()
            self.units.insertRow(r)
            kind = "set" if action.write else "query" if action.query else ""
            command = action.write or action.query or ""
            for c, text in enumerate((name, kind, action.unit or "-", command)):
                self.units.setItem(r, c, QTableWidgetItem(str(text)))
