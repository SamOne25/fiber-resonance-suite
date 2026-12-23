# Contributing to Fiber Resonance Suite

Thank you for your interest in improving Fiber Resonance Suite.

## Ground rules

- **Language:** code, comments, docstrings, GUI texts and documentation are in English.
- **Architecture:** respect the layers described in [`docs/architecture.md`](docs/architecture.md).
  `core`, `io`, `analysis`, `instruments` and `acquisition` must never import Qt or plotting
  libraries. This is checked automatically by `lint-imports`.
- **Calculations:** every calculation has a docstring with formula, assumptions and source, and
  tests with known results (for example a synthetic Gaussian peak with known width). Changes to a
  calculation that alter results must be described in `docs/calculations.md` and the changelog.
- **Logging:** use the `logging` module, never `print` (except in the command line entry point).
- **Data:** never commit real measurement data, personal paths or settings. Example data in
  `examples/` is synthetic.
- **Decisions:** larger design decisions are recorded in [`docs/decisions.md`](docs/decisions.md).

## Setup

```bash
python -m pip install -e ".[dev]"
```

## Before opening a pull request

```bash
ruff check . && ruff format --check .
lint-imports
mypy
pytest
```

Tests that need real instruments are marked `hardware` and tests that need real measurement files
are marked `local_data`; neither runs in CI. Set `FRSUITE_LOCAL_DATA` to a folder with your own
files to run the `local_data` tests locally.

## Reporting bugs

Use *Help → Report a problem* in the program: it opens a GitHub issue with the program version and the
instrument profiles filled in. Please describe what you did and attach the log (*Tools → Log*,
*Save as ...*) after checking it for folder names and addresses.
