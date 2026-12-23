"""Fiber Resonance Suite: measurement and analysis software for resonant fiber setups.

The package is split into layers (see ``docs/architecture.md``):

* :mod:`frsuite.core` - units, metadata schema, settings, logging, paths.
* :mod:`frsuite.io` - reading and writing measurement files (current and legacy formats).
* :mod:`frsuite.analysis` - all calculations, usable without any GUI.
* :mod:`frsuite.instruments` - device profiles, transports (VISA, simulation), device roles.
* :mod:`frsuite.acquisition` - measurement engine, measurement plans, journal, recovery.
* :mod:`frsuite.gui_common` - shared Qt widgets.
* :mod:`frsuite.apps` - the applications (measurement, analysis, combined suite).

Only :mod:`frsuite.gui_common` and :mod:`frsuite.apps` may import Qt.
"""

__all__ = ["__version__"]

__version__ = "0.1.0.dev0"
