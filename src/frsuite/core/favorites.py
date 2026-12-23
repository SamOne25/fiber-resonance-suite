"""Favourite frequencies with names and keyboard shortcuts (stage 6, Phase 1 proposal 11).

Favourites are stored as JSON (``favorites.json`` in the user configuration folder) and are
offered everywhere a frequency is entered: the frequency control, the frequency scan and the
multi-frequency hop.
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Favorite", "FavoriteStore"]

log = logging.getLogger(__name__)

FAVORITES_VERSION = 1


@dataclass
class Favorite:
    """One favourite frequency.

    Attributes:
        name: Name shown in lists (e.g. "Grating 2").
        frequency_hz: Frequency in Hz.
        shortcut: Optional keyboard shortcut (e.g. ``"Ctrl+1"``).
    """

    name: str
    frequency_hz: float
    shortcut: str = ""

    def label(self) -> str:
        """Text for lists: ``"Grating 2 (200032 Hz)"``."""
        return f"{self.name} ({self.frequency_hz:.6g} Hz)"


class FavoriteStore:
    """List of favourites with persistence.

    Args:
        path: JSON file (``None`` = memory only).
    """

    def __init__(self, path: Path | None = None) -> None:
        """Create the store and read the file if it exists."""
        self.path = path
        self.items: list[Favorite] = []
        self.warnings: list[str] = []
        if path is not None and path.exists():
            self._load(path)

    def __iter__(self) -> Iterator[Favorite]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def _load(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            entries = data.get("favorites", []) if isinstance(data, dict) else []
            for e in entries:
                f = float(e["frequency_hz"])
                if not (math.isfinite(f) and f > 0):
                    raise ValueError(f"invalid frequency {f}")
                self.items.append(Favorite(str(e["name"]), f, str(e.get("shortcut", ""))))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.warnings.append(f"Favourites cannot be read ({exc}).")
            log.warning("favorites.json cannot be read: %s", exc)

    def save(self) -> None:
        """Write the file atomically (no-op without a path)."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": FAVORITES_VERSION,
            "favorites": [
                {"name": f.name, "frequency_hz": f.frequency_hz, "shortcut": f.shortcut}
                for f in self.items
            ],
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, name: str, frequency_hz: float, shortcut: str = "") -> Favorite:
        """Add a favourite or update the one with the same name.

        Raises:
            ValueError: Empty name, invalid frequency or a shortcut used by another favourite.
        """
        name = name.strip()
        if not name:
            raise ValueError("the favourite needs a name")
        if not (math.isfinite(frequency_hz) and frequency_hz > 0):
            raise ValueError("the frequency must be a positive number")
        shortcut = shortcut.strip()
        if shortcut:
            other = self.by_shortcut(shortcut)
            if other is not None and other.name != name:
                raise ValueError(f"the shortcut {shortcut} is already used by '{other.name}'")
        existing = self.by_name(name)
        if existing is not None:
            existing.frequency_hz = float(frequency_hz)
            existing.shortcut = shortcut
            return existing
        fav = Favorite(name, float(frequency_hz), shortcut)
        self.items.append(fav)
        return fav

    def remove(self, name: str) -> bool:
        """Remove a favourite by name; returns True if it existed."""
        before = len(self.items)
        self.items = [f for f in self.items if f.name != name]
        return len(self.items) != before

    def by_name(self, name: str) -> Favorite | None:
        """Favourite with this name."""
        return next((f for f in self.items if f.name == name), None)

    def by_shortcut(self, shortcut: str) -> Favorite | None:
        """Favourite with this shortcut (case-insensitive)."""
        key = shortcut.strip().lower()
        return next((f for f in self.items if f.shortcut and f.shortcut.lower() == key), None)
