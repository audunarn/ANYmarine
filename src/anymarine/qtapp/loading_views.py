"""Linked example modes. Never replace the user's mechanical project or saved results."""
import numpy as np
from PySide6.QtCore import QElapsedTimer, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget)
from any3dview import MeshArrays, create_viewer
from any3dview.qt import QtViewerHostAdapter

from ..bulker_rao import DOFS, PERIODS, body_frame
from ..bulker_scene import loading_parts, motion_frame, water_grid
from .rao_panel import RaoGrid
from .mesh_outline import coplanar_outline_groups, prism_edges


class LoadingViews(QWidget):
    def __init__(self, pane, window):
        super().__init__(window)
        self.pane = pane
        self.hydro = pane.hydro_workspace()
        self.mode = None
        self.surface = None
        self.timer = QTimer(self)
        self.motion = None
        self.clock = QElapsedTimer()
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.advance)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(0)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pane.document_changed.connect(self._update_title)
        self.title.setStyleSheet("font-size:17px;font-weight:600;color:#16455d")
        bar.addWidget(self.title, 1)
        self.edit_headings = QPushButton("Edit headings…")
        self.edit_headings.clicked.connect(pane.open_hydro)
        bar.addWidget(self.edit_headings)
        back = QPushButton("Return to project")
        back.clicked.connect(window._leave_loading)
        bar.addWidget(back)
        layout.addLayout(bar)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        controls = QHBoxLayout()
        self.heading = QComboBox()
        for i in range(self.hydro.heading.count()):
            self.heading.addItem(self.hydro.heading.itemText(i), self.hydro.heading.itemData(i))
        self.heading.currentIndexChanged.connect(self._select_direction)
        self.period = QComboBox()
        for t in PERIODS:
            self.period.addItem(f"{t} s", t)
        self.period.setCurrentIndex(len(PERIODS)//2)
        self.period.currentIndexChanged.connect(self.refresh)
        self.height_controls = QWidget()
        heights = QHBoxLayout(self.height_controls)
        heights.setContentsMargins(0, 0, 0, 0)
        self.wave_height = QDoubleSpinBox()
        self.wave_height.setRange(0., 20.)
        self.wave_height.setDecimals(1)
        self.wave_height.setSingleStep(.5)
        self.wave_height.setSuffix(" m")
        self.wave_height.setValue(2.)
        self.wave_height.setKeyboardTracking(False)
        self.wave_height.setAccessibleName("Wave height in metres, crest to trough")
        label = QLabel("Wave &height")
        label.setBuddy(self.wave_height)
        self.height_slider = QSlider(Qt.Orientation.Horizontal)
        self.height_slider.setAccessibleName("Wave height in tenths of a metre")
        self.height_slider.setRange(0, 200)
        self.height_slider.setValue(20)
        self.height_slider.setMinimumWidth(100)
        self.height_slider.setMaximumWidth(300)
        self.height_slider.valueChanged.connect(lambda ticks: self.wave_height.setValue(ticks/10))
        self.wave_height.valueChanged.connect(self._scale_height)
        self.reset_height = QPushButton("Reset to 2 m")
        self.reset_height.clicked.connect(lambda: self.wave_height.setValue(2.))
        self.height_controls.setToolTip("Crest to trough. Both waves and vessel motion use half the height as amplitude.")
        for widget in (label, self.height_slider, self.wave_height, self.reset_height):
            heights.addWidget(widget)
        self.play = QPushButton("Play waves")
        self.play.setCheckable(True)
        self.play.toggled.connect(self._play)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setToolTip("Scrub one wave cycle")
        self.slider.valueChanged.connect(self._scrub)
        self.animate = QPushButton("Animate response")
        self.animate.clicked.connect(lambda: self._animate(window))
        self.fit = QPushButton("Fit view")
        self.fit.clicked.connect(self.fit_view)
        self.calculate = QPushButton("Calculate stability")
        self.calculate.clicked.connect(pane.ensure_equilibrium)
        self.quantity = QComboBox()
        self.heading.setAccessibleName("Wave heading")
        self.period.setAccessibleName("Wave period")
        self.quantity.setAccessibleName("RAO display")
        self.slider.setAccessibleName("Wave cycle")
        self.quantity.addItems(["Amplitude", "Phase"])
        self.quantity.currentIndexChanged.connect(self._curves)
        for widget in (self.heading, self.period, self.height_controls, self.animate, self.fit, self.calculate, self.quantity):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)
        playback = QHBoxLayout()
        playback.addWidget(self.play)
        playback.addWidget(self.slider, 1)
        layout.addLayout(playback)
        self.stack = QStackedWidget()
        self.viewer = create_viewer(self, window.viewer.backend_name, host=QtViewerHostAdapter())
        self.viewer.set_view(-70, 24)
        self.grid = RaoGrid()
        self.stack.addWidget(self.viewer)
        self.stack.addWidget(self.grid)
        layout.addWidget(self.stack, 1)
        self.offsets = QLabel()
        self.offsets.setWordWrap(True)
        layout.addWidget(self.offsets)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        pane.changed.connect(self.refresh)

    def _animate(self, window):
        window._set_mode("waves")
        self.play.setChecked(True)

    def _play(self, on):
        target = "motion" if self.motion is not None else "waves"
        self.play.setText(("Pause " if on else "Play ")+target)
        if on and self.surface is not None:
            self.clock.start()
            self.timer.start()
        else:
            self.timer.stop()

    def _scale_height(self, height):
        with QSignalBlocker(self.height_slider):
            self.height_slider.setValue(round(height*10))
        if self.mode == "waves" and self.surface is not None:
            self._frame(self.fraction)

    def _scrub(self, value):
        self.play.setChecked(False)
        if self.mode == "waves" and self.surface is not None:
            self._frame(value/self.slider.maximum())

    def advance(self):
        if self.mode != "waves" or self.surface is None:
            return
        elapsed = self.clock.restart()/1000 if self.timer.isActive() else self.timer.interval()/1000
        self._frame((self.fraction + elapsed/self.period.currentData()) % 1.)

    def _frame(self, fraction):
        self.fraction = fraction
        angle = 2*np.pi*fraction
        with QSignalBlocker(self.slider):
            self.slider.setValue(round(fraction*self.slider.maximum()))
        amplitude = self.wave_height.value()/2
        profile = np.cos(self.phase-angle)
        self.points[:,2] = amplitude*profile
        self.surface.update_positions(self.points)
        # Keep the fixed colour range centred on still water at every height.
        self.surface.update_node_scalars(profile if amplitude else np.zeros_like(profile))
        if self.motion is not None:
            transform, values = motion_frame(self.motion, self.centre, angle, amplitude=amplitude)
            # All part vertices already include the loaded heel, trim and draught.
            for part in self.parts.values():
                part.set_transform(transform)
            self.offsets.setText("   ·   ".join(
                f"{name.title()} {v:+.3f} m" if i < 3 else f"{name.title()} {np.degrees(v):+.3f}°"
                for i, (name, v) in enumerate(zip(DOFS, values))))
        self.viewer.redraw()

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

    def _select_direction(self, index):
        if index >= 0:
            target = self.hydro.heading.findData(self.heading.itemData(index))
            if target >= 0:
                self.hydro.heading.setCurrentIndex(target)

    def _curves(self):
        self.hydro.draw_grid(self.grid, self.quantity.currentIndex() == 1)

    def _update_title(self):
        pane = self.pane
        self.title.setText(f"{pane.document.text()}   /   {pane.case.currentText()}   /   {pane.study.total.kg/1000:,.2f} t")
        self.title.setToolTip(self.title.text())

    def refresh(self):
        self._curves()
        if self.mode is None:
            return
        s, result = self.pane.study, self.pane.result
        waves, rao = self.mode == "waves", self.mode == "rao"
        self._update_title()
        text = (f"{len(s.holds)} holds   ·   {len(s.ballast)} tanks   ·   {len(s.fixed)} fixed loads"
                f"   ·   KG {s.total.z:.3f} m")
        if result:
            text += (f"   ·   Draught {result.draft:.3f} m   ·   Trim {result.forward_trim:+.3f} m"
                     f"   ·   Heel {np.degrees(result.heel_rad):+.3f}°   ·   GM {result.gm:.3f} m")
        else:
            text += "   ·   "+self.pane.status.text()
        self.detail.setText(text)
        self.edit_headings.setVisible(waves or rao)
        self.heading.setVisible(waves or rao)
        with QSignalBlocker(self.heading):
            available = self.hydro.calculated_headings()
            self.heading.clear()
            for i in range(self.hydro.heading.count()):
                value = self.hydro.heading.itemData(i)
                if available is None or value in available:
                    self.heading.addItem(self.hydro.heading.itemText(i), value)
            self.heading.setCurrentIndex(self.heading.findData(self.hydro.heading.currentData()))
        self.heading.setEnabled(self.hydro.process is None and self.heading.count() > 1)
        self.heading.setToolTip("Calculated headings only. Use Edit headings to run more directions."
                                if available is not None else "Wave heading")
        self.quantity.setVisible(rao)
        solved = result is not None and self.hydro.response is not None
        self.period.setVisible(waves or (rao and solved))
        self.animate.setVisible(rao and solved)
        self.height_controls.setVisible(waves and result is not None)
        self.slider.setVisible(waves and result is not None)
        self.offsets.setVisible(waves and solved)
        self.play.setVisible(waves)
        self.play.setEnabled(result is not None)
        self.fit.setVisible(not rao)
        self.calculate.setVisible(result is None)
        self.stack.setCurrentWidget(self.grid if rao else self.viewer)
        if rao:
            self.note.setText(self.hydro.mesh.currentText()+"   ·   "+self.hydro.status.text()+
                              ("   Open Hydro to calculate." if self.hydro.response is None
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
        try:
            parts = list(loading_parts(study, result))
        except (ImportError, ValueError) as exc:
            self.note.setText(f"Loading geometry unavailable. {exc}")
            self.play.setEnabled(False)
            return
        for i, (kind, name, vertices, faces) in enumerate(parts):
            color, alpha = palette[kind]
            edges = prism_edges(vertices) if kind in ("hull", "envelope") else None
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
            self.motion = None
            if waves:
                if self.hydro.response is not None:
                    self.motion = self.hydro.response[PERIODS.index(self.period.currentData())]
                    self.centre = body_frame(study, result, (max(xs)+min(xs))/2)[2]
                    self.note.setText("Linear response   ·   Rigid motion about virtual G   ·   "
                                      "True scale   ·   "+self.hydro.status.text())
                else:
                    self.note.setText("Incident wave only   ·   "
                                      "Run Hydro for this heading to animate the vessel.")
                self._play(False)
            self.surface = self.viewer.add_mesh_arrays(
                MeshArrays(positions=self.points, triangles=faces, node_scalars=self.points[:,2].copy()),
                scalar_range=(-1.,1.), color="#4ca8cb", opacity=.36 if waves else .18,
                tags="surface", two_sided_shell=True, pickable=False, lit=False,
                _outline_groups=np.zeros(len(faces), dtype=np.uint32))
            if waves:
                self._frame(0.)
        self.fit_view()
