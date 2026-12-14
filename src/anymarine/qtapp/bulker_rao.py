"""Non-blocking ANYhydro study for the active BULKER loading only."""
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
from PySide6.QtCore import QProcess, QProcessEnvironment, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..bulker_rao import (DOFS, PERIODS, automatic_inertia, heading_spec, loading_mass,
                          panel_count, parse_headings)
from ..rao_view import Series
from ..services import ServiceError
from ..vessel_file import (Condition, batch_data, response_data, run_inputs,
                           rerun_differences)
from .rao_panel import RaoGrid

_GRID = (("surge","roll"), ("sway","pitch"), ("heave","yaw"))
_NAMES = {180: "Head seas", 135: "Bow quarter", 90: "Beam seas", 45: "Aft quarter", 0: "Following"}
_SINGLE = (180, 135, 90, 45, 0)
_PRESETS = (("Five headings · 180° to 0° by 45°", _SINGLE),
            ("Eight headings · every 45°", tuple(range(0, 360, 45))),
            ("Twelve headings · every 30°", tuple(range(0, 360, 30))))


def _read_data(path):
    if path.stat().st_size > 100_000:
        raise ValueError("Oversized response")
    return json.loads(path.read_text(encoding="utf8"))


def read_response(path, spec):
    return response_data(_read_data(path), spec)


def _label(heading):
    return f"{_NAMES[heading]} · {heading}°" if heading in _NAMES else f"{heading}°"


