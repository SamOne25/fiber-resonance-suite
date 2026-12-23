"""Checks against real measurement files (only run when FRSUITE_LOCAL_DATA is set).

Real measurements are never part of the repository. Set the environment variable
FRSUITE_LOCAL_DATA to a folder with your own .npz/.json files to run these tests.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from frsuite.core.model import Status
from frsuite.io import open_measurement, save_measurement

pytestmark = pytest.mark.local_data


def test_all_local_files_open_and_convert(local_data_dir: Path, tmp_path: Path) -> None:
    files = sorted(local_data_dir.glob("*.npz")) + sorted(local_data_dir.glob("*.npy"))
    if not files:
        pytest.skip("no measurement files in FRSUITE_LOCAL_DATA")
    for path in files:
        mf = open_measurement(path)
        assert not [n for n in mf.notes if n[0] == "error" and "frequency" not in n[1]], path
        assert mf.n_sweeps == len(mf.meta.sweeps)
        spectra = mf.spectra
        if spectra is not None:
            assert np.allclose(
                spectra[..., 2], 10 ** (spectra[..., 1] / 10), rtol=1e-6, equal_nan=True
            )
        for s in mf.meta.sweeps:
            f = s.get("generator", "frequency")
            assert f is not None
            assert f.ok or f.status is Status.MISSING
        out = save_measurement(mf.to_measurement(), tmp_path / path.stem)
        back = open_measurement(out)
        assert back.meta.to_dict() == mf.meta.to_dict()
        assert np.array_equal(back.spectra, mf.spectra, equal_nan=True)
