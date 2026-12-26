# File format

## Version 2 (current)

A measurement consists of two files with the same name:

```
<base>/<YYYYMMDD>/<Label>/NNNN_<Label>_HHMMSS.npz
<base>/<YYYYMMDD>/<Label>/NNNN_<Label>_HHMMSS.json
```

Labels: `Spectra` (single sweep), `FreqScan`, `ParamScan`, `FreqHop` (multi-frequency hop),
`Scope` (scope snapshot). Demo measurements start with `DEMO_`. Names are never reused: the
running number `NNNN` is one higher than the highest number in the folder (including
unfinished measurements).

### `.npz` content

| Key | Shape | Columns |
|---|---|---|
| `spectra` | (sweeps, points, 3) | wavelength [nm], power [dBm], power [mW] |
| `scope` | (sweeps, samples, 5) | time [s], CH1, CH2, CH3, CH4 [V]; channels not recorded are NaN |
| `metadata` | () | metadata as JSON text, see `metadata_schema.md` |

All arrays are `float64`. There is no `peaks` array any more (version 1 had one): the raw peak
of each sweep is stored in the sweep results and the frequency in the sweep settings. If sweeps differ in length (e.g. the parameter scan changes the number
of OSA points), shorter sweeps are padded with NaN; the sweep records hold the valid lengths
(`n_points`, `n_samples`).

The `.json` file contains the same metadata and can be read with any text editor. If both
exist, the metadata in the `.npz` are authoritative.

### Reading without Fiber Resonance Suite

```python
import json
import numpy as np

with np.load("0002_FreqScan_120000.npz") as z:
    spectra = z["spectra"]  # (sweeps, points, 3)
    meta = json.loads(str(z["metadata"]))
f = [s["settings"]["generator"]["frequency"]["value"] for s in meta["sweeps"]]
```

MATLAB, Julia and other tools can read `.npz` (zip of `.npy` files) with common libraries; the
metadata are plain JSON.

### Notes edited later (`<name>.notes.json`)

Changed notes are never written into the measurement file. The analysis stores them next to it
(also for old `.npz` and `.npy` files) and applies them when the file is opened:

```json
{
  "schema": "frsuite-notes", "schema_version": 1, "edited": "2026-12-14T18:00:00",
  "notes": "new note of the measurement", "tags": ["threshold"],
  "sweep_notes": {"3": "fiber touched"},
  "annotations": [{"at": "2026-12-14T18:00:00", "text": "reference for the A/B series"}]
}
```

Sweep numbers in `sweep_notes` are zero-based indices. Keep this file together with the
measurement when copying data.

### Saved analysis (`<name>.analysis.json`)

Marked ranges and, after *Save analysis*, the settings of the *FreqScan* view. The measurement file is not
changed; deleting this file only removes the marks and settings.

```json
{
  "schema": "frsuite-analysis", "schema_version": 1, "edited": "2026-12-26T14:00:00",
  "ranges": [{"from": 2000.1, "to": 2000.3, "unit": "Hz", "kind": "ghost", "text": "side peak"}],
  "view": {"setup": {}, "x_axis": 0}, "parameters": {}
}
```

`kind` is `good`, `ghost`, `anomaly` or `other`; `unit` is `Hz` or, for files without frequencies, `sweep`
(numbers from 1). `view` and `parameters` (analysis parameters) are optional. For parameter scans the optional
`param_scan` holds a changed kind (`type`: `threshold`, `pulse`, `harmonic`, `rbw`, `other`) and chosen limits
of the threshold fit (`fit_range`, `fit_setting`).

### Crash safety

Files are written to a temporary file, flushed to disk and renamed (atomic). During a
measurement every finished sweep is stored immediately in a journal folder
`NNNN_<Label>_HHMMSS.partial/` (one `.npz` per sweep, `header.json`, `events.jsonl`). At the end
the journal is merged into the final files and removed. After a crash the program finds the
journal and offers to recover the measurement (`status.state = "recovered"`) or to resume it.

## Version 1 (AIO Control, legacy, read only)

Same `.npz` keys and column layout plus `peaks` (sweeps, 3: frequency [Hz], peak power [dBm],
peak wavelength [nm]) for frequency scans, but `metadata` is a flat dictionary with all values as text
(several sweeps under `individual_sweeps`, units in `param_units`). A `.json` with the same
content lies next to the file. Converted on reading; see `metadata_schema.md`.

Known properties of version 1 files:

- Scope time axis starts at 0; the trigger offset was not stored.
- Spectrum and scope trace were recorded one after the other, not at the same time.
- Channel names are empty in many files (bug); default roles CH2 = electrical pulse,
  CH3 = optical pulse.
- Frequency lists were built by adding floats (values like `4000.990000000031`).
- Stopping a scan discarded all data, so incomplete measurements do not exist as files.

## Single spectra of the first version (legacy, read only)

One `.npy` per spectrum, shape (points, ≥3): wavelength [nm], power [dBm], power in varying
units (recomputed in mW from dBm on reading). Optional `.json` with the same name.
Names: `Spektrum_NNNN_HHMMSS.npy` or `NNNN_HHMMSS.npy`. `.npy` files that are not spectra
(e.g. peak lists) are rejected.
