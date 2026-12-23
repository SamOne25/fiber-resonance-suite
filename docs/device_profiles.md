# Device profiles

Fiber Resonance Suite does not hard-code instrument commands. Every instrument is described by a **device
profile**: a YAML file that maps the *actions* the program needs (for example
`set_center_wavelength`, `read_trace`) to the SCPI commands of one instrument model. A new
instrument therefore needs a new profile, not new code.

Shipped profiles (`frsuite profile list`):

| Profile id | Role | Instrument |
|---|---|---|
| `anritsu-ms9740a` | osa | Anritsu MS9740A optical spectrum analyzer |
| `keysight-33500b` | generator | Keysight 33500B function generator, channel 1 |
| `tektronix-dpo7354` | scope | Tektronix DPO7354 oscilloscope |
| `manual-power-supply` | manual | Lab power supply, set by hand |

The files are in `src/frsuite/instruments/profiles/`, the schema in
`src/frsuite/instruments/schema/device-profile.schema.json`.

## Workflow for a new instrument

The easiest way is *Tools → New instrument with AI ...*, which leads through the steps below (see
the [user guide](user_guide.md#new-instrument-with-the-help-of-an-ai)). By hand:

1. Copy the template below (or a shipped profile of the same role) and fill in the commands
   from the programming manual — or let an AI do it with the [prompt below](#generating-a-profile-with-an-ai).
2. Check it: `frsuite profile check my_osa.yaml`. The output lists every problem with its
   location (e.g. `actions → set_span → value → type: 'number' is not one of [...]`) and shows
   which required and optional actions of the role are present.
3. Test every action once with the instrument in the SCPI console:
   `frsuite console --profile my_osa.yaml --address 192.168.1.30`, then for example
   `!set_span 2 nm`, `!get_span`, `!read_trace`. Read-back values that differ by a factor
   1000 indicate a unit mismatch (the console says so).
4. Save it in the `profiles` folder of the configuration (*Tools → Profile editor → Save as ...*);
   it then appears in the instrument list.

## Roles and actions

Required actions must be present, otherwise the profile cannot be used. Missing optional
actions disable the corresponding control; the value is stored as `not_supported` in the
metadata. Settings use the pair `set_<name>` / `get_<name>`; a `set_` action with
`readback: get_<name>` is verified after every change.

| Role | Required actions | Optional actions |
|---|---|---|
| `osa` | identify, set_center_wavelength, set_span, set_resolution, set_sampling_points, start_single_sweep, wait_complete, read_axis, read_trace | clear_status, get_center_wavelength, get_span, get_resolution, set/get_video_bandwidth, get_sampling_points, set/get_reference_level, set/get_level_offset, set/get_smoothing, start_repeat_sweep, stop_sweep, read_error, read_event_status |
| `generator` | identify, set_frequency, get_frequency | set/get_pulse_width, set/get_amplitude, set/get_offset, set/get_output, burst mode (prepare_burst, set/get_burst, set/get_burst_cycles, set/get_burst_period), read_error, read_event_status |
| `scope` | identify, select_channel, read_curve, read_y_multiplier, read_y_zero, read_y_offset, read_x_increment | read_record_length, set_data_start, set_data_stop, read_x_zero, read_time_scale, read_channel_scale, read_trigger_level, stop_acquisition, start_acquisition, control actions (see below), read_error, read_event_status |
| `manual` | – | – (uses `manual_parameters`) |

Expected answers of the special actions:

* `read_axis` (OSA): `csv` with the fields `start`, `stop` (nm) and optionally `points`.
* `read_trace` (OSA): `float_list` in dBm.
* `read_curve` (scope): raw values (`binary_block` or `float_list`); the program scales them
  with V = (raw − YOFF)·YMULT + YZERO and t = XZERO + i·XINCR.
* `wait_complete`: a query that only answers when the sweep is finished (e.g. `*OPC?`); give it
  a long `timeout_ms`.

A measurement only reads the scope (decision C5). It uses `stop_acquisition` / `start_acquisition`
only in the optional single-acquisition mode, which is off by default. The other **control actions**
are used only by the instrument control panel:

* set/get pairs for `time_scale`, `time_position`, `trigger_source`, `trigger_slope`,
  `trigger_level`, `trigger_mode`, `acquisition_mode`, `averages`;
* set/get pairs per channel for `channel_display`, `channel_coupling`, `channel_scale`,
  `channel_offset`, `channel_position`. Their commands contain the placeholder `{channel}`, which
  is replaced by `CH1` … `CH4`, e.g. `"{channel}:SCALE {value:.6g}"`;
* `run_continuous`, `run_single`, `force_trigger`, `get_acquisition_state`.

`read_event_status` (all roles, normally `*ESR?` with `returns: {type: int}`) tells whether the
instrument rejected a command (bits 4, 8, 16, 32 of the standard event status register, IEEE 488.2).
Without it, a command that has no read-back is assumed to be accepted.

## File structure

```yaml
schema: frsuite.device-profile    # fixed
schema_version: 1                  # fixed

device:
  id: vendor-model                 # lower case, digits, hyphens; unique
  label: Vendor Model              # shown in the program and stored in the metadata
  role: osa                        # osa | generator | scope | manual
  vendor: Vendor                   # optional
  model: Model                     # optional
  profile_version: 1.0.0           # optional, stored in the metadata
  author: Name                     # optional
  source: "Programming manual, chapter 5"   # optional: where the commands come from
  notes: "Things to verify"        # optional

connection:
  interface: visa
  resource_template: "TCPIP0::{host}::inst0::INSTR"   # {host} = address entered by the user
  timeout_ms: 10000
  read_termination: "\n"           # optional
  write_termination: "\n"          # optional
  idn_contains: "MODEL"            # optional: warning if *IDN? does not contain this text
  init: ["HEADER OFF"]             # optional: sent after connecting

timing:                            # optional, can be overridden in the settings
  command_delay_s: 0.0             # before every command
  readback_delay_s: 0.0            # between setting and reading back

properties:                        # optional, free key/value pairs
  detection_limit_dbm: -120

safe_state: [stop_sweep]           # optional: actions run after an abort

actions:
  set_center_wavelength:
    write: "CNT {value:.3f}"       # Python format: {value}, {value:.3f}, {value:g}, {value:d}
    value: {type: float, unit: nm, min: 600, max: 1750}
    readback: get_center_wavelength
    tolerance: {abs: 0.001}        # or {rel: 1e-6}
  get_center_wavelength:
    query: "CNT?"
    returns: {type: float, unit: nm}
```

Property `channel_format`: how the instrument writes a channel in commands with `{channel}`, e.g.
`properties: {channel_format: "CHAN{n}"}` for `CHAN1`. Without it `CH1` … `CH4` are used.

`read_axis`: give `start` and `stop` their unit (`{name: start, unit: m}`), the program converts to nm.

### Action fields

| Field | Meaning |
|---|---|
| `write` / `query` | Command template (exactly one of both). `{value}` is replaced by the value. A query expects an answer. |
| `value` | Type and limits of the value: `type` (`float`, `int`, `string`, `choice`, `bool`), `unit`, `min`, `max`; `choices` for `choice`; `true_command` / `false_command` for `bool`; `suggestions` (values offered in the GUI). |
| `returns` | Answer format: `type` = `float`, `int`, `string`, `bool`, `idn`, `choice` (with `choices_from: <set action>`), `csv` (with `fields` and `separator`), `float_list` (with `separator`, `whitespace` allowed), `binary_block` (with `datatype` = struct code `b`, `B`, `h`, `H`, `i`, `I`, `f`, `d` and `big_endian`); `unit`. |
| `readback` | Name of the `get_` action used to verify a `set_` action. |
| `tolerance` | Allowed difference when verifying: `abs` and/or `rel`. |
| `timeout_ms` | Timeout of this action (e.g. long sweeps). |
| `delay_after_s` | Wait after the action. |
| `log` | `full` (default) or `summary` (long answers are only counted in the log). |
| `description` | Free text shown in the profile editor and the console. |

### Choices: what the GUI shows vs. what the instrument receives

```yaml
set_video_bandwidth:
  write: "VBW {value}"
  value:
    type: choice
    unit: Hz
    choices:
      - {command: "1KHZ", label: "1 kHz", value: 1000}
      - {command: "100HZ", label: "100 Hz", value: 100}
```

The GUI shows the `label`, the metadata store the `value` (1000 Hz), the instrument receives the
`command` (`1KHZ`). An input of `1000`, `1 kHz`, `1khz` or `(1, "kHz")` selects the same choice.

### Transfer formats (oscilloscopes)

```yaml
transfer_formats:
  rp2:
    label: "binary unsigned, 2 bytes"
    commands: ["DATA:ENC RPBINARY", "DATA:WIDTH 2"]
    decode: {type: binary_block, datatype: H, big_endian: true}
  ascii:
    label: "ASCII (slow, for debugging)"
    commands: ["DATA:ENC ASCII", "DATA:WIDTH 2"]
    decode: {type: float_list, separator: ","}
default_transfer_format: rp2
```

The commands are sent before reading the curves; `decode` replaces the `returns` of
`read_curve`. The format can be chosen in the advanced instrument settings.

### Manual devices

```yaml
device: {id: my-power-supply, label: Power supply, role: manual}
connection: {interface: visa}
manual_parameters:
  - {name: supply_voltage, label: Supply voltage, unit: V, min: 0, max: 60}
actions: {}
```

Manual parameters are entered by hand in the parameter scan table and stored with source
`manual`.

## Generating a profile with an AI

Copy this prompt into an AI assistant, attach (or paste) the programming manual of the
instrument and fill in the first two lines. Always check the result with
`frsuite profile check` and test every action in the SCPI console before measuring — AI
output can contain wrong commands.

```text
Instrument: <vendor and model>
Role: <osa | generator | scope>

Write a device profile for the program "Fiber Resonance Suite" as YAML for this instrument, using only
commands that appear in the attached programming manual.

Rules:
- Start with "schema: frsuite.device-profile" and "schema_version: 1".
- device: id (lower case, digits, hyphens), label, role, vendor, model, profile_version 1.0.0,
  source (manual name and version), notes (everything you are unsure about).
- connection: interface visa, resource_template with {host} (LAN/VXI-11 by default),
  timeout_ms, idn_contains (part of the *IDN? answer), init only if needed.
- actions: use exactly these names. Required for the role:
  osa: identify, set_center_wavelength, set_span, set_resolution, set_sampling_points,
       start_single_sweep, wait_complete, read_axis, read_trace
  generator: identify, set_frequency, get_frequency
  scope: identify, select_channel, read_curve, read_y_multiplier, read_y_zero,
         read_y_offset, read_x_increment
  Optional (add all the manual supports):
  osa: clear_status, get_center_wavelength, get_span, get_resolution, set_video_bandwidth,
       get_video_bandwidth, get_sampling_points, set_reference_level, get_reference_level,
       set_level_offset, get_level_offset, set_smoothing, get_smoothing, start_repeat_sweep,
       stop_sweep, read_error, read_event_status
  generator: set_pulse_width, get_pulse_width, set_amplitude, get_amplitude, set_offset,
       get_offset, set_output, get_output, prepare_burst, set_burst, get_burst,
       set_burst_cycles, get_burst_cycles, set_burst_period, get_burst_period, read_error,
       read_event_status
  scope: read_record_length, set_data_start, set_data_stop, read_x_zero, read_time_scale,
       read_channel_scale, read_trigger_level, stop_acquisition, start_acquisition,
       run_continuous, run_single, force_trigger, get_acquisition_state, set_/get_ pairs for
       time_scale, time_position, trigger_source, trigger_slope, trigger_level, trigger_mode,
       acquisition_mode, averages and, with {channel} in the command (replaced by CH1 ... CH4),
       channel_display, channel_coupling, channel_scale, channel_offset, channel_position;
       read_error, read_event_status
- Every action has either "write" or "query" with {value} as placeholder (Python format,
  e.g. {value:.3f}). Set actions have "value" (type float/int/string/choice/bool, unit, min,
  max) and "readback" pointing to the matching get action. Get actions have "returns".
- Units: wavelengths in nm, frequencies in Hz, times in s, voltages in V, levels in dBm/dB.
  If the instrument expects other units in a command, use the unit of the instrument and
  write it in "unit".
- Values the instrument only accepts from a list (resolution, video bandwidth, points,
  smoothing) are "choice" with entries {command: <exact text for the instrument>,
  label: <readable text>, value: <number in the unit>}; get actions use
  "returns: {type: choice, choices_from: <set action>}".
- osa: read_axis returns {type: csv, fields: [{name: start, unit: nm}, {name: stop, unit: nm},
  {name: points, type: int}]}; read_trace returns {type: float_list, unit: dBm} with the right
  separator ("whitespace" if values are separated by line breaks or spaces); wait_complete is
  a query that answers when the sweep is finished, with a long timeout_ms; add
  safe_state: [stop_sweep] if the instrument has a stop command.
- read_event_status is the query of the standard event status register, normally *ESR?, with
  "returns: {type: int}".
- scope: set_ actions need a readback. Do not add reset, autoset or calibration commands. Add
  transfer_formats (binary and ASCII) with the commands to select them
  and default_transfer_format.
- Mark every command you could not verify in the manual with a YAML comment "# unverified".
- Output only the YAML file.
```

## Schema versions

The schema has its own version (`schema_version`). Profiles of an older version will be
converted or rejected with a clear message when the schema changes; the profile version
(`device.profile_version`) and the profile id are stored in every measurement file.
