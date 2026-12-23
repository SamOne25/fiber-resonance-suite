"""Reading and writing measurement files.

Covers the current file format (``.npz`` + ``.json``, schema version 2, see
``docs/file_format.md``), the crash-safe journal used during a measurement, and readers
for all legacy formats (``.npz`` version 1 from AIO Control, single-spectrum ``.npy``
files of the first version).

Typical use::

    from frsuite.io import open_measurement
    mf = open_measurement("0002_FreqScan_120000.npz")
    print(mf.meta.mode, mf.n_sweeps)
    spectra = mf.spectra          # unpacked on first access
"""

from frsuite.io.files import (
    LegacyFormatError,
    MeasurementFile,
    NotAMeasurementError,
    legacy_mode,
    open_measurement,
    set_legacy_mode,
)
from frsuite.io.format_v2 import save_measurement, write_measurement
from frsuite.io.journal import Journal, find_incomplete

__all__ = [
    "Journal",
    "LegacyFormatError",
    "MeasurementFile",
    "NotAMeasurementError",
    "find_incomplete",
    "legacy_mode",
    "open_measurement",
    "save_measurement",
    "set_legacy_mode",
    "write_measurement",
]
