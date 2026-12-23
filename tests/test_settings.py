"""Program settings with two levels and persistent hints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from frsuite.core.settings import (
    DEFINITIONS,
    Settings,
    adopt_old_config,
    config_dir,
    default_data_dir,
)


def test_defaults_and_levels() -> None:
    s = Settings()
    assert s.get("export.decimal") == ","
    assert s.get("saving.crash_safe") is True
    assert s.get("timing.settling_time_s") == 0.2
    levels = {d.level for d in DEFINITIONS}
    assert levels == {"basic", "advanced"}
    assert len({d.key for d in DEFINITIONS}) == len(DEFINITIONS)


def test_set_validates() -> None:
    s = Settings()
    s.set("timing.settling_time_s", 0.5)
    assert s.get("timing.settling_time_s") == 0.5
    with pytest.raises(ValueError, match="below"):
        s.set("timing.settling_time_s", -1)
    with pytest.raises(ValueError, match="not one of"):
        s.set("export.decimal", ";")
    with pytest.raises(ValueError, match="true/false"):
        s.set("saving.crash_safe", "yes")
    s.set("export.decimal", ",")  # equal to the default: not stored
    assert "export.decimal" not in s.values


def test_round_trip_and_unknown_keys(tmp_path: Path) -> None:
    p = tmp_path / "settings.json"
    s = Settings(path=p)
    s.set("export.decimal", ".")
    s.hide_hint("startup.units", "Check the instrument units")
    s.extra["future.key"] = 42
    s.save()
    back = Settings.load(p)
    assert back.get("export.decimal") == "."
    assert back.hint_hidden("startup.units")
    assert back.extra == {"future.key": 42}
    back.show_hint_again("startup.units")
    assert not back.hint_hidden("startup.units")


def test_invalid_values_fall_back_with_warning(tmp_path: Path) -> None:
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"values": {"export.decimal": "x", "logging.backups": 3}}))
    s = Settings.load(p)
    assert s.get("export.decimal") == ","
    assert s.get("logging.backups") == 3
    assert any("export.decimal" in w for w in s.warnings)


def test_damaged_file_gives_defaults(tmp_path: Path) -> None:
    p = tmp_path / "settings.json"
    p.write_text("{not json")
    s = Settings.load(p)
    assert s.get("export.decimal") == ","
    assert s.warnings


def test_reset_one_level() -> None:
    s = Settings()
    s.set("export.decimal", ".")
    s.set("timing.settling_time_s", 1.0)
    s.reset("advanced")
    assert s.get("export.decimal") == "."
    assert s.get("timing.settling_time_s") == 0.2
    s.reset()
    assert s.values == {}


def test_config_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRSUITE_CONFIG_DIR", str(tmp_path))
    assert config_dir() == tmp_path


def test_settings_and_data_folder_of_the_old_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FRSUITE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    new = config_dir()
    assert adopt_old_config() is None  # nothing to copy
    assert default_data_dir().parent.name == "Fiber Resonance Suite"
    old = new.with_name("fbgsuite" if new.name == "frsuite" else "FBG Suite")
    (old / "logs").mkdir(parents=True)
    (old / "settings.json").write_text("{}", encoding="utf-8")
    assert adopt_old_config() == old
    assert (new / "settings.json").exists()
    assert not (new / "logs").exists()
    assert (old / "settings.json").exists()
    assert adopt_old_config() is None  # only once
    (tmp_path / "Documents" / "FBG Suite" / "Measurements").mkdir(parents=True)
    assert default_data_dir().parent.name == "FBG Suite"
