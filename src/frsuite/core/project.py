"""Project address, beta status and the text for error reports.

:data:`REPOSITORY_URL` is the **only** place in the program with the address of the repository.
After a move, change it here and in ``pyproject.toml`` (a test compares both).
"""

from __future__ import annotations

import platform
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlencode

from frsuite import __version__

__all__ = [
    "BETA_FEATURES",
    "BETA_NOTICE",
    "ISSUES_URL",
    "REPOSITORY_URL",
    "BetaFeature",
    "new_issue_url",
    "report_text",
]

REPOSITORY_URL = "https://github.com/SamOne25/fiber-resonance-suite"
ISSUES_URL = REPOSITORY_URL + "/issues"

BETA_NOTICE = (
    "Fiber Resonance Suite is still in development and may contain errors. Functions marked "
    "BETA have only been tested with simulated instruments, not with real ones. Please check "
    "important values on the instrument itself. If something does not work, please report it on "
    "GitHub (Help → Report a problem)."
)


@dataclass(frozen=True)
class BetaFeature:
    """A function that has not been tested with real instruments yet."""

    title: str
    reason: str


BETA_FEATURES: dict[str, BetaFeature] = {
    "control_panel": BetaFeature(
        "Instrument control",
        "Tested only with simulated instruments. Check on the instrument that it does what "
        "the program shows.",
    ),
    "scope_control": BetaFeature(
        "Oscilloscope control",
        "The commands for time base, channels, trigger and acquisition come from the command "
        "reference and have never been sent to a real oscilloscope.",
    ),
    "adaptive_scan": BetaFeature(
        "Adaptive frequency scan",
        "Tested only with simulated instruments. Compare it once with a normal scan of the "
        "same range.",
    ),
    "sequence": BetaFeature(
        "Sequences",
        "Tested only with simulated instruments. Try a short sequence before you leave a "
        "long one unattended.",
    ),
}
"""Remove an entry (and the badges using it) once the function has been tested in the lab."""


def report_text(instruments: Iterable[str] = (), error: str = "") -> str:
    """Text of an error report: questions to answer plus version and system.

    Contains no file paths, addresses or serial numbers.

    Args:
        instruments: Descriptions such as ``"osa: Anritsu MS9740A (profile 1.1.0)"``.
        error: Error message, if there is one.
    """
    lines = [
        "**What did you do, and what happened?**",
        "",
        "",
        "**What did you expect?**",
        "",
        "",
    ]
    if error:
        lines += ["**Error message**", "```", error.strip()[-1500:], "```", ""]
    lines += [
        "**System**",
        f"- Fiber Resonance Suite {__version__}, Python {platform.python_version()}, "
        f"{platform.system()} {platform.release()}",
        *(f"- {text}" for text in instruments),
    ]
    return "\n".join(lines)


def new_issue_url(body: str) -> str:
    """Address that opens a new, prefilled issue (nothing is sent until the user submits it)."""
    return f"{ISSUES_URL}/new?{urlencode({'body': body})}"
