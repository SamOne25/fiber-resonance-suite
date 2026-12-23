# Metadata schema (version 2)

Every measurement file carries its metadata as JSON: inside the `.npz` (key `metadata`) and
as a `.json` file next to it. The Python model is in `frsuite.core.model`.

## Principles

1. **Values carry their unit, source and status.** A value is never stored as plain text.
2. **Nothing is invented.** If a value could not be read or set, it is stored as
   `"value": null` with a status that explains why.
3. **Measurement and sweep are separate.** Values that can change from sweep to sweep live in
   the sweep record; values that describe the whole measurement live at the top.
4. **Read-back over setpoint.** Instrument settings are read back after setting them; the
   requested value is kept in `setpoint` if it differs.
5. **Raw data stay untouched.** Notes added later go to `annotations`.

## Quantity

```json
{"value": 2000.318, "unit": "Hz", "source": "readback", "status": "ok"}
```

| Field | Meaning |
|---|---|
| `value` | number, text (e.g. `"OFF"`) or `null` |
| `unit` | canonical unit (`"nm"`, `"Hz"`, `"dBm"`, `""` for none) |
| `source` | `readback`, `setpoint`, `measured`, `manual`, `derived`, `config`, `legacy` |
| `status` | `ok`, `manual`, `not_supported`, `read_failed`, `missing` |
| `reason` | optional explanation (always given for `not_supported` / `read_failed`) |
| `raw` | optional original text (instrument answer or legacy file) |
| `approximate` | optional, `true` for values like `"~10000"` |
| `setpoint` | optional requested value if it differs from the read-back value |

## Top level

```json
{
  "schema": "frsuite.measurement",
  "schema_version": 2,
  "software": {"name": "frsuite", "version": "0.1.0"},
  "demo": false,
  "measurement": {...},
  "instruments": [...],
  "channels": [...],
  "arrays": {...},
  "sweeps": [...],
  "annotations": [...],
  "legacy": {...}
}
```

`legacy` is only present for files converted from an old format.

### `measurement`

| Field | Meaning |
|---|---|
| `id` | file name stem, e.g. `0002_FreqScan_120000` |
| `mode` | `live`, `single_sweep`, `frequency_scan`, `parameter_scan`, `multi_frequency_hop`, `scope_snapshot`, `unknown` |
| `started`, `finished` | ISO 8601 times |
| `duration_s` | seconds (derived) |
| `status` | `{state, reason, at, sweeps_done, sweeps_planned}`; `state` is `in_progress`, `complete`, `aborted`, `failed`, `recovered` or `unknown` |
| `plan` | mode-specific parameters (see below) |
| `setup` | free fields describing the setup, each a quantity (e.g. `fiber_length`) |
| `notes` | free text |
| `tags` | list of keywords |

**Plans** (written by the measurement engine; every plan has `kind`, `settings` = settings sent before the first step, and the mode-specific fields below):

| Mode | Plan content |
|---|---|
| `single_sweep` | `repeats`, `note` |
| `frequency_scan` | `start_hz`, `stop_hz`, `step_hz`, `frequencies_hz` (exact list, rounded to 1 µHz), `repeats`; adaptive scan also `adaptive` = `{fine_step_hz, threshold_db, margin_steps, passes, pulse_start_s, pulse_end_s, windows_hz, limit_dbm, results, found}` (`windows_hz` = list of `[from, to]`, `null` until the coarse pass is finished; `results` = step, pulse, windows and limit per pass; `found` = peaks with `frequency_hz`, `peak_dbm`, `wavelength_nm`, `from_hz`, `to_hz`; `frequencies_hz` then contains the coarse and after them the fine frequencies) |
| `parameter_scan` | `columns` (`role.key`, e.g. `osa.resolution`, `manual.supply_voltage`), `rows` (`values` with `null` = empty cell, `delay_s`, `note`), `repeats` |
| `multi_frequency_hop` | `frequencies_hz` (up to 6), `sequence` (indices, user-defined order), `rounds` (or `null` = endless), `delay_s`, `ask_after_round` |
| legacy files | `legacy: true`, `varied_parameters`, for hops also `frequencies_hz`, `sequence` |

