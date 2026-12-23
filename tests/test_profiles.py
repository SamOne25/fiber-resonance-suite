"""Tests for device profiles: schema, loader, cross-checks and role coverage (stage 3)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from frsuite.__main__ import main
from frsuite.instruments.procedures import SCOPE_CHANNEL_SETTINGS, SCOPE_SETTINGS
from frsuite.instruments.profile import (
    ProfileError,
    coverage,
    list_shipped_profiles,
    load_profile,
    parse_profile,
)
from frsuite.instruments.roles import ROLES

SHIPPED = ["anritsu-ms9740a", "keysight-33500b", "manual-power-supply", "tektronix-dpo7354"]


def minimal_generator() -> dict[str, Any]:
    return {
        "schema": "frsuite.device-profile",
        "schema_version": 1,
        "device": {"id": "my-generator", "label": "My generator", "role": "generator"},
        "connection": {"interface": "visa"},
        "actions": {
            "identify": {"query": "*IDN?", "returns": {"type": "idn"}},
            "set_frequency": {
                "write": "FREQ {value:.3f}",
                "value": {"type": "float", "unit": "Hz", "min": 0},
                "readback": "get_frequency",
            },
            "get_frequency": {"query": "FREQ?", "returns": {"type": "float", "unit": "Hz"}},
        },
    }


def test_shipped_profiles_are_listed() -> None:
    assert list_shipped_profiles() == SHIPPED


@pytest.mark.parametrize("pid", SHIPPED)
def test_shipped_profiles_are_valid_and_usable(pid: str) -> None:
    profile = load_profile(pid)
    assert profile.id == pid
    assert profile.role in ROLES
    cov = coverage(profile)
    assert cov.usable, cov.to_text()
    assert not cov.missing_required


def test_osa_profile_details() -> None:
    p = load_profile("anritsu-ms9740a")
    assert p.properties["detection_limit_dbm"] == -120
    assert p.safe_state == ["stop_sweep"]
    assert p.resource("192.168.1.10") == "TCPIP0::192.168.1.10::inst0::INSTR"
    assert p.resource("GPIB0::8::INSTR") == "GPIB0::8::INSTR"
    assert p.actions["read_trace"].log == "summary"


def test_scope_profile_control_actions() -> None:
    p = load_profile("tektronix-dpo7354")
    for key in (*SCOPE_SETTINGS, *SCOPE_CHANNEL_SETTINGS):
        assert p.has(f"set_{key}"), key
        assert p.has(f"get_{key}"), key  # everything that can be set is read back
    for action in ("run_continuous", "run_single", "stop_acquisition", "force_trigger"):
        assert p.has(action)
    assert "*RST" not in " ".join(str(a.write) for a in p.actions.values())
    assert p.default_transfer_format == "rp2"
    assert set(p.transfer_formats) == {"rp2", "ri2", "ascii"}


def test_minimal_profile_and_coverage_report() -> None:
    p = parse_profile(minimal_generator(), "test")
    cov = coverage(p)
    assert cov.usable
    assert "set_pulse_width" in cov.missing_optional
    text = cov.to_text()
    assert "Usable: yes" in text


def test_missing_required_action_makes_profile_unusable() -> None:
    data = minimal_generator()
    del data["actions"]["get_frequency"]
    del data["actions"]["set_frequency"]["readback"]
    cov = coverage(parse_profile(data, "test"))
    assert not cov.usable
    assert cov.missing_required == ["get_frequency"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d["device"].update(role="laser"), "role"),
        (lambda d: d["device"].update(id="My Generator"), "id"),
        (lambda d: d.update(schema_version=99), "schema_version"),
        (lambda d: d["actions"]["set_frequency"].update(readback="get_nothing"), "get_nothing"),
        (lambda d: d["actions"]["get_frequency"].pop("query"), "get_frequency"),
        (
            lambda d: d["actions"].update(identify={"query": "*IDN?", "returns": {"type": "x"}}),
            "type",
        ),
        (lambda d: d["actions"]["set_frequency"].pop("value"), "{value}"),
        (lambda d: d.update(safe_state=["switch_off"]), "switch_off"),
    ],
)
def test_invalid_profiles_give_readable_errors(change: Any, expected: str) -> None:
    data = copy.deepcopy(minimal_generator())
    change(data)
    with pytest.raises(ProfileError) as info:
        parse_profile(data, "broken.yaml")
    message = str(info.value)
    assert "broken.yaml" in message
    assert expected in message


def test_load_profile_from_file(tmp_path: Path) -> None:
    import yaml

    path = tmp_path / "my_generator.yaml"
    path.write_text(yaml.safe_dump(minimal_generator()), encoding="utf-8")
    p = load_profile(path)
    assert p.id == "my-generator"
    assert str(path) in p.source


def test_cli_profile_list_and_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import yaml

    assert main(["profile", "list"]) == 0
    assert "anritsu-ms9740a" in capsys.readouterr().out
    assert main(["profile", "check", "tektronix-dpo7354"]) == 0
    assert "Usable: yes" in capsys.readouterr().out
    data = minimal_generator()
    del data["actions"]["identify"]
    path = tmp_path / "incomplete.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert main(["profile", "check", str(path)]) == 1
    assert "identify" in capsys.readouterr().out
    path.write_text("device: [unclosed", encoding="utf-8")
    assert main(["profile", "check", str(path)]) == 1
