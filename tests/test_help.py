"""Stage 8: tooltips in two levels, help panel, "How was this calculated?" and the guides."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from frsuite.apps.analyze.compute import AnalysisParams, evaluate
from frsuite.apps.analyze.explain import DOC_CHAPTERS, explain_sweep, to_html, to_text
from frsuite.gui_common.tooltip_texts import TIPS
from frsuite.io import open_measurement

from test_analysis import make_files

SRC = Path(__file__).resolve().parents[1] / "src" / "frsuite"
DOCS = Path(__file__).resolve().parents[1] / "docs"


# --------------------------------------------------------------------------- tooltip texts
def _keys_in_source() -> set[str]:
    keys: set[str] = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        keys |= set(re.findall(r"set_tip\(\s*[\w.\[\]]+,\s*\"([\w.]+)\"", text))
        keys |= set(re.findall(r"button\(\s*\"[^\"]*\",\s*\"([\w.]+)\"", text))
    return keys


def test_every_tooltip_key_used_in_the_code_exists() -> None:
    used = _keys_in_source()
    assert len(used) > 100
    assert used - set(TIPS) == set()
    # keys built at run time
    from frsuite.apps.measure.tiles import TILES

    assert {f"tiles.{k}" for k in TILES} <= set(TIPS)
    params = re.findall(
        r"\(self\.\w+, \"(\w+)\"\)", (SRC / "apps/analyze/params_panel.py").read_text("utf-8")
    )
    assert params
    assert {f"params.{k}" for k in params} <= set(TIPS)


def test_tooltip_texts_are_filled() -> None:
    for key, tip in TIPS.items():
        assert tip.short.strip(), key
        assert "\n" not in tip.short, key
        assert len(tip.short) <= 110, key
    extended = [k for k, t in TIPS.items() if t.extended.strip()]
    assert len(extended) >= 60  # most controls explain what the program does


def test_markup_and_levels() -> None:
    from frsuite.gui_common.tooltips import markup_to_html, tooltip_html

    html = markup_to_html("First `code`, **bold**, *it*.\n\n- one\n  more\n- two <3 2*3")
    assert "<code>code</code>" in html
    assert "<b>bold</b>" in html
    assert html.count("<li>") == 2
    assert "&lt;3" in html
    assert "one more" in html
    assert "<i>it</i>" in html
    assert "2*3" in html
    assert tooltip_html("measure.start", False) == TIPS["measure.start"].short
    ext = tooltip_html("measure.start", True)
    assert ext.startswith("<b>")
    assert "read_trace" in ext
    # a tip without extended text stays short; extra text makes it extended
    assert tooltip_html("freq.minus", True) == TIPS["freq.minus"].short
    assert "SET:X" in tooltip_html("freq.minus", True, "`SET:X`")


@pytest.mark.gui
def test_tooltip_filter_switches_levels(qtbot) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QPushButton, QWidget

    from frsuite.gui_common.tooltips import TooltipFilter, label_tips, set_tip

    w = QWidget()
    qtbot.addWidget(w)
    form = QFormLayout(w)
    edit = QLineEdit()
    set_tip(edit, "params.n_g")
    form.addRow(QLabel("n_g:"), edit)
    label_tips(form)
    label = form.itemAt(0, QFormLayout.ItemRole.LabelRole).widget()
    assert edit.toolTip() == TIPS["params.n_g"].short == label.toolTip()

    state = {"on": False}
    f = TooltipFilter(lambda: state["on"])
    assert f.text_for(edit) == TIPS["params.n_g"].short
    assert "1.468" in (f.text_for(edit, shift=True) or "")
    state["on"] = True
    assert "1.468" in (f.text_for(label) or "")
    assert f.text_for(QPushButton()) is None  # widgets without key keep Qt's behaviour

    ev = QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(10, 10))
    assert f.eventFilter(edit, ev) is True
    edit.setToolTip("disabled because ...")  # replaced by the program: shown as it is
    assert f.eventFilter(edit, ev) is False
    with pytest.raises(KeyError):
        set_tip(edit, "no.such.key")


# --------------------------------------------------------------------------- explanations
def test_explain_sweep_covers_every_step(tmp_path: Path) -> None:
    files = make_files(tmp_path)
    mf = open_measurement(files["hop"])
    params = AnalysisParams()
    ev = evaluate(mf, 0, params)
    sections = explain_sweep(ev, params)
    titles = [s.title for s in sections]
    for t in (
        "Sweep",
        "Peak wavelength",
        "Baseline, line width and power (spectrum evaluation)",
        "Lasing classification",
        "Optical pulse",
        "Harmonic, fundamental frequency and fiber length",
        "Pulse energy and peak power",
    ):
        assert t in titles
    power = next(s for s in sections if s.title == "Pulse energy and peak power")
    steps = {n: v for n, v, _u in power.steps}
    assert steps["P_peak from P_FWHM"] == ev.peak_power_w
    assert steps["τ taken from"] == "FWHM of the optical scope trace"
    length = next(s for s in sections if s.title.startswith("Harmonic"))
    assert dict((n, v) for n, v, _u in length.steps)["fiber length L"] == ev.length_m
    html = to_html(sections)
    assert "help:calculations.md#2-peak-wavelength" in html
    assert "Formula" in html
    text = to_text(sections)
    assert "see docs/calculations.md, 4. Spectrum evaluation" in text


def test_calculation_chapters_exist() -> None:
    from frsuite.gui_common.help_panel import parse_sections

    titles = [
        s.title
        for s in parse_sections("calculations.md", (DOCS / "calculations.md").read_text("utf-8"))
    ]
    for chapter in DOC_CHAPTERS.values():
        assert any(t.startswith(chapter) for t in titles), chapter


# --------------------------------------------------------------------------- help documents
def test_sections_and_search() -> None:
    from frsuite.gui_common.help_panel import docs_dir, parse_sections, search_sections, slug

    assert docs_dir() == DOCS
    md = "# T\nintro\n## A `x`\nfoo bar\n```\n# not a heading\n```\n### B\nbar baz\n"
    secs = parse_sections("d.md", md)
    assert [(s.title, s.level) for s in secs] == [("T", 1), ("A x", 2), ("B", 3)]
    assert "# not a heading" in secs[1].text
    assert [s.title for s in search_sections(secs, "BAR")] == ["A x", "B"]
    assert [s.title for s in search_sections(secs, "bar baz")] == ["B"]
    assert search_sections(secs, "  ") == []
    assert slug("1. Detection limit — `analysis.peak`") == "1-detection-limit--analysispeak"


def test_guides_cover_the_program() -> None:
    user = (DOCS / "user_guide.md").read_text("utf-8")
    for word in (
        "Frequency hop",
        "Parameter scan",
        "How was this calculated?",
        "Extended tooltips",
    ):
        assert word in user
    dev = (DOCS / "developer_guide.md").read_text("utf-8")
    for word in ("lint-imports", "set_tip", "AnalysisPage", "Plan"):
        assert word in dev
    # relative links between the documents point to existing files
    for doc in DOCS.glob("*.md"):
        for target in re.findall(r"\]\(([\w_]+\.md)(?:#[\w-]+)?\)", doc.read_text("utf-8")):
            assert (DOCS / target).is_file(), (doc.name, target)


@pytest.fixture
def window(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path))
    w = MainWindow(s, "analyze", show_startup_hints=False)
    qtbot.addWidget(w)
    return w


@pytest.mark.gui
def test_every_control_of_the_window_has_a_known_tooltip(window) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QWidget

    keys = [w.property("fbg_tip") for w in window.findChildren(QWidget) if w.property("fbg_tip")]
    assert len(keys) > 120
    assert set(keys) <= set(TIPS)


@pytest.mark.gui
def test_extended_tooltips_menu_and_setting(window) -> None:  # type: ignore[no-untyped-def]
    assert window.settings.get("help.extended_tooltips") is True
    window.tips_action.setChecked(False)
    assert window.settings.get("help.extended_tooltips") is False
    w = window.params_panel.n_g
    assert window.tooltip_filter.text_for(w) == TIPS["params.n_g"].short
    window.tips_action.setChecked(True)
    assert "c₀" in (window.tooltip_filter.text_for(w) or "")


@pytest.mark.gui
def test_context_help_finds_every_view(window) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import CONTEXT_HELP

    panel = window.help_panel
    for doc, heading, after in CONTEXT_HELP.values():
        assert panel.show_topic(doc, heading, after), heading
    # F1 on the analysis view "Plot builder" goes to the analysis chapter, not to measuring
    window.show_analysis_page([p.title for p in window.analysis.pages].index("Plot builder"))
    assert window.context_help()
    block = panel.view.textCursor().block()
    assert block.text() == "Plot builder"
    analysing = panel.view.document().find("Analysing")
    assert block.position() > analysing.position()
    window.tabs.setCurrentWidget(window.measure)
    assert window.context_help()
    assert panel.view.textCursor().block().text() == "Measuring"
    # links of the calculation chapters and between the documents
    for chapter in DOC_CHAPTERS.values():
        assert panel.show_topic(
            "calculations.md", re.sub(r"[^\w -]", "", chapter.lower()).replace(" ", "-")
        )
    assert panel.show_topic("developer_guide.md", "A tooltip")
    assert not panel.show_topic("user_guide.md", "No such heading")
    assert not panel.show_topic("missing.md")


@pytest.mark.gui
def test_help_search_lists_sections(window, qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = window.help_panel
    panel.search.setText("exclusion zone")
    assert panel.toc.topLevelItemCount() >= 2
    assert "found" in panel.status.text()
    item = panel.toc.topLevelItem(0)
    panel._clicked(item)
    assert panel.current_doc.endswith(".md")
    panel.search.setText("")
    assert panel.toc.topLevelItemCount() == 10  # one entry per document


@pytest.mark.gui
def test_calculation_dialog(window, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    files = make_files(tmp_path)
    window.analysis.open_paths([files["param"]])
    titles = [p.title for p in window.analysis.pages]
    window.show_analysis_page(titles.index("Trend / threshold"))  # threshold fit
    window.analysis.refresh_current()
    dlg = window.analysis.explain_dialog()
    assert dlg.sweep.count() == 10
    text = dlg.browser.toPlainText()
    assert "View 'Trend / threshold'" in text
    assert "threshold" in text
    assert "Peak wavelength" in text
    copied = dlg.copy()
    assert "Formula:" in copied
    assert "Lasing classification" in copied
    dlg.sweep.setCurrentIndex(5)
    assert re.search(r"sweep\W+6\W+of 10", dlg.browser.toPlainText())
    # links go to the help panel
    from PySide6.QtCore import QUrl

    dlg._link(QUrl("help:calculations.md#4-spectrum-evaluation"))
    assert window.help_panel.current_doc == "calculations.md"
    assert window.help_panel.view.textCursor().block().text().startswith("4. Spectrum evaluation")
    dlg.close()
    # the peak view shows the same explanation
    peak = titles.index("Peak / line width")
    window.show_analysis_page(peak)
    window.analysis.refresh_current()
    assert "Pulse energy and peak power" in window.analysis.pages[peak].log.toPlainText()


@pytest.mark.gui
def test_every_plot_is_explained(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Each plot has a "?" and each section of plots.md belongs to a plot or table."""
    import pyqtgraph as pg

    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings
    from frsuite.gui_common.help_panel import parse_sections, slug
    from frsuite.gui_common.plot_help import PLOTS_DOC, PlotHelpButton, plot_topics

    w = MainWindow(Settings(tmp_path / "settings.json"), show_startup_hints=False)
    qtbot.addWidget(w)
    without = [
        p
        for p in w.findChildren(pg.PlotWidget)
        if not p.findChildren(PlotHelpButton) and type(p.parent()).__name__ != "Tile"
    ]
    assert without == []
    topics = set(plot_topics(w)) | {t for p in w.analysis.pages for t in p.extra_topics}
    sections = parse_sections(PLOTS_DOC, (DOCS / PLOTS_DOC).read_text("utf-8"))
    group = ""
    explained = set()
    for s in sections:
        if s.level == 2:
            group = s.title
        elif s.level == 3 and group != "Basics":
            explained.add(s.title)
    assert topics == explained
    # the button finds exactly its section, the dialog links to the plots of the view
    for button in w.findChildren(PlotHelpButton):
        assert button.open_help()
        assert w.help_panel.current_doc == PLOTS_DOC
        assert w.help_panel.view.textCursor().block().text() == button.topic
    dlg = w.analysis.explain_dialog()
    assert "Spectrum heatmap (FreqScan)" in dlg.browser.toPlainText()
    dlg.close()
    # links inside the documents
    known = {
        name: {slug(s.title) for s in parse_sections(name, (DOCS / name).read_text("utf-8"))}
        for name in (PLOTS_DOC, "calculations.md", "user_guide.md")
    }
    for doc, anchor in re.findall(r"\]\(([\w.]*)#([^)]+)\)", (DOCS / PLOTS_DOC).read_text("utf-8")):
        titles = known[doc or PLOTS_DOC]
        assert any(t.startswith(anchor) for t in titles), anchor
