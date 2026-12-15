"""Shared navigation for new, example and reopened loading studies."""
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout)


class VesselWorkflow(QFrame):
    STEPS = (
        ("loading", "Loading", "Edit holds, ballast tanks and fixed loads"),
        ("model", "3D model", "Inspect the current load arrangement"),
        ("stability", "Stability", "Review equilibrium and the righting lever (GZ) curve"),
        ("mesh", "Mesh", "Inspect the hull and generate or refine panels"),
        ("hydro", "Hydro", "Edit the heading table, choose inertia and mesh, or restore a run"),
        ("rao", "RAOs", "Choose a solved heading and inspect amplitude and phase for all six motions"),
        ("waves", "Motion", "Choose a heading and wave period, then play or scrub the response"),
    )

    def __init__(self, window, pane):
        super().__init__()
        self.window, self.pane = window, pane
        pane.hydro_button.hide()
        pane.run.setText("Recalculate")
        host = window._stability_host
        menu = pane.vessel.menu()
        menu.addSeparator()
        menu.addAction("Saved studies && engineering", host.back_button.click)
        menu.addAction("Live analytical box", host.legacy_button.click)
        menu.addAction("Return to project", window._leave_loading)
        host.tabs.currentChanged.connect(self._study_navigation)
        self.setAccessibleName("Vessel workflow")
        self.setObjectName("vesselWorkflow")
        self.setStyleSheet("""
            #vesselWorkflow { background: #edf4f7; border-bottom: 1px solid #bfd1db; }
            #vesselWorkflow QLabel { color: #173b51; }
            #vesselWorkflow QPushButton:checked { background: #125474; color: white; }
            #vesselWorkflow QPushButton:focus { border: 2px solid #00857b; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(4)
        steps = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.buttons = {}
        for number, (key, name, hint) in enumerate(self.STEPS, 1):
            button = QPushButton(f"{number}  {name}")
            button.setToolTip(hint)
            button.setAccessibleDescription(hint)
            button.clicked.connect(lambda checked=False, stage=key: self.go(stage))
            button.setCheckable(True)
            self.group.addButton(button)
            self.buttons[key] = button
            steps.addWidget(button, 1)
        layout.addLayout(steps)
        row = QHBoxLayout()
        condition = QLabel("&Condition")
        condition.setBuddy(pane.case)
        row.addWidget(condition)
        row.addWidget(pane.case)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.hint, 1)
        self.next = QPushButton()
        self.next.setProperty("primary", True)
        self.next.clicked.connect(lambda: self.go(self.target))
        row.addWidget(self.next)
        self.save = QPushButton("Save vessel")
        self.save.setToolTip("Save all conditions and results together (Ctrl+S)")
        self.save.clicked.connect(lambda: pane.save_vessel())
        row.addWidget(self.save)
        layout.addLayout(row)
        pane.changed.connect(self.refresh)
        pane.document_changed.connect(self.refresh)
        pane.navigate.connect(self.go)
        pane.case.currentIndexChanged.connect(self._refresh_mesh_condition)
        self.refresh()

    def _study_navigation(self):
        host = self.window._stability_host
        if host.tabs.currentWidget() is self.pane:
            host.back_button.hide()
            host.legacy_button.hide()
        else:
            host.bulker_button.setText("Return to vessel")

    def show_options(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Vessel study options")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(self.hint.text()))
        for key, name, description in self.STEPS:
            button = QPushButton(f"{name}  ·  {description}")
            button.clicked.connect(lambda checked=False, stage=key: (dialog.accept(), self.go(stage)))
            layout.addWidget(button)
        dialog.exec()
        dialog.deleteLater()

    def _refresh_mesh_condition(self):
        if self.window._mode == "mesh" and self.window._vessel_visible():
            self.window._manage_panels()

    def go(self, stage):
        pane, window = self.pane, self.window
        if stage == "mesh":
            window._manage_panels()
            self.refresh()
            return
        if stage in ("loading", "stability", "calculate"):
            window.open_training_bulker()
            if stage == "loading":
                pane.tabs.setFocus()
                pane.verticalScrollBar().setValue(0)
            else:
                if stage == "calculate":
                    pane.ensure_equilibrium()
                pane.comparison.setCurrentIndex(0)
                pane.comparison.setFocus()
                pane.ensureWidgetVisible(pane.plot)
                if stage == "calculate" and pane.result is None:
                    pane.ensureWidgetVisible(pane.status)
                stage = "stability"
            self.buttons[stage].setChecked(True)
        else:
            window._set_mode("waves" if stage == "animate" else stage)
            if stage == "animate" and window._loading_views.motion is not None:
                window._loading_views.play.setChecked(True)
        self.refresh()

    def refresh(self):
        pane = self.pane
        mode = self.window._mode
        if mode in ("model", "rao", "waves", "hydro", "mesh"):
            self.buttons[mode].setChecked(True)
        elif mode == "stability" and not self.buttons["stability"].isChecked():
            self.buttons["loading"].setChecked(True)
        hydro = pane.hydro
        busy = pane._running()
        ready = pane.result is not None and hydro is not None and hydro.response is not None
        pane.run.setVisible(pane.result is not None)
        pane.case.setEnabled(not busy)
        if self.window._vessel_visible():
            self.window._mesh_action.setEnabled(not busy)
        self.buttons["mesh"].setEnabled(not busy)
        self.next.setVisible(mode not in ("mesh", "hydro"))
        self.save.setEnabled(not busy)
        self.save.setText("Save vessel *" if pane._states() != pane._clean else "Save vessel")
        if busy:
            hint = "Hydro running. Finish or cancel before changing condition or saving."
            action = "Show progress", "hydro"
        elif pane.result is None:
            hint = "Edit holds, ballast and fixed loads. Calculate equilibrium and GZ before hydro."
            if mode == "stability" and self.buttons["stability"].isChecked():
                hint = "Calculate stability to review draught, trim, heel, GM and the GZ curve."
            action = "Calculate stability", "calculate"
        elif not ready:
            hint = ("Stability available. Select a saved run or run hydro for the new settings."
                    if hydro and hydro.runs else
                    "Stability available. Set the heading table, inertia and mesh in Hydro.")
            if mode == "waves":
                hint = "Waves only. " + hint
            action = "Open Hydro", "hydro"
        else:
            heading = hydro.heading.currentData()
            hint = f"RAOs at {heading}°. "
            run = hydro.runs[hydro.selected] if hydro.selected >= 0 else None
            if run and "headings" in run:
                headings = run["headings"]
                index = headings.index(heading)
                hint = f"RAOs at {heading}° ({index+1} of {len(headings)}). "
                run = run["runs"][index]
            if run and run["reciprocity"]["exceeds"]:
                hint += "Reciprocity exceeds 2%. "
            if mode == "waves":
                hint += "Choose a period, then play or scrub one cycle."
            action = ("Animate motion", "animate") if mode == "rao" else ("View RAOs", "rao")
        if mode == "hydro" and not ready and not busy:
            hint = "Set the mesh, inertia and headings. Run calculates equilibrium if needed."
        if mode == "mesh":
            hint = "Preview the hull and panels. Apply mesh updates Hydro for this condition."
        self.hint.setText(hint)
        self.next.setText(action[0])
        self.target = action[1]
