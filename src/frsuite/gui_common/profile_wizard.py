"""Assistant for a new instrument: request for an AI, answer, check, test, use.

Pages:

1. **Instrument**: role and name; copy or save the request (rules, questions, template).
2. **Answer**: paste or open the answer of the AI. It is checked at once
   (:func:`frsuite.instruments.ai_profile.review`); problems can be copied back for the AI.
3. **Commands**: every command of the profile, conspicuous ones marked.
4. **Test**: read, send the present values again and measure once
   (:mod:`frsuite.instruments.profile_test`). Nothing is sent before the user confirms it, and
   the generator output is never switched.
5. **Use**: save as own profile and choose it for the setup.

The answer is only data: it is never executed, and all texts are shown as plain text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from frsuite.gui_common.beta import beta_badge
from frsuite.gui_common.instrument_manager import ROLES, InstrumentManager
from frsuite.gui_common.tooltips import set_tip
from frsuite.gui_common.worker import run_async
from frsuite.instruments.ai_profile import Review, request_text, review
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument
from frsuite.instruments.profile import DeviceProfile
from frsuite.instruments.profile_test import (
    ProfileTest,
    TestResult,
    plan_tests,
    results_text,
    run_test,
)

__all__ = ["ProfileWizard"]

log = logging.getLogger(__name__)

_GOOD, _BAD, _ATTENTION = QColor("#1e6b30"), QColor("#a00000"), QColor("#a05a00")


def _button(text: str, tip: str, slot: Callable[[], object]) -> QPushButton:
    btn = QPushButton(text)
    set_tip(btn, tip)
    btn.clicked.connect(lambda: slot())
    return btn


def _text(readonly: bool = False) -> QPlainTextEdit:
    edit = QPlainTextEdit()
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    edit.setFont(font)
    edit.setReadOnly(readonly)
    return edit


def _plain(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    head = table.horizontalHeader()
    head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    head.setStretchLastSection(True)
    return table


def _add_row(table: QTableWidget, texts: list[str], color: QColor | None = None) -> None:
    row = table.rowCount()
    table.insertRow(row)
    for col, text in enumerate(texts):
        item = QTableWidgetItem(text)
        item.setToolTip(text if len(text) > 30 and "<" not in text else "")
        if color is not None:
            item.setForeground(color)
        table.setItem(row, col, item)


class _InstrumentPage(QWizardPage):
    """Page 1: which instrument, and the request for the AI."""

    def __init__(self) -> None:
        super().__init__()
        self.setTitle("1. Ask an AI for the commands")
        self.setSubTitle(
            "Copy the request into an AI assistant of your choice and attach the programming "
            "manual of the instrument (PDF). The program itself sends nothing to an AI."
        )
        self.role = QComboBox()
        for role, label in ROLES.items():
            if role != "manual":
                self.role.addItem(label, role)
        self.name = QLineEdit()
        self.name.setPlaceholderText("vendor and model, as printed on the instrument")
        set_tip(self.role, "wizard.role")
        set_tip(self.name, "wizard.name")
        form = QFormLayout()
        form.addRow("Instrument type:", self.role)
        form.addRow("Vendor and model:", self.name)
        self.request = _text(readonly=True)
        self.copied = QLabel("")
        row = QHBoxLayout()
        row.addWidget(_button("Copy request", "wizard.copy", self.copy))
        row.addWidget(_button("Save as file ...", "wizard.save_request", self._save))
        row.addWidget(self.copied, 1)
        row.addWidget(beta_badge("profile_wizard"))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.request, 1)
        lay.addLayout(row)
        self.role.currentIndexChanged.connect(self._refresh)
        self.name.textChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self.request.setPlainText(request_text(str(self.role.currentData()), self.name.text()))
        self.copied.setText("")

    def copy(self) -> None:
        """Copy the request to the clipboard."""
        QGuiApplication.clipboard().setText(self.request.toPlainText())
        self.copied.setText("Copied. Paste it into the AI and attach the manual.")

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save request", f"request_{self.role.currentData()}.txt", "Text (*.txt)"
        )
        if path:
            Path(path).write_text(self.request.toPlainText(), encoding="utf-8")


class _AnswerPage(QWizardPage):
    """Page 2: answer of the AI and its problems."""

    def __init__(self) -> None:
        super().__init__()
        self.setTitle("2. Load the answer")
        self.setSubTitle("Paste the whole answer or open the file. It is checked at once.")
        self.result = Review("")
        self.answer = _text()
        self.answer.setPlaceholderText("Paste the answer of the AI here ...")
        self.report = _text(readonly=True)
        self.report.setMaximumHeight(170)
        self.again = _button("Copy problems for the AI", "wizard.copy_problems", self._copy)
        row = QHBoxLayout()
        row.addWidget(_button("Paste", "wizard.paste", self._paste))
        row.addWidget(_button("Open file ...", "wizard.open", self._open))
        row.addStretch(1)
        row.addWidget(self.again)
        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(self.answer, 1)
        lay.addWidget(self.report)
        self.answer.textChanged.connect(self.check)

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        self.check()

    def cleanupPage(self) -> None:  # noqa: N802 - Qt API
        pass  # keep the answer when going back

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return self.result.usable

    def check(self) -> None:
        """Check the text for the chosen role."""
        text = self.answer.toPlainText()
        wizard = self.wizard()
        role = wizard.role if isinstance(wizard, ProfileWizard) else None
        self.result = review(text, role) if text.strip() else Review("")
        r = self.result
        if not text.strip():
            report = ""
        elif r.usable and r.profile is not None and r.coverage is not None:
            missing = r.coverage.missing_optional
            report = (
                f"✓ {r.profile.label}: valid, {len(r.profile.actions)} actions, all required "
                "actions present.\n"
            )
            if missing:
                report += "Not available with this instrument: " + ", ".join(missing) + "\n"
            report += "\n".join(f"! {w}" for w in r.warnings)
        else:
            report = "✖ Cannot be used yet:\n" + "\n".join(f"- {p}" for p in r.problems)
        self.report.setPlainText(report)
        self.again.setEnabled(bool(r.problems))
        self.completeChanged.emit()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.result.reply_text())

    def _paste(self) -> None:
        self.answer.setPlainText(QGuiApplication.clipboard().text())

    def _open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open answer", "", "Text (*.yaml *.yml *.txt *.md);;All files (*)"
        )
        if path:
            self.load(Path(path))

    def load(self, path: Path) -> None:
        """Read the answer from a file."""
        try:
            if path.stat().st_size > 1_000_000:
                raise ValueError("the file is too large for a profile")
            self.answer.setPlainText(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Open answer", f"The file cannot be read: {exc}")


class _CommandsPage(QWizardPage):
    """Page 3: every command of the profile."""

    def __init__(self) -> None:
        super().__init__()
        self.setTitle("3. Look at the commands")
        self.setSubTitle(
            "These are all commands the program can send with this profile. AI answers can be "
            "wrong: compare a few of them with the manual, above all the marked ones."
        )
        self.table = _table(["Action", "Command", "Remark"])
        self.table.setColumnWidth(0, 190)
        self.table.setColumnWidth(1, 300)
        self.seen = QCheckBox("I have looked at the commands")
        set_tip(self.seen, "wizard.seen")
        self.seen.toggled.connect(lambda _on: self.completeChanged.emit())
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.seen)

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        self.seen.setChecked(False)
        self.table.setRowCount(0)
        wizard = self.wizard()
        assert isinstance(wizard, ProfileWizard)
        for c in sorted(wizard.review.commands, key=lambda c: not c.remark):
            _add_row(self.table, [c.where, c.command, c.remark], _ATTENTION if c.remark else None)

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return self.seen.isChecked()


class _TestPage(QWizardPage):
    """Page 4: short test with the instrument (can be left out)."""

    def __init__(self, manager: InstrumentManager, busy: Callable[[], bool]) -> None:
        super().__init__()
        self.setTitle("4. Test with the instrument")
        self.setSubTitle(
            "Reads all values, sends the present values again and measures once. The settings "
            "stay as they are, and the output of a generator is never switched."
        )
        self.manager = manager
        self.busy = busy
        self.instrument: Instrument | None = None
        self.results: list[TestResult] = []
        self._todo: list[ProfileTest] = []
        self.running = False
        self._run = 0
        self.address = QLineEdit()
        self.address.setPlaceholderText("IP address or VISA resource")
        self.demo = QCheckBox("Demo (simulated instrument; knows only the shipped commands)")
        self.writes = QCheckBox("Also send the present values again")
        self.writes.setChecked(True)
        set_tip(self.address, "inst.address")
        set_tip(self.demo, "inst.demo")
        set_tip(self.writes, "wizard.writes")
        self.start_btn = _button("Start test", "wizard.start", self.start)
        self.stop_btn = _button("Stop", "wizard.stop", self.stop)
        self.copy_btn = _button("Copy result for the AI", "wizard.copy_result", self._copy)
        self.state = _plain()
        self.table = _table(["Action", "Test", "Result"])
        self.table.setColumnWidth(0, 190)
        self.table.setColumnWidth(1, 70)
        row = QHBoxLayout()
        row.addWidget(QLabel("Address:"))
        row.addWidget(self.address, 1)
        row.addWidget(self.demo)
        row2 = QHBoxLayout()
        row2.addWidget(self.writes)
        row2.addStretch(1)
        for btn in (self.start_btn, self.stop_btn, self.copy_btn):
            row2.addWidget(btn)
        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addLayout(row2)
        lay.addWidget(self.state)
        lay.addWidget(self.table, 1)
        self.demo.toggled.connect(self.address.setDisabled)

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        self.cancel()
        self.results = []
        self.table.setRowCount(0)
        self.state.setText("Not tested yet. You can also go on without a test.")
        self._update()

    def cleanupPage(self) -> None:  # noqa: N802 - Qt API
        self.cancel()

    def isComplete(self) -> bool:  # noqa: N802 - Qt API
        return not self.running

    def _update(self) -> None:
        self.start_btn.setEnabled(not self.running)
        self.stop_btn.setEnabled(self.running)
        self.copy_btn.setEnabled(bool(self.results) and not self.running)
        self.completeChanged.emit()

    def confirm(self, text: str) -> bool:
        """Ask before anything is sent."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Start the test")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return bool(box.exec() == QMessageBox.StandardButton.Yes)

    def _question(self, profile: DeviceProfile, tests: list[ProfileTest]) -> str:
        where = "the simulated instrument" if self.demo.isChecked() else self.address.text().strip()
        lines = [f"Send commands to {where}?", ""]
        if init := profile.connection.get("init", []):
            lines.append("When connecting: " + "; ".join(map(str, init)))
        reads = sum(t.kind == "read" for t in tests)
        lines.append(f"{reads} queries that change nothing.")
        if writes := [t.command for t in tests if t.kind == "write"]:
            lines.append("With the values the instrument has now: " + "; ".join(writes))
        lines += [f"Then {t.action}." for t in tests if t.kind == "measure"]
        if profile.role == "generator":
            lines += [
                "",
                "A wrong command could change the output signal. Disconnect the output or switch "
                "off the supply of the light source first.",
            ]
        return "\n".join(lines)

    def start(self) -> bool:
        """Connect and run the tests after a confirmation."""
        wizard = self.wizard()
        assert isinstance(wizard, ProfileWizard)
        profile = wizard.review.profile
        if self.running or profile is None:
            return False
        demo, address = self.demo.isChecked(), self.address.text().strip()
        if self.busy():
            self.state.setText("A measurement is running. Test the profile afterwards.")
            return False
        if not demo and not address:
            self.state.setText("Please enter the address of the instrument.")
            return False
        if not demo and self.manager.roles[profile.role].instrument is not None:
            self.state.setText(
                f"{ROLES[profile.role]}: an instrument is connected in the program. Disconnect it "
                "first (Tools → Instruments)."
            )
            return False
        tests = plan_tests(profile, wizard.review.commands)
        if not self.writes.isChecked():
            tests = [
                ProfileTest(t.action, "skip", t.command, "not selected") if t.kind == "write" else t
                for t in tests
            ]
        if not self.confirm(self._question(profile, tests)):
            return False
        self.results, self._todo = [], tests
        self.table.setRowCount(0)
        self.running = True
        self.state.setText("Connecting ...")
        self._update()
        lab, guard = self.manager.lab if demo else None, self.manager.guard
        this_run = self._run

        def connected(inst: Instrument) -> None:
            if this_run != self._run:  # closed or left in the meantime
                run_async(inst.close, serial=True)
                return
            self.instrument = inst
            idn = inst.info.idn_raw or ""
            expected = str(profile.connection.get("idn_contains", ""))
            fits = not expected or expected.lower() in idn.lower()
            self.state.setText(
                f"Connected: {idn}"
                + ("" if fits else f" - does not contain '{expected}': is this the instrument?")
            )
            self._next()

        def failed(exc: BaseException, _tb: str) -> None:
            if this_run != self._run:
                return
            self.state.setText(f"Connection failed: {exc}")
            self._finish()

        run_async(
            lambda: open_instrument(profile, address or None, lab=lab, guard=guard),
            connected,
            failed,
            serial=True,
        )
        return True

    def _next(self) -> None:
        inst = self.instrument
        if inst is None or not self._todo:
            self._summary()
            self._finish()
            return
        test = self._todo.pop(0)
        this_run = self._run

        def done(result: TestResult) -> None:
            if this_run != self._run:
                return
            self.results.append(result)
            color = {True: _GOOD, False: _BAD, None: None}[result.ok]
            kind = {"read": "read", "write": "send", "measure": "measure"}.get(test.kind, "-")
            mark = {True: "✓ ", False: "✖ ", None: "not tested: "}[result.ok]
            _add_row(self.table, [test.action, kind, mark + result.text], color)
            self._next()

        def failed(exc: BaseException, _tb: str) -> None:
            done(TestResult(test, False, str(exc)))

        run_async(lambda: run_test(inst, test), done, failed, serial=True)

    def _summary(self) -> None:
        good = sum(r.ok is True for r in self.results)
        bad = [r.test.action for r in self.results if r.ok is False]
        text = f"{good} actions work"
        if bad:
            text += f", {len(bad)} failed: {', '.join(bad)}. Copy the result for the AI."
        else:
            text += ", none failed. Check on the instrument that the values shown are correct."
        self.state.setText(text)

    def stop(self) -> None:
        """Stop after the test that is running."""
        self._todo = [t for t in self._todo if t.kind == "skip"]

    def _finish(self) -> None:
        self.running = False
        self.close_instrument()
        self._update()

    def close_instrument(self) -> None:
        """Close the connection of the test."""
        inst, self.instrument = self.instrument, None
        self._todo = []
        self._run += 1
        if inst is not None:
            run_async(inst.close, serial=True)

    def cancel(self) -> None:
        """End a running test, e.g. when the page or the window is left."""
        self.running = False
        self.close_instrument()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(results_text(self.results))


