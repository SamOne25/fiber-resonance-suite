"""Command line entry point: ``frsuite`` or ``python -m frsuite``.

* ``frsuite [suite|measure|analyze] [--demo] [--legacy] [files ...]`` - start the GUI.
  Modes: normal (only files of the current format), ``--demo`` (simulated instruments),
  ``--legacy`` (also old AIO Control files, with all corrections for their known defects).
* ``frsuite console --profile ID|PATH (--address ADDR | --demo) [-c CMD ...]`` - SCPI console.
* ``frsuite profile list`` / ``frsuite profile check ID|PATH`` - device profiles.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from frsuite import __version__

APPS = ("suite", "measure", "analyze")
TOOLS = ("console", "profile")


def build_parser() -> argparse.ArgumentParser:
    """Create the command line parser for the applications.

    Returns:
        The configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="frsuite",
        description="Measurement and analysis for FBGs, fiber lasers and fiber sensors.",
        epilog="Tools: 'frsuite console --help', 'frsuite profile --help'.",
    )
    parser.add_argument("--version", action="version", version=f"frsuite {__version__}")
    parser.add_argument(
        "app",
        nargs="?",
        default=None,
        choices=APPS,
        help="Which application to start: suite = measurement and analysis, measure, analyze "
        "(default: the start dialog, or the choice saved in the settings).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Start with simulated instruments (demo mode, no hardware needed).",
    )
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="Also read old measurement files (AIO Control .npz/.npy) and correct their known "
        "defects; without it only files of the current format are opened.",
    )
    parser.add_argument("files", nargs="*", help="Measurement files to open (.npz, .npy).")
    return parser


def build_console_parser() -> argparse.ArgumentParser:
    """Create the parser of ``frsuite console``."""
    parser = argparse.ArgumentParser(
        prog="frsuite console",
        description="Send SCPI commands or profile actions to one instrument.",
    )
    parser.add_argument(
        "--profile", required=True, help="Profile id (see 'frsuite profile list') or file."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--address", help="IP address/host or full VISA resource string.")
    target.add_argument("--demo", action="store_true", help="Use the simulated instrument.")
    parser.add_argument("--backend", default="", help="PyVISA backend, e.g. '@py' for pyvisa-py.")
    parser.add_argument(
        "-c",
        "--command",
        action="append",
        default=[],
        help="Run this command and exit (can be given several times).",
    )
    parser.add_argument("--log", action="store_true", help="Show every sent command and answer.")
    return parser


def build_profile_parser() -> argparse.ArgumentParser:
    """Create the parser of ``frsuite profile``."""
    parser = argparse.ArgumentParser(prog="frsuite profile", description="Device profiles.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List the shipped profiles.")
    check = sub.add_parser("check", help="Validate a profile and show which actions it covers.")
    check.add_argument("profile", help="Profile id or path to a YAML/JSON file.")
    return parser


def run_profile(argv: Sequence[str]) -> int:
    """Run ``frsuite profile``; returns the exit code (1 = invalid or not usable)."""
    from frsuite.instruments.profile import (
        ProfileError,
        coverage,
        list_shipped_profiles,
        load_profile,
    )

    args = build_profile_parser().parse_args(argv)
    if args.command == "list":
        for pid in list_shipped_profiles():
            p = load_profile(pid)
            print(f"{pid:<24} {p.role:<10} {p.label}")
        return 0
    try:
        profile = load_profile(args.profile)
    except ProfileError as exc:
        print(exc)
        return 1
    except OSError as exc:
        print(f"cannot read '{args.profile}': {exc}")
        return 1
    print(f"{profile.label} ({profile.id}, version {profile.version or '-'}): valid")
    cov = coverage(profile)
    print(cov.to_text())
    return 0 if cov.usable else 1


def run_console(argv: Sequence[str]) -> int:
    """Run ``frsuite console``; returns the exit code."""
    from frsuite.core.settings import Settings
    from frsuite.instruments import console, factory, limits, profile, simulation
    from frsuite.instruments.instrument import InstrumentError
    from frsuite.instruments.transport import TransportError

    args = build_console_parser().parse_args(argv)

    def log(level: str, source: str, message: str) -> None:
        if args.log or level in ("warning", "error"):
            print(f"  [{level}] {message}")

    lab = simulation.SimLab() if args.demo else None
    guard = limits.GeneratorGuard(limits.GeneratorLimits.from_settings(Settings.load()))
    try:
        inst = factory.open_instrument(
            args.profile, args.address, lab=lab, log=log, backend=args.backend, guard=guard
        )
    except (profile.ProfileError, InstrumentError, TransportError, ValueError, OSError) as exc:
        print(f"cannot open the instrument: {exc}")
        return 1
    con = console.ScpiConsole(inst, lab)
    try:
        if args.command:
            failed = False
            for cmd in args.command:
                for line in con.execute(cmd):
                    failed |= line.startswith("ERROR")
                    print(line)
            return 1 if failed else 0
        print(f"{inst.info.idn_raw or inst.profile.label} - 'help' for help, 'quit' to leave")
        while not con.finished:
            try:
                line = input(con.prompt)
            except (EOFError, KeyboardInterrupt):
                print()
                break
            for out in con.execute(line):
                print(out)
        return 0
    finally:
        inst.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line interface.

    Args:
        argv: Command line arguments without the program name. ``None`` uses ``sys.argv``.

    Returns:
        The process exit code.
    """
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "console":
        return run_console(args_list[1:])
    if args_list and args_list[0] == "profile":
        return run_profile(args_list[1:])
    if args_list and args_list[0].lower().endswith((".npz", ".npy")):
        args_list.insert(0, "suite")  # "frsuite file.npz" opens the file in the suite
    args = build_parser().parse_intermixed_args(args_list)
    from frsuite.apps.suite.app import run

    return run(args.app, args.demo, args.files, legacy=args.legacy)


if __name__ == "__main__":
    raise SystemExit(main())
