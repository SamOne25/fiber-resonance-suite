# Fiber Resonance Suite

**For fiber Bragg gratings (FBG), fiber lasers and fiber sensors.** Measurement and analysis
software for setups with an optical spectrum analyzer (OSA), a function generator and an
oscilloscope.

> **Status: beta.** Some of the newer functions have only been tested with simulated instruments
> so far. Data model, file IO (current and legacy formats,
> crash-safe journal), the complete analysis library, the instrument layer (device profiles,
> VISA, simulated instruments, SCPI console), the measurement engine, the measurement GUI, the
> analysis GUI and the built-in help (two-level tooltips, help panel with search, "How was this
> calculated?") are done. See the
> [user guide](docs/user_guide.md), the [developer guide](docs/developer_guide.md) and
> [`docs/decisions.md`](docs/decisions.md) for the design decisions and the roadmap.

The program may still contain errors. Please report them as a
[GitHub issue](https://github.com/SamOne25/fiber-resonance-suite/issues) or with *Help → Report a problem*.

## Origin

Fiber Resonance Suite (first called *FBG Suite*) grew out of my own earlier program
**OSA-Wavegen-Scope-Control** (formerly *AIO Control*) and the analysis viewer that went with it. It is the AI-upgraded version: both programs were
merged, reworked and extended with the help of an AI assistant (Claude).

## What it will do

**Measurement**
- Live mode, single sweep, frequency scan (pause, stop, resume), parameter scan (editable table,
  manual steps) and multi-frequency hop (up to 6 frequencies in a user-defined order).
- Instruments described by device profiles (YAML + JSON schema) instead of hard-coded commands;
  shipped profiles for Anritsu MS9740A, Keysight 33500B and Tektronix DPO7354.
- Instrument control panel for all three instruments, adaptive frequency scan and unattended
  sequences (**beta**: tested only with simulated instruments so far).
- SCPI console, profile editor, demo mode with simulated instruments.
- Crash-safe saving: every sweep is written immediately; interrupted measurements can be recovered
  and resumed.

**Analysis** (also usable as a Python library without GUI)
- Peak wavelength (raw maximum, Gaussian fit with uncertainty, further methods), line width at
  selectable levels with baseline and RBW handling, power and pulse energy, peak power with
  selectable or measured pulse shape.
- Frequency scan evaluation: harmonics, fiber length, dispersion correction, length mapping,
  heatmap; mark ranges with own categories, measure distances (Hz, ns, m), save the analysis beside
  the measurement.
- Frequency and parameter scans as tiles in four places, with tabs and own windows (also on a second
  screen); play through the sweeps, compare sweeps and files, plot builder for own diagrams.
- Every plot has a **?** that explains what it shows and how it is calculated.
- Trends and threshold fits, multi-frequency hop comparison, publication-ready export
  (PNG/SVG/PDF, CSV, Excel) including all parameters used.
- Every result shows how it was calculated.

## Installation (development)

Requires Python 3.11 or newer.

```bash
git clone https://github.com/SamOne25/fiber-resonance-suite.git
cd fiber-resonance-suite
python -m pip install -e ".[dev]"
```

Optional extras: `instruments`, `gui`, `excel`, `measure`, `analyze`, `all`, `dev`.
The base package (`pip install fiber-resonance-suite`) only needs NumPy and SciPy.

## Quick start

```bash
frsuite --version
frsuite measure --demo     # measurement GUI with simulated instruments

# device profiles and SCPI console (needs the 'instruments' extra)
frsuite profile list
frsuite profile check my_osa.yaml
frsuite console --profile anritsu-ms9740a --demo          # simulated OSA
frsuite console --profile keysight-33500b --address 192.168.1.20
```

See [`docs/device_profiles.md`](docs/device_profiles.md) for writing a profile for another
instrument (including a ready-made prompt for generating one from a programming manual).

## Development

```bash
ruff check . && ruff format --check .   # lint and formatting
lint-imports                            # architecture rules
mypy                                    # type checking
pytest                                  # tests
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/architecture.md`](docs/architecture.md).

## License

[PolyForm Noncommercial 1.0.0](LICENSE): free for personal use, research, teaching and
non-profit organisations; any commercial use, including selling the software, is not
permitted without a separate licence from the authors.
