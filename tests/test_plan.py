"""Tests for measurement plans (stage 4)."""

from __future__ import annotations

import itertools

import pytest

from frsuite.acquisition.plan import (
    FrequencyScanPlan,
    HopPlan,
    LivePlan,
    ParameterScanPlan,
    ParamRow,
    PlanError,
    SingleSweepPlan,
    frequency_list,
    plan_from_dict,
)
from frsuite.core.model import MeasurementMode


def test_frequency_list_is_exact() -> None:
    # the old program produced 3999.639999999999 and 4000.990000000031 (F14)
    f = frequency_list(3999.60, 4000.99, 0.01)
    assert len(f) == 140
    assert f[4] == 3999.64
    assert f[-1] == 4000.99
    assert all(round(x, 2) == x for x in f)
    assert frequency_list(10, 8, 1) == [10, 9, 8]
    assert frequency_list(1, 1.25, 0.1) == [1, 1.1, 1.2]
    with pytest.raises(PlanError):
        frequency_list(1, 2, 0)


def test_frequency_scan_steps() -> None:
    plan = FrequencyScanPlan(100.0, 102.0, 1.0, {"osa": {"span": 2.0}}, repeats=2)
    steps = list(plan.steps())
    assert plan.mode is MeasurementMode.FREQUENCY_SCAN
    assert plan.planned_steps == 6
    assert [s.index for s in steps] == list(range(6))
    assert [s.settings["generator"]["frequency"] for s in steps] == [100, 100, 101, 101, 102, 102]
    assert steps[0].settings["osa"] == {"span": 2.0}
    assert "osa" not in steps[1].settings
    assert plan.to_dict()["frequencies_hz"] == [100.0, 101.0, 102.0]


def test_parameter_scan_empty_cells() -> None:
    plan = ParameterScanPlan(
        ["osa.resolution", "generator.frequency", "manual.supply_voltage"],
        [
            ParamRow(
                {"osa.resolution": 0.03, "generator.frequency": 1000.0, "manual.supply_voltage": 12}
            ),
            ParamRow({"manual.supply_voltage": None}, delay_s=2.0, note="warm up"),
            ParamRow({"osa.resolution": 0.05}),
        ],
    )
    assert plan.validate() == []
    steps = list(plan.steps())
    assert steps[0].settings == {"osa": {"resolution": 0.03}, "generator": {"frequency": 1000.0}}
    assert steps[0].manual == {"supply_voltage": 12}
    # empty instrument cell = keep (nothing sent); empty manual cell = ask whether it changed
    assert steps[1].settings == {}
    assert steps[1].manual == {"supply_voltage": None}
    assert steps[1].delay_s == 2.0
    assert steps[1].note == "warm up"
    assert steps[2].settings == {"osa": {"resolution": 0.05}}
    assert [s.label for s in steps] == ["row 1", "row 2", "row 3"]


def test_parameter_scan_validation() -> None:
    plan = ParameterScanPlan(
        ["resolution", "osa.span", "osa.span"], [ParamRow({"x.y": 1}, delay_s=-1)]
    )
    problems = plan.validate()
    assert any("role.key" in p for p in problems)
    assert any("unique" in p for p in problems)
    assert any("unknown columns" in p for p in problems)
    assert any("negative" in p for p in problems)
    with pytest.raises(PlanError):
        ParameterScanPlan(["osa.span"], []).check()


def test_hop_free_order_and_rounds() -> None:
    plan = HopPlan([1000.0, 2000.0, 3000.0], sequence=[0, 1, 0, 2], rounds=2, delay_s=5)
    steps = list(plan.steps())
    assert plan.planned_steps == 8
    assert [s.label for s in steps[:4]] == ["hop A", "hop B", "hop A", "hop C"]
    assert [s.settings["generator"]["frequency"] for s in steps[:4]] == [1000, 2000, 1000, 3000]
    assert [s.last_in_round for s in steps[:4]] == [False, False, False, True]
    assert steps[4].round == 1
    assert steps[4].delay_s == 5
    assert steps[0].delay_s == 0


def test_hop_validation_and_endless() -> None:
    assert HopPlan([1.0] * 7).validate()
    assert HopPlan([1.0, 2.0], sequence=[0, 2]).validate()
    endless = HopPlan([1.0, 2.0], rounds=None)
    assert endless.planned_steps is None
    assert endless.estimate_s(1.0) is None
    assert len(list(itertools.islice(endless.steps(), 25))) == 25


def test_live_and_single() -> None:
    live = LivePlan({"osa": {"span": 1.0}}, interval_s=0.5)
    first, second = itertools.islice(live.steps(), 2)
    assert not live.saves
    assert first.settings == {"osa": {"span": 1.0}}
    assert second.settings == {}
    assert second.delay_s == 0.5
    single = SingleSweepPlan(repeats=3)
    assert single.planned_steps == 3
    assert single.estimate_s(2.0) == 6.0
    assert SingleSweepPlan(repeats=0).validate()


@pytest.mark.parametrize(
    "plan",
    [
        LivePlan({"osa": {"span": 1.0}}, 0.5),
        SingleSweepPlan({"osa": {"span": 1.0}}, 2, "note"),
        FrequencyScanPlan(1.0, 2.0, 0.5, {"osa": {"span": 1.0}}, 2),
        ParameterScanPlan(["osa.span", "manual.v"], [ParamRow({"osa.span": 1}, 1.0, "n")]),
        HopPlan([1.0, 2.0], [1, 0], None, 2.0, True),
    ],
)
def test_plan_roundtrip(plan: object) -> None:
    data = plan.to_dict()  # type: ignore[attr-defined]
    again = plan_from_dict(data)
    assert again.to_dict() == data
    assert type(again) is type(plan)


def test_plan_from_dict_errors() -> None:
    with pytest.raises(PlanError, match="unknown"):
        plan_from_dict({"kind": "timescan"})
    with pytest.raises(PlanError, match="incomplete"):
        plan_from_dict({"kind": "frequency_scan"})
