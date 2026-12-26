"""Reports and tables for a folder of measurements, and the new analysis views."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from frsuite.analysis.sensing import Calibration
from frsuite.apps.analyze.batch import BatchOptions, FileResult, find_measurements, run_batch
from frsuite.apps.analyze.compute import AnalysisParams

from test_analysis import make_files

pytest.importorskip("matplotlib")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    base = tmp_path / "data $x$"  # must not be read as a formula in the PDF
    (base / "day2").mkdir(parents=True)
    files = make_files(base)
    shutil.copy(files["hop"], base / "day2" / files["hop"].name)
    (base / "broken.npz").write_bytes(b"not a zip")
    journal = base / "0009_X.partial"
    journal.mkdir()
    shutil.copy(files["hop"], journal / "sweep_0001.npz")
    return base


def test_find_measurements(folder: Path) -> None:
    names = [str(p.relative_to(folder).as_posix()) for p in find_measurements(folder)]
    assert "day2/0002_FreqHop_120000.npz" in names
    assert not any(".partial" in n for n in names)
    assert not any("day2" in str(p) for p in find_measurements(folder, recursive=False))


def test_batch_writes_reports_and_tables(folder: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    steps: list[tuple[int, FileResult | None]] = []
    paths = find_measurements(folder)
    before = {p: p.read_bytes() for p in paths}
    res = run_batch(
        paths,
        out,
        AnalysisParams(),
        [Calibration(1550.0)],
        progress=lambda k, r: steps.append((k, r)),
    )
    assert res.count("ok") == len(paths) - 1
    assert res.count("failed") == 1  # broken.npz does not stop the others
    assert len(steps) == 2 * len(paths)
    reports = [f.report for f in res.files if f.report is not None]
    assert len(set(reports)) == len(paths) - 1
    assert out / "day2" / "0002_FreqHop_120000_report.pdf" in reports
    assert all(p.read_bytes().startswith(b"%PDF") for p in reports)
    assert not list(out.rglob("*.part"))
    assert [p.name for p in res.tables] == ["summary.csv", "all_sweeps.csv", "gratings.csv"]
    text = (out / "summary.csv").read_text("utf-8-sig")
    assert "0001_FreqScan_120000" in text
    assert "RBW;automatic" in text
    assert {p: p.read_bytes() for p in paths} == before


def test_batch_same_names_excel_and_stop(folder: Path, tmp_path: Path) -> None:
    pytest.importorskip("openpyxl")
    path = folder / "0002_FreqHop_120000.npz"
    res = run_batch([path, path], tmp_path / "a", AnalysisParams(), options=BatchOptions(tables=""))
    assert [f.report.name for f in res.files if f.report] == [
        "0002_FreqHop_120000_report.pdf",
        "0002_FreqHop_120000_2_report.pdf",
    ]
    calls = iter([False] * 12 + [True] * 100)  # stops inside the second file (8 sweeps each)
    res = run_batch(
        [path, path],
        tmp_path / "b",
        AnalysisParams(),
        options=BatchOptions(pdf=False, tables="xlsx"),
        cancelled=lambda: next(calls),
    )
    assert res.cancelled
    assert len(res.files) == 1
    assert (tmp_path / "b" / "summary.xlsx").is_file()
    assert not list((tmp_path / "b").rglob("*.pdf"))


def test_report_open_in_a_viewer_is_reported(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*_a: object, **_k: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "replace", denied)
    res = run_batch(
        [folder / "0002_FreqHop_120000.npz"],
        tmp_path / "c",
        AnalysisParams(),
        options=BatchOptions(tables=""),
    )
    assert res.files[0].state == "failed"
    assert "in use" in res.files[0].text


# --------------------------------------------------------------------------- GUI
@pytest.fixture
def tab(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.analysis_tab import AnalysisTab
    from frsuite.apps.analyze.params_panel import ParamsPanel
    from frsuite.core.settings import Settings
    from frsuite.gui_common.data_panel import DataPanel

    settings = Settings(tmp_path / "settings.json")
    data = DataPanel(settings)
    params = ParamsPanel(tmp_path / "analysis.json")
    t = AnalysisTab(settings, data, params)
    for w in (data, params, t):
        qtbot.addWidget(w)
    return t


def _show(tab, title: str):  # type: ignore[no-untyped-def]
    k = next(i for i, p in enumerate(tab.pages) if p.title == title)
    tab.show_page(k)
    tab.invalidate()
    tab.refresh_current()
    return tab.pages[k]


@pytest.mark.gui
def test_rbw_and_points_in_the_panel(tab, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    tab.open_paths([make_files(tmp_path)["hop"]])
    page = _show(tab, "Peak / line width")
    panel = tab.params_panel
    assert not panel.rbw.isEnabled()
    assert panel.rbw.value() == pytest.approx(0.03)
    assert panel.points.value() == 801
    assert "801 points" in panel.dl_info.text()
    # switching to manual keeps the values of the file until they are changed
    panel.rbw_mode.setCurrentIndex(panel.rbw_mode.findData("manual"))
    panel.points_mode.setCurrentIndex(panel.points_mode.findData("manual"))
    assert (tab.params.rbw_manual_nm, tab.params.points_manual) == (0.03, 801)
    panel.rbw.setValue(0.05)
    panel.points.setValue(1601)
    assert (tab.params.rbw_manual_nm, tab.params.points_manual) == (0.05, 1601)
    assert "1.25 pm" in panel.dl_info.text()
    tab.refresh_current()
    assert "(manual)" in page.summary.text()
    panel.rbw_mode.setCurrentIndex(panel.rbw_mode.findData("auto"))
    panel.points_mode.setCurrentIndex(panel.points_mode.findData("auto"))
    assert (tab.params.rbw_manual_nm, tab.params.points_manual) == (None, None)
    assert panel.rbw.value() == pytest.approx(0.03)
    assert panel.points.value() == 801


@pytest.mark.gui
def test_finder_and_sensor_views(qtbot, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze import analysis_tab
    from frsuite.apps.analyze.params_panel import ParamsPanel
    from frsuite.apps.analyze.sensor_page import CalibrateDialog, SensorPage
    from frsuite.core.settings import Settings
    from frsuite.gui_common.data_panel import DataPanel

    monkeypatch.setattr(analysis_tab, "SHOW_SENSORS", True)  # switched off in the program
    settings = Settings(tmp_path / "settings.json")
    data, params = DataPanel(settings), ParamsPanel(tmp_path / "analysis.json")
    tab = analysis_tab.AnalysisTab(settings, data, params)
    for w in (data, params, tab):
        qtbot.addWidget(w)
    files = make_files(tmp_path)
    page = _show(tab, "FBG finder")
    assert "Select sweeps" in page.summary.text()
    tab.open_paths([files["scan"]])
    page = _show(tab, "FBG finder")
    assert len(page.gratings) == 2
    assert len(page.table()[0]) == 2
    assert page.explain_view()

    tab.open_paths([files["hop"]])
    hop = tab.files()[-1]
    tab.select([(hop, i) for i in range(hop.n_sweeps)])
    page = _show(tab, "Temperature / strain")
    assert len(page.series) == 1
    assert "typical" in page.info.text()
    dlg = CalibrateDialog(page.series, tab.selection(), page)
    assert dlg.calibration is None
    for r in range(8):
        dlg.set_value(r, 20 + (r // 2) * 1.0 + (r % 2) * 10.0)  # 1 pm = 1 °C, as in the file
    assert dlg.calibration is not None
    assert dlg.calibration.k1_pm == pytest.approx(1.0, abs=0.1)
    page.set_calibration(0, dlg.calibration)
    assert page.series[0].value[7] == pytest.approx(33.0, abs=0.5)
    # stored, and changed in the table
    page.cal_table.item(0, 2).setText("2,0")
    assert page.series[0].calibration.k1_pm == 2.0
    page.cal_table.item(0, 2).setText("abc")
    assert page.series[0].calibration.k1_pm == 2.0
    again = SensorPage(tab, page.path)
    assert [c.k1_pm for c in again.calibrations] == [2.0]
    page.cal_table.cellWidget(0, 1).setCurrentIndex(1)
    assert page.series[0].calibration.quantity == "strain"
    page.view.setCurrentIndex(1)
    assert "FBG 1 strain [µε]" in page.table()[0][0]
    page.set_calibration(0, None)
    assert page.calibrations == []


@pytest.mark.gui
def test_batch_dialog(tab, folder: Path, qtbot) -> None:  # type: ignore[no-untyped-def]
    dlg = tab.batch_dialog(folder)
    qtbot.addWidget(dlg)
    n = dlg.list.topLevelItemCount()
    assert n == 5
    assert Path(dlg.out.text()) == folder / "reports"
    with qtbot.waitSignal(dlg.finished_run, timeout=60000) as sig:
        dlg.start()
        dlg.close()  # closing while it runs only asks to stop
        assert dlg.isVisible()
        dlg._cancel.clear()
    assert len(sig.args[0].files) >= 1
    assert not dlg.running
    assert dlg.open_btn.isEnabled()
    dlg.folder.setText(str(folder / "missing"))
    dlg.search()
    assert not dlg.start_btn.isEnabled()
    dlg.close()
    assert not dlg.isVisible()
