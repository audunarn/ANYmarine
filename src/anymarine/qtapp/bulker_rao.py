"""Non-blocking ANYhydro study for the active BULKER loading only."""
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
from PySide6.QtCore import QProcess, QProcessEnvironment, QSignalBlocker, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout)

from ..bulker_rao import DOFS, PERIODS, automatic_inertia, loading_mass, panel_count
from ..rao_view import Series
from ..services import ServiceError
from ..vessel_file import Condition, response_data, run_inputs, rerun_differences
from .rao_panel import RaoGrid

_GRID = (("surge","roll"), ("sway","pitch"), ("heave","yaw"))


def _read_data(path):
    if path.stat().st_size > 100_000:
        raise ValueError("Oversized response")
    return json.loads(path.read_text(encoding="utf8"))


def read_response(path, spec):
    return response_data(_read_data(path), spec)


class HydroDialog(QDialog):
    changed = Signal()

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.process = self.response = None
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
        for deg, name in ((180,"Head seas"),(135,"Bow quarter"),(90,"Beam seas"),(45,"Aft quarter"),(0,"Following")):
            self.heading.addItem(f"{name} · {deg}°", deg)
        self.heading.currentIndexChanged.connect(self.invalidate)
        bar.addWidget(QLabel("Heading"))
        self.heading.setAccessibleName("Wave heading")
        bar.addWidget(self.heading)
        layout.addLayout(bar)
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
        layout.addWidget(self.grid, 1)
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
        return dict(auto=auto, mesh=self.mesh.currentData(), heading=self.heading.currentData(),
                    phase=bool(self.mode.currentIndex()),
                    radii=list(self.manual) if auto else [v.value() for v in self.radii])

    def snapshot(self):
        return Condition(self.pane.study, self.pane.result, self.controls(), self.runs, self.selected)

    def _history(self):
        with QSignalBlocker(self.history):
            self.history.clear()
            self.history.addItem("Select a retained run…")
            for i, data in enumerate(self.runs, 1):
                spec = data["inputs"]
                inertia = "Auto" if "inertia" in spec else "Manual"
                self.history.addItem(f"{i}   ·   {spec['heading']}°   ·   {spec['mesh']}   ·   "
                                     f"{data['panels']:,} panels   ·   {inertia}")
            self.history.setCurrentIndex(self.selected+1)
        self.history.setEnabled(bool(self.runs) and self.process is None)

    def _select_run(self, index):
        if not index:
            self.invalidate()
            return
        data = self.runs[index-1]
        spec = data["inputs"]
        controls = dict(self.controls(), mesh=spec["mesh"], heading=spec["heading"],
                        auto="inertia" in spec, radii=spec.get("radii", [0., 0., 0.]))
        self.restore(Condition(self.pane.study, self.pane.result, controls, self.runs, index-1))

    def restore(self, state):
        c = state.controls
        with QSignalBlocker(self), QSignalBlocker(self.inertia_mode), QSignalBlocker(self.mode), \
                QSignalBlocker(self.mesh), QSignalBlocker(self.heading):
            self.heading.setCurrentIndex(self.heading.findData(c["heading"]))
            self.mesh.setCurrentIndex(self.mesh.findData(c["mesh"]))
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
        response, diag = response_data(data, self.spec)
        label = "Resolution warning" if diag["exceeds"] else "Development result"
        self.status.setText(f"{label} · Maximum reciprocity defect: added mass {diag['added_mass']['max']:.2%}, "
                            f"radiation damping {diag['radiation_damping']['max']:.2%}.")
        self.response = response
        self.plot()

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
        self.run.setEnabled(self.process is None and (not auto or self.estimate is not None))

    def invalidate(self):
        s = self.pane.study
        self.loading.setText(f"Training BULKER   /   {s.case.title()}   /   {s.total.kg/1000:,.2f} t   /   KG {s.total.z:.3f} m")
        if self.process is not None:
            self.cancel("Loading changed")
        self.response = None
        self.selected = -1
        self._history()
        self.status.setText("Ready for a new calculation.")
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
            self.spec = run_inputs(study, self.controls())
            loading_mass(study, self.spec, np.eye(3), np.zeros(3))
            self.directory = Path(tempfile.mkdtemp(prefix="anymarine-bulker-"))
            (self.directory/"inputs.json").write_text(json.dumps(self.spec), encoding="utf8")
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            self.changed.emit()
            return
        self.evidence.setText(f'<a style="color:#195578" href="{self.directory.as_uri()}">Last run · temporary inputs, logs and output</a>')
        process = self.process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
            env.insert(key, "1")
        env.insert("PYTHONPATH", os.pathsep.join(p for p in sys.path if p and os.path.isdir(p)))
        process.setProcessEnvironment(env)
        process.setStandardErrorFile(str(self.directory/"stderr.log"))
        process.setStandardOutputFile(str(self.directory/"stdout.log"))
        process.finished.connect(self._run_finished)
        process.errorOccurred.connect(self.error)
        self.compare_index = compare
        self.cancelled = ""
        self._busy(True)
        self.status.setText("Solving radiation and diffraction for nine frequencies…")
        self.changed.emit()
        self.timer.start(360000 if panel_count(self.spec["mesh"]) >= 3500 else 120000)
        process.start(sys.executable, ["-P", "-X", "utf8", "-m", "anymarine.bulker_rao", str(self.directory)])

    def _busy(self, value):
        for control in (*self.radii, self.run, self.heading, self.mesh, self.inertia_mode):
            control.setEnabled(not value)
        self.stop.setEnabled(value)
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
        self._busy(False)
        self.process.deleteLater()
        self.process = None
        self._history()
        try:
            if self.cancelled:
                self.status.setText(self.cancelled)
                return
            if code or status != QProcess.ExitStatus.NormalExit:
                log = (self.directory/"stderr.log").read_text(encoding="utf8", errors="replace")
                self.status.setText("Run failed. " + (log.strip().splitlines() or ["See logs"])[-1][:300])
                return
            data = _read_data(self.directory/"response.json")
            self._show_result(data)
            if self.compare_index is not None:
                index = self.compare_index
                original = self.runs[index]
                differences = rerun_differences(original, data)
                if differences:
                    summary = f"Run {index+1} differs in " + ", ".join(differences) + "."
                    if "backend" in differences:
                        summary += f" Backend {original.get('backend')} → {data.get('backend')}."
                else:
                    summary = f"Exact match to run {index+1} including stability, coefficients and RAOs."
                self.status.setText(summary + " " + self.status.text())
            self.runs += (data,)
            self.selected = len(self.runs)-1
            self._history()
        except (OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
            self.status.setText(f"Result refused. {exc}")
        finally:
            self.changed.emit()

    def reject(self):
        self.cancel()
        super().reject()
