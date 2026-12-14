"""Interactive teaching study. All mechanics belong to ANYstability."""
from math import degrees, prod, floor
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QSignalBlocker, Signal, QEvent
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox, QMenu,
    QDialog, QDialogButtonBox, QLineEdit, QFormLayout, QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QScrollArea, QSizePolicy, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ..services import ServiceError
from ..vessel_file import Condition, read_vessel, settings, write_vessel

FILTER = "ANYmarine vessel (*.anyvessel)"
FILE_ERRORS = (OSError, ServiceError, ValueError, TypeError, KeyError, OverflowError, ImportError)

INK = "#193851"
TEAL = "#007c78"
MUTED = "#526b80"
CENTER = Qt.AlignmentFlag.AlignCenter
STYLE = """
QWidget#bulker {background:#f1f5f8;}
QWidget#bulker QLabel {color:#193851;}
QWidget#bulker QLabel#title {font-size:22px;font-weight:600;}
QWidget#bulker QLabel#note {color:#526b80;}
QWidget#bulker QFrame#card {background:white;border:1px solid #dbe4ec;border-radius:7px;}
QWidget#bulker QLabel#metric {font-size:19px;font-weight:600;color:#006d69;}
QWidget#bulker QPushButton#calculate {background:#006e69;color:white;padding:8px 17px;border-radius:5px;}
QWidget#bulker QTableWidget {background:white;alternate-background-color:#f5f8fb;border:0;color:#193851;}
QWidget#bulker QHeaderView::section {background:#e4edf4;color:#284760;border:0;padding:6px;}
QWidget#bulker QDoubleSpinBox {background:#f1fbfa;color:#005b56;border:1px solid #a1c8c5;padding:3px;}
"""


def label(text, name="note"):
    item = QLabel(text)
    item.setObjectName(name)
    return item


def table(headers, n):
    widget = QTableWidget(n, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(32)
    widget.setAlternatingRowColors(True)
    widget.setShowGrid(False)
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
    return widget


def row(widget, i, *fields):
    for col, value in enumerate(fields):
        if value is None:
            continue
        item = QTableWidgetItem(str(value))
        if col:
            item.setTextAlignment(CENTER)
        widget.setItem(i, col, item)


def draw_loading(p, bounds, geometry):
    """Project the load model. Plan colour shows fill, not liquid extent."""
    left = bounds.left()+14
    width = bounds.width()-28
    row_height = bounds.height()/2
    for plan, (outline, boxes, title) in enumerate((
        (geometry.profile, geometry.cargo, "Cargo profile   /   Equivalent loads · % of reference volume"),
        (geometry.plan, geometry.ballast, "Ballast plan   /   Port above · darker means fuller"),
    )):
        xx, yy = zip(*outline)
        top = bounds.top()+row_height*plan
        dx = width/(max(xx)-min(xx))
        dy = (row_height-34)/(max(yy)-min(yy))

        def project(x, y):
            return QPointF(left+(x-min(xx))*dx, top+25+(max(yy)-y)*dy)

        p.setPen(QColor(MUTED))
        p.drawText(QPointF(left, top+17), title)
        p.drawText(QRectF(left, top, width, 23), Qt.AlignmentFlag.AlignRight |
                   Qt.AlignmentFlag.AlignVCenter, "Bow →")
        p.setBrush(QColor("#eef4f8"))
        p.setPen(QPen(QColor(INK), 1.4))
        p.drawPolygon(QPolygonF([project(*point) for point in outline]))
        labels = []
        for box in boxes:
            load = box.load
            x = load.x-box.length/2
            if plan:
                corner = project(x, load.y+box.width/2)
                rect = QRectF(corner.x(), corner.y(), box.length*dx, box.width*dy)
                p.fillRect(rect, QColor("#c7dce6"))
                shade = QColor(TEAL)
                shade.setAlphaF(box.fraction)
                p.fillRect(rect, shade)
            else:
                floor = load.z-box.filled_height/2
                corner = project(x, floor+box.height)
                rect = QRectF(corner.x(), corner.y(), box.length*dx, box.height*dy)
                p.fillRect(rect, QColor(255, 246, 231, 145))
                p.fillRect(QRectF(rect.left(), rect.bottom()-box.filled_height*dy,
                                  rect.width(), box.filled_height*dy), QColor(237, 178, 92, 185))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(MUTED), .8))
            p.drawRect(rect)
            labels.append((rect, box))
        # Equivalent mass envelopes may overlap. Draw labels above every fill.
        for rect, box in labels:
            p.setPen(QColor("white" if plan and box.fraction > .6 else INK))
            pct = f"{box.fraction:.0%}"
            for text in (box.load.name+"\n"+pct, box.load.name+"  "+pct, pct):
                size = p.fontMetrics().boundingRect(rect.toRect(), CENTER, text)
                if size.width()+4 <= rect.width() and size.height() <= rect.height():
                    p.drawText(rect, CENTER, text)
                    break


