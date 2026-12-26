# Developer guide

How the code is organised, how to check a change and how to extend the program. The design
decisions are in [decisions.md](decisions.md), the layers and the threading model in
[architecture.md](architecture.md), every formula in [calculations.md](calculations.md).

## Setting up

```
git clone https://github.com/SamOne25/fiber-resonance-suite.git
cd fiber-resonance-suite
python -m venv .venv
.venv/Scripts/activate          # Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"
```

`[dev]` installs all extras plus pytest, pytest-qt, ruff, mypy and import-linter. The base
package needs only NumPy and SciPy; the analysis can be used as a plain library:

```python
from frsuite.io import open_measurement
from frsuite.analysis.spectrum import analyze_spectrum

mf = open_measurement("0001_single_sweep_101500.npz")
sp = mf.sweep_spectrum(0)  # columns: nm, dBm, mW
result = analyze_spectrum(sp[:, 0], sp[:, 1], rbw_nm=0.03)
print(result.peak.wavelength_nm, result.width_nm)
print(result.log.to_text())  # how it was calculated
```

Start the GUI with `frsuite --demo` (simulated instruments). `FRSUITE_CONFIG_DIR` points the
configuration folder somewhere else (useful for a clean test run).

## Checks

Every push runs these on Windows and Linux with Python 3.11 and 3.13
(`.github/workflows/tests.yml`); run them before committing:

```
ruff check .
ruff format --check .
lint-imports
mypy
pytest
```

- **ruff**: style, import order, Google docstrings (every public module, class and function).
- **lint-imports**: the layer rules (see below).
- **mypy**: strict typing of `src/`. Code must also pass on Python 3.11 with older NumPy.
- **pytest**: GUI tests use pytest-qt; on a machine without display set
  `QT_QPA_PLATFORM=offscreen`. Markers: `gui`, `hardware` (real instruments, never in CI),
  `local_data` (real measurement files; set `FRSUITE_LOCAL_DATA` to their folder - they are
  never committed).

Tip: the Qt test output can be long; write it to a file (`pytest > out.txt`) instead of piping
it through a filter.

## Layers

```
apps  >  gui_common  >  acquisition  >  instruments | analysis | io  >  core
```

A package imports only from packages to its right. `core`, `io`, `analysis`, `instruments` and
`acquisition` never import Qt or plotting libraries. In `apps/analyze`, `compute.py` and
`explain.py` hold the calculations of the views without Qt, so they are tested without a
display.

| Package | Content |
|---|---|
| `core` | units (`core.units`), data model and metadata (`core.model`), settings (`core.settings`), favourites |
| `io` | file format v2, journal, legacy readers, CSV/Excel export, notes files |
| `analysis` | peak, line shapes, spectrum evaluation, pulses, resonator, frequency scan, series, classification; every function returns a `ProcessingLog` |
| `instruments` | profiles (YAML + JSON schema), transports (VISA, simulation), procedures, console |
| `acquisition` | measurement plans, engine (worker thread), events and `Interaction`, journal store, recovery |
| `gui_common` | shared Qt widgets: docking, settings dialog, hints, guided tour, tooltips, help panel, notifications, log, instrument manager, console, profile editor, data panel, plots, figure export |
| `apps` | `measure` (measurement tab and panels), `analyze` (analysis tab and views), `suite` (main window, start-up) |

## Conventions

- English for code, comments, GUI texts and documents.
- **SI units inside the program**; conversion happens only at the instrument (profile units) and
  in the GUI (display units). Wavelengths in the analysis are in nm, powers in mW - the names say
  so (`peak_nm`, `p_line_mw`).
- Every calculated result carries a `ProcessingLog` (method, formula, parameters, intermediate
  values, warnings). Never return a bare number from a new analysis function.
- A calculation change that alters earlier results is documented in `calculations.md` (with
  **Change:** and its impact) before it is made.
- Instrument commands only in device profiles, never in Python code.
- Every design decision goes into `decisions.md` (new number, or the old number with a note).

## Recipes

### A new setting

Add one `SettingDef` to `DEFINITIONS` in `core/settings.py` (key, label, type, default, level
`basic`/`advanced`, group, help text). The settings dialog, the defaults, saving and validation
follow automatically. Read it with `settings.get("group.key")`.

### A tooltip

