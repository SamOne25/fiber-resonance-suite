"""Request for an AI, check of the answer and the test with the instrument."""

from __future__ import annotations

from importlib import resources

import pytest

from frsuite.instruments.ai_profile import extract_yaml, request_text, review, template_text
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument
from frsuite.instruments.limits import GeneratorGuard, GeneratorLimits
from frsuite.instruments.profile import used_before
from frsuite.instruments.profile_test import plan_tests, results_text, run_test
from frsuite.instruments.roles import ROLES
from frsuite.instruments.simulation import SimLab


def shipped(name: str) -> str:
    folder = resources.files("frsuite.instruments") / "profiles"
    return (folder / f"{name}.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["osa", "generator", "scope"])
def test_request_names_every_action(role: str) -> None:
    text = request_text(role, "Example  1000\nB")
    assert text.startswith("Instrument: Example 1000 B\n")
    assert template_text(role) in text
    for action in ROLES[role].all_actions():
        assert f"\n  {action}:\n" in text
    # sending the template back is not an answer
    assert review(text, role).problems


@pytest.mark.parametrize(
    ("name", "role"),
    [("anritsu_ms9740a", "osa"), ("keysight_33500b", "generator"), ("tektronix_dpo7354", "scope")],
)
def test_good_answer(name: str, role: str) -> None:
    text = shipped(name)
    result = review(f"Here it is:\r\n\r\n```yaml\n{text}```\nGood luck!", role)
    assert result.usable, result.problems
    assert result.text.strip() == text.strip()
    assert not [c for c in result.commands if c.remark and c.where != "set_output"]
    assert review(text, role).usable  # without a code block


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("role: generator", "role: osa", "expected 'generator'"),
        ('"SOUR1:FREQ?"', "&a SOUR1:FREQ?", "anchors, aliases and tags"),
        ('"SOUR1:FREQ?"', "!!python/name:os.system x", "anchors, aliases and tags"),
        ('"SOUR1:FREQ?"', '"SOUR1:FREQ?\\nOUTP1 ON"', "line breaks"),
        ('"SOUR1:FREQ?"', '"<command>?"', "not filled in"),
        ("{value:.6f}", "{value.__class__}", "unknown placeholder"),
        ("{value:.6f}", "{value:999999999d}", "unknown placeholder"),
        ("{value:.6f}", "{other}", "unknown placeholder"),
        ("  get_frequency:", "  get_freq:", "unknown action 'get_frequency'"),
        ("label: Keysight 33500B (channel 1)", "label: <b>x</b>", "not a valid id or label"),
        ("schema_version: 1", "schema_version: [", "YAML syntax error"),
    ],
)
def test_bad_answers(old: str, new: str, problem: str) -> None:
    text = shipped("keysight_33500b")
    assert old in text
    result = review(text.replace(old, new, 1), "generator")
    assert not result.usable
    assert problem in "\n".join(result.problems)
    assert problem in result.reply_text()


def test_unusual_texts() -> None:
    assert review("").problems == ["the text is empty"]
    assert "too long" in review("x" * 300_000).problems[0]
    assert review("I cannot help with that.").problems
    assert extract_yaml("```\nprint(1)\n```\n```yaml\nschema: x\n```") == "schema: x\n"


def test_conspicuous_commands_are_marked_and_not_tested() -> None:
    text = shipped("keysight_33500b")
    text = text.replace('  idn_contains: "335"', '  idn_contains: "335"\n  init: ["*RST"]')
    text = text.replace('"TCPIP0::{host}::inst0::INSTR"', '"TCPIP0::10.0.0.1::inst0::INSTR"')
    text = text.replace('write: "SOUR1:VOLT {value:.6g}"', 'write: "OUTP1 ON;:SOUR1:VOLT {value}"')
    text = text.replace('query: "SOUR1:VOLT?"', 'query: "SOUR1:VOLT?" # unverified')
    result = review(text, "generator")
    assert result.usable, result.problems
    warnings = "\n".join(result.warnings)
    assert "when connecting (*RST): resets the instrument" in warnings
    assert "always connects to TCPIP0::10.0.0.1" in warnings
    assert "set_amplitude (OUTP1 ON" in warnings
    assert "marked as unverified" in warnings
    assert result.profile is not None
    kinds = {t.action: t.kind for t in plan_tests(result.profile, result.commands)}
    assert kinds["set_amplitude"] == kinds["set_output"] == "skip"
    assert kinds["get_amplitude"] == "read"
    assert kinds["set_frequency"] == "write"


@pytest.mark.parametrize("name", ["anritsu_ms9740a", "keysight_33500b", "tektronix_dpo7354"])
def test_test_changes_nothing(name: str) -> None:
    result = review(shipped(name))
    assert result.profile is not None
    lab = SimLab(output_on=False, frequency_hz=1234.5)
    before = vars(lab).copy()
    inst = open_instrument(result.profile, lab=lab)
    inst.timing["readback_delay_s"] = 0.0
    results = [run_test(inst, t) for t in plan_tests(result.profile, result.commands)]
    assert [r.test.action for r in results if r.ok is False] == []
    assert sum(r.ok is True for r in results) > 10
    assert vars(lab) == before
    history = inst.transport.device.history  # type: ignore[attr-defined]
    assert not [c for c in history if c.startswith("OUTP1 ")]
    assert "failed" not in results_text(results)


def test_limits_are_not_reported_as_mistakes() -> None:
    result = review(shipped("keysight_33500b"), "generator")
    assert result.profile is not None
    guard = GeneratorGuard(GeneratorLimits(max_frequency_hz=100))
    inst = open_instrument(result.profile, lab=SimLab(frequency_hz=1000), guard=guard)
    tests = plan_tests(result.profile, result.commands)
    test = next(t for t in tests if t.action == "set_frequency")
    outcome = run_test(inst, test)
    assert outcome.ok is None
    assert "your generator limits" in outcome.text


def test_wrong_commands_are_found() -> None:
    text = shipped("keysight_33500b").replace("SOUR1:PULS:WIDT?", "SOUR1:WIDTH?")
    text = text.replace('"SOUR1:VOLT?"', '"SOUR1:FREQ?"')  # answers, but with another value
    result = review(text, "generator")
    assert result.profile is not None
    inst: Instrument = open_instrument(result.profile, lab=SimLab())
    inst.timing["readback_delay_s"] = 0.0
    results = [run_test(inst, t) for t in plan_tests(result.profile, result.commands)]
    failed = {r.test.action for r in results if r.ok is False}
    assert failed == {"get_pulse_width", "set_pulse_width", "set_amplitude"}
    text = results_text(results)
    assert "- get_pulse_width (SOUR1:WIDTH?)" in text
    assert "Not tested: set_output" in text


def test_used_before() -> None:
    gen = open_instrument("keysight-33500b", lab=SimLab())
    assert used_before(gen.profile, gen.info.idn_raw or "")
    assert not used_before(gen.profile, "Agilent,33622A,0,1")
    own = review(shipped("keysight_33500b")).profile
    assert own is not None
    assert not used_before(own)
