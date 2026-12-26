"""Categories for marked ranges: name and colour, stored in the configuration folder.

A range keeps the key and the name of its category in the analysis file, so it can still be read
if the category was deleted or the file is opened on another computer.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from frsuite.io._atomic import write_json_atomic

__all__ = ["DEFAULT_KINDS", "NEW_COLORS", "KindList", "RangeKind", "new_key"]

log = logging.getLogger(__name__)

GREY = "#7f7f7f"
NEW_COLORS = ("#1f77b4", "#ff7f0e", "#17becf", "#e377c2", "#bcbd22", "#8c564b")
"""Colours offered for new categories, one after the other."""


@dataclass(frozen=True)
class RangeKind:
    """One category: key in the files, name shown, colour ``#rrggbb``."""

    key: str
    name: str
    color: str = GREY


DEFAULT_KINDS = (
    RangeKind("good", "Good", "#2ca02c"),
    RangeKind("ghost", "Ghost peak", "#9467bd"),
    RangeKind("anomaly", "Anomaly", "#d62728"),
    RangeKind("other", "Other", GREY),
)


def new_key(name: str, used: Sequence[str]) -> str:
    """Key of a new category made from its name (``Side peak`` → ``side_peak``)."""
    base = re.sub(r"\W+", "_", name.strip().lower()).strip("_") or "kind"
    key, n = base, 2
    while key in used:
        key, n = f"{base}_{n}", n + 1
    return key


class KindList:
    """Categories of the program; read once, stored when they are changed."""

    def __init__(self, path: Path | None = None) -> None:
        """Read the categories (``None`` = not stored; the default ones if there is no file)."""
        self.path = path
        self.kinds: list[RangeKind] = self._read() or list(DEFAULT_KINDS)

    def _read(self) -> list[RangeKind]:
        if self.path is None or not self.path.is_file():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            kinds = [RangeKind(str(k["key"]), str(k["name"]), str(k["color"])) for k in data]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("Categories in %s cannot be read: %s", self.path, exc)
            return []
        ok = [k for k in kinds if k.key and k.name and re.fullmatch(r"#[0-9a-fA-F]{6}", k.color)]
        return list({k.key: k for k in ok}.values())

    def set(self, kinds: Sequence[RangeKind]) -> None:
        """Use and store other categories.

        Raises:
            ValueError: If there is none, or a name is empty or used twice.
            OSError: If they cannot be stored.
        """
        names = [k.name.strip().lower() for k in kinds]
        if not names:
            raise ValueError("At least one category is needed")
        if "" in names:
            raise ValueError("Every category needs a name")
        if len(set(names)) < len(names):
            raise ValueError("Two categories have the same name")
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(
                self.path, [{"key": k.key, "name": k.name, "color": k.color} for k in kinds]
            )
        self.kinds = list(kinds)

    def get(self, key: str, name: str = "") -> RangeKind:
        """Category of a range; a grey one with the stored name if it does not exist (any more)."""
        known = (*self.kinds, *(DEFAULT_KINDS if not name else ()))
        found = next((k for k in known if k.key == key), None)
        return found or RangeKind(key, name or key)