class Drawing(QWidget):
    def __init__(self, pane, chart=False):
        super().__init__()
        self.pane, self.chart = pane, chart
        self.setMinimumHeight(152 if chart else 162)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(self.rect(), QColor("white"))
            painter.setFont(QFont("Segoe UI", 9))
            if self.chart:
                self._curve(painter)
            elif self.pane.geometry is not None:
                draw_loading(painter, QRectF(self.rect()), self.pane.geometry)
            else:
                painter.drawText(self.rect(), CENTER, "Update ANYstability to view loading geometry")
        finally:
            painter.end()

    def _curve(self, p):
        p.setPen(QColor(INK))
        p.drawText(12, 18, "Restoring arm GZ (m)   ·   fixed trim")
        result = self.pane.result
        if not result or len(result.gz) < 2:
            p.drawText(self.rect(), CENTER, "No calculated curve")
            return
        points = [(degrees(a), z) for a,z in result.gz]
        scale = max(.01, max(abs(z) for _,z in points))
        limit = max(abs(a) for a,_ in points)
        x0, y0 = self.width()/2+14, self.height()/2
        dx, dy = (self.width()-80)/2/limit, (self.height()-65)/2/scale
        for v in (-scale, 0., scale):
            y = y0-v*dy
            p.setPen(QColor("#d8e3ea"))
            p.drawLine(QPointF(50, y), QPointF(self.width()-15, y))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, y-10, 50, 20), CENTER, f"{v:.2f}")
        p.drawLine(QPointF(x0, 28), QPointF(x0, self.height()-28))
        for a in (-limit, 0, limit):
            p.drawText(QRectF(x0+a*dx-23, self.height()-24, 46, 20), CENTER, f"{a:.0f}°")
        curve = QPainterPath()
        for i,(a,z) in enumerate(points):
            (curve.lineTo if i else curve.moveTo)(x0+a*dx, y0-z*dy)
        p.setPen(QPen(QColor(TEAL), 2.5))
        p.drawPath(curve)


class AddLoadDialog(QDialog):
    """Enter hull coordinates in metres. Mass inputs use tonnes."""
    def __init__(self, pane, kind):
        super().__init__(pane)
        self.kind = kind
        self.pane = pane
        xs, ys = zip(*pane.geometry.plan)
        depth = max(z for _, z in pane.geometry.profile)
        title = ("hold", "ballast tank", "fixed load")[kind]
        self.setWindowTitle("Add "+title)
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        form.addRow("Name", self.name)
        self.fields = {}
        for key, text, initial, lo, hi in (
                ("x", "LCG from aft (m)", (min(xs)+max(xs))/2, min(xs), max(xs)),
                ("y", "TCG, port positive (m)", 0, min(ys), max(ys)),
                ("z", "KG (m)" if kind == 2 else "Bottom above keel (m)", 2, 0, 2*depth if kind == 2 else depth)):
            self._field(form, key, text, initial, lo, hi)
        if kind != 2:
            for key, initial in (("length", 10), ("width", 5), ("height", 3)):
                self._field(form, key, key.title()+" (m)", initial, .01, max(xs)-min(xs))
        if kind == 1:
            self._field(form, "value", "Fill (%)", 0, 0, 100)
        else:
            self._field(form, "value", "Mass (t)", 1, .01 if kind == 2 else 0, 100000)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setMinimumWidth(325)
        form.addRow(self.note)
        if kind == 0:
            for key in ("length", "width", "height"):
                self.fields[key].valueChanged.connect(self._capacity)
            self._capacity()
        elif kind == 1:
            self.note.setText("Rectangular tank · seawater · free surface at partial fill.")
        else:
            self.note.setText("Point mass at the specified centre. No intrinsic inertia or liquid correction.")
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#a03923")
        form.addRow(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                        QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)

    def _field(self, form, key, title, initial, lo, hi):
        box = QDoubleSpinBox()
        box.setRange(lo, hi)
        box.setValue(initial)
        self.fields[key] = box
        form.addRow(title, box)

    def _capacity(self):
        density = self.pane.study.reference.density
        cap = prod(self.fields[k].value() for k in ("length", "width", "height"))*density/1000
        self.note.setText(f"Capacity {cap:,.2f} t at {density:g} kg/m³ · current cargo type")

    def _submit(self):
        values = [v.value() for v in self.fields.values()]
        amount = values.pop()
        if self.kind == 2:
            values.append(round(amount*1000, 3))
        entry = (self.name.text().strip(), *values)
        try:
            self.pane.change_rows(self.kind, entry=entry, amount=amount)
        except ServiceError as error:
            self.error.setText(str(error))
            return
        self.accept()


