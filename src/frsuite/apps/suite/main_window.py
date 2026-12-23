"""Main window of Fiber Resonance Suite.

The shell (stage 5) provides theme, detachable panels with saved layouts, settings (two
levels), hints with "Don't show again", the notification bar, the log, the instrument manager,
the profile editor, the SCPI console and the data panel with both CSV exports. Stage 6 adds the
measurement tab with its panels (measurement settings, measurement modes, scope). Stage 7 adds
the analysis tab with the file browser and the analysis parameters as panels. The overview tab
shows all instruments together as tiles (OSA spectrum, scope, function generator), the
instrument control tab sets them (BETA).
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QByteArray, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from frsuite import __version__
from frsuite.apps.analyze.analysis_tab import AnalysisTab
from frsuite.apps.analyze.file_browser import FileBrowser
from frsuite.apps.analyze.params_panel import ParamsPanel
from frsuite.apps.measure.measure_tab import MeasurementTab
from frsuite.apps.suite.overview import OverviewTab
from frsuite.apps.suite.tour_pages import tour_pages
from frsuite.core.favorites import FavoriteStore
from frsuite.core.project import BETA_NOTICE, REPOSITORY_URL, device_feedback_text
from frsuite.core.settings import Settings, config_dir
from frsuite.gui_common.beta import ReportDialog
from frsuite.gui_common.console_panel import ConsolePanel
from frsuite.gui_common.data_panel import DataPanel
from frsuite.gui_common.docking import DockManager
from frsuite.gui_common.help_panel import HelpPanel
from frsuite.gui_common.hints import ask_safety, show_hint
from frsuite.gui_common.instrument_manager import ROLES, InstrumentManager, InstrumentPanel
from frsuite.gui_common.logs import LogPanel
from frsuite.gui_common.notifications import NotificationBar
from frsuite.gui_common.profile_editor import ProfileEditor
from frsuite.gui_common.profile_wizard import ProfileWizard
from frsuite.gui_common.settings_dialog import SettingsDialog
from frsuite.gui_common.simulation_starter import SimulationStarter
from frsuite.gui_common.theme import apply_theme
from frsuite.gui_common.tooltips import install_tooltips, set_tip
from frsuite.gui_common.tour import Tour
from frsuite.instruments.limits import GeneratorLimits
from frsuite.instruments.profile import used_before

__all__ = ["MainWindow"]

log = logging.getLogger(__name__)

TOUR_HINT = "startup.tour"
"""Id of the tour among the hidden hints (Settings → Hints shows it again)."""

DEMO_SPEED = 0.2
"""Simulated sweep time factor in the GUI demo (1 = as slow as the real OSA)."""

TITLES = {
    "suite": "Fiber Resonance Suite",
    "measure": "Fiber Resonance Suite - Measure",
    "analyze": "Fiber Resonance Suite - Analyze",
}

CONTEXT_HELP: dict[str, tuple[str, str, str]] = {
    "measure": ("user_guide.md", "Measuring", ""),
    "overview": ("user_guide.md", "Overview", ""),
    "control": ("user_guide.md", "Instrument control", ""),
    "View": ("user_guide.md", "View", "Analysing"),
    "Peak / line width": ("user_guide.md", "Peak / line width", "Analysing"),
    "FBG finder": ("user_guide.md", "FBG finder", "Analysing"),
    "Temperature / strain": ("user_guide.md", "Temperature / strain", "Analysing"),
    "Frequency scan": ("user_guide.md", "Frequency scan", "Analysing"),
    "FreqScan view": ("user_guide.md", "FreqScan view", "Analysing"),
    "Trend / threshold": ("user_guide.md", "Trend / threshold", "Analysing"),
    "Hop / A-B comparison": ("user_guide.md", "Hop / A-B comparison", "Analysing"),
    "Compare files": ("user_guide.md", "Compare files", "Analysing"),
}
"""Context help (F1): tab or analysis view → (document, heading, look below this heading)."""


class MainWindow(QMainWindow):
    """The application window.

    Args:
        settings: Program settings.
        app_name: ``suite``, ``measure`` or ``analyze`` (decides the panels shown first).
        demo: Start with all instruments in demo mode.
        only: Show only the part of ``app_name`` (``measure``: all tabs but the analysis,
            ``analyze``: analysis); ``False`` keeps all tabs and only chooses the first one.
        show_startup_hints: Show the start-up hints and the tour (off in tests).
    """

    def __init__(
        self,
        settings: Settings,
        app_name: str = "suite",
        demo: bool = False,
        show_startup_hints: bool = True,
        only: bool = False,
    ) -> None:
        """Create the window."""
        super().__init__()
        self.settings = settings
        self.app_name = app_name
        self._feedback_asked: set[str] = set()
        self.setWindowTitle(
            TITLES.get(app_name, "Fiber Resonance Suite") + (" (demo mode)" if demo else "")
        )
        self.resize(1400, 900)
        cfg = settings.path.parent if settings.path is not None else config_dir()

        # shared objects
        self.instruments = InstrumentManager(cfg / "instruments.json", self)
        self.instruments.lab.speed = DEMO_SPEED
        self.instruments.set_limits(GeneratorLimits.from_settings(settings))
        if demo:
            for rc in self.instruments.roles.values():
                rc.demo = True
        self.favorites = FavoriteStore(cfg / "favorites.json")

        # central area: notification bar + main tabs
        self.notifications = NotificationBar()
        self.measure = MeasurementTab(
            settings,
            self.instruments,
            self.favorites,
            cfg / "measure.json",
            open_console=self.open_console,
        )
        self.data_panel = DataPanel(settings)
        self.params_panel = ParamsPanel(cfg / "analysis.json")
        self.file_browser = FileBrowser(settings)
        self.analysis = AnalysisTab(settings, self.data_panel, self.params_panel)
        self.overview = OverviewTab(
            self.measure,
            lambda key: self.docks.show(key),
            lambda: self.tabs.setCurrentWidget(self.measure),
        )
        self.tabs = QTabWidget()
        self.tabs.addTab(self.overview, "Overview")
        self.tabs.addTab(self.measure, "Measurement")
        self.tabs.addTab(self.measure.instrument_control, "Instrument control")
        self.tabs.addTab(self.analysis, "Analysis")
        self.simulation = SimulationStarter(cfg / "logs" / "pulse_simulation.log", self)
        self.simulation_button = QPushButton("Pulse simulation")
        set_tip(self.simulation_button, "tools.simulation")
        self.simulation_button.clicked.connect(self.open_simulation)
        self.tour_button = QPushButton("Tour")
        set_tip(self.tour_button, "help.tour")
        self.tour_button.clicked.connect(self.start_tour)
        corner = QWidget()
        row = QHBoxLayout(corner)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.simulation_button)
        row.addWidget(self.tour_button)
        self.tabs.setCornerWidget(corner)
        if app_name == "analyze":
            self.tabs.setCurrentWidget(self.analysis)
        elif app_name == "measure":
            self.tabs.setCurrentWidget(self.measure)
        if only and app_name == "measure":
            self.tabs.setTabVisible(self.tabs.indexOf(self.analysis), False)
        elif only and app_name == "analyze":
            for tab in (self.overview, self.measure, self.measure.instrument_control):
                self.tabs.setTabVisible(self.tabs.indexOf(tab), False)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.notifications)
        cl.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        # panels
        self.instrument_panel = InstrumentPanel(self.instruments)
        self.console = ConsolePanel(self.instruments)
        self.profile_editor = ProfileEditor(cfg / "profiles")
        self.log_panel = LogPanel()
        self.help_panel = HelpPanel()
        self.docks = DockManager(self, cfg / "layouts.json")
        analyze = app_name == "analyze"
        measure = app_name == "measure"
        self.docks.add("data", "Data", self.data_panel, "left", visible=not measure)
        self.docks.add("files", "File browser", self.file_browser, "left", visible=not measure)
        self.docks.add(
            "analysis_params", "Analysis parameters", self.params_panel, "right", visible=analyze
        )
        self.docks.add(
            "instruments", "Instruments", self.instrument_panel, "right", visible=not analyze
        )
        self.docks.add("console", "SCPI console", self.console, "bottom", visible=False)
        self.docks.add("profiles", "Profile editor", self.profile_editor, "right", visible=False)
        self.docks.add("log", "Log", self.log_panel, "bottom", visible=True)
        self.docks.add("help", "Help", self.help_panel, "right", visible=False)
        self.docks.add(
            "measure_settings",
            "Measurement settings",
            self.measure.settings_widget,
            "left",
            visible=not analyze,
        )
        self.docks.add(
            "measure_modes", "Measurement modes", self.measure.modes, "right", visible=not analyze
        )
        self.docks.add("scope", "Scope", self.measure.scope, "right", visible=False)
        self.tabifyDockWidget(self.docks.docks["instruments"], self.docks.docks["measure_modes"])
        self.tabifyDockWidget(self.docks.docks["measure_modes"], self.docks.docks["scope"])
        self.tabifyDockWidget(
            self.docks.docks["measure_modes"], self.docks.docks["analysis_params"]
        )
        self.tabifyDockWidget(self.docks.docks["data"], self.docks.docks["files"])
        self.docks.docks["measure_modes"].raise_()
        self.docks.docks["data"].raise_()
        self.docks.remember_default()
        self.docks.restore_last()

        self.tooltip_filter = install_tooltips(
            _app(), lambda: bool(self.settings.get("help.extended_tooltips")), self
        )
        self._build_menus()
        self._show_simulation_button()
        self.statusBar().showMessage(
            f"Fiber Resonance Suite {__version__}" + ("  |  demo mode" if demo else "")
        )
        apply_theme(_app(), str(settings.get("general.theme")))
        for w in settings.warnings + self.favorites.warnings:
            self.notifications.notify(w, "warning")
        self.measure.message.connect(lambda level, text: self.notifications.notify(text, level))
        self.simulation.failed.connect(self._simulation_failed)
        self.measure.command_failed.connect(self._command_failed)
        self.measure.instrument_control.generator_read.connect(self.overview.show_generator)
        self.instruments.connection_failed.connect(self._connection_failed)
        self.instruments.warning.connect(lambda text: self.notifications.notify(text, "warning"))
        self.instruments.changed.connect(self._check_new_instrument)
        self.instrument_panel.new_requested.connect(self.new_instrument)
        self.profile_editor.saved.connect(self._profile_saved)
        self.measure.instrument_control.limits_requested.connect(
            lambda: self.open_settings(0, "limits.max_frequency_hz")
        )
        self.measure.instrument_control.feedback_requested.connect(self.instrument_feedback)
        self.measure.finished.connect(self._measurement_finished)
        self.measure.area_requested.connect(self._show_area)
        self.measure.scope.saved.connect(lambda path: self.data_panel.open_paths([path]))
        self.analysis.message.connect(lambda level, text: self.notifications.notify(text, level))
        self.analysis.help_requested.connect(self.show_help)
        self.file_browser.open_requested.connect(self._open_from_browser)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tour: Tour | None = None
        self._before_tour: tuple[QByteArray, int, int] | None = None
        self._tour_at_show = show_startup_hints and not settings.hint_hidden(TOUR_HINT)
        if show_startup_hints:
            self._startup_checks()
        log.info(
            "Fiber Resonance Suite %s started (%s%s)",
            __version__,
            app_name,
            ", demo" if demo else "",
        )

    # ------------------------------------------------------------------ menus
    def _build_menus(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&File")
        self._action(
            m_file,
            "&Open measurements ...",
            self.data_panel._ask_files,
            QKeySequence.StandardKey.Open,
        )
        self._action(m_file, "Open &folder ...", self.data_panel._ask_folder)
        m_file.addSeparator()
        self._action(m_file, "Export &raw data (CSV) ...", self.data_panel.export_raw_dialog)
        self._action(m_file, "Export r&esults (CSV) ...", self.data_panel.export_results_dialog)
        m_file.addSeparator()
        self._action(m_file, "&Quit", self.close, QKeySequence.StandardKey.Quit)

        m_view = mb.addMenu("&View")
        self.docks.fill_menu(m_view.addMenu("&Panels"))
        m_layouts = m_view.addMenu("&Layouts")
        self._action(m_layouts, "Save layout as ...", self._save_layout)
        self._layouts_menu = m_layouts.addMenu("Load layout")
        self._delete_menu = m_layouts.addMenu("Delete layout")
        self._action(m_layouts, "Reset layout", self.docks.reset)
        self._fill_layout_menus()
        m_view.addSeparator()
        self.perf_action = QAction("Performance mode", self, checkable=True)
        self.perf_action.setChecked(bool(self.settings.get("general.performance_mode")))
        self.perf_action.toggled.connect(self._set_performance)
        m_view.addAction(self.perf_action)

        m_meas = mb.addMenu("&Measurement")
        self._action(m_meas, "&Start", self.measure.start).setShortcut(QKeySequence("F5"))
        self._action(m_meas, "&Pause / resume", self.measure.pause_resume).setShortcut(
            QKeySequence("F6")
        )
        self._action(m_meas, "S&top", self.measure.stop).setShortcut(QKeySequence("F7"))
        m_meas.addSeparator()
        self._action(m_meas, "Measurement &settings", lambda: self.docks.show("measure_settings"))
        self._action(m_meas, "Measurement &modes", lambda: self.docks.show("measure_modes"))
        self._action(m_meas, "S&cope", lambda: self.docks.show("scope"))
        self._action(m_meas, "&Interrupted measurements ...", self.recover_dialog)

        m_ana = mb.addMenu("&Analysis")
        for k, page in enumerate(self.analysis.pages):
            self._action(m_ana, page.title, functools.partial(self.show_analysis_page, k))
        m_ana.addSeparator()
        self._action(m_ana, "Analysis &parameters", lambda: self.docks.show("analysis_params"))
        self._action(m_ana, "&File browser", lambda: self.docks.show("files"))
        self._action(m_ana, "Edit &notes ...", self.analysis.edit_notes)
        m_ana.addSeparator()
        self._action(
            m_ana, "Export r&esults with parameters ...", self.analysis.export_results_dialog
        )
        self._action(m_ana, "Export &figure (PNG/PDF) ...", self.analysis.export_figure_dialog)

        self._action(m_ana, "&Reports for a folder (PDF) ...", lambda: self.analysis.batch_dialog())

        m_tools = mb.addMenu("&Tools")
        self._action(m_tools, "&Instruments ...", lambda: self.docks.show("instruments"))
        self._action(m_tools, "&New instrument with AI ...", self.new_instrument)
        self._action(m_tools, "SCPI &console", lambda: self.docks.show("console"))
        self._action(m_tools, "&Profile editor", lambda: self.docks.show("profiles"))
        self._action(m_tools, "&Log", lambda: self.docks.show("log"))
        self.simulation_action = self._action(m_tools, "Pulse &simulation", self.open_simulation)

        m_set = mb.addMenu("&Settings")
        self._action(
            m_set,
            "&Settings ...",
            lambda: self.open_settings(0),
            QKeySequence.StandardKey.Preferences,
        )
        self._action(m_set, "&Advanced settings ...", lambda: self.open_settings(1))
        self._action(m_set, "&Hints ...", lambda: self.open_settings(2))

        m_help = mb.addMenu("&Help")
        self._action(m_help, "&Help for this view", self.context_help).setShortcut(
            QKeySequence(QKeySequence.StandardKey.HelpContents)
        )
        self._action(m_help, "Guided &tour", self.start_tour)
        self._action(m_help, "&User guide", lambda: self.show_help("user_guide.md"))
        self._action(m_help, "&Calculations", lambda: self.show_help("calculations.md"))
        self._action(m_help, "&Device profiles", lambda: self.show_help("device_profiles.md"))
        self._action(m_help, "Common &instruments", lambda: self.show_help("instruments.md"))
        self._action(m_help, "D&eveloper guide", lambda: self.show_help("developer_guide.md"))
        m_help.addSeparator()
        self.tips_action = QAction("&Extended tooltips", self, checkable=True)
        self.tips_action.setChecked(bool(self.settings.get("help.extended_tooltips")))
        self.tips_action.toggled.connect(self._set_extended_tips)
        m_help.addAction(self.tips_action)
        m_help.addSeparator()
        self._action(m_help, "&Report a problem ...", lambda: self.report_problem())
        self._action(m_help, "&About Fiber Resonance Suite", self._about)

    def _action(
        self,
        menu: QMenu,
        text: str,
        slot: Callable[[], object],
        shortcut: QKeySequence.StandardKey | None = None,
    ) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(shortcut)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _fill_layout_menus(self) -> None:
        self._layouts_menu.clear()
        self._delete_menu.clear()
        names = self.docks.layout_names()
        for name in names:
            self._action(self._layouts_menu, name, functools.partial(self.docks.load_layout, name))
            self._action(self._delete_menu, name, functools.partial(self._delete_layout, name))
        self._layouts_menu.setEnabled(bool(names))
        self._delete_menu.setEnabled(bool(names))

    def _save_layout(self) -> None:
        name, ok = QInputDialog.getText(self, "Save layout", "Name of the layout:")
        if ok and name.strip():
            self.docks.save_layout(name.strip())
            self._fill_layout_menus()

    def _delete_layout(self, name: str) -> None:
        self.docks.delete_layout(name)
        self._fill_layout_menus()

    # ------------------------------------------------------------------ actions
    def open_settings(self, page: int = 0, key: str = "") -> None:
        """Open the settings dialog on a page (0 settings, 1 advanced, 2 hints) or at a setting."""
        dlg = SettingsDialog(self.settings, self, page)
        dlg.applied.connect(
            lambda: self.instruments.set_limits(GeneratorLimits.from_settings(self.settings))
        )
        if key:
            dlg.show_setting(key)
        if dlg.exec():
            self._show_simulation_button()
            apply_theme(_app(), str(self.settings.get("general.theme")))
            self.perf_action.setChecked(bool(self.settings.get("general.performance_mode")))
            self.tips_action.setChecked(bool(self.settings.get("help.extended_tooltips")))

    def _show_simulation_button(self) -> None:
        """The simulation is a separate program: only shown if its folder is set."""
        there = bool(str(self.settings.get("simulation.folder")).strip())
        self.simulation_button.setVisible(there)
        self.simulation_action.setVisible(there)

    def open_simulation(self) -> None:
        """Start the pulse simulation in a process of its own."""
        if self.simulation.running:
            self.statusBar().showMessage("The pulse simulation is already open", 5000)
            return
        folder = str(self.settings.get("simulation.folder"))
        if self.simulation.start(folder, str(self.settings.get("simulation.environment"))):
            self.statusBar().showMessage("The pulse simulation is starting ...", 8000)

    def _simulation_failed(self, text: str) -> None:
        self.notifications.notify(
            text, "error", ("Open settings", functools.partial(self.open_settings, 0))
        )

    def show_help(self, doc: str, anchor: str = "", after: str = "") -> bool:
        """Show the help panel with a document (and heading); returns True if found."""
        self.docks.show("help")
        return self.help_panel.show_topic(doc, anchor, after)

    def context_help(self) -> bool:
        """Help for the visible tab or analysis view (F1)."""
        if self.tabs.currentWidget() is self.analysis:
            key = self.analysis.current_page.title
        elif self.tabs.currentWidget() is self.overview:
            key = "overview"
        elif self.tabs.currentWidget() is self.measure.instrument_control:
            key = "control"
        else:
            key = "measure"
        doc, heading, after = CONTEXT_HELP.get(key, ("user_guide.md", "", ""))
        return self.show_help(doc, heading, after)

    def _set_extended_tips(self, on: bool) -> None:
        self.settings.set("help.extended_tooltips", bool(on))
        self.settings.save()
        self.statusBar().showMessage("Extended tooltips " + ("on" if on else "off"), 3000)

    def _set_performance(self, on: bool) -> None:
        self.measure.set_performance(bool(on))
        self.settings.set("general.performance_mode", bool(on))
        self.settings.save()
        self.statusBar().showMessage("Performance mode " + ("on" if on else "off"), 3000)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About Fiber Resonance Suite",
            f"<b>Fiber Resonance Suite {__version__}</b><p>Measurement and analysis software for "
            "fiber Bragg gratings, fiber lasers and fiber sensors.</p>"
            "<p>Licence: PolyForm Noncommercial 1.0.0 - free "
            "for non-commercial use; selling or other commercial use is not permitted.</p>"
            f"<p>{BETA_NOTICE}</p><p><a href='{REPOSITORY_URL}'>{REPOSITORY_URL}</a></p>",
        )

    def report_problem(self, error: str = "") -> None:
        """Open the dialog for an error report on GitHub (nothing is sent by the program)."""
        instruments = [
            f"{role}: {inst.profile.label} (profile {inst.profile.version}"
            + (", demo)" if inst.simulated else ")")
            for role, inst in self.instruments.connected().items()
        ]
        ReportDialog(instruments, error, self).exec()

    # ------------------------------------------------------------------ other instruments
    def new_instrument(self) -> ProfileWizard:
        """Open the assistant for a new device profile."""
        wizard = ProfileWizard(
            self.instruments, self.profile_editor.own_dir, lambda: self.measure.busy, self
        )
        wizard.feedback_requested.connect(self._device_feedback)
        wizard.show()
        return wizard

    def _profile_saved(self, path: str) -> None:
        try:
            self.instruments.add_profile_file(Path(path))
        except (OSError, ValueError) as exc:
            self.notifications.notify(f"The profile cannot be used: {exc}", "warning")

    def _check_new_instrument(self, role: str) -> None:
        """Ask once for feedback about an instrument the program was not used with yet."""
        inst = self.instruments.connected().get(role)
        if inst is None or inst.profile.id in self._feedback_asked:
            return
        if used_before(inst.profile, inst.info.idn_raw or ""):
            return
        self._feedback_asked.add(inst.profile.id)
        self.notifications.notify(
            f"{inst.profile.label}: this program was not used with this instrument so far (BETA). "
            "Compare the values with the instrument, and please tell us whether it works.",
            "info",
            ("Give feedback", functools.partial(self.instrument_feedback, role)),
        )

    def instrument_feedback(self, role: str) -> None:
        """Feedback dialog for the connected instrument of a role."""
        inst = self.instruments.connected().get(role)
        if inst is not None:
            self._device_feedback(inst.profile.label, inst.profile.id)

    def _device_feedback(self, label: str, profile_id: str) -> None:
        text = device_feedback_text(label, profile_id)
        ReportDialog(parent=self, text=text, title=f"Instrument feedback: {label}").exec()

    def _startup_checks(self) -> None:
        """Start-up hints (beta status, units B3) and interrupted measurements (D3)."""
        show_hint(
            self,
            self.settings,
            "startup.beta",
            extra_button=("Report a problem ...", self.report_problem),
        )
        show_hint(
            self,
            self.settings,
            "startup.units",
            extra_button=("Open instrument settings", lambda: self.docks.show("instruments")),
        )
        self.check_interrupted()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Open the tour at the first start (the start-up hints were answered before)."""
        super().showEvent(event)
        if self._tour_at_show:
            self._tour_at_show = False
            QTimer.singleShot(300, self.start_tour)

    def start_tour(self) -> None:
        """Guide through the parts of the window (Help → Guided tour)."""
        if self.tour is not None or not self.isVisible():
            return
        if self.measure.busy:  # the tour would cover the Stop button
            self.statusBar().showMessage("The tour can be opened after the measurement", 5000)
            return
        self._before_tour = (
            self.saveState(),
            self.tabs.currentIndex(),
            self.analysis.tabs.currentIndex(),
        )
        self.tour = Tour(self, tour_pages(self))
        self.tour.closed.connect(self._tour_closed)

    def _tour_closed(self, again: bool) -> None:
        """Remember the choice and go back to the tabs and panels from before the tour."""
        self._leave_tour()
        if again:
            self.settings.show_hint_again(TOUR_HINT)
        else:
            self.settings.hide_hint(TOUR_HINT, "Guided tour")
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("Settings cannot be saved: %s", exc)

    def _leave_tour(self) -> None:
        self.tour = None
        if self._before_tour is not None:
            state, tab, view = self._before_tour
            self._before_tour = None
            self.tabs.setCurrentIndex(tab)
            self.analysis.tabs.setCurrentIndex(view)
            self.restoreState(state)

    def check_interrupted(self) -> int:
        """Notify about interrupted measurements in the data folder; returns their number."""
        from frsuite.acquisition.recovery import find_interrupted

        base = Path(str(self.settings.get("general.data_dir")))
        if not base.is_dir():
            return 0
        try:
            found = find_interrupted(base)
        except OSError as exc:
            log.warning("Search for interrupted measurements failed: %s", exc)
            return 0
        for item in found:
            self.notifications.notify(
                f"Interrupted measurement found: {item.name} ({item.sweeps_done} sweeps). "
                "The sweeps are safe in the journal folder.",
                "warning",
                ("Resume or save ...", functools.partial(self.recover_dialog, item.folder)),
            )
        return len(found)

    def recover_dialog(self, folder: Path | None = None) -> None:
        """Offer resume / save as is / later for interrupted measurements (decision D3)."""
        from frsuite.acquisition.recovery import find_interrupted, rescue

        base = Path(str(self.settings.get("general.data_dir")))
        items = [i for i in (find_interrupted(base) if base.is_dir() else [])]
        if folder is not None:
            items = [i for i in items if i.folder == folder]
        if not items:
            QMessageBox.information(self, "Interrupted measurements", "None found.")
            return
        for item in items:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("Interrupted measurement")
            planned = f" of {item.sweeps_planned}" if item.sweeps_planned else ""
            box.setText(
                f"<b>{item.name}</b> ({item.mode.value})<br>{item.sweeps_done}{planned} "
                f"sweeps measured, last event: {item.last_event or '-'}"
            )
            resume = box.addButton("Resume", QMessageBox.ButtonRole.AcceptRole)
            resume.setEnabled(item.resumable)
            save = box.addButton("Save as it is", QMessageBox.ButtonRole.ActionRole)
            box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is resume:
                self.tabs.setCurrentWidget(self.measure)
                self.measure.resume_interrupted(item.folder)
                return  # one measurement at a time
            if box.clickedButton() is save:
                try:
                    path = rescue(item.folder)
                except (OSError, ValueError) as exc:
                    self.notifications.notify(f"Saving failed: {exc}", "error")
                    continue
                if path is not None:
                    self.notifications.notify(f"Saved as 'recovered': {path}", "success")
                    self.data_panel.open_paths([path])

    def open_console(self, instrument: str, command: str) -> None:
        """Show the SCPI console for an instrument (by label) prefilled with a command."""
        for role, inst in self.instruments.connected().items():
            if inst.profile.label == instrument or role == instrument:
                self.console.select(role)
                break
        self.console.input.setText(command)
        self.docks.show("console")
        self.console.input.setFocus()

    def _command_failed(self, text: str, instrument: str, command: str) -> None:
        """A command outside a measurement was not accepted: show it with a way to test it."""
        log.error("%s", text)
        self.notifications.notify(
            text,
            "error",
            ("Test in console", functools.partial(self.open_console, instrument, command)),
        )

    def _connection_failed(self, role: str, text: str) -> None:
        self.notifications.notify(
            f"{ROLES[role]}: connection failed: {text}",
            "error",
            ("Open instruments", functools.partial(self.docks.show, "instruments")),
        )

    def show_analysis_page(self, index: int) -> None:
        """Show the analysis tab with one of its views."""
        self.tabs.setCurrentWidget(self.analysis)
        self.analysis.tabs.setCurrentIndex(index)

    def _tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.analysis:
            self.analysis.refresh_current()

    def _open_from_browser(self, paths: list[Path]) -> None:
        self.analysis.open_paths(paths)
        self.docks.show("data")

    def _show_area(self, kind: str) -> None:
        if kind in ("frequency_scan", "parameter_scan", "multi_frequency_hop", "sequence"):
            self.docks.show("measure_modes")

    def _measurement_finished(self, ev: object) -> None:
        path = getattr(ev, "path", None)
        if path is not None:
            self.data_panel.open_paths([path])

    def open_files(self, paths: Sequence[str]) -> None:
        """Open measurement files (command line)."""
        errors = self.data_panel.open_paths(paths)
        for e in errors:
            self.notifications.notify(e, "error")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        """Ask during a measurement, save layout and inputs, close the instruments."""
        if self.measure.busy:
            if not ask_safety(
                self,
                "Measurement running",
                "A measurement is running. Stop it and close? What was measured is saved.",
            ):
                event.ignore()
                return
            self.measure.stop_and_wait()
        self._leave_tour()  # the panels it opened are not saved
        self.measure.save_state()
        try:
            self.docks.save_last()
        except OSError as exc:
            log.warning("Layout cannot be saved: %s", exc)
        self.instruments.save()
        self.instruments.disconnect_all()
        super().closeEvent(event)


def _app() -> QApplication:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    return app