class HydroDialog(QDialog):
    changed = Signal()

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.process = self.response = None
        self.batch = None
        self.jobs, self.completed_rows, self.job = [], [], None
        self.table_headings, self.table_error = _SINGLE, ""
        self._prefix = ""
        self.setWindowTitle("Training BULKER · Hydro & RAO")
        self.resize(970, 765)
        layout = QVBoxLayout(self)
        self.loading = QLabel()
        layout.addWidget(self.loading)
        layout.addWidget(QLabel("Illustrative hull  ·  Free floating  ·  Deep water  ·  No viscous damping  ·  8–16 s"))
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        bar = QHBoxLayout()
        self.inertia_mode = QComboBox()
        self.inertia_mode.addItems(["Auto · load model", "Manual · principal axes"])
        bar.addWidget(QLabel("Inertia"))
        self.inertia_mode.setAccessibleName("Radii of gyration source")
        bar.addWidget(self.inertia_mode)
        self.manual = (0., 0., 0.)
        self.radii = []
        self.radius_labels = []
        for name in ("Roll", "Pitch", "Yaw"):
            bar.addWidget(QLabel(name+" (m)"))
            value = QLabel()
            value.setStyleSheet("color:#006e69;font-size:16px;font-weight:600;")
            self.radius_labels.append(value)
            bar.addWidget(value)
            box = QDoubleSpinBox()
            box.setAccessibleName(name + " radius of gyration in metres")
            box.setDecimals(3)
            box.setRange(0, 193)
            box.setSpecialValueText("Required")
            box.setMinimumWidth(105)
            box.valueChanged.connect(self.invalidate)
            self.radii.append(box)
            bar.addWidget(box)
        self.heading = QComboBox()
        self.batch_on = QCheckBox("Run every heading in the table")
        self._fill_headings()
        self.heading.currentIndexChanged.connect(self._heading_changed)
        bar.addWidget(QLabel("Heading"))
        self.heading.setAccessibleName("Wave heading")
        bar.addWidget(self.heading)
        layout.addLayout(bar)
        heading_panel = self._heading_table()
        bar = QHBoxLayout()
        self.mesh = QComboBox()
        for key, name in (("original", "Original"), ("uniform", "Uniform"),
                          ("section1", "Section coarse"), ("section2", "Section medium"),
                          ("section3", "Section fine"), ("graded1", "Graded coarse"),
                          ("graded2", "Graded medium"), ("graded3", "Graded fine")):
            self.mesh.addItem(f"{name} · {panel_count(key):,} panels", key)
        self.mesh.setCurrentIndex(self.mesh.findData("section3"))
        self.mesh.currentIndexChanged.connect(self.invalidate)
        bar.addWidget(QLabel("Mesh"))
        bar.addWidget(self.mesh)
        self.preview = None
        self.panels = QPushButton("Panels…")
        self.panels.setToolTip("Inspect, remesh or export the current hull and lid")
        self.panels.clicked.connect(self.open_mesh)
        bar.addWidget(self.panels)
        self.run = QPushButton("Run ANYhydro + RAOs")
        self.run.clicked.connect(self.start)
        self.stop = QPushButton("Cancel")
        self.stop.setEnabled(False)
        self.stop.clicked.connect(self.cancel)
        self.mode = QComboBox()
        self.mode.addItems(["Amplitude", "Phase"])
        self.mode.currentIndexChanged.connect(self.plot)
        for control in (self.run, self.stop, self.mode):
            bar.addWidget(control)
        layout.addLayout(bar)
        self.runs, self.selected = (), -1
        self.history = QComboBox()
        self.history.currentIndexChanged.connect(self._select_run)
        self.mesh.setAccessibleName("Hydrodynamic mesh")
        self.mode.setAccessibleName("RAO display")
        self.history.setAccessibleName("Retained hydro run")
        results = QHBoxLayout()
        results.addWidget(QLabel("Run history"))
        results.addWidget(self.history, 1)
        self.rerun = QPushButton("Rerun and compare")
        self.rerun.setToolTip("Select a retained run to repeat stability and hydro with its exact inputs")
        self.rerun.clicked.connect(self._rerun)
        results.addWidget(self.rerun)
        self.view_rao = QPushButton("View RAOs")
        self.animate = QPushButton("Animate motion")
        for button, stage in ((self.view_rao, "rao"), (self.animate, "animate")):
            results.addWidget(button)
            button.clicked.connect(lambda checked=False, key=stage: self._navigate(key))
        self.changed.connect(self._update_navigation)
        pane.changed.connect(self._update_navigation)
        layout.addLayout(results)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.grid = RaoGrid()
        charts = QHBoxLayout()
        charts.addLayout(heading_panel)
        charts.addWidget(self.grid, 1)
        layout.addLayout(charts, 1)
        layout.addWidget(QLabel("Virtual CG · global axes · propagation from +X toward +Y · unit wave amplitude · exp(−iωt) · unqualified"))
        self.evidence = QLabel()
        self.evidence.setWordWrap(True)
        self.evidence.setOpenExternalLinks(True)
        layout.addWidget(self.evidence)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.cancel("Time limit reached"))
        self.inertia_mode.currentIndexChanged.connect(self._mode_changed)
        self.loading_changed()

    # --- heading table -------------------------------------------------
    def _set_mesh_profile(self, key):
        if self.mesh.findData(key) < 0:
            from ..bulker_rao import mesh_topology
            kind = "Triangles" if mesh_topology(key) == "triangles" else "Quad first"
            self.mesh.addItem(f"{kind} · {panel_count(key):,} panels", key)
            self.mesh.setItemData(self.mesh.count()-1, key, Qt.ToolTipRole)
        self.mesh.setCurrentIndex(self.mesh.findData(key))

    def open_mesh(self):
        if self.process is not None or not self.pane.ensure_equilibrium():
            return
        study, pose, key = self.pane.study, self.pane.result, self.mesh.currentData()
        dialog = None
        try:
            from .panel_model import MeshDialog

            dialog = MeshDialog(study, pose, key, self if self.isVisible() else self.pane)
            dialog.headings = (tuple(self.controls().get("headings", (self.heading.currentData(),)))
                               if not (self.batch_on.isChecked() and self.table_error) else ())
            body = dialog.body
            if self.selected >= 0:
                saved = self.runs[self.selected]
                sample = saved["runs"][0] if "runs" in saved else saved
                if (sample.get("mesh") != body.mesh.mesh_hash or
                        sample.get("lid_mesh", body.lid_mesh.mesh_hash) != body.lid_mesh.mesh_hash):
                    raise ValueError("Rebuilt panels differ from the selected run")
            if dialog.exec() != QDialog.Accepted:
                return
            if (self.process is not None or study is not self.pane.study or pose is not self.pane.result
                    or key != self.mesh.currentData()):
                raise ValueError("Condition changed while editing panels")
            body = dialog.body
            self.preview = (study, pose, dialog.profile, body.mesh.mesh_hash, body.lid_mesh.mesh_hash)
            self._set_mesh_profile(dialog.profile)
        except (ImportError, ValueError, RuntimeError) as exc:
            self.status.setText(f"Panels unavailable. {exc}")
            self.pane.status.setText(self.status.text())
        finally:
            if dialog is not None:
                dialog.deleteLater()

    def _heading_table(self):
        column = QVBoxLayout()
        self.batch_on.setToolTip("One Run solves every listed heading in order, one direction at a time")
        self.batch_on.setAccessibleName("Run every heading in the table")
        self.batch_on.toggled.connect(self._batch_toggled)
        column.addWidget(self.batch_on)
        self.presets = QComboBox()
        self.presets.setAccessibleName("Heading presets")
        self.presets.addItem("Heading presets…")
        for name, values in _PRESETS:
            self.presets.addItem(name, values)
        self.presets.activated.connect(self._apply_preset)
        column.addWidget(self.presets)
        self.new_heading = QDoubleSpinBox()
        self.new_heading.setDecimals(3)
        self.new_heading.setRange(0, 359.999)
        self.new_heading.setSuffix("°")
        self.new_heading.setValue(22.5)
        self.new_heading.setAccessibleName("Heading to add in degrees")
        self.table = QTableWidget(0, 1)
        self.table.setHorizontalHeaderLabels(["Propagation (°)"])
        self.table.setAccessibleName("Wave heading table")
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setMaximumWidth(260)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setToolTip("Double-click to edit degrees. Select a solved row to display its RAOs.")
        self.table.itemChanged.connect(self._table_edited)
        self.table.currentCellChanged.connect(self._select_heading_row)
        self._set_table(self.table_headings)
        column.addWidget(self.table, 1)
        add_row = QHBoxLayout()
        add_row.addWidget(self.new_heading, 1)
        self.add_heading = QPushButton("Add heading")
        self.add_heading.clicked.connect(self._add_heading)
        self.remove_heading = QPushButton("Remove selected")
        self.remove_heading.clicked.connect(self._remove_headings)
        add_row.addWidget(self.add_heading)
        column.addLayout(add_row)
        column.addWidget(self.remove_heading)
        return column

    def _table_controls(self):
        return (self.batch_on, self.presets, self.new_heading, self.table,
                self.add_heading, self.remove_heading)

    def _set_table(self, values):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(values))
            for i, value in enumerate(values):
                self.table.setItem(i, 0, QTableWidgetItem(str(value)))

    def _table_text(self):
        cells = (self.table.item(i, 0) for i in range(self.table.rowCount()))
        return [cell.text() if cell is not None else "" for cell in cells]

    def _select_heading_row(self, row, *_):
        if self.batch is not None and 0 <= row < len(self.batch):
            self.heading.setCurrentIndex(row)

    def _highlight_heading(self):
        with QSignalBlocker(self.table):
            self.table.setCurrentCell(self.heading.currentIndex(), 0)

    def _fill_headings(self, extra=None):
        """Single mode offers the presets. Table mode offers exactly the table headings."""
        with QSignalBlocker(self.heading):
            current = self.heading.currentData()
            values = list(self.table_headings) if self.batch_on.isChecked() else list(_SINGLE)
            if extra is not None and extra not in values:
                values.append(extra)
            self.heading.clear()
            for value in values:
                self.heading.addItem(_label(value), value)
            index = self.heading.findData(current if extra is None else extra)
            self.heading.setCurrentIndex(max(index, 0))

    def _table_edited(self, *_):
        # Editing the table is an explicit choice to run the listed headings.
        was_active = self.batch_on.isChecked()
        with QSignalBlocker(self.batch_on):
            self.batch_on.setChecked(True)
        try:
            values = parse_headings(self._table_text())
        except ValueError as error:
            self.table_error = str(error)
            self.invalidate()
            self._sync_run()
            return
        changed = not was_active or values != self.table_headings or bool(self.table_error)
        self.table_error = ""
        self.table_headings = values
        if changed:
            self._fill_headings()
            self.invalidate()
        self._sync_run()

    def _apply_preset(self, index):
        if index > 0:
            self._set_table(self.presets.itemData(index))
            self._table_edited()
            self.presets.setCurrentIndex(0)

    def _add_heading(self):
        self._set_table(self._table_text() + [str(self.new_heading.value())])
        self._table_edited()
        self.table.setCurrentCell(self.table.rowCount()-1, 0)
        self.table.scrollToBottom()

    def _remove_headings(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        if not rows:
            return
        self._set_table([t for i, t in enumerate(self._table_text()) if i not in rows])
        self._table_edited()

    def _batch_toggled(self, on):
        self._fill_headings()
        self._sync_run()
        self.invalidate()

    def _sync_run(self):
        auto = self.inertia_mode.currentIndex() == 0
        blocked = self.batch_on.isChecked() and bool(self.table_error)
        if blocked:
            self.run.setText("Check headings")
        elif self.batch_on.isChecked():
            count = len(self.table_headings)
            self.run.setText("Run 1 heading" if count == 1 else f"Run {count} headings")
        else:
            self.run.setText("Run ANYhydro + RAOs")
        self.run.setEnabled(self.process is None and (not auto or self.estimate is not None)
                            and not blocked)

    def _heading_changed(self, _=0):
        heading = self.heading.currentData()
        if self.batch is not None and self.process is None and heading in self.batch:
            # Every calculated heading is already stored. Nothing is rerun or invalidated.
            self._highlight_heading()
            self.response = self.batch[heading]
            self._show_status(self.runs[self.selected])
            self.plot()
            self.changed.emit()
        else:
            self.invalidate()

    # --- navigation ----------------------------------------------------
    def _update_navigation(self):
        enabled = self.process is None and self.response is not None and self.pane.result is not None
        self.rerun.setEnabled(enabled and self.selected >= 0)
        for button in (self.view_rao, self.animate):
            button.setEnabled(enabled)
            button.setToolTip("" if enabled else "Run hydro or select a retained run first")

    def _navigate(self, stage):
        self.hide()
        self.pane.navigate.emit(stage)

    def controls(self):
        auto = self.inertia_mode.currentIndex() == 0
        c = dict(auto=auto, mesh=self.mesh.currentData(), heading=self.heading.currentData(),
                 phase=bool(self.mode.currentIndex()),
                 radii=list(self.manual) if auto else [v.value() for v in self.radii])
        if self.batch_on.isChecked():
            c["headings"] = list(self.table_headings)
        return c

    def snapshot(self):
        return Condition(self.pane.study, self.pane.result, self.controls(), self.runs, self.selected)

    def _history(self):
        with QSignalBlocker(self.history):
            self.history.clear()
            self.history.addItem("Select a retained run…")
            for i, data in enumerate(self.runs, 1):
                spec = data["inputs"]
                inertia = "Auto" if "inertia" in spec else "Manual"
                heading = (f"{len(spec['headings'])} headings" if "headings" in spec
                           else f"{spec['heading']}°")
                self.history.addItem(f"{i}   ·   {heading}   ·   {spec['mesh']}   ·   "
                                     f"{data['panels'] if 'panels' in data else data['runs'][0]['panels']:,} panels   ·   {inertia}")
            self.history.setCurrentIndex(self.selected+1)
        self.history.setEnabled(bool(self.runs) and self.process is None)

    def _select_run(self, index):
        if not index:
            self.invalidate()
            return
        data = self.runs[index-1]
        spec = data["inputs"]
        controls = {k: v for k, v in self.controls().items() if k != "headings"}
        controls.update(mesh=spec["mesh"], auto="inertia" in spec, radii=spec.get("radii", [0., 0., 0.]))
        if "headings" in spec:
            current = self.heading.currentData()
            controls.update(headings=list(spec["headings"]),
                            heading=current if current in spec["headings"] else spec["headings"][0])
        else:
            controls["heading"] = spec["heading"]
        self.restore(Condition(self.pane.study, self.pane.result, controls, self.runs, index-1))

    def restore(self, state):
        c = state.controls
        with QSignalBlocker(self), QSignalBlocker(self.inertia_mode), QSignalBlocker(self.mode), \
                QSignalBlocker(self.mesh), QSignalBlocker(self.heading), \
                QSignalBlocker(self.batch_on):
            batch = "headings" in c
            self.batch_on.setChecked(batch)
            self.table_headings = tuple(c.get("headings", _SINGLE))
            self.table_error = ""
            self._set_table(self.table_headings)
            self._fill_headings(extra=None if batch else c["heading"])
            self.heading.setCurrentIndex(self.heading.findData(c["heading"]))
            self._set_mesh_profile(c["mesh"])
            self.inertia_mode.setCurrentIndex(0 if c["auto"] else 1)
            self.mode.setCurrentIndex(int(c["phase"]))
            self.manual = tuple(c["radii"])
            self.evidence.clear()
            self._update_radii()
            self.runs, self.selected = state.runs, state.selected
            self._history()
            if self.selected >= 0:
                self.spec = run_inputs(state.study, c)
                self._show_result(self.runs[self.selected])
        self.changed.emit()

    def _show_result(self, data):
        if "runs" in data:
            responses, _ = batch_data(data, self.spec)
            heading = self.heading.currentData()
            if heading not in responses:
                heading = next(iter(responses))
                with QSignalBlocker(self.heading):
                    self.heading.setCurrentIndex(self.heading.findData(heading))
            self.batch = responses
            self.response = responses[heading]
            self._highlight_heading()
            self._prefix = f"{len(responses)} headings calculated · "
        else:
            self.response, _ = response_data(data, self.spec)
            self.batch, self._prefix = None, ""
        self._show_status(data)
        self.plot()

    def _show_status(self, data):
        heading = self.heading.currentData()
        if self.batch is not None:
            data = data["runs"][data["headings"].index(heading)]
        diag = data["reciprocity"]
        label = "Resolution warning" if diag["exceeds"] else "Development result"
        shown = f"Showing {heading}° · " if self.batch is not None else ""
        self.status.setText(f"{self._prefix}{shown}{label} · Maximum reciprocity defect: "
                            f"added mass {diag['added_mass']['max']:.2%}, "
                            f"radiation damping {diag['radiation_damping']['max']:.2%}.")

    def _mode_changed(self):
        if self.inertia_mode.currentIndex() == 0:
            self.manual = tuple(box.value() for box in self.radii)
        self._update_radii()

    def _update_radii(self):
        self.invalidate()
        auto = self.inertia_mode.currentIndex() == 0
        self.estimate = None
        values = self.manual
        if auto:
            self.explanation.setText(
                "Estimated about the loaded CG from the illustrative hull, cargo prisms and filled tanks. "
                "The solver uses the full tensor. Service loads are point masses.")
            try:
                self.estimate = automatic_inertia(self.pane.study)
                values = self.estimate["radii_m"]
            except (ValueError, ImportError) as exc:
                values = (0.,)*3
                self.status.setText(str(exc))
        else:
            self.explanation.setText("Enter radii about the loaded CG. Manual mode assumes the ship axes are principal axes.")
        for box, label, value in zip(self.radii, self.radius_labels, values):
            box.setVisible(not auto)
            label.setVisible(auto)
            label.setText(f"{value:.3f}" if self.estimate else "—")
            with QSignalBlocker(box):
                box.setValue(0 if auto else value)
        self._sync_run()

    def invalidate(self):
        s = self.pane.study
        self.loading.setText(f"Training BULKER   /   {s.case.title()}   /   {s.total.kg/1000:,.2f} t   /   KG {s.total.z:.3f} m")
        if self.process is not None:
            self.cancel("Loading changed")
        self.response = self.batch = None
        self.selected = -1
        self._history()
        self.status.setText(self.table_error if self.batch_on.isChecked() and self.table_error
                            else "Ready for a new calculation.")
        self.plot()
        self.changed.emit()

    def loading_changed(self):
        self.runs = ()
        self.evidence.clear()
        self.manual = (0., 0., 0.)
        self._update_radii()

    def plot(self):
        self.draw_grid(self.grid, self.mode.currentIndex() == 1)

    def draw_grid(self, grid, phase):
        curves = {}
        if self.response is not None:
            for i,dof in enumerate(DOFS):
                q = self.response[::-1,i]
                y = np.angle(q, deg=True) if phase else np.abs(q)
                if not phase and i >= 3:
                    y = np.degrees(y)
                curves[dof] = [Series("BEM", "marker" if phase else "line", PERIODS[::-1], tuple(y))]
        grid.show_series(_GRID, curves, "Period (s)",
                              lambda d: "Phase (°)" if phase else ("m/m" if d in DOFS[:3] else "°/m"))

    def _rerun(self):
        if self.process is not None or self.selected < 0:
            return
        original = self.runs[self.selected]
        study = self.pane.study
        try:
            spec = run_inputs(study, self.controls())
            if spec != original["inputs"]:
                raise ValueError("Settings changed. Select the retained run again.")
            _, preview = self.pane.service.training_bulker(
                study.case, spec["holds"], spec["ballast"], layout=spec.get("layout"),
                allow_reference=True)
            if preview != self.pane.result:
                raise ValueError("Stability differs from the saved result. Hydro was not started.")
        except (ServiceError, ValueError, ImportError) as error:
            self.status.setText(str(error))
            return
        self.start(compare=self.selected)

    # --- run: one single-direction process per heading, strictly sequential
    def _prepare(self, n):
        _, spec = self.jobs[n]
        self.job = self.directory if len(self.jobs) == 1 and "headings" not in self.spec \
            else self.directory/f"heading-{n+1:03d}"
        self.job.mkdir(exist_ok=True)
        (self.job/"inputs.json").write_text(json.dumps(spec), encoding="utf8")

    def start(self, *, compare=None):
        if self.process is not None:
            return
        self.invalidate()
        if not self.pane.ensure_equilibrium():
            self.status.setText(self.pane.status.text())
            self.changed.emit()
            return
        study = self.pane.study
        try:
            if self.batch_on.isChecked() and self.table_error:
                raise ValueError(self.table_error)
            self.spec = run_inputs(study, self.controls())
            loading_mass(study, self.spec, np.eye(3), np.zeros(3))
            if "headings" in self.spec:
                self.jobs = [(h, heading_spec(self.spec, h)) for h in self.spec["headings"]]
            else:
                self.jobs = [(self.spec["heading"], self.spec)]
            self.completed_rows = []
            self.directory = Path(tempfile.mkdtemp(prefix="anymarine-bulker-"))
            self._prepare(0)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            self.changed.emit()
            return
        self.evidence.setText(f'<a style="color:#195578" href="{self.directory.as_uri()}">Last run · temporary inputs, logs and output</a>')
        self.compare_index = compare
        self.cancelled = ""
        self._busy(True)
        self._launch()

    def _launch(self):
        n = len(self.completed_rows)
        process = self.process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
            env.insert(key, "1")
        env.insert("PYTHONPATH", os.pathsep.join(p for p in sys.path if p and os.path.isdir(p)))
        process.setProcessEnvironment(env)
        process.setStandardErrorFile(str(self.job/"stderr.log"))
        process.setStandardOutputFile(str(self.job/"stdout.log"))
        process.finished.connect(self._run_finished)
        process.errorOccurred.connect(self.error)
        heading = self.jobs[n][0]
        if len(self.jobs) > 1 or "headings" in self.spec:
            self.status.setText(f"Heading {n+1} of {len(self.jobs)} ({heading}°): "
                                "solving radiation and diffraction for nine frequencies…")
        else:
            self.status.setText("Solving radiation and diffraction for nine frequencies…")
        # The existing limit applies to each heading and restarts for the next one.
        self.changed.emit()  # Publish busy state only once the process is assigned.
        self.timer.start(360000 if panel_count(self.spec["mesh"]) >= 3500 else 120000)
        process.start(sys.executable, ["-P", "-X", "utf8", "-m", "anymarine.bulker_rao", str(self.job)])

    def _busy(self, value):
        for control in (*self.radii, self.run, self.heading, self.mesh, self.panels, self.inertia_mode,
                        *self._table_controls()):
            control.setEnabled(not value)
        self.stop.setEnabled(value)
        if not value:
            self._sync_run()
        self.history.setEnabled(not value and bool(self.runs))

    def cancel(self, reason="Cancelled"):
        if self.process is not None:
            self.cancelled = reason or "Cancelled"
            self.process.kill()

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.cancelled = self.process.errorString()
            self._run_finished(-1, QProcess.ExitStatus.CrashExit)

    def _run_finished(self, code, status):
        self.timer.stop()
        self.process.deleteLater()
        self.process = None
        more = False
        try:
            if self.cancelled:
                self.completed_rows = []
                self.status.setText(self.cancelled)
                return
            n = len(self.completed_rows)
            if code or status != QProcess.ExitStatus.NormalExit:
                self.completed_rows = []
                log = (self.job/"stderr.log").read_text(encoding="utf8", errors="replace")
                where = f"Heading {self.jobs[n][0]}° " if len(self.jobs) > 1 or "headings" in self.spec else ""
                self.status.setText(where + "Run failed. " + (log.strip().splitlines() or ["See logs"])[-1][:300])
                return
            data = _read_data(self.job/"response.json")
            if self.preview is not None:
                study, pose, key, wet, lid = self.preview
                if (self.pane.study is study and pose == self.pane.result and key == self.spec["mesh"]
                        and (data.get("mesh"), data.get("lid_mesh")) != (wet, lid)):
                    raise ValueError("Solver panels differ from the applied preview")
            if "headings" in self.spec:
                # Fail closed on each record before the next heading starts.
                response_data(data, self.jobs[n][1])
                self.completed_rows.append(data)
                if len(self.completed_rows) < len(self.jobs):
                    self._prepare(len(self.completed_rows))
                    more = True
                    self._launch()
                    return
                data = dict(inputs=self.spec, headings=list(self.spec["headings"]), runs=self.completed_rows)
            self._show_result(data)
            if self.compare_index is not None:
                index = self.compare_index
                original = self.runs[index]
                differences = rerun_differences(original, data)
                if differences:
                    summary = f"Run {index+1} differs in " + ", ".join(differences) + "."
                    if any(d == "backend" or d.endswith(":backend") for d in differences):
                        first = lambda r: r["runs"][0] if "runs" in r else r
                        summary += f" Backend {first(original).get('backend')} → {first(data).get('backend')}."
                else:
                    summary = f"Exact match to run {index+1} including stability, coefficients and RAOs."
                self.status.setText(summary + " " + self.status.text())
            self.runs += (data,)
            self.selected = len(self.runs)-1
        except (OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
            self.completed_rows = []
            self.response = self.batch = None
            self.status.setText(f"Result refused. {exc}")
        finally:
            if not more:
                self._busy(False)
                self._history()
                self.changed.emit()

    def reject(self):
        self.cancel()
        super().reject()