class BulkerPane(QScrollArea):
    changed = Signal()
    document_changed = Signal()
    navigate = Signal(str)

    def __init__(self, service, recorder=None):
        super().__init__()
        self.service, self.recorder = service, recorder
        study, _ = service.training_bulker("ore")
        self.study, self.result = study, None
        self.geometry = None
        self.saved = {"ore": Condition(study), "grain": Condition(service.training_bulker("grain")[0])}
        self._clean = self.saved.copy()
        self.path = None
        self.hydro = None
        self.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("bulker")
        body.setStyleSheet(STYLE)
        self.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(14, 10, 14, 12)
        outer.setSpacing(6)
        top = QHBoxLayout()
        self.title = label("Training BULKER", "title")
        top.addWidget(self.title)
        self.vessel = QPushButton("Vessel")
        menu = QMenu(self.vessel)
        menu.addAction("Open vessel…", self.open_vessel)
        menu.addAction("Save vessel", lambda: self.save_vessel())
        menu.addAction("Save vessel as…", lambda: self.save_vessel(True))
        self.vessel.setMenu(menu)
        top.addWidget(self.vessel)
        self.case = QComboBox()
        self.case.setAccessibleName("Loading condition")
        self.case.addItem("Iron ore", "ore")
        self.case.addItem("Grain", "grain")
        self.case.setMinimumWidth(125)
        top.addWidget(self.case)
        self.reset = QPushButton("Restore preset")
        self.reset.setToolTip("Replace only this condition with its original training loads")
        top.addWidget(self.reset)
        top.addStretch()
        self.live = QCheckBox("Live stability")
        self.live.setToolTip("Recalculate equilibrium and GZ after each load edit. Hydro runs separately.")
        self.run = QPushButton("Calculate stability")
        self.run.setObjectName("calculate")
        self.hydro_button = QPushButton("Hydro && RAO…")
        self.hydro_button.clicked.connect(self.open_hydro)
        for control in (self.live, self.run, self.hydro_button):
            top.addWidget(control)
        outer.addLayout(top)
        info = QHBoxLayout()
        self.document = label("Unsaved vessel")
        self.document.setTextFormat(Qt.TextFormat.PlainText)
        self.document.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info.addWidget(self.document, 1)
        info.addWidget(label("Illustrative hull  ·  NAPA preset comparison  ·  Positive trim by bow, heel to starboard  ·  Teaching only"))
        outer.addLayout(info)
        strip = QHBoxLayout()
        self.metrics = []
        for title in ("Cargo  /  t", "Displacement  /  t", "KG  /  m", "Draught  /  m",
                      "Trim  /  m", "Heel  /  °", "GM corrected  /  m"):
            card = QFrame()
            card.setObjectName("card")
            layout = QVBoxLayout(card)
            layout.addWidget(label(title))
            item = label("—", "metric")
            self.metrics.append(item)
            layout.addWidget(item)
            strip.addWidget(card, 1)
        outer.addLayout(strip)
        columns = QGridLayout()
        self.ship = Drawing(self)
        self.plot = Drawing(self, True)
        columns.addWidget(self.ship, 0, 0)
        columns.addWidget(self.plot, 0, 1)
        left, right = QTabWidget(), QTabWidget()
        self.comparison = right
        editor = QWidget()
        edit_layout = QVBoxLayout(editor)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        edit_layout.addWidget(left)
        actions = QHBoxLayout()
        self.add_button = QPushButton()
        self.remove_button = QPushButton("Remove selected")
        self.add_button.clicked.connect(lambda: AddLoadDialog(self, left.currentIndex()).exec())
        self.remove_button.clicked.connect(self._remove)
        self.remove_button.setToolTip("Select a row to remove it. Lightship supplies the structural mass.")
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)
        actions.addStretch()
        edit_layout.addLayout(actions)
        columns.addWidget(editor, 1, 0)
        columns.addWidget(right, 1, 1)
        columns.setColumnStretch(0, 6)
        columns.setColumnStretch(1, 5)
        columns.setRowStretch(0, 4)
        columns.setRowStretch(1, 6)
        left.setMinimumSize(475, 186)
        right.setMinimumSize(390, 228)
        outer.addLayout(columns, 1)
        self.cargo = table(["Hold", "Load (t)", "Capacity %", "LCG (m)", "KG (m)"], len(study.holds))
        self.cargo.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.cargo.setColumnWidth(1, 123)
        self.tanks = table(["Tank", "Fill %", "Mass (t)", "TCG (m)", "FSM (t·m)"], len(study.ballast))
        self.fixed = table(["Component", "Mass (t)", "LCG (m)", "TCG (m)", "KG (m)", "FSM (t·m)"], len(study.fixed))
        left.addTab(self.cargo, "Cargo holds")
        left.addTab(self.tanks, "Ballast")
        left.addTab(self.fixed, "Fixed loads")
        self.tabs = left
        self.tables = (self.cargo, self.tanks, self.fixed)
        left.currentChanged.connect(self._selection)
        for widget in self.tables:
            widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            widget.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
            widget.currentCellChanged.connect(self._selection)
        if not hasattr(study, "layout"):
            self.add_button.setEnabled(False)
            self.add_button.setToolTip("Update ANYstability for editable compartments")
            self.remove_button.hide()
        self.compare = table(["Quantity", "Model", "NAPA", "Δ"], 9)
        self.compare.setToolTip("NAPA values are published comparison data. Calculate stability reruns the illustrative model.")
        self.replay = table(["Preset totals", "Replay", "NAPA", "Δ"], 4)
        right.addTab(self.compare, "Stability vs preset")
        right.addTab(self.replay, "Weight check")
        self.details = label("")
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.details.setMargin(12)
        self.details.setOpenExternalLinks(True)
        right.addTab(self.details, "Source && limits")
        self.status = label("")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.case.currentIndexChanged.connect(self._switch)
        self.reset.clicked.connect(self._reset)
        self.run.clicked.connect(lambda: self._refresh(True))
        self.live.toggled.connect(lambda enabled: self._refresh(True) if enabled else None)
        self._populate(study)

    def _selection(self):
        kind = self.tabs.currentIndex()
        index = self.tables[kind].currentRow()
        self.add_button.setText(("Add hold…", "Add tank…", "Add load…")[kind])
        self.remove_button.setEnabled(index >= 0 and (kind != 2 or index > 0))

    def _remove(self):
        kind = self.tabs.currentIndex()
        try:
            self.change_rows(kind, remove=self.tables[kind].currentRow())
        except ServiceError as error:
            self.status.setText(str(error))

    def change_rows(self, kind, *, entry=None, amount=0., remove=None):
        s = self.study
        groups = [list(group) for group in s.layout]
        values = [[h.kg for h in s.holds], list(s.fractions)]
        if remove is None:
            groups[kind].append(entry)
            if kind < 2:
                values[kind].append(round(amount*1000, 3) if kind == 0 else amount/100)
        else:
            if not 0 <= remove < len(groups[kind]):
                raise ServiceError("Select a row first.")
            groups[kind].pop(remove)
            if kind < 2:
                values[kind].pop(remove)
        updated, _ = self.service.training_bulker(s.case, *values, layout=groups)
        self._populate(updated)
        widget = self.tables[kind]
        if widget.rowCount():
            widget.selectRow(widget.rowCount()-1 if remove is None else min(remove, widget.rowCount()-1))
        self._selection()

    def _rebuild(self):
        self.inputs = []
        for widget, rows in zip(self.tables, (self.study.holds, self.study.ballast, self.study.fixed)):
            widget.setRowCount(0)
            widget.setRowCount(len(rows))
            if widget is self.fixed:
                continue
            for i in range(len(rows)):
                spin = QDoubleSpinBox()
                spin.setDecimals(2)
                spin.setRange(0, 100)
                spin.setSingleStep(250 if widget is self.cargo else 5)
                spin.setKeyboardTracking(False)
                spin.valueChanged.connect(lambda value, index=len(self.inputs): self._edit(index))
                spin.installEventFilter(self)
                widget.setCellWidget(i, 1, spin)
                self.inputs.append(spin)
        self._selection()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn and obj in self.inputs:
            i = self.inputs.index(obj)
            n = len(self.study.holds)
            widget = self.cargo if i < n else self.tanks
            widget.setCurrentCell(i if i < n else i-n, 1)
        return super().eventFilter(obj, event)

    def ensure_equilibrium(self):
        if self.result is None:
            self._refresh(True)
        return self.result is not None

    def hydro_dialog(self):
        if self.hydro is None:
            from .bulker_rao import HydroDialog
            self.hydro = HydroDialog(self)
            self.hydro.changed.connect(self.changed)
        return self.hydro

    def open_hydro(self):
        self.hydro_dialog().show()
        self.hydro.raise_()

    def _populate(self, study):
        changed = study != self.study
        self.study = study
        if self.hydro and changed:
            self.hydro.loading_changed()
        self._rebuild()
        self._restore_controls()
        if not changed and self.result is not None:
            self._render()
        else:
            self._refresh(self.live.isChecked())

    def _restore_controls(self):
        study = self.study
        n = len(study.holds)
        for i, spin in enumerate(self.inputs):
            with QSignalBlocker(spin):
                if i < n:
                    spin.setMaximum(floor(study.limits_kg[i]/10)/100)
                    spin.setValue(study.holds[i].kg/1000)
                else:
                    spin.setValue(100*study.fractions[i-n])

    def _snapshot(self):
        return self.hydro.snapshot() if self.hydro else Condition(self.study, self.result)

    def _states(self):
        return {**self.saved, self.study.case: self._snapshot()}

    def _running(self):
        return self.hydro is not None and self.hydro.process is not None

    def _restore_state(self, state):
        self.study, self.result = state.study, state.result
        with QSignalBlocker(self.case):
            self.case.setCurrentIndex(self.case.findData(self.study.case))
        self._rebuild()
        self._restore_controls()
        self.status.setText("Retained equilibrium and GZ · teaching model" if self.result else
                            "Choose Calculate stability or enable Live stability.")
        self._render()
        if self.hydro or state.runs or state.controls != settings():
            self.hydro_dialog().restore(state)

    def save_to(self, path):
        if self._running():
            raise ValueError("Wait for hydro to finish or cancel the run before saving.")
        if self.hydro and self.hydro.batch_on.isChecked() and self.hydro.table_error:
            raise ValueError(f"Correct the heading table before saving. {self.hydro.table_error}")
        states = self._states()
        write_vessel(path, self.study.case, self.live.isChecked(), states, self.service)
        self._clean = states
        self._set_path(path)

    def _set_path(self, path):
        self.path = Path(path)
        self.document.setText(self.path.name)
        self.document.setToolTip(str(self.path))
        self.document_changed.emit()

    def new_loading(self, *, preset=False):
        if self._running():
            raise ServiceError("Finish or cancel hydro before starting a new study.")
        options = {} if preset else dict(holds_kg=(), ballast_fractions=(), layout=((), (), (0,)))
        states = {key: Condition(self.service.training_bulker(key, **options)[0]) for key in self.saved}
        if not self.confirm_replace():
            return False
        self.path = None
        self.document.setText("Unsaved vessel")
        self.document.setToolTip("")
        self.saved = states.copy()
        self._clean = states
        with QSignalBlocker(self.live):
            self.live.setChecked(False)
        self.tabs.setCurrentIndex(0)
        self._restore_state(states[self.case.itemData(0)])
        return True

    def save_vessel(self, save_as=False):
        path = None if save_as else self.path
        if path is None:
            name, _ = QFileDialog.getSaveFileName(self, "Save vessel and results",
                                                  str(self.path or "Training BULKER.anyvessel"), FILTER)
            if not name:
                return False
            path = Path(name)
            if path.suffix.lower() != ".anyvessel":
                path = Path(name+".anyvessel")
                if path.exists() and QMessageBox.question(
                        self, "Replace vessel?", f"Replace {path.name}?") != QMessageBox.StandardButton.Yes:
                    return False
        try:
            self.save_to(path)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, "Vessel not saved", str(error))
            return False
        self.status.setText(f"Saved both loading conditions to {path.name}")
        return True

    def confirm_replace(self):
        if self._states() == self._clean:
            return True
        choice = QMessageBox.StandardButton
        answer = QMessageBox.question(self, "Unsaved vessel",
                                      "Save the modified vessel and its results?",
                                      choice.Save | choice.Discard | choice.Cancel, choice.Save)
        return answer == choice.Discard or (answer == choice.Save and self.save_vessel())

    def open_from(self, path):
        if self._running():
            raise ValueError("Wait for hydro to finish or cancel the run before opening a vessel.")
        return self.adopt_document(path, read_vessel(path, self.service))

    def adopt_document(self, path, document):
        if self._running():
            raise ValueError("Finish or cancel hydro before opening another vessel.")
        active, live, states = document
        if not self.confirm_replace():
            return False
        if self.path == Path(path):
            # Save from the confirmation may have just replaced this same file.
            active, live, states = read_vessel(path, self.service)
        self.saved = states.copy()
        self._clean = states
        self._set_path(path)
        with QSignalBlocker(self.live):
            self.live.setChecked(live)
        self._restore_state(states[active])
        return True

    def open_vessel(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open vessel and results",
                                              str(self.path.parent) if self.path else "", FILTER)
        if name:
            try:
                return self.open_from(name)
            except FILE_ERRORS as error:
                QMessageBox.warning(self, "Vessel not opened", str(error))
        return False

    def _switch(self):
        if self._running():
            with QSignalBlocker(self.case):
                self.case.setCurrentIndex(self.case.findData(self.study.case))
            self.status.setText("Finish or cancel hydro before switching conditions.")
            return
        self.saved[self.study.case] = self._snapshot()
        self._restore_state(self.saved[self.case.currentData()])
        if self.live.isChecked() and self.result is None:
            self._refresh(True)

    def _reset(self):
        try:
            self._populate(self.service.training_bulker(self.study.case)[0])
        except ServiceError as error:
            self.status.setText(str(error))

    def _edit(self, index):
        self._refresh(self.live.isChecked(), edited=index)

    def _refresh(self, solve, *, edited=None):
        # The two-decimal widgets are a display, not the source for untouched inputs.
        n = len(self.study.holds)
        holds = tuple(round(self.inputs[i].value()*1000, 3) if i == edited else h.kg
                      for i, h in enumerate(self.study.holds))
        tanks = tuple(self.inputs[i+n].value()/100 if i+n == edited else fraction
                      for i, fraction in enumerate(self.study.fractions))
        args = (self.study.case, holds, tanks)
        options = {"layout": self.study.layout} if getattr(self.study, "custom", False) else {}
        self.result = None
        message = "Choose Calculate stability or enable Live stability. NAPA columns show the original preset."
        code = f"bulker, preview = service.training_bulker{args!r}"
        if options:
            code = code[:-1]+f", layout={self.study.layout!r})"
        try:
            old = self.study
            self.study, _ = self.service.training_bulker(*args, **options)
            if self.hydro and self.study != old:
                self.hydro.loading_changed()
        except ServiceError as error:
            if self.hydro:
                self.hydro.loading_changed()
            self._restore_controls()
            self.status.setText(str(error))
            self._render()
            if self.recorder:
                self.recorder("Training BULKER", code+"\n", "refused", str(error))
            return
        if solve:
            code = code[:-1]+", allow_reference=True)"
            try:
                _, self.result = self.service.training_bulker(*args, allow_reference=True, **options)
                message = "GZ stops before deck or keel contact. NAPA values stay fixed while you edit. No compliance assessment."
            except ServiceError as error:
                message = str(error)
        if self.recorder and solve:
            if self.result is None:
                self.recorder("Training BULKER", code+"\n", "refused", message)
            else:
                self.recorder("Training BULKER", code+"\n")
        self.status.setText(message)
        self._render()

    def _render(self):
        s, r = self.study, self.result
        self.title.setText("BULKER hull" if getattr(s, "custom", False) else "Training BULKER")
        g, ref = s.total, s.reference
        for i, hold in enumerate(s.holds):
            row(self.cargo, i, hold.name, None, f"{100*hold.kg/s.limits_kg[i]:.1f}",
                f"{hold.x:.2f}" if hold.kg else "—", f"{hold.z:.2f}" if hold.kg else "—")
        for i, t in enumerate(s.ballast):
            row(self.tanks, i, t.name, None, f"{t.kg/1000:,.1f}", f"{t.y:.1f}", f"{t.fsm_kg_m/1000:.1f}")
        for i, w in enumerate(s.fixed):
            row(self.fixed, i, w.name, f"{w.kg/1000:,.1f}", f"{w.x:.2f}",
                f"{w.y:.2f}", f"{w.z:.2f}", f"{w.fsm_kg_m/1000:.1f}")
        values = [sum(h.kg for h in s.holds)/1000, g.kg/1000, g.z]
        values.extend([r.draft, r.forward_trim, degrees(r.heel_rad), r.gm] if r else [None]*4)
        for i, (item, v) in enumerate(zip(self.metrics, values)):
            item.setText("—" if v is None else format(v, ",.2f" if i < 2 else ".3f"))
        names = ("Cargo (t)", "Mass (t)", "KG (m)", "Draught (m)", "Trim (m)", "Heel (°)", "GM (m)", "LCG (m)", "KM (m)")
        published = (ref.cargo.kg/1000, ref.displacement/1000, ref.kg_height, ref.draft,
                     ref.forward_trim, degrees(ref.heel), ref.gm, ref.lcg, 13.76)
        values.extend([g.x, r.km if r else None])
        for i, (actual, target) in enumerate(zip(values, published)):
            row(self.compare, i, names[i], "—" if actual is None else f"{actual:,.3f}",
                f"{target:,.3f}", "—" if actual is None else f"{actual-target:+.3f}")
        for i, (j, value) in enumerate(((1, s.replay.kg/1000), (7, s.replay.x), (2, s.replay.z), (6, s.replay_gm))):
            row(self.replay, i, names[j], f"{value:,.3f}", f"{published[j]:,.3f}", f"{value-published[j]:+.3f}")
        self.replay.setToolTip("Original aggregate cargo and published KM. Independent of your edits.")
        page = 62 if s.case == "ore" else 73
        self.details.setText(
            f"<b>Original NAPA preset</b> · Peak GZ {ref.peak:.3f} m at {degrees(ref.peak_angle):.3f}°."
            f"<p><a href='https://www.theseus.fi/bitstream/handle/10024/786787/Rautomaki_Henri.pdf?isAllowed=y&amp;sequence=2#page={page}'>"
            "Rautomäki (2022) · Onboard-NAPA report</a></p><p>Weight check uses aggregate cargo and published KM. "
            "Model uses individual holds, which differ from the totals. Both references stay fixed while you edit.</p>"
            "<p>Assumed 193 × 32 × 19.5 m wall-sided hull, tapered ends, 1,020 kg/m³ water. Estimated cargo centres, "
            "equivalent mass envelopes, illustrative ballast and constant free-surface correction. "
            "No grain shift, flooding, strength or regulatory checks.</p>")
        self.geometry = getattr(s, "arrangement", None)
        if self.geometry is not None:
            for widget, boxes in ((self.cargo, self.geometry.cargo), (self.tanks, self.geometry.ballast)):
                for i, box in enumerate(boxes):
                    load = box.load
                    widget.item(i, 0).setToolTip(
                        f"{box.length:.2f} × {box.width:.2f} × {box.height:.2f} m\n"
                        f"Centre x {load.x:.2f} m, y {load.y:.2f} m, bottom {load.z-box.filled_height/2:.2f} m")
        self.ship.update()
        self.plot.update()
        self.changed.emit()
