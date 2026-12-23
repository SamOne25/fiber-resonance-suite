# Architecture

## Layers

```mermaid
flowchart TB
  APPS["apps: measure / analyze / suite (Qt)"]
  GUI["gui_common: shared Qt widgets"]
  ACQ["acquisition: engine, measurement plans, journal, recovery, safety"]
  INS["instruments: profiles, validation, transports (VISA / simulation), roles"]
  ANA["analysis: peak, line width, baseline, power, resonator, frequency scan, hop, trend, pulse"]
  IO["io: file format v2, journal files, legacy readers, export"]
  CORE["core: units, metadata schema, settings, logging, paths"]
  APPS --> GUI
  GUI --> ACQ
  GUI --> ANA
  GUI --> IO
  ACQ --> INS
  ACQ --> ANA
  ACQ --> IO
  INS --> CORE
  ANA --> CORE
  IO --> CORE
```

A layer may only import from layers below it. `instruments`, `analysis` and `io` are independent
of each other. The rules are enforced by import-linter (`lint-imports`, configured in
`pyproject.toml`):

1. `apps > gui_common > acquisition > (instruments | analysis | io) > core`
2. `core`, `io`, `analysis`, `instruments` and `acquisition` never import `PySide6`, `pyqtgraph`
   or `matplotlib`.

This keeps the analysis usable as a plain Python library and allows splitting the project later
into separate distributions (`frsuite-core`, `frsuite-measure`, `frsuite-analyze`) without
moving code.

## Threading model

- The **GUI thread** only draws and reacts to user input.
- The **measurement engine** (`acquisition.engine.Engine`) runs in a worker thread and is the only
  component that talks to the instruments. The GUI sends commands (`pause`, `resume`, `stop`)
  and receives events (`StateChanged`, `Progress`, `SweepAcquired`, `LogMessage`, `Finished`)
  through a plain callback; `gui_common` translates them into Qt signals.
- Questions to the user (manual parameters, failed commands, "continue after this round?",
  "save on stop?") go through an `Interaction` object; the GUI implementation shows a dialog and
  blocks the worker thread until it is answered. `AutoInteraction` answers without a user
  (scripts, tests).
- In the GUI, `gui_common.engine_bridge` does both: `EventBridge` re-emits engine events as a
  Qt signal, `GuiInteraction` sends each question to the GUI thread and blocks the worker
  until the dialog is answered (when the window closes, safe default answers are given).
- Instrument commands the GUI starts outside a measurement (frequency, settings, scope
  snapshot, instrument control, console) run in worker threads one after another (`run_async(serial=True)`).
- Python's cyclic garbage collection runs only in the GUI thread
  (`gui_common.worker.GuiGarbageCollector`): a worker thread must never delete Qt objects.
- Every finished sweep is written to a journal folder before the next one starts
  (`acquisition.store.JournalStore`); with crash-safe saving off the sweeps are kept in memory
  (`MemoryStore`); live mode saves nothing (`NullStore`).

## Measurement flow

A **plan** (`acquisition.plan`) is pure data and produces numbered steps. The engine executes
each step:

1. send the instrument settings of the step (empty value = keep, nothing sent; OSA points
   before span),
2. wait the settling time after a frequency change (default 0.2 s),
3. ask for manual parameters (value → "please set"; empty → "has it changed?"),
4. wait the row delay,
5. OSA sweep, read the recorded scope channels,
6. store the sweep with all settings in effect (read back), the raw peak and the timing,
7. report progress; hops ask after a round if configured.

Pause and stop act between sweeps and interrupt waiting times immediately. A failing
instrument command pauses the measurement and asks: retry, skip, skip always, or abort
(the measured part is saved). Unexpected errors end the measurement as `failed` and save it.
A plan may be **dynamic** (`AdaptiveScanPlan`): the engine passes the peak level of every sweep
to `Plan.observe`, and later steps depend on it. Their step indices do not depend on what was
found, so resuming works as for fixed plans.

A **sequence** (`acquisition.sequence`) is a list of measurement, settings and waiting blocks.
`SequenceRunner` has the control methods of the engine and runs one engine per measurement, so
every file is the same as from a measurement started by hand.

After an abort the instruments go into the safe state of their profile and, optionally, the
generator output is switched off.

Because step numbers are deterministic, an interrupted measurement can be **resumed** from its
journal: done steps are skipped, their settings are sent again before the next step, and the
last manual values are taken over. `acquisition.recovery` lists interrupted measurements and
rescues them as `recovered`.

## Repository layout

```
src/frsuite/
  core/           units, metadata schema, settings, logging, paths
  io/             file format v2, journal, legacy readers, export
  analysis/       calculations with processing log
  instruments/    profiles/ (shipped YAML), schema/ (JSON schema), transports, simulation, roles,
                  procedures (OSA sweep, scope read-out), factory, console
  acquisition/    plan, engine, events (+ Interaction), store, recovery, demo
  gui_common/     Qt widgets (incl. tooltips in two levels, tooltip_texts.py, help panel)
  apps/           measure/ (measurement GUI, stage 6), analyze/ (analysis GUI, stage 7:
                  compute.py and explain.py without Qt, one module per view), suite/ (main window)
docs/             decisions, architecture, calculations, device profiles, user/developer guides
examples/         synthetic example data and scripts
tests/            pytest suite (simulated instruments, synthetic data)
```
