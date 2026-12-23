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
                w.docks.show(key)

        return show

    pages = [
        Step(
            "Welcome",
            "This short tour shows what is where. Nothing is sent to an instrument.\n\n"
            "The tabs in the middle change the view. The panels around them can be moved, "
            "undocked and closed; View → Panels brings them back.",
            at(w.overview if measure else w.analysis),
            lambda: [tabs.tabBar()],
        )
    ]
    if measure:
        pages += [
            Step(
                "Connect the instruments",
                "Choose the profile and the address of every instrument, then press Connect. "
                "With Demo ticked an instrument is simulated, so you can try everything without "
                "hardware. New instrument (AI) helps with an instrument that is not in the list.",
                at(w.overview, "instruments"),
                lambda: [docks["instruments"]],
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
                "Instrument control",
                "Operate the generator, the OSA and the oscilloscope like on their front panels. "
                "Limits sets a maximum frequency or current for the generator. Functions marked "
                "BETA have only been tested with simulated instruments.",
                at(w.measure.instrument_control),
                lambda: [w.measure.instrument_control],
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
                "Analysis",
                "Every view evaluates the selected files in its own way: peak and line width, "
                "frequency scan, FBG finder, temperature and strain, trends and more. How was "
                "this calculated? explains every number.",
                at(w.analysis),
                lambda: [w.analysis],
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
