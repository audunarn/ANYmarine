"""Start with the user's inputs. No vendor or solver calls on the GUI thread."""
import json
import math
import os
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFrame, QGridLayout, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .hydro_exchange import ExchangeWidget, parse_headings
from .theme import APP_BG
from ..bulker_rao import PERIODS

ROUTES = (
    ("Panels + known mass", "Calculate RAOs and pressures",
     "Open a wet GDF and supply CG height and principal radii, or solve an existing OrcaWave model (.owd). No stability calculation."),
    ("Prepare mass", "Prepare inputs without a stability study",
     "Calculate displacement and horizontal CG at the supplied waterline. Enter vertical CG and radii or calculate them from known component masses and dimensions."),
    ("Stability + hydro", "Start with a loading condition",
     "Open a vessel or use the training hull for loading, stability and hydro. For a GDF, solve the free-floating model and check initial restoring at that condition."),
    ("Extract results", "Get existing RAOs or panel pressures",
     "Choose .owr for RAOs and pressure banks. For ANYfem choose Pressures only. A .sim supplies native vessel displacement tables, not wave panel pressures."),
    ("Check stability", "Check initial restoring from results",
     "Use the stored hydrostatic stiffness from an OrcaWave .owr or an OrcaFlex .sim vessel. No wave solve or RAO import is needed."),
)


def button(text, slot, primary=False):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setProperty("primary", primary)
    b.clicked.connect(slot)
    return b