1. Add a `Tip(short, extended)` to `TIPS` in `gui_common/tooltip_texts.py`. The short text is
   one line; the extended text explains what the program does, which commands are sent, the
   formula and the limits. Markup: blank line = paragraph, `- ` = bullet, backticks = code,
   `**bold**`.
2. In the widget code: `set_tip(widget, "area.key")`. For form rows call
   `label_tips(form)` afterwards so the labels get the same tooltip. Text known only at run
   time (e.g. the SCPI command of a profile action) goes into `set_tip(..., extra=...)`.

`TooltipFilter` (installed by the main window) chooses the short or the extended text when the
tooltip appears, so no widget has to be updated when the user switches the level. A test
checks that every key used in the code exists and that no text is empty.

### A help topic

The help panel shows the Markdown files listed in `DOCUMENTS` in `gui_common/help_panel.py`;
they are the files of `docs/` (also included in the wheel as `frsuite/docs`). Headings become
the table of contents and the targets of links (`calculations.md#4-spectrum-evaluation`).
Context help (F1) maps the visible tab or analysis view to a heading in `CONTEXT_HELP`
(`apps/suite/main_window.py`); a test checks that every heading exists. Keep headings stable or
update the map.

### A value in tables, trends and exports

Add a `Quantity` to `_Q` in `apps/analyze/compute.py` (key, label, unit, getter from
`SweepEval`). It then appears in the result tables, the trend axes, the hop comparison and the
exports. If it needs a new calculation, do it in `_evaluate` and store the result in a new
`SweepEval` field; add its explanation to `explain_sweep` in `apps/analyze/explain.py`.

### An analysis view

Subclass `AnalysisPage` (`apps/analyze/base.py`) and add it to a
group in `AnalysisTab.groups` (`AnalysisTab.pages` is the flat list in the same order):

- `title` - tab title (also the key for context help),
- `refresh()` - recalculate and redraw from `self.ctx` (selection, files, parameters); called only
  when the view is visible and outdated,
- `table()` - rows of the results export and the parameters of the view,
- `plot_widgets()` - plots for the figure export,
- `explain_method`, `explain_formula`, `explain_doc` or `explain_view()` - for
  "How was this calculated?".

A view made of **tiles** subclasses `PanelPage` (`apps/analyze/panels.py`): `build_panels()` takes the
tiles with key, title, widget, place and visibility and adds the *Tiles* menu, *Reset layout* and the
stored arrangement. Calculations go into modules without Qt (`series.py`, `plot_spec.py`).

Every plot needs a section in `docs/plots.md` and `add_plot_help(plot, "<heading>")`
(`gui_common/plot_help.py`); tables with an own section are named in `extra_topics`.

### A panel of the main window

Add it in `MainWindow` with `self.docks.add(...)` and name it in `TAB_PANELS` for the tabs where it is
visible at first. The set of every tab is stored in `tab_panels.json`.

### A measurement mode

Write a `Plan` subclass in `acquisition/plan.py`: it is pure data and yields numbered `Step`s
(settings per role, manual values, delay, note). The engine runs any plan; because step numbers
are deterministic, resuming works without extra code. Add the mode to `MODES`
(`apps/measure/control_bar.py`) and a panel in `apps/measure/` that builds the plan.

### A new instrument or role

Usually only a profile is needed (see [Device profiles](device_profiles.md)). A new role (e.g.
a power meter) needs its actions in `instruments/roles.py`, a simulation in the simulated
transport, and a place in the engine that reads or sets it.

### Metadata and file format

The metadata schema is versioned (`docs/metadata_schema.md`, `core.model`). New fields are
optional with a sensible default so older files stay readable. Old file layouts are read by
`io`, never by changing old files; every adaptation is reported in the load notes.

## Documentation

- `docs/user_guide.md` - for users; shown in the program (F1).
- `docs/calculations.md` - every formula with assumptions and changes.
- `docs/file_format.md`, `docs/metadata_schema.md` - the files.
- `docs/device_profiles.md` - profiles and the AI prompt.
- `docs/architecture.md`, this guide, `docs/decisions.md` - for developers.

When a change is visible to users, update the user guide and the tooltip texts in the same
commit.

## Releases

The version is in `src/frsuite/__init__.py`. The licence is PolyForm Noncommercial 1.0.0
(decision A2): no commercial use or resale. Stage 9 adds the Windows build and the first
release.
