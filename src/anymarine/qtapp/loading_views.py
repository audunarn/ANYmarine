"""Linked example modes. Never replace the user's mechanical project or saved results."""
import numpy as np
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)
from any3dview import MeshArrays, create_viewer
from any3dview.qt import QtViewerHostAdapter

from ..bulker_rao import PERIODS
from ..bulker_scene import loading_parts, water_grid
from .rao_panel import RaoGrid
from .mesh_outline import coplanar_outline_groups


class LoadingViews(QWidget):
    def __init__(self, pane, window):
        super().__init__(window)
        self.pane = pane
        self.hydro = pane.hydro_dialog()
        self.mode = None
        self.surface = None
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.advance)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-size:17px;font-weight:600;color:#16455d")
        bar.addWidget(self.title, 1)
        for name, action in (("Edit loading", window.open_training_bulker),
                             ("Hydro && RAO…", pane.open_hydro),
                             ("Return to project", window._leave_loading)):
            button = QPushButton(name)
            button.clicked.connect(action)
            bar.addWidget(button)
        layout.addLayout(bar)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        controls = QHBoxLayout()
        self.heading = QComboBox()
        for i in range(self.hydro.heading.count()):
            self.heading.addItem(self.hydro.heading.itemText(i), self.hydro.heading.itemData(i))
        self.heading.currentIndexChanged.connect(self.hydro.heading.setCurrentIndex)
        self.period = QComboBox()
        for t in PERIODS:
            self.period.addItem(f"{t} s", t)
        self.period.setCurrentIndex(len(PERIODS)//2)
        self.period.currentIndexChanged.connect(self.refresh)
        self.play = QPushButton("Play waves")
        self.play.setCheckable(True)
        self.play.toggled.connect(self._play)
        self.fit = QPushButton("Fit view")
        self.fit.clicked.connect(self.fit_view)
        self.calculate = QPushButton("Calculate stability")
        self.calculate.clicked.connect(pane.ensure_equilibrium)
        self.quantity = QComboBox()
        self.quantity.addItems(["Amplitude", "Phase"])
        self.quantity.currentIndexChanged.connect(self._curves)
        for widget in (self.heading, self.period, self.play, self.fit, self.calculate, self.quantity):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)
        self.stack = QStackedWidget()
        self.viewer = create_viewer(self, window.viewer.backend_name, host=QtViewerHostAdapter())
        self.viewer.set_view(-70, 24)
        self.grid = RaoGrid()
        self.stack.addWidget(self.viewer)
        self.stack.addWidget(self.grid)
        layout.addWidget(self.stack, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        pane.changed.connect(self.refresh)

    def _play(self, on):
        self.play.setText("Pause waves" if on else "Play waves")
        if on and self.surface is not None:
            self.timer.start()
        else:
            self.timer.stop()

    def advance(self):
        self.time += self.timer.interval()/1000
        self.points[:,2] = np.cos(self.phase-2*np.pi*self.time/self.period.currentData())
        self.surface.update_positions(self.points)
        self.surface.update_node_scalars(self.points[:,2].copy())

    def select(self, mode):
        self.play.setChecked(False)
        self.mode = mode
        self.refresh()
        if mode in ("waves", "model"):
            QTimer.singleShot(0, self.fit_view)

    def fit_view(self):
        if self.mode not in ("waves", "model"):
            return
        if self.surface is not None:
            self.surface.set_visible(False)
        try:
            aspect = self.stack.width()/max(1, self.stack.height())
            padding = max(.82, 1.37/max(1., aspect))
            self.viewer.fit_to_scene(padding=padding, redraw=False)
        finally:
            if self.surface is not None:
                self.surface.set_visible(True)
            self.viewer.redraw()

    def _curves(self):
        self.hydro.draw_grid(self.grid, self.quantity.currentIndex() == 1)

    def refresh(self):
        self._curves()
        if self.mode is None:
            return
        s, result = self.pane.study, self.pane.result
        waves, rao = self.mode == "waves", self.mode == "rao"
        self.title.setText(f"Training BULKER   /   {s.case.title()}   /   {s.total.kg/1000:,.2f} t")
        text = (f"{len(s.holds)} holds   ·   {len(s.ballast)} tanks   ·   {len(s.fixed)} fixed loads"
                f"   ·   KG {s.total.z:.3f} m")
        if result:
            text += (f"   ·   Draught {result.draft:.3f} m   ·   Trim {result.forward_trim:+.3f} m"
                     f"   ·   Heel {np.degrees(result.heel_rad):+.3f}°   ·   GM {result.gm:.3f} m")
        else:
            text += "   ·   "+self.pane.status.text()
        self.detail.setText(text)
        self.heading.setVisible(waves or rao)
        with QSignalBlocker(self.heading):
            self.heading.setCurrentIndex(self.hydro.heading.currentIndex())
        self.heading.setEnabled(self.hydro.process is None)
        self.quantity.setVisible(rao)
        self.period.setVisible(waves)
        self.play.setVisible(waves)
        self.play.setEnabled(result is not None)
        self.fit.setVisible(not rao)
        self.calculate.setVisible(result is None)
        self.stack.setCurrentWidget(self.grid if rao else self.viewer)
        if rao:
            self.note.setText(self.hydro.mesh.currentText()+"   ·   "+self.hydro.status.text()+
                              ("   Open Hydro & RAO to calculate." if self.hydro.response is None
                               and self.hydro.process is None else ""))
            return
        self._scene(s, result, waves)

    def _scene(self, study, result, waves):
        self.viewer.clear(keep_canvas=True)
        self.surface = None
        self.play.setChecked(False)
        palette = {"hull": ("#497794", .22), "cargo": ("#e0a038", .95),
                   "ballast": ("#078780", .95), "envelope": ("#7196a9", .12),
                   "fixed": ("#8c467c", 1.), "cg": ("#ce372d", 1.)}
        self.parts = {}
        for i, (kind, name, vertices, faces) in enumerate(loading_parts(study, result)):
            color, alpha = palette[kind]
            edges = None
            if kind in ("hull", "envelope"):
                n = len(vertices)//2
                ids = np.arange(n, dtype=np.uint32)
                ring = np.column_stack((ids, np.roll(ids, -1)))
                edges = np.vstack((ring, ring+n, np.column_stack((ids, ids+n))))
            self.parts[kind, name] = self.viewer.add_mesh_arrays(
                MeshArrays(positions=vertices, triangles=faces, lines=edges), color=color,
                line_color="#183e56" if kind == "hull" else "#6e8794",
                opacity=alpha, _outline_groups=coplanar_outline_groups(vertices, faces),
                tags=f"load-{i}", two_sided_shell=True, back_color=color)
        self.note.setText("Equivalent volumes   ·   Gold cargo   ·   Teal ballast   ·   "
                          "Purple load centres   ·   Red loaded CG   ·   Teaching model")
        if result is None:
            self.note.setText("Upright geometry only. Calculate stability for the waterline and waves.")
        else:
            xs = [x for x, _ in study.arrangement.plan]
            self.points, faces, self.phase = water_grid(max(xs)-min(xs), self.period.currentData(),
                                                        self.heading.currentData())
            self.time = 0.
            if waves:
                self.points[:,2] = np.cos(self.phase)
                self.note.setText("Incident wave only   ·   1 m amplitude   ·   Deep water   ·   "
                                  "Static equilibrium pose   ·   Changing heading clears the RAOs")
            self.surface = self.viewer.add_mesh_arrays(
                MeshArrays(positions=self.points, triangles=faces, node_scalars=self.points[:,2].copy()),
                scalar_range=(-1.,1.), color="#4ca8cb", opacity=.36 if waves else .18,
                tags="surface", two_sided_shell=True, pickable=False, lit=False,
                _outline_groups=np.zeros(len(faces), dtype=np.uint32))
        self.fit_view()