def note(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def line(*widgets):
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    return container


def card():
    frame = QFrame()
    frame.setObjectName("Card")
    return frame


class LoadingDialog(QDialog):
    def __init__(self, rows, parent):
        super().__init__(parent)
        self.setWindowTitle("Mass properties from loading")
        self.resize(760, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(note("One row per uniform rectangular component in the GDF frame. "
                              "Give each mass once. Enter zero dimensions only for a point mass. "
                              "Use mesh x/y coordinates. Choose the vertical datum. Accepted rows are stored relative to the waterline."))
        self.datum = QComboBox()
        self.datum.addItems(["Waterline z = 0", "Baseline z = 0"])
        self.draft = QLineEdit()
        self.draft.setPlaceholderText("Waterline above baseline (m)")
        self.draft.setEnabled(False)
        self.datum.currentIndexChanged.connect(lambda i: self.draft.setEnabled(i == 1))
        layout.addWidget(line(QLabel("Vertical datum"), self.datum, self.draft))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Mass (kg)", "CG x (m)", "CG y (m)", "CG z (m)",
                                              "Length (m)", "Beam (m)", "Height (m)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table)
        for row in rows or [[""]*7]:
            i = self.table.rowCount()
            self.table.insertRow(i)
            for j, v in enumerate(row):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        layout.addWidget(line(button("Add component", lambda: self.table.insertRow(self.table.rowCount())),
                              button("Remove row", lambda: self.table.removeRow(self.table.currentRow()))))
        self.message = note()
        layout.addWidget(self.message)
        actions = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)

    def accept(self):
        try:
            from anystability.hydro_inputs import box_loading
            self.rows = [[float(self.table.item(i, j).text()) for j in range(7)]
                         for i in range(self.table.rowCount())]
            if self.datum.currentIndex() == 1:
                draft = float(self.draft.text())
                if not math.isfinite(draft) or draft <= 0:
                    raise ValueError("Enter a positive baseline draft in metres.")
                for row in self.rows:
                    row[3] -= draft
            self.mass = box_loading(self.rows)
        except Exception as exc:
            self.message.setText(f"Fill every cell with a number. {exc}")
            return
        super().accept()


class StudyStart(QDialog):
    def __init__(self, window, route=None):
        super().__init__(window)
        self.setWindowTitle("ANYmarine · Start a study")
        self.setStyleSheet(f"QDialog {{ background: {APP_BG}; }}")
        self.resize(1080, 700)
        self.window = window
        self.process = self.solved = self.loading = None
        self.last_folder = ""
        layout = QHBoxLayout(self)
        self.routes = QListWidget()
        self.routes.setAccessibleName("Study workflow")
        self.routes.setFixedWidth(200)
        self.routes.setStyleSheet("QListWidget::item {padding: 12px 6px;}")
        self.routes.addItem("Blank study")
        self.routes.addItems([r[0] for r in ROUTES])
        layout.addWidget(self.routes)
        main = QVBoxLayout()
        layout.addLayout(main, 1)
        self.inputs = card()
        top = QVBoxLayout(self.inputs)
        self.title, self.help = note(), note()
        self.title.setObjectName("PanelTitle")
        top.addWidget(self.title)
        top.addWidget(self.help)
        self.vessel_actions = line(
            button("Open vessel…", lambda: self._vessel("open"), True),
            button("Training BULKER", lambda: self._vessel("example")),
            button("New BULKER loading", lambda: self._vessel("new")))
        top.addWidget(self.vessel_actions)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setAccessibleName("Source file")
        self.choose = button("Choose file…", self._browse)
        top.addWidget(line(self.path, self.choose))
        self.ship = QComboBox()
        self.ship.setAccessibleName("OrcaFlex vessel")
        self.ship.currentIndexChanged.connect(self._ship_changed)
        self.flex = button("Export native RAOs…", self._flex)
        self.companion = button("Use companion .owr…", self._companion)
        self.sim_controls = line(QLabel("Vessel"), self.ship, self.flex, self.companion)
        top.addWidget(self.sim_controls)

        self.form = QWidget()
        grid = QGridLayout(self.form)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(6)
        self.fields = {}
        for i, (name, label, initial) in enumerate([
            ("density", "Water density (kg/m³)", ""), ("depth", "Depth (m)", ""),
            ("cg", "CG z (m)", ""), ("rx", "Roll radius (m)", ""),
            ("ry", "Pitch radius (m)", ""), ("rz", "Yaw radius (m)", "")]):
            field = self.fields[name] = QLineEdit(initial)
            field.setAccessibleName(label)
            field.textEdited.connect(self._manual_mass)
            grid.addWidget(QLabel(label), i//3, 2*(i%3))
            grid.addWidget(field, i//3, 2*(i%3)+1)
        self.fields["depth"].setPlaceholderText("Infinite")
        self.fields["cg"].setPlaceholderText("Above water = +")
        self.periods = QLineEdit()
        self.periods.setAccessibleName("Periods in seconds")
        self.periods.textChanged.connect(self._input_changed)
        grid.addWidget(QLabel("Periods (s)"), 2, 0)
        grid.addWidget(self.periods, 2, 1, 1, 5)
        self.headings = QTableWidget(1, 1)
        self.headings.setAccessibleName("Propagation headings in degrees")
        self.headings.horizontalHeader().hide()
        self.headings.verticalHeader().hide()
        self.headings.horizontalHeader().setMinimumSectionSize(58)
        self.headings.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.headings.setFixedHeight(50)
        self.headings.setSelectionMode(QAbstractItemView.SingleSelection)
        self.headings.itemChanged.connect(self._input_changed)
        grid.addWidget(QLabel("Headings (°)"), 3, 0)
        grid.addWidget(self.headings, 3, 1, 1, 4)
        grid.addWidget(line(button("+", lambda: self._column(1)), button("−", lambda: self._column(-1))), 3, 5)
        self.triangles = QCheckBox("Split quads into triangles")
        self.triangles.toggled.connect(self._input_changed)
        self.mass = button("Calculate displacement", self._mass)
        self.ledger = button("Use loading…", self._ledger)
        self.prepare = button("Create .owd…", self._prepare, True)
        grid.addWidget(line(self.triangles, self.mass, self.ledger, self.prepare), 4, 0, 1, 6)
        self.assumptions = note("Free floating at z = 0. Mass and horizontal CG follow displacement. "
                                "Supply radii about CG aligned with the mesh axes. Use a general .owd for other inertia or constraints.")
        grid.addWidget(self.assumptions, 5, 0, 1, 6)
        top.addWidget(self.form)
        self.edit_model = button("Edit model inputs", self._edit_model)
        top.addWidget(self.edit_model)
        self.mass_check = QLineEdit()
        self.mass_check.setAccessibleName("Known ship mass in kilograms")
        self.mass_check.setPlaceholderText("Optional check against displacement")
        self.mass_check.textEdited.connect(self._input_changed)
        self.known = line(QLabel("Known mass (kg)"), self.mass_check)
        grid.addWidget(self.known, 6, 0, 1, 6)
        self.mass_info = note()
        top.addWidget(self.mass_info)
        self.check = button("Calculate initial restoring", self._restoring, True)
        top.addWidget(self.check)
        main.addWidget(self.inputs)
        self.out = card()
        area = QVBoxLayout(self.out)
        self.exchange = ExchangeWidget()
        self.pressure_only = self.exchange.pressure_only
        self.exchange.busy_changed.connect(self._busy)
        self.exchange.solved.connect(self._solved)
        self.exchange.view_raos.connect(self._view)
        area.addWidget(self.exchange)
        main.addWidget(self.out)
        self.message = note()
        self.message.setObjectName("ReferenceBanner")
        main.addWidget(self.message)
        main.addStretch()
        foot = QHBoxLayout()
        self.clear_inputs = button("Clear inputs", self._route)
        foot.addWidget(self.clear_inputs)
        foot.addStretch()
        self.stop = button("Cancel operation", self._cancel)
        self.stop.hide()
        foot.addWidget(self.stop)
        foot.addWidget(button("Close", self.reject))
        main.addLayout(foot)
        self.routes.currentRowChanged.connect(self._route)
        self.routes.setCurrentRow(0 if route is None else route + 1)

    @property
    def route(self):
        row = self.routes.currentRow()
        return row - 1 if row > 0 else None

    def _route(self, *_):
        i = self.route
        blank = i is None
        self.clear_inputs.setVisible(blank)
        self.vessel_actions.setVisible(blank or i == 2)
        if blank:
            self.title.setText("Blank study")
            self.help.setText("Open a vessel or choose a file. Use panels to build a model, or open results "
                              "to export RAOs or pressures and check initial restoring. "
                              "The other starts provide optional presets.")
            self.choose.setText("Choose file…")
            self.path.setPlaceholderText("Panels (.gdf), model (.owd) or results (.owr, .sim)")
        else:
            self.title.setText(ROUTES[i][1])
            self.help.setText(ROUTES[i][2])
            self.choose.setText("Choose panels or model…" if i < 3 else "Choose results…")
            self.path.setPlaceholderText("WAMIT panels (.gdf) or OrcaWave model (.owd)" if i < 3
                                         else "OrcaWave (.owr) or OrcaFlex (.sim)")
        self.set_source("")
        self.exchange.reset_options(guided=not blank)
        self.fields["density"].setText("" if blank else "1025")
        self.fields["depth"].clear()
        self.periods.setText("" if blank else ", ".join(map(str, PERIODS)))
        self.triangles.setChecked(False)
        values = ("",) if blank else ("0", "45", "90", "135", "180")
        self.headings.setColumnCount(len(values))
        for j, h in enumerate(values):
            self.headings.setItem(0, j, QTableWidgetItem(h))

    def set_source(self, source):
        if self.process or self.exchange.busy:
            return
        blank = self.route is None
        ext = Path(source).suffix.lower()
        first_panel = blank and not self.path.text() and ext == ".gdf"
        self.path.setText(str(source))
        self.path.setCursorPosition(0)
        self.path.setToolTip(str(source))
        self.solved = None
        self.ship.clear()
        if not first_panel:
            self.loading = None
            self.mass_check.clear()
            for k in ("cg", "rx", "ry", "rz"):
                self.fields[k].clear()
            self.mass_info.clear()
        self._say("")
        results = ext in (".sim", ".owr") if blank else self.route >= 3
        sim = ext == ".sim"
        self.sim_controls.setVisible(sim)
        self.flex.setVisible(blank or self.route == 3)
        self.companion.setVisible(blank or self.route == 3)
        self.edit_model.hide()
        self.form.setVisible(not results and ext != ".owd")
        self.known.setVisible(blank or self.route == 0)
        self.mass.setVisible(blank or self.route in (1, 2))
        self.ledger.setVisible(blank or self.route in (1, 2))
        self.prepare.setEnabled(ext == ".gdf")
        self.mass.setEnabled(ext == ".gdf")
        self.ledger.setEnabled(blank or ext == ".gdf")
        self.check.setVisible(self.route == 4 or (blank and results))
        self.check.setEnabled(ext == ".owr")
        self.out.setVisible(self.route != 4 and ext in (".owr", ".owd"))
        self.exchange.set_source(source if ext in (".owr", ".owd") else "", solve=ext == ".owd")
        if ext == ".owd":
            self._run("grid")
            return
        if sim:
            self.flex.setEnabled(False)
            self._run("vessels")
        elif ext == ".owr" and self.route == 3:
            self.exchange.scan()
        elif ext == ".gdf" and self.route == 1:
            self._mass()

    def _say(self, message):
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def _browse(self):
        if self.route is None:
            pattern = "Panels, models and results (*.gdf *.owd *.owr *.sim)"
        else:
            pattern = "Panel or model (*.gdf *.owd)" if self.route < 3 else "Results (*.owr *.sim)"
        path, _ = QFileDialog.getOpenFileName(self, "Choose input", self.last_folder, pattern)
        if path:
            self.last_folder = str(Path(path).parent)
            self.set_source(path)

    def _companion(self):
        candidate = Path(self.path.text()).with_suffix(".owr")
        path, _ = QFileDialog.getOpenFileName(self, "Confirm matching OrcaWave results",
                                              str(candidate), "OrcaWave (*.owr)")
        if path:
            self.set_source(path)

    def _column(self, delta):
        n = self.headings.columnCount()
        if not 1 <= n+delta <= 72:
            return
        if delta > 0:
            self.headings.insertColumn(n)
            self.headings.setCurrentCell(0, n)
        else:
            j = self.headings.currentColumn()
            self.headings.removeColumn(j if j >= 0 else n-1)
        self._input_changed()

    def _manual_mass(self, *_):
        if self.sender() in (self.fields[k] for k in ("cg", "rx", "ry", "rz")):
            self.loading = None
        self._input_changed()

    def _edit_model(self):
        self.edit_model.hide()
        self.form.show()
        self._input_changed()

    def _input_changed(self, *_):
        if self.path.text().lower().endswith(".gdf"):
            self.out.hide()
            self.check.hide()
            self.exchange.set_source("")
            self.solved = None
            self._say("")
            self.mass_info.clear()

    def _ledger(self):
        dialog = LoadingDialog(self.loading or [], self)
        if dialog.exec():
            values = [dialog.mass["cg_m"][2], *dialog.mass["radii_m"]]
            for key, value in zip(("cg", "rx", "ry", "rz"), values):
                self.fields[key].setText(str(value))
            self.loading = dialog.rows
            self.mass_info.setText(f"Loading mass {dialog.mass['mass_kg']:,.2f} kg   ·   "
                                   f"CG {dialog.mass['cg_m']} m. Model creation checks displacement balance.")
        dialog.deleteLater()

    def _number(self, key, positive=True):
        field = self.fields[key]
        try:
            x = float(field.text())
            if math.isfinite(x) and (not positive or x > 0):
                return x
        except ValueError:
            pass
        field.setFocus()
        raise ValueError(f"Enter a {'positive ' if positive else ''}number for {field.accessibleName()}.")

    def _mass(self):
        try:
            self._run("mass", density=self._number("density"), triangles=self.triangles.isChecked())
        except ValueError as exc:
            self._say(str(exc))

    def _prepare(self):
        try:
            radii = [self._number(k) for k in ("rx", "ry", "rz")]
            z = self._number("cg", False)
            rho = self._number("density")
            depth = self._number("depth") if self.fields["depth"].text().strip() else None
            expected = float(self.mass_check.text()) if self.mass_check.text().strip() else None
            if expected is not None and (not math.isfinite(expected) or expected <= 0):
                raise ValueError("Enter a positive ship mass in kg.")
            periods = parse_headings(self.periods.text())
            if not periods or min(periods) <= 0:
                raise ValueError("Enter positive periods in seconds.")
            from ..bulker_rao import parse_headings as grid
            headings = grid([self.headings.item(0, j).text() if self.headings.item(0, j) else ""
                             for j in range(self.headings.columnCount())])
        except ValueError as exc:
            self._say(str(exc))
            return
        target = Path(self.path.text())
        self._save("prepare", target.stem+"_hydro.owd", "OrcaWave (*.owd)", density=rho, depth=depth,
                   periods=periods, headings=headings, radii=radii, cg_z=z, loading=self.loading, expected=expected,
                   triangles=self.triangles.isChecked())

    def _save(self, mode, name, pattern, **kwargs):
        path, _ = QFileDialog.getSaveFileName(self, "Choose a new output", str(Path(self.path.text()).with_name(name)),
                                              pattern, options=QFileDialog.DontConfirmOverwrite)
        if path:
            if not Path(path).suffix:
                path += Path(name).suffix
            self._run(mode, output=path, **kwargs)

    def _ship_changed(self, *_):
        self.flex.setEnabled(self.ship.currentIndex() >= 0)
        self.check.setEnabled(self.ship.currentIndex() >= 0)
        self._say("")

    def _flex(self):
        self._save("flex", Path(self.path.text()).stem+"_displacement.json", "Native tables (*.json)",
                   vessel=self.ship.currentText())

    def _restoring(self):
        self._run("restoring", vessel=self.ship.currentText() or None)

    def _solved(self, path):
        self.solved = path
        self.check.setVisible(self.route in (None, 2))
        self.check.setEnabled(True)

    def _busy(self, value):
        self.inputs.setEnabled(not value)
        self.clear_inputs.setEnabled(not value)
        self.routes.setEnabled(not value)
        self.exchange.setEnabled(not self.process)
        self.stop.setVisible(bool(self.process))

    def _cancel(self):
        if self.process:
            self.cancelled = True
            self.process.kill()
        elif self.exchange.busy:
            self.exchange.cancel()

    def reject(self):
        if self.process or self.exchange.busy:
            self._say("Cancel the operation or wait for it to finish before closing.")
            return
        super().reject()

    def _run(self, mode, **settings):
        if self.process or self.exchange.busy:
            return
        self.cancelled = False
        self.mode = mode
        src = self.solved if mode == "restoring" and self.solved else self.path.text()
        self.process = p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", os.pathsep.join(v for v in sys.path if v and os.path.isdir(v)))
        p.setProcessEnvironment(env)
        p.finished.connect(lambda code, status: self._finished(p, code, status))
        p.errorOccurred.connect(lambda error: self._failed(p, error))
        self._busy(True)
        self._say("Reading "+Path(src).name+"…" if mode != "prepare" else "Preparing OrcaWave model…")
        p.start(sys.executable, ["-P", "-X", "utf8", "-m", "anymarine.workflow_job", mode, src])
        p.write(json.dumps(settings).encode())
        p.closeWriteChannel()

    def _failed(self, p, error):
        if self.process is p and error == QProcess.FailedToStart:
            self._finished(p, 1, QProcess.CrashExit)

    def _finished(self, p, code, status):
        if self.process is not p:
            return
        self.process = None
        self._busy(False)
        p.deleteLater()
        if self.cancelled:
            self._say("Cancelled. Check the chosen folder for partial files.")
            return
        if code or status != QProcess.NormalExit:
            text = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            if "not planar" in text:
                text = "Warped quad detected. Select Split quads into triangles and retry. This changes the surface approximation."
            self._say(text[:550] or p.errorString())
            return
        try:
            self._report(json.loads(bytes(p.readAllStandardOutput())))
        except (KeyError, TypeError, ValueError) as exc:
            self._say(f"Unexpected response. {exc}")

    def _report(self, data):
        if self.mode == "grid":
            self.exchange.set_source(self.path.text(), solve=True, headings=data["headings_deg"])
            self._say(f"Model loaded. {len(data['headings_deg'])} headings. Export a subset or keep them all.")
        elif self.mode == "vessels":
            self.ship.addItems(data["vessels"])
            if self.ship.count() > 1:
                self.ship.setCurrentIndex(-1)
                self.ship.setPlaceholderText("Select vessel")
            self._say("Select a vessel to use its saved draught." if self.ship.count()
                      else "No vessels in this simulation.")
        elif self.mode == "mass":
            x, y = data["cg_xy_m"]
            self.mass_info.setText(f"At this waterline   ·   {data['panels']:,} panels   ·   "
                                   f"{data['mass_kg']:,.2f} kg   ·   CG x {x:.5g} m, y {y:.5g} m")
            self._say("Enter CG z and radii or use component loading. Hull shape alone cannot supply these.")
        elif self.mode == "prepare":
            self.form.hide()
            self.edit_model.show()
            self.exchange.set_source(data["model"], solve=True, headings=data["headings_deg"])
            self.out.show()
            self._say(f"Created {data['model']}   ·   {data['panels']:,} panels   ·   "
                      f"{data['mass_kg']:,.2f} kg displaced. Keep the GDF alongside it.")
        elif self.mode == "flex":
            self._say(f"Saved {data['count']} native displacement directions to {data['output']}. "
                      "The tables retain the OrcaFlex axes, units and phase convention.")
        else:
            least = data["least_m"]
            if "volume_m3" in data:
                residual = data["mass_kg"]-data["density_kg_m3"]*data["volume_m3"]
                offset = math.dist(data["cg_m"][:2], data["cb_m"][:2])
                balance = f"Mass minus displacement {residual:+.5g} kg. Horizontal CG–CB offset {offset:.5g} m."
            else:
                balance = "The simulator stiffness table alone cannot verify weight and buoyancy balance."
            self._say(f"Initial restoring at the supplied datum   ·   {data['mass_kg']:,.2f} kg\n"
                      f"Free-heave stiffness per unit weight (m)   ·   Roll {data['roll_m']:.5g}   ·   "
                      f"Pitch {data['pitch_m']:.5g}   ·   Coupling {data['coupling_m']:.5g}\n"
                      f"Least principal value {least:.5g} m. {balance}\n"
                      "Assumes heave is free. These are local stiffness ratios, not verified GM, finite-angle GZ or compliance. "
                      "For a loading study use Stability + hydro with compatible hull and tank data.")

    def _view(self, path):
        from ..reference_comparison import load
        try:
            data = load(Path(path))
        except Exception as exc:
            self._say(str(exc))
            return
        if self.window._confirm_discard():
            self.accept()
            self.window._show_external_reference(data, Path(path), "exported RAOs")

    def _vessel(self, action):
        self.accept()
        if action == "open":
            self.window._vessel_action("open")
        else:
            self.window._new_loading(preset=action == "example")
