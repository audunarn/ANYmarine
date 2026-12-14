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
from .rao_panel import RaoGrid

_GRID = (("surge","roll"), ("sway","pitch"), ("heave","yaw"))


def read_response(path, spec):
    if path.stat().st_size > 100_000:
        raise ValueError("Oversized response")
    data = json.loads(path.read_text(encoding="utf8"))
    profile = spec.get("mesh", "original")
    if (not isinstance(data, dict) or data.get("inputs") != spec or
            data.get("periods") != list(PERIODS) or data.get("dofs") != list(DOFS)
            or data.get("mesh_profile", "original") != profile
            or data.get("panels") != panel_count(profile)):
        raise ValueError("Stale or incompatible BULKER result")
    q = np.asarray(data["response"], dtype=float)
    if q.shape != (len(PERIODS), 6, 2) or not np.all(np.isfinite(q)):
        raise ValueError("Invalid complex RAO data")
    return q[:,:,0] + 1j*q[:,:,1], data["reciprocity"]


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
        self.status.setText("Ready for a new calculation.")
        self.plot()
        self.changed.emit()

    def loading_changed(self):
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

    def start(self):
        if self.process is not None:
            return
        self.invalidate()
        if not self.pane.ensure_equilibrium():
            self.status.setText(self.pane.status.text())
            self.changed.emit()
            return
        study = self.pane.study
        self.spec = dict(case=study.case, holds=[h.kg for h in study.holds],
                         ballast=list(study.fractions),
                         heading=self.heading.currentData(), mesh=self.mesh.currentData())
        if getattr(study, "custom", False):
            self.spec["layout"] = json.loads(json.dumps(study.layout))
        if self.inertia_mode.currentIndex() == 0:
            self.spec["inertia"] = self.estimate
        else:
            self.spec["radii"] = [r.value() for r in self.radii]
        try:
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
        try:
            if self.cancelled:
                self.status.setText(self.cancelled)
                return
            if code or status != QProcess.ExitStatus.NormalExit:
                log = (self.directory/"stderr.log").read_text(encoding="utf8", errors="replace")
                self.status.setText("Run failed. " + (log.strip().splitlines() or ["See logs"])[-1][:300])
                return
            response, diag = read_response(self.directory/"response.json", self.spec)
            label = "Resolution warning" if diag["exceeds"] else "Development result"
            self.status.setText(f"{label} · Maximum reciprocity defect: added mass {diag['added_mass']['max']:.2%}, "
                                f"radiation damping {diag['radiation_damping']['max']:.2%}.")
            self.response = response
            self.plot()
        except (OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
            self.status.setText(f"Result refused. {exc}")
        finally:
            self.changed.emit()

    def reject(self):
        self.cancel()
        super().reject()