class _UsePage(QWizardPage):
    """Page 5: save and use."""

    def __init__(self, busy: Callable[[], bool]) -> None:
        super().__init__()
        self.setTitle("5. Use the instrument")
        self.busy = busy
        self.info = _plain()
        self.use = QCheckBox("Use this instrument in my setup")
        self.use.setChecked(True)
        self.share = QCheckBox("Tell the developer about it, so that it can be added to the list")
        set_tip(self.use, "wizard.use")
        set_tip(self.share, "wizard.share")
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addWidget(self.use)
        lay.addWidget(self.share)
        lay.addStretch(1)

    def initializePage(self) -> None:  # noqa: N802 - Qt API
        wizard = self.wizard()
        assert isinstance(wizard, ProfileWizard)
        path = wizard.target()
        text = f"The profile is saved as\n{path}"
        if path.exists():
            text += "\n\nThis file already exists and will be replaced."
        if not any(r.ok for r in wizard.test.results):
            text += "\n\nThe profile was not tested. Try every function before you rely on it."
        self.info.setText(text)
        free = not self.busy()
        self.use.setEnabled(free)
        self.use.setChecked(free)


class ProfileWizard(QWizard):
    """Assistant for a new device profile.

    Args:
        manager: Instruments of the setup.
        own_dir: Folder for own profiles.
        busy: Tells whether a measurement is running.

    Signals:
        saved: Path of the saved profile.
        feedback_requested: ``(label, profile id)`` if the user wants to report the instrument.
    """

    saved = Signal(str)
    feedback_requested = Signal(str, str)

    def __init__(
        self,
        manager: InstrumentManager,
        own_dir: Path,
        busy: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ) -> None:
        """Create the assistant."""
        super().__init__(parent)
        self.setWindowTitle("New instrument with the help of an AI")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.manager = manager
        self.own_dir = own_dir
        self.first = _InstrumentPage()
        self.answer = _AnswerPage()
        self.commands = _CommandsPage()
        self.test = _TestPage(manager, busy)
        self.last = _UsePage(busy)
        for page in (self.first, self.answer, self.commands, self.test, self.last):
            self.addPage(page)
        self.resize(860, 640)

    @property
    def role(self) -> str:
        """Chosen role."""
        return str(self.first.role.currentData())

    @property
    def review(self) -> Review:
        """Check of the answer."""
        return self.answer.result

    def target(self) -> Path:
        """File the profile is saved to."""
        profile = self.review.profile
        assert profile is not None
        return self.own_dir / f"{profile.id}.yaml"

    def accept(self) -> None:
        """Save the profile and use it."""
        profile, path = self.review.profile, self.target()
        assert profile is not None
        try:
            self.own_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(self.review.text, encoding="utf-8")
            pid = self.manager.add_profile_file(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save profile", f"The profile cannot be saved: {exc}")
            return
        log.info("Own profile saved: %s", path)
        if self.last.use.isChecked():
            self.manager.choose(
                profile.role, pid, self.test.address.text().strip(), self.test.demo.isChecked()
            )
        self.saved.emit(str(path))
        if self.last.share.isChecked():
            self.feedback_requested.emit(profile.label, profile.id)
        super().accept()

    def done(self, result: int) -> None:
        """Close the test connection with the window."""
        self.test.cancel()
        super().done(result)
