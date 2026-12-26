"""Pages of the guided tour through the main window (shown by :mod:`frsuite.gui_common.tour`).

A page opens the tab and the panels it explains and names the widgets to frame. Pages about
tabs that are hidden (``frsuite measure``, ``frsuite analyze``) are left out.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QWidget

from frsuite.gui_common.tour import Step

if TYPE_CHECKING:
    from frsuite.apps.analyze.base import AnalysisPage
    from frsuite.apps.suite.main_window import MainWindow

__all__ = ["tour_pages"]


def tour_pages(window: MainWindow) -> list[Step]:
    """The pages that fit the visible tabs of the window."""
    w, tabs, docks = window, window.tabs, window.docks.docks
    measure = tabs.isTabVisible(tabs.indexOf(w.measure))
    analyze = tabs.isTabVisible(tabs.indexOf(w.analysis))

    def at(tab: QWidget, *panels: str) -> Callable[[], None]:
        def show() -> None:
            tabs.setCurrentWidget(tab)
            for key in panels:
                if key in ("instruments", "control"):  # its own window would lie on the tour
                    docks["instruments"].setFloating(False)
                w.show_panel(key)

        return show

    def view(page: AnalysisPage) -> Callable[[], None]:
        def show() -> None:
            tabs.setCurrentWidget(w.analysis)
            w.analysis.show_page(page)

        return show

    pages = [
        Step(
            "Welcome",
            "This short tour shows what is where. Nothing is sent to an instrument.\n\n"
            "The tabs in the middle change the view, and every tab keeps its own panels around it. "
            "Panels can be moved, undocked and closed; View → Panels brings them back.",
            at(w.overview if measure else w.analysis),
            lambda: [tabs.tabBar()],
        )
    ]
    if measure:
        pages += [
            Step(
                "Connect the instruments",
                "The button Instruments at the top right opens this window. Choose the profile and "
                "the address of every instrument, press Connect and close the window again. "
                "With Demo ticked an instrument is simulated, so you can try everything without "
                "hardware. New instrument (AI) helps with an instrument that is not in the list.",
                at(w.overview, "instruments"),
                lambda: [docks["instruments"], w.instruments_button],
            ),
            Step(
                "Overview",
                "All instruments at a glance. Live starts sweeps without end; nothing is saved.",
                at(w.overview),
                lambda: [w.overview],
            ),
            Step(
                "Measurement settings",
                "Frequency, favourites and the values for the OSA and the generator. An empty "
                "field means: the instrument keeps its value.",
                at(w.measure, "measure_settings"),
                lambda: [docks["measure_settings"]],
            ),
            Step(
                "Measurement modes",
                "Set up a frequency scan, a parameter scan, a frequency hop or a whole sequence "
                "here.",
                at(w.measure, "measure_modes"),
                lambda: [docks["measure_modes"]],
            ),
            Step(
                "Start a measurement",
                "Choose the mode, then press Start (F5). Pause (F6) and Stop (F7) act after the "
                "current sweep; what was measured is saved.",
                at(w.measure),
                lambda: [w.measure.control],
            ),
            Step(
                "Live results",
                "The latest spectrum with its key figures below. Every sweep updates them.",
                at(w.measure),
                lambda: [w.measure.spectrum, w.measure.tiles],
            ),
            Step(
                "Operate the instruments",
                "The second page of the same window: generator, OSA and oscilloscope like on their "
                "front panels. "
                "Limits sets a maximum frequency or current for the generator. Functions marked "
                "BETA have only been tested with simulated instruments.",
                at(w.measure, "control"),
                lambda: [docks["instruments"]],
            ),
        ]
    if analyze:
        pages += [
            Step(
                "Measurement files",
                "Open files here or drop them on the list, then select what you want to see."
                + (" A finished measurement appears by itself." if measure else ""),
                at(w.analysis, "data"),
                lambda: [docks["data"]],
            ),
            Step(
                "One measurement as tiles",
                "FreqScan and ParamScan (also for single spectra) show one measurement sweep by "
                "sweep; choose the measurement at the top. Play runs through its sweeps. "
                "More plots are behind the tabs. "
                "Drag a title or a tab to move tiles to another place or into an own window; "
                "the menu Tiles switches them on and off. The ? in a "
                "plot explains how it is calculated.",
                view(w.analysis.dtscan),
                lambda: [w.analysis.dtscan],
            ),
            Step(
                "Compare measurements",
                "Right click on sweeps in the list or on a plot to add them to Compare sweeps. "
                "The plot builder puts curves of several measurements into one plot with your own "
                "range, axis names, title and legend. Scan values lists frequencies, wavelengths "
                "and levels of all scans with the difference to a reference.",
                view(w.analysis.plot_page),
                lambda: [w.analysis.plot_page],
            ),
            Step(
                "Tools",
                "Peak and line width, FBG finder and the hop comparison. "
                "How was this calculated? explains every number.",
                view(w.analysis.groups[-1][1][0]),
                lambda: [w.analysis.tabs],
            ),
            Step(
                "Analysis parameters",
                "How the views determine peak, line width and baseline, and the resolution and "
                "fiber data they calculate with.",
                at(w.analysis, "analysis_params"),
                lambda: [docks["analysis_params"]],
            ),
        ]
    pages.append(
        Step(
            "That is all",
            "Rest the mouse on a control to see what it does, or press F1 for help on the "
            "visible tab. This button opens the tour again.",
            at(w.overview if measure else w.analysis),
            lambda: [w.tour_button],
        )
    )
    return pages