### `instruments`

One entry per instrument: `role` (`osa`, `generator`, `scope`, `manual` …), `label`,
`profile_id`, `profile_version`, `address`, `vendor`, `model`, `serial`, `firmware`
(from `*IDN?`), `idn_raw`, `simulated`.

### `channels`

One entry per oscilloscope channel: `channel` (`CH1`…), `name` (free), `role`
(`electrical_pulse`, `optical_pulse`, `trigger`, `other`, `unused`), `recorded`.
Calculations select signals by role.

### `arrays`

Column layout of the arrays in the `.npz` (see `file_format.md`), e.g.
`{"spectra": {"columns": [{"name": "wavelength", "unit": "nm"}, ...]}}`.

### `sweeps`

| Field | Meaning |
|---|---|
| `index` | position in the arrays (0-based) |
| `started`, `finished` | times of this sweep |
| `label` | short description (e.g. `"hop B"`) |
| `note` | note for this sweep (e.g. from the parameter scan table) |
| `n_points`, `n_samples` | valid lengths if the arrays are padded with NaN |
| `settings` | quantities grouped by role (below) |
| `results` | quantities calculated during the measurement: `peak_power_raw` [dBm], `peak_wavelength_raw` [nm] (raw maximum); further results from stage 2 on |

**Setting keys** (instrument groups follow the actions of the device profiles, stage 3):

| Group | Keys |
|---|---|
| `osa` | `center_wavelength`, `span`, `resolution`, `video_bandwidth`, `sampling_points`, `reference_level`, `level_offset`, `smoothing` |
| `generator` | `frequency`, `pulse_width`, `amplitude` (Vpp), `offset`, `output` |
| `scope` | `time_scale`, `record_length`, `sample_interval`, `x_zero`, `trigger_level`, `channel_scale_CH1` … `channel_scale_CH4` (read only, only recorded channels) |
| `manual` | `supply_voltage`, `optical_pulse_width`, `optical_pulse_shape` (manually entered values) |
| `timing` | `settle_after_frequency`, `row_delay` (and `delay_between_commands` when set) |
| `setup` | per-sweep setup values (legacy: `fiber_length`) |
| `legacy` | keys of old files that have no place in this schema |

### `annotations`

Notes added later: `[{"at": "2026-12-06T18:00:00", "text": "..."}]`.

Notes edited after the measurement in the analysis are stored in `<name>.notes.json` next to the
measurement (see `file_format.md`) and applied to `notes`, `tags`, the sweep `note`s and
`annotations` when the file is opened; the measurement file itself is not changed.

## Conversion of legacy metadata

| Legacy key | New location | Notes |
|---|---|---|
| `central_wl` | `osa.center_wavelength` [nm] | |
| `span` | `osa.span` [nm] | |
| `resolution` | `osa.resolution` [nm] | |
| `integration` | `osa.video_bandwidth` | `"1KHZ"` → 1 kHz, raw text kept |
| `points` | `osa.sampling_points` | integer |
| `offset` | `osa.level_offset` [dB] | |
| `reference_lvl` | `osa.reference_level` [dBm] | |
| `frequency` | `generator.frequency` [Hz] | empty/absent → status `missing` |
| `pulse width`, `pulse_width` | `generator.pulse_width` [ns] | newer key wins |
| `voltage` | `manual.supply_voltage` [V] | |
| `fiberlen` | `setup.fiber_length` (sweep) and `measurement.setup` if constant | `~` → approximate; unit `km` with value ≥ 1000 → metres |
| `timestamp` | sweep `finished` | old timestamps were taken after the sweep |
| `notes` | sweep `note` | automatic `"Sweep n"` dropped; TimeScan notes → `label` |
| `instrument` | `instruments[role=osa].label` | |
| `osc_ch_name` | `channels[].name` | empty names → default roles CH2 electrical, CH3 optical |
| `scan_start/stop/step`, `param_units`, `*_column_units`, `date`, `time`, `peaks` | dropped | kept in `legacy.original_metadata` |
| anything else | `settings.legacy.<key>` | |

The complete original metadata are always kept in `legacy.original_metadata`.
