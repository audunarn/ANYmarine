"""Reusable 3D panel-mesh viewer and the BULKER remesh editor."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout,
                               QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)
from any3dview import MeshArrays, create_viewer
from any3dview.qt import QtViewerHostAdapter

from .theme import APP_BG
from .. import bulker_rao
from .. import panel_model as pm

HULL, LID = "hull", "lid"
_COLORS = {HULL: "#3f86b5", LID: "#e0a038"}
_VIEWS = (("Iso", -70, 24), ("Top", -90, 89), ("Bottom", -90, -89), ("Side", -90, 0), ("End", 0, 0))


def _section(text):
    label = QLabel(text)
    label.setProperty("role", "section")
    return label


def _card():
    panel = QFrame()
    panel.setObjectName("Card")
    return panel


def _mono(lines):
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    box.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    box.setMinimumHeight(lines*box.fontMetrics().lineSpacing() + 14)
    return box


class PanelView(QWidget):
    """Inspect any ANYhydro HydroPanelMesh, with an optional numerical lid."""
    selection_changed = Signal(str, int)

    def __init__(self, parent=None, *, backend="software"):
        super().__init__(parent)
        self.backend, self.units = backend, "m"
        self.arrays, self.geometry, self.stats, self._cache = {}, {}, {}, {}
        self.labels = {HULL: "Hull", LID: "Lid"}
        self.role, self.index = HULL, 0
        self.viewer = create_viewer(self, backend, host=QtViewerHostAdapter())
        self.viewer.set_view(-70, 24)
        self.viewer.setMinimumSize(420, 360)

        scene = _card()
        canvas = QVBoxLayout(scene)
        canvas.setContentsMargins(10, 8, 10, 8)
        side = _card()
        side.setFixedWidth(335)
        column = QVBoxLayout(side)
        column.setSpacing(8)
        self.totals = QLabel()
        self.totals.setStyleSheet("color:#006e69;font-size:17px;font-weight:600")
        column.addWidget(_section("PREVIEW"))
        column.addWidget(self.totals)
        self.breakdown = QLabel()
        column.addWidget(self.breakdown)
        show = QHBoxLayout()
        self.hull_check = QCheckBox("Hull")
        self.lid_check = QCheckBox("Lid")
        self.edges_check = QCheckBox("Edges")
        self.normals_check = QCheckBox("Normals")
        for box, color in ((self.hull_check, _COLORS[HULL]), (self.lid_check, _COLORS[LID])):
            box.setStyleSheet(f"color:{color};font-weight:600")
        for i, box in enumerate((self.hull_check, self.lid_check, self.edges_check, self.normals_check)):
            box.setChecked(box is not self.normals_check)
            box.toggled.connect(self.refresh)
            show.addWidget(box)
        show.addStretch()
        views = QHBoxLayout()
        for name, azimuth, elevation in _VIEWS:
            button = QPushButton(name)
            button.setAccessibleName(f"{name} view")
            button.clicked.connect(lambda _=False, a=azimuth, e=elevation: self.set_view(a, e))
            views.addWidget(button)
        fit = QPushButton("Fit")
        fit.clicked.connect(self.fit)
        views.addWidget(fit)
        views.addStretch()
        canvas.addLayout(views)
        canvas.addWidget(self.viewer, 1)
        canvas.addLayout(show)

        pick = QHBoxLayout()
        pick.addWidget(QLabel("Panel"))
        self.role_box = QComboBox()
        self.role_box.setAccessibleName("Panel surface")
        self.role_box.currentIndexChanged.connect(self._role_changed)
        self.id_box = QSpinBox()
        self.id_box.setAccessibleName("Panel id")
        self.id_box.setKeyboardTracking(False)
        self.id_box.valueChanged.connect(self._id_changed)
        pick.addWidget(self.role_box)
        pick.addWidget(self.id_box, 1)
        tabs = QTabWidget()
        inspector = QWidget()
        inspect = QVBoxLayout(inspector)
        inspect.setContentsMargins(0, 8, 0, 0)
        inspect.addLayout(pick)
        self.details = _mono(8)
        self.details.setAccessibleName("Selected panel details")
        inspect.addWidget(self.details, 1)
        self.summary = _mono(8)
        self.summary.setAccessibleName("Mesh quality statistics")
        tabs.addTab(inspector, "Inspect panel")
        tabs.addTab(self.summary, "Mesh quality")
        column.addWidget(tabs, 1)
        export = QHBoxLayout()
        self.gdf_button = QPushButton("Export GDF…")
        self.gdf_button.setToolTip("Wet hull only, ULEN 1, no symmetry. The lid is never written.")
        self.gdf_button.clicked.connect(lambda: self._export("GDF", "WAMIT GDF (*.gdf)", ".gdf", self.export_gdf))
        self.data_button = QPushButton("Export data…")
        self.data_button.setToolTip("Hull and lid with connectivity, normals, ids, units and hashes")
        self.data_button.clicked.connect(lambda: self._export("data", "JSON (*.json)", ".json", self.export_data))
        export.addWidget(self.gdf_button)
        export.addWidget(self.data_button)
        column.addLayout(export)
        self.status = QLabel()
        self.status.setWordWrap(True)
        column.addWidget(self.status)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scene, 1)
        layout.addWidget(side)
        self._enable()

    # --- data ----------------------------------------------------------
    def set_mesh(self, wet, lid=None):
        """Show a wet hull mesh and optional lid. Raises ValueError and keeps the old view if invalid."""
        if wet is None:
            raise ValueError("A wet hull mesh is required")
        arrays = {HULL: pm.panel_arrays(wet)}
        if lid is not None:
            arrays[LID] = pm.panel_arrays(lid)
        if any(not len(surface.faces) for surface in arrays.values()):
            raise ValueError("An empty panel surface cannot be displayed")
        geometry = {role: pm.panel_geometry(a) for role, a in arrays.items()}
        cache = {}
        for role, a in arrays.items():
            tri, _ = pm.triangulate(a)
            cache[role] = dict(
                positions=a.vertices, triangles=tri.astype(np.uint32),
                edges=pm.boundary_edges(a).astype(np.uint32),
                needles=pm.normal_needles(a, geometry[role]))
        self.arrays, self.geometry, self._cache = arrays, geometry, cache
        self.stats = {role: pm.quality(a, geometry[role]) for role, a in arrays.items()}
        total = sum(a["panels"] for a in self.stats.values())
        quads = sum(a["quads"] for a in self.stats.values())
        tris = sum(a["triangles"] for a in self.stats.values())
        self.totals.setText(f"{total:,} panels")
        self.breakdown.setText(f"{quads:,} quads    ·    {tris:,} triangles")
        self.role_box.blockSignals(True)
        self.role_box.clear()
        for role in arrays:
            self.role_box.addItem(self.labels[role], role)
        self.role_box.blockSignals(False)
        self.lid_check.setEnabled(LID in arrays)
        self.role, self.index = HULL, 0
        self.summary.setPlainText("\n\n".join(
            pm.format_quality(self.labels[role], self.stats[role], self.units) for role in arrays))
        self._sync_ids()
        self._enable()
        self.status.clear()
        self.refresh()
        self.fit()

    def select_panel(self, role, panel_id):
        """Highlight one panel. Ids are one-based within each surface."""
        if role not in self.arrays or not 1 <= panel_id <= len(self.arrays[role].faces):
            raise ValueError("No such panel")
        self.role_box.blockSignals(True)
        self.role_box.setCurrentIndex(self.role_box.findData(role))
        self.role_box.blockSignals(False)
        self.role, self.index = role, panel_id - 1
        self._sync_ids()
        self.refresh()

    def _sync_ids(self):
        count = len(self.arrays[self.role].faces) if self.role in self.arrays else 0
        self.id_box.blockSignals(True)
        self.id_box.setRange(1 if count else 0, count)
        self.id_box.setValue(self.index + 1 if count else 0)
        self.id_box.blockSignals(False)

    def _role_changed(self, _=0):
        role = self.role_box.currentData()
        if role in self.arrays:
            self.select_panel(role, 1)

    def _id_changed(self, value):
        if self.role in self.arrays and value >= 1:
            self.select_panel(self.role, value)

    def _enable(self):
        ready = HULL in self.arrays
        for widget in (self.gdf_button, self.data_button, self.role_box, self.id_box):
            widget.setEnabled(ready)

    # --- drawing -------------------------------------------------------
    def set_view(self, azimuth, elevation):
        self.viewer.set_view(azimuth, elevation)
        self.viewer.redraw()

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def fit(self):
        if self.arrays:
            width, height = self.viewer.viewport_size
            wide = width > 1.35*height
            length, beam, height = np.ptp(self.arrays[HULL].vertices, axis=0)
            elongated = length > 4*max(beam, height)
            self.viewer.fit_to_scene(padding=.8 if wide and elongated else 1., redraw=False)
        self.viewer.redraw()

    def refresh(self, *_):
        """Rebuild the scene from the current toggles and selection."""
        self.viewer.clear(keep_canvas=True)
        shown = {HULL: self.hull_check.isChecked(), LID: self.lid_check.isChecked()}
        for role, a in self.arrays.items():
            if not shown[role]:
                continue
            c = self._cache[role]
            self.viewer.add_mesh_arrays(
                MeshArrays(positions=c["positions"], triangles=c["triangles"],
                           lines=c["edges"] if self.edges_check.isChecked() and len(c["edges"]) else None),
                color=_COLORS[role], line_color="#10202c", opacity=1., tags=f"panel-{role}",
                two_sided_shell=True, back_color=_COLORS[role])
            positions, triangles = c["needles"]
            if self.normals_check.isChecked() and len(triangles):
                self.viewer.add_mesh_arrays(
                    MeshArrays(positions=positions, triangles=triangles.astype(np.uint32)),
                    color="#c0392b", opacity=1., tags=f"normals-{role}", two_sided_shell=True,
                    back_color="#c0392b", pickable=False)
        if self.role in self.arrays:
            self._highlight(shown[self.role])
            self.details.setPlainText(pm.format_details(
                self.labels[self.role], pm.panel_details(self.arrays[self.role], self.geometry[self.role],
                                                    self.index), self.units))
            self.selection_changed.emit(self.role, self.index + 1)
        self.viewer.redraw()

    def _highlight(self, visible):
        if not visible:
            return
        a, g = self.arrays[self.role], self.geometry[self.role]
        ids = a.faces[self.index, :a.sizes[self.index]]
        lift = .03*(g.edge_mean[self.index] or 1.)*g.normals[self.index]
        points = a.vertices[ids]
        positions = np.vstack((points + lift, points - lift))
        n = len(ids)
        fan = np.array([[0, k, k + 1] for k in range(1, n - 1)])
        ring = np.column_stack((np.arange(n), np.roll(np.arange(n), -1)))
        self.viewer.add_mesh_arrays(
            MeshArrays(positions=positions, triangles=np.vstack((fan, fan + n)).astype(np.uint32),
                       lines=np.vstack((ring, ring + n)).astype(np.uint32)),
            color="#ffe14d", line_color="#7a1d1d", opacity=1., tags="panel-selected",
            two_sided_shell=True, back_color="#ffe14d", pickable=False)

    # --- export --------------------------------------------------------
    def export_gdf(self, path):
        """Write the wet hull only. Refuses to overwrite and returns the path."""
        if HULL not in self.arrays:
            raise ValueError("No mesh to export")
        pm.write_new(path, pm.gdf_text(self.arrays[HULL]))
        return Path(path)

    def export_data(self, path):
        if HULL not in self.arrays:
            raise ValueError("No mesh to export")
        pm.write_new(path, pm.data_text(self.arrays[HULL], self.arrays.get(LID), units=self.units))
        return Path(path)

    def _export(self, name, pattern, suffix, action):
        path, _ = QFileDialog.getSaveFileName(self, f"Export {name}", "", pattern,
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        path = Path(path)
        path = path if path.suffix else path.with_suffix(suffix)
        try:
            action(path)
        except FileExistsError:
            self.status.setText(f"{path.name} already exists. Nothing was written.")
        except (OSError, ValueError) as error:
            self.status.setText(f"Export refused: {error}")
        else:
            self.status.setText(f"Wrote {path}")


_NAMES = {"original": "Original", "uniform": "Uniform", "section1": "Section coarse",
          "section2": "Section medium", "section3": "Section fine", "graded1": "Graded coarse",
          "graded2": "Graded medium", "graded3": "Graded fine"}


class MeshDialog(QDialog):
    """Stage, build and compare a BULKER panel recipe. Nothing is applied until Apply."""
    applied = Signal(str)

    def __init__(self, study, pose, profile, parent=None, *, backend="software"):
        super().__init__(parent)
        self.study, self.pose = study, pose
        self.setWindowTitle("Training BULKER · Mesh")
        self.setStyleSheet(f"QDialog {{ background-color: {APP_BG}; }}")
        self.resize(1100, 750)
        ends, middle, across, vertical, graded = bulker_rao.mesh_parameters(profile)
        body = bulker_rao.panel_body(study, pose, profile)[0]
        self._original = (profile, body)
        self._built = (profile, body)
        self._loading = True  # no staged edits until every control exists

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        title = QHBoxLayout()
        heading = QLabel("Panel mesh")
        heading.setObjectName("PanelTitle")
        title.addWidget(heading)
        title.addWidget(QLabel("Training BULKER   /   Equilibrium frame"))
        title.addStretch()
        self.count = QLabel()
        self.count.setObjectName("RendererStatus")
        title.addWidget(self.count)
        layout.addLayout(title)
        recipe = _card()
        grid = QGridLayout(recipe)
        grid.setHorizontalSpacing(12)
        self.topology = QComboBox()
        self.topology.setAccessibleName("Panel type")
        self.topology.addItem("Quad first", "quad_first")
        self.topology.addItem("Triangles only", "triangles")
        self.topology.setToolTip("Quad first keeps quadrilaterals except at the tips. Triangles only splits each quad along its shorter diagonal.")
        self.topology.setCurrentIndex(self.topology.findData(bulker_rao.mesh_topology(profile)))
        self.topology.currentIndexChanged.connect(self._edited)
        grid.addWidget(_section("Panel type"), 0, 0)
        grid.addWidget(self.topology, 1, 0)
        self.preset = QComboBox()
        self.preset.setAccessibleName("Mesh preset")
        for key in bulker_rao.MESHES:
            self.preset.addItem(_NAMES.get(key, key), key)
        self.preset.addItem("By size…", "size")
        self.preset.addItem("Custom", None)
        self.preset.currentIndexChanged.connect(self._preset_changed)  # after the items exist
        grid.addWidget(_section("Resolution"), 0, 1)
        grid.addWidget(self.preset, 1, 1)
        self.spins = []
        for column, (text, low, value) in enumerate((
                ("Each end", 1, ends), ("Midbody", 1, middle),
                ("Beam", 2, across), ("Depth", 1, vertical)), 2):
            spin = QSpinBox()
            spin.setRange(low, 256)
            spin.setValue(value)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(text)
            spin.valueChanged.connect(self._edited)
            self.spins.append(spin)
            grid.addWidget(_section(text), 0, column)
            grid.addWidget(spin, 1, column)
        self.spacing = QComboBox()
        self.spacing.setAccessibleName("Strip spacing")
        self.spacing.addItem("Uniform", False)
        self.spacing.addItem("Cosine", True)
        self.spacing.setCurrentIndex(int(graded))
        self.spacing.currentIndexChanged.connect(self._edited)
        self.spacing.setToolTip("Cosine spacing concentrates strips at the chines and waterline.")
        grid.addWidget(_section("Spacing"), 0, 6)
        grid.addWidget(self.spacing, 1, 6)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        layout.addWidget(recipe)
        self.view = PanelView(self, backend=backend)
        layout.addWidget(self.view, 1)
        self.comparison = QLabel()
        layout.addWidget(self.comparison)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        self.remesh_button = QPushButton("Remesh")
        self.reset_button = QPushButton("Reset")
        self.cancel_button = QPushButton("Cancel")
        self.apply_button = QPushButton("Apply mesh")
        self.apply_button.setProperty("primary", True)
        for button in (self.remesh_button, self.reset_button, self.cancel_button, self.apply_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.orcawave = QPushButton("Create OrcaWave model…")
        self.orcawave.setAutoDefault(False)
        self.orcawave.clicked.connect(self._create_model)
        self.headings = ()
        buttons.addWidget(self.orcawave)
        self.solve_native = QPushButton("Solve and export…")
        self.solve_native.setAutoDefault(False)
        self.solve_native.hide()
        self.solve_native.clicked.connect(self._solve_native)
        buttons.addWidget(self.solve_native)
        buttons.addStretch()
        grid.addWidget(self.remesh_button, 1, 7)
        for button in (self.reset_button, self.cancel_button, self.apply_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.remesh_button.clicked.connect(self.remesh)
        self.reset_button.clicked.connect(self.reset)
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button.clicked.connect(self.accept)
        self._loading = False
        self._show(body)
        self._edited()

    def _create_model(self):
        from PySide6.QtWidgets import QFormLayout, QLineEdit, QDialogButtonBox
        from ..orcawave import create_model

        if not self.headings:
            self.message.setText("Set valid wave headings in Hydro before creating a model.")
            return
        settings = QDialog(self)
        settings.setWindowTitle("Free-floating OrcaWave model")
        form = QFormLayout(settings)
        form.addRow(QLabel("Wet hull only. OrcaWave derives displacement and horizontal CG.\n"
                           "Enter axis-aligned principal radii about the CG. This model does\n"
                           "not transfer the vessel inertia tensor or free-surface corrections."))
        form.addRow("Periods (s)", QLabel(", ".join(map(str, bulker_rao.PERIODS))))
        grid = QLabel(", ".join(map(str, self.headings)))
        grid.setWordWrap(True)
        form.addRow("Headings (°)", grid)
        fields = [QLineEdit() for _ in range(5)]
        for label, field in zip(("Rx (m)", "Ry (m)", "Rz (m)", "CG z above water (m)",
                                 "Depth (m), blank for infinite"), fields):
            form.addRow(label, field)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(settings.accept)
        buttons.rejected.connect(settings.reject)
        form.addRow(buttons)
        if not settings.exec():
            return
        try:
            radii = [float(field.text()) for field in fields[:3]]
            z = float(fields[3].text())
            depth = float(fields[4].text()) if fields[4].text().strip() else None
            path, _ = QFileDialog.getSaveFileName(self, "New model and companion GDF", "", "OrcaWave (*.owd)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
            if not Path(path).suffix:
                path += ".owd"
            saved = create_model(self.body.mesh, path, periods_s=bulker_rao.PERIODS,
                                 headings_deg=self.headings, radii_m=radii, cog_z_m=z, depth_m=depth)
            self.native_path = saved
            self.solve_native.show()
            self.message.setText(f"Created {saved}. Keep the companion GDF beside the model.")
        except Exception as exc:  # optional vendor exceptions are not imported at startup
            self.message.setText(f"OrcaWave model unavailable. {exc}")

    def _solve_native(self):
        from .study_start import StudyStart
        # Keep the current vessel and preview intact. The reference viewer
        # can be opened from File after closing this nested workflow.
        dialog = StudyStart(self, 0)
        dialog.routes.hide()
        dialog.choose.hide()
        dialog.exchange.view.hide()
        dialog.set_source(self.native_path)
        dialog.exec()
        dialog.deleteLater()

    # --- accepted result ------------------------------------------------
    @property
    def profile(self):
        return self._built[0]

    @property
    def body(self):
        return self._built[1]

    # --- staged recipe --------------------------------------------------
    def _values(self):
        return (*(s.value() for s in self.spins), self.spacing.currentData())

    def _set_values(self, values):
        self._loading = True
        try:
            for spin, value in zip(self.spins, values[:4]):
                spin.setValue(value)
            self.spacing.setCurrentIndex(int(values[4]))
        finally:
            self._loading = False

    def _recipe(self):
        """Canonical key of the staged controls, or (None, reason)."""
        try:
            options = {"topology": "triangles"} if self.topology.currentData() == "triangles" else {}
            key = bulker_rao.mesh_profile(*self._values(), **options)
            return key, bulker_rao.panel_count(key)
        except ValueError as error:
            return None, str(error)

    def _preset_changed(self, _=0):
        key = self.preset.currentData()
        if key == "size" and not self._loading:
            from PySide6.QtWidgets import QInputDialog
            from anymesher.marine_panels import nominal_resolution

            size, ok = QInputDialog.getDouble(
                self, "Size by length", "Nominal strip spacing (m) before grading.\n"
                "Diagonals and sloping edges may be longer.", 4., .01, 200., 2)
            self._edited()
            if not ok:
                return
            try:
                shape = bulker_rao.panel_geometry(self.study, self.pose)[0]
                counts = nominal_resolution(shape, size)
            except ValueError as exc:
                self.message.setText(str(exc))
                return
            self._set_values((*counts, self.spacing.currentData()))
            self._edited()
        elif key is not None and not self._loading:
            self._set_values(bulker_rao.mesh_parameters(key))
            self._edited()

    def _edited(self, *_):
        if self._loading:
            return
        key, info = self._recipe()
        self._loading = True
        preset = next((name for name, recipe in bulker_rao.MESHES.items() if recipe == self._values()), None)
        self.preset.setCurrentIndex(self.preset.findData(preset) if preset else self.preset.count() - 1)
        self._loading = False
        built = self._built[0]
        self.solve_native.hide()
        self.orcawave.setEnabled(key == built)
        self.remesh_button.setEnabled(key is not None and key != built)
        self.apply_button.setEnabled(key is not None and key == built and key != self._original[0])
        if key is None:
            self.count.setText("Recipe not valid")
            self.message.setText(info)
        else:
            self.count.setText(f"Target   {info:,} panels    /    12,288 limit")
            self.message.setText(
                "Preview matches these inputs." + (" This is the current mesh." if key == self._original[0]
                                                    else " Apply to use it.") if key == built
                else "Edits are not meshed yet. Press Remesh to preview them.")

    # --- build, compare, reset -------------------------------------------
    def _validate(self, body, key):
        hull, lid = pm.panel_arrays(body.mesh), pm.panel_arrays(body.lid_mesh)
        expected = bulker_rao.panel_count(key)
        if len(hull.faces) + len(lid.faces) != expected:
            raise ValueError("Panel count differs from the recipe")
        for name, arrays in (("hull", hull), ("lid", lid)):
            q = pm.quality(arrays)
            if q["degenerate"] or q["nonmanifold_edges"]:
                raise ValueError(f"The {name} has degenerate or over-shared panels")
        if hull.outward_normals_verified is False:
            raise ValueError("Hull normals are not verified outward")

    def remesh(self):
        """Build and validate the staged recipe. A failure leaves the last good preview in place."""
        key, info = self._recipe()
        if key is None:
            self.message.setText(info)
            return False
        if key == self._original[0]:
            body = self._original[1]
        else:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                body = bulker_rao.panel_body(self.study, self.pose, key)[0]
                self._validate(body, key)
            except (ValueError, ImportError) as error:
                self._edited()
                self.message.setText(f"Remesh refused: {error}")
                return False
            finally:
                QApplication.restoreOverrideCursor()
        self._built = (key, body)
        self._show(body)
        self._edited()
        return True

    def reset(self):
        self._built = self._original
        self.topology.setCurrentIndex(self.topology.findData(bulker_rao.mesh_topology(self._original[0])))
        self._set_values(bulker_rao.mesh_parameters(self._original[0]))
        self._show(self._original[1])
        self._edited()

    def _show(self, body):
        self.view.set_mesh(body.mesh, body.lid_mesh)
        original = self._original[1]
        counts = lambda b: (len(b.mesh.faces), len(b.lid_mesh.faces))
        (oh, ol), (nh, nl) = counts(original), counts(body)
        self.comparison.setText(
            f"Current   {oh+ol:,} panels      /      "
            f"Preview   {nh:,} hull + {nl:,} lid      /      "
            f"Change {nh+nl-oh-ol:+,}")

    def accept(self):
        if not self.apply_button.isEnabled():
            self.message.setText("Remesh the current inputs before applying.")
            return
        super().accept()
        self.applied.emit(self.profile)


class ProjectMeshDialog(QDialog):
    """Inspect project geometry and stage one body refinement at a time."""

    def __init__(self, project, parent=None, *, read_only=False):
        super().__init__(parent)
        self.setWindowTitle("Project panels · equilibrium frame")
        self.setStyleSheet(f"QDialog {{ background-color: {APP_BG}; }}")
        self.resize(1100, 750)
        self.original, self.candidate = project, None
        self.read_only = read_only
        layout = QVBoxLayout(self)
        self.choice = QComboBox()
        for i, body in enumerate(project.bodies):
            label = f"{body.name} · {body.body_id}"
            self.choice.addItem(label, (i, None))
            for j, surface in enumerate(body.hydro_surfaces):
                if surface.mesh is not None:
                    self.choice.addItem(f"{label} · sheet {surface.semantics.surface_id}", (i, j))
        layout.addWidget(self.choice)
        self.view = PanelView(self)
        layout.addWidget(self.view, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        row = QHBoxLayout()
        self.refine = QPushButton("Preview 4× refinement")
        self.reset = QPushButton("Reset")
        self.apply = QPushButton("Apply mesh")
        self.apply.setProperty("primary", True)
        cancel = QPushButton("Close")
        for button in (self.refine, self.reset, cancel, self.apply):
            row.addWidget(button)
        layout.addLayout(row)
        self.choice.currentIndexChanged.connect(self._load)
        self.refine.clicked.connect(lambda: self._load(refine=True))
        self.reset.clicked.connect(self._load)
        self.apply.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self._load()

    def _load(self, *_args, refine=False):
        from ..hydro import HydroImportError
        from anyhydro.errors import HydroError

        self.candidate = None
        self.apply.setEnabled(False)
        self.refine.setEnabled(False)
        self.view.hide()
        i, j = self.choice.currentData()
        body = self.original.bodies[i]
        sheet = None if j is None else body.hydro_surfaces[j]
        reason = ("Reference or running analysis is read-only." if self.read_only
                  else pm.refinement_blocker(self.original, body))
        try:
            project = pm.refine_body(self.original, body) if refine and not reason else self.original
            hull, lid = pm.project_surfaces(project, project.bodies[i], sheet)
            self.view.labels[HULL] = "Sheet" if sheet else "Hull"
            self.view.set_mesh(hull, lid)
        except (HydroImportError, HydroError, ValueError) as exc:
            self.message.setText(f"{exc}  Use Reset to return to the original.")
            return
        self.view.show()
        # Project triangles can include dry surfaces or a sheet. Never
        # advertise them as an admitted, verified wet hull.
        self.view.gdf_button.setVisible(False)
        self.view.hull_check.setText("Sheet" if sheet else "Hull")
        self.view.data_button.setVisible(sheet is None)
        if project is not self.original:
            self.candidate = project
            self.apply.setEnabled(True)
            self.message.setText("Preview only. Applying changes the model and can make stored results stale.")
        else:
            self.refine.setEnabled(not reason)
            self.message.setText(reason or "Original triangles. Refinement splits each hull and lid triangle into four.")
