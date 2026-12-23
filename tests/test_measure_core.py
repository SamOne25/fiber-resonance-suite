"""Stage 6 without Qt: favourites, live plan updates, notes before saving, live evaluation."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from frsuite.acquisition import AutoInteraction, Engine, EngineConfig, demo_instruments
from frsuite.acquisition.plan import LivePlan, SingleSweepPlan
from frsuite.core.favorites import FavoriteStore
from frsuite.core.model import Quantity, Source, SweepRecord
from frsuite.io.files import open_measurement

from synthetic import spectrum


# --------------------------------------------------------------------------- favourites
def test_favorites_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "favorites.json"
    store = FavoriteStore(path)
    store.add("Grating 2", 200032.0, "Ctrl+2")
    store.add("Grating 1", 200010.0)
    store.add("Grating 2", 200032.5, "Ctrl+2")  # update, not duplicate
    store.save()
    again = FavoriteStore(path)
    assert [f.name for f in again] == ["Grating 2", "Grating 1"]
    assert again.by_name("Grating 2").frequency_hz == 200032.5  # type: ignore[union-attr]
    assert again.by_shortcut("ctrl+2").name == "Grating 2"  # type: ignore[union-attr]
    assert again.remove("Grating 1")
    assert not again.remove("missing")


def test_favorites_validation(tmp_path: Path) -> None:
    store = FavoriteStore()
    store.add("A", 1000.0, "Ctrl+1")
    with pytest.raises(ValueError, match="already used"):
        store.add("B", 2000.0, "Ctrl+1")
    with pytest.raises(ValueError, match="name"):
        store.add("  ", 1000.0)
    with pytest.raises(ValueError, match="positive"):
        store.add("C", -1.0)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert FavoriteStore(bad).warnings
    bad.write_text(json.dumps({"favorites": [{"name": "x", "frequency_hz": -5}]}))
    assert FavoriteStore(bad).warnings


# --------------------------------------------------------------------------- live plan
def test_live_plan_update_is_sent_before_next_sweep() -> None:
    plan = LivePlan({"osa": {"span": 5.0}}, 0.0)
    steps = plan.steps()
    first = next(steps)
    assert first.settings == {"osa": {"span": 5.0}}
    plan.update("generator", "frequency", 200033.0)
    second = next(steps)
    assert second.settings == {"generator": {"frequency": 200033.0}}
    assert next(steps).settings == {}  # sent once


def test_live_plan_frequency_change_reaches_instrument() -> None:
    inst = demo_instruments()
    plan = LivePlan({}, 0.0)
    seen: list[float] = []

    def on_event(ev: object) -> None:
        from frsuite.acquisition.events import SweepAcquired

        if isinstance(ev, SweepAcquired):
            q = ev.record.settings["generator"]["frequency"]
            seen.append(float(q.value))  # type: ignore[arg-type]
            if len(seen) == 2:
                plan.update("generator", "frequency", 200040.0)
            if len(seen) == 5:
                engine.stop()

    engine = Engine(inst, EngineConfig(), on_event=on_event)
    engine.run(plan)
    assert seen[-1] == pytest.approx(200040.0)
    assert seen[0] != pytest.approx(200040.0)


# --------------------------------------------------------------------------- notes
class NotesInteraction(AutoInteraction):
    def __init__(self, answer: tuple[str, list[str]] | None) -> None:
        super().__init__()
        self.answer = answer
        self.notes_asked: list[tuple[str, list[str], int]] = []

    def edit_notes(self, notes: str, tags: list[str], sweeps: int) -> tuple[str, list[str]] | None:
        self.notes_asked.append((notes, tags, sweeps))
        return self.answer


@pytest.mark.parametrize("crash_safe", [True, False])
def test_notes_before_saving(tmp_path: Path, crash_safe: bool) -> None:
    inter = NotesInteraction(("Lasing at 16 V", ["lasing", "demo"]))
    cfg = EngineConfig(base_dir=tmp_path, crash_safe=crash_safe, notes="first", tags=["x"])
    result = Engine(demo_instruments(), cfg, interaction=inter).run(SingleSweepPlan({}, 2))
    assert inter.notes_asked == [("first", ["x"], 2)]
    assert result.path is not None
    meta = open_measurement(result.path).meta
    assert meta.notes == "Lasing at 16 V"
    assert meta.tags == ["lasing", "demo"]


def test_notes_none_keeps_and_live_never_asks(tmp_path: Path) -> None:
    inter = NotesInteraction(None)
    cfg = EngineConfig(base_dir=tmp_path, notes="keep")
    result = Engine(demo_instruments(), cfg, interaction=inter).run(SingleSweepPlan({}, 1))
    assert result.path is not None
    assert open_measurement(result.path).meta.notes == "keep"
    # live mode saves nothing, so no note dialog
    inter2 = NotesInteraction(("x", []))
    plan = LivePlan({}, 0.0)
    eng = Engine(demo_instruments(), cfg, interaction=inter2)
    eng.start(plan)
    eng.stop()
    eng.wait(10)
    assert inter2.notes_asked == []


# --------------------------------------------------------------------------- live evaluation
def _record(rbw_nm: float | None, f: float | None = 200032.0) -> SweepRecord:
    rec = SweepRecord(0)
    if rbw_nm is not None:
        rec.settings["osa"] = {"resolution": Quantity(rbw_nm, "nm", Source.READBACK)}
    if f is not None:
        rec.settings["generator"] = {"frequency": Quantity(f, "Hz", Source.READBACK)}
    return rec


def test_live_evaluation_total_power_corrected() -> None:
    pytest.importorskip("scipy")
    from frsuite.apps.measure.live_eval import evaluate_sweep

    sp = spectrum()
    step = float(np.mean(np.diff(sp[:, 0])))
    full = evaluate_sweep(sp, _record(0.03))
    raw_sum = float(np.sum(10 ** (sp[:, 1] / 10)))
    assert full.factor == pytest.approx(step / 0.03)
    assert full.total_mw == pytest.approx(raw_sum * step / 0.03, rel=1e-6)
    assert full.result is not None
    assert full.width_nm is not None
    assert full.frequency_hz == 200032.0
    quick = evaluate_sweep(sp, _record(0.03), full=False)
    assert quick.result is None
    assert quick.method == "raw"
    assert quick.total_mw == pytest.approx(full.total_mw, rel=1e-6)
    assert quick.peak_nm == pytest.approx(full.peak_nm, abs=0.05)


def test_live_evaluation_with_manual_rbw_and_points() -> None:
    from frsuite.apps.measure.live_eval import evaluate_sweep

    sp = spectrum()
    auto = evaluate_sweep(sp, _record(0.03))
    assert auto.step_nm is not None
    assert not auto.manual
    for full in (True, False):
        v = evaluate_sweep(sp, _record(0.03), full=full, rbw_nm=0.06)
        assert v.manual
        assert v.rbw_nm == 0.06
        assert v.factor == pytest.approx(auto.factor / 2)
        assert v.total_mw == pytest.approx((auto.total_mw or 0) / 2)
        half = evaluate_sweep(sp, _record(0.03), full=full, points=(len(sp) - 1) * 2 + 1)
        assert half.step_nm == pytest.approx(auto.step_nm / 2)
        assert half.total_mw == pytest.approx((auto.total_mw or 0) / 2)
    # typed in although the instrument did not answer
    assert evaluate_sweep(sp, _record(None, None), rbw_nm=0.03).factor == pytest.approx(auto.factor)


def test_live_evaluation_edge_cases() -> None:
    from frsuite.apps.measure.live_eval import evaluate_sweep

    no_rbw = evaluate_sweep(spectrum(), _record(None, None))
    assert no_rbw.factor == 1.0
    assert any("RBW" in e for e in no_rbw.errors)
    assert evaluate_sweep(None, None).errors == ["no spectrum"]
    dead = spectrum()
    dead[:, 1] = -150.0
    v = evaluate_sweep(dead, _record(0.03))
    assert v.peak_nm is None
    assert "detection limit" in v.errors[-1]
