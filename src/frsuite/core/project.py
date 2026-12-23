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
    "USED_PROFILES",
    "BetaFeature",
    "device_feedback_text",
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
    level: str = "BETA"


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
    "other_instrument": BetaFeature(
        "Other instrument",
        "The program has not been used with this instrument so far. Its commands may be wrong: "
        "compare the values with the instrument.",
    ),
    "profile_wizard": BetaFeature(
        "New instrument with the help of an AI",
        "Tested only with simulated instruments. The commands come from an AI and can be wrong.",
    ),
    "burst": BetaFeature(
        "Burst mode",
        "Never tested on a real generator, and it may not work at all. The commands come from the "
        "documentation of the Keysight 33500 series. Watch the signal on an oscilloscope.",
        level="SUPER BETA",
    ),
}
"""Remove an entry (and the badges using it) once the function has been tested in the lab."""


USED_PROFILES = ("anritsu-ms9740a", "keysight-33500b", "tektronix-dpo7354")
"""Shipped profiles of the instruments the program has been used with."""


def device_feedback_text(label: str, profile_id: str) -> str:
    """Text for the feedback about an instrument that is not in :data:`USED_PROFILES`.

    Contains no address and no serial number.
    """
    return "\n".join(
        [
            f"**Instrument:** {label} (profile `{profile_id}`)",
            "",
            "**What works?** (connect, read, send, measure)",
            "",
            "",
            "**What does not work?**",
            "",
            "",
            "**Firmware version** (from the *IDN? answer, please leave out the serial number)",
            "",
            "",
            "**May the profile be added to the program?** If yes, please attach the YAML file "
            "(Tools → Profile editor). It contains no address.",
            "",
            "",
            "**System**",
            f"- Fiber Resonance Suite {__version__}, Python {platform.python_version()}, "
            f"{platform.system()} {platform.release()}",
        ]
    )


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


def new_issue_url(body: str, title: str = "") -> str:
    """Address that opens a new, prefilled issue (nothing is sent until the user submits it)."""
    query = {"title": title, "body": body} if title else {"body": body}
    return f"{ISSUES_URL}/new?{urlencode(query)}"
