"""Reusable output selection and asynchronous execution widget for OrcaWave exchange.

The widget turns an OrcaWave source into ANYmarine files by driving the existing command line
(``python -m anymarine orcawave ...``) in one owned child process at a time:

* ``.owr`` source (``solve=False``): RAO reference JSON and/or one panel pressure JSON per heading.
* ``.owd`` source (``solve=True``): the model is solved to a new ``.owr`` in the output folder first,
  then the same extraction steps run on that new file.

Nothing here calls a vendor library inside the Qt process. Existing files are never overwritten:
every output name is made unique before a step starts and the command line itself refuses to
overwrite.
"""
import json
import math
import os
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

COMPOSITIONS = (("Fixed body, diffraction only", "fixed_diffraction"),
                ("Total, with source motion", "total_with_source_motion"))
INLINE_JSON_BYTES = 4 * 1024 * 1024


def format_heading(value):
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def parse_headings(text):
    """Finite, unique headings in degrees from comma, semicolon or space separated text."""
    words = text.replace(";", ",").replace(",", " ").split()
    values, seen = [], set()
    for word in words:
        try:
            value = float(word)
        except ValueError:
            raise ValueError(f"'{word}' is not a number") from None
        if not math.isfinite(value):
            raise ValueError(f"Heading {word} is not finite")
        key = value % 360
        if key in seen:
            raise ValueError(f"Heading {format_heading(value)}° is listed twice")
        seen.add(key)
        values.append(value)
    return values


def parse_scan(text):
    """Validate the sole JSON object printed by ``workflow_job scan``."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"Scan did not print a JSON object ({exc})") from None
    if not isinstance(data, dict):
        raise ValueError("Scan did not print a JSON object")
    headings, bodies = data.get("headings_deg"), data.get("body_ids")
    if not isinstance(headings, list) or not isinstance(bodies, list):
        raise ValueError("Scan result lacks headings_deg or body_ids")
    for value in headings:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Scan returned a non-numeric heading")
    for value in bodies:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("Scan returned an invalid body id")
    headings = [float(v) for v in headings]
    if len({v % 360 for v in headings}) != len(headings) or len(set(bodies)) != len(bodies):
        raise ValueError("Scan returned duplicate headings or body ids")
    return headings, list(bodies)


def check_json_file(path):
    """Fail closed unless ``path`` is a non-empty JSON object file of sane size."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"{path.name} was not written")
    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"{path.name} is empty")
    if size > INLINE_JSON_BYTES:
        # The child serializes validated data and publishes atomically.
        # Avoid duplicating large pressure banks in the GUI process.
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name} is not valid JSON ({exc})") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not a JSON object")


def _unique(folder, name, reserved):
    base = Path(name)
    candidate, n = base.name, 1
    while candidate in reserved or (folder / candidate).exists():
        n += 1
        candidate = f"{base.stem}-{n}{base.suffix}"
    reserved.add(candidate)
    return folder / candidate


def _last_line(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


class ExchangeWidget(QWidget):
    solved = Signal(str)
    view_raos = Signal(str)
    busy_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source, self._solve = "", False
        self._process = self._mode = None
        self._steps, self._index, self._done, self._errors = [], 0, [], []
        self._cancelled = False
        self._out = self._err = b""
        self._scan_ids = []
        self._folder_touched = False
        self._rao_path = None
        self._busy = False
        self._export_folder = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        layout.addLayout(grid)

        grid.addWidget(QLabel("Output folder"), 0, 0)
        self.folder = QLineEdit()
        self.folder.setAccessibleName("Output folder")
        self.folder.setPlaceholderText("Choose an existing folder or create a new one")
        self.folder.textEdited.connect(self._folder_edited)
        grid.addWidget(self.folder, 0, 1)
        self.choose_folder = QPushButton("Existing folder…")
        self.choose_folder.clicked.connect(self._choose_existing)
        self.new_folder = QPushButton("New folder…")
        self.new_folder.clicked.connect(self._choose_new)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.choose_folder)
        row.addWidget(self.new_folder)
        grid.addLayout(row, 0, 2)

        grid.addWidget(QLabel("Outputs"), 1, 0)
        self.want_raos = QCheckBox("RAOs")
        self.want_raos.setToolTip("Displacement RAO reference, one JSON file for the viewer")
        self.want_pressures = QCheckBox("Panel pressures")
        self.want_pressures.setToolTip("One pressure JSON file per heading for ANYfem")
        self.want_raos.setChecked(True)
        self.want_pressures.setChecked(True)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.want_raos)
        row.addWidget(self.want_pressures)
        row.addStretch(1)
        grid.addLayout(row, 1, 1, 1, 2)
        self.want_raos.toggled.connect(self._refresh)
        self.want_pressures.toggled.connect(self._refresh)
        self.pressure_only = QPushButton("ANYfem · Pressures only")
        self.pressure_only.setAutoDefault(False)
        self.pressure_only.clicked.connect(self.select_pressures)
        row.addWidget(self.pressure_only)

        grid.addWidget(QLabel("Pressure"), 2, 0)
        pressure = QHBoxLayout()
        pressure.setSpacing(8)
        pressure.addWidget(QLabel("Body ID"))
        self.body = QSpinBox()
        self.body.setRange(0, 999)
        self.body.setToolTip("Zero-based OrcaWave body ID")
        self.body.setAccessibleName("Body ID, zero based")
        pressure.addWidget(self.body)
        self.composition = QComboBox()
        self.composition.setAccessibleName("Pressure composition")
        for label, key in COMPOSITIONS:
            self.composition.addItem(label, key)
        pressure.addWidget(self.composition)
        pressure.addWidget(QLabel("Headings (°)"))
        self.headings = QLineEdit()
        self.headings.setAccessibleName("Pressure headings in degrees")
        self.headings.setPlaceholderText("for example 0, 90, 180")
        pressure.addWidget(self.headings, 1)
        self.read_headings = QPushButton("Read headings")
        self.read_headings.setToolTip("Read the headings and body IDs stored in the .owr file")
        self.read_headings.clicked.connect(self.scan)
        pressure.addWidget(self.read_headings)
        grid.addLayout(pressure, 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.export = QPushButton("Export")
        self.export.setProperty("primary", True)
        self.export.setAutoDefault(False)
        self.export.clicked.connect(self.start)
        self.stop = QPushButton("Cancel")
        self.stop.clicked.connect(self.cancel)
        self.view = QPushButton("View RAOs")
        self.view.clicked.connect(self._view_clicked)
        self.open_button = QPushButton("Open folder")
        self.open_button.clicked.connect(self._open_folder)
        for button in (self.export, self.stop, self.view, self.open_button):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.results = QPlainTextEdit()
        self.results.setReadOnly(True)
        self.results.setAccessibleName("Exported files")
        self.results.setMaximumHeight(84)
        self.results.setMinimumHeight(55)
        layout.addWidget(self.results)
        self.set_source("")

    # --- public API ----------------------------------------------------
    @property
    def busy(self):
        return self._busy

    def reset_options(self, *, guided):
        if self.busy:
            return
        self._folder_touched = False
        self.want_raos.setChecked(guided)
        self.want_pressures.setChecked(guided)
        self.set_source("")

    def set_source(self, path, *, solve=False, headings=()):
        """Set the source and discard stale outputs. Returns False and changes nothing while busy."""
        if self._busy:
            return False
        self._source = str(path) if path else ""
        self._solve = bool(solve)
        self._scan_ids = []
        self._rao_path = self._export_folder = None
        self.results.clear()
        self.body.setValue(0)
        self.headings.setText(", ".join(format_heading(float(h)) for h in headings or ()))
        if self._source and not self._folder_touched:
            self.folder.setText(str(Path(self._source).parent / f"{Path(self._source).stem}_exchange"))
        elif not self._source and not self._folder_touched:
            self.folder.clear()
        ready = "Choose the pressure headings, then solve and export." if solve else "Choose outputs and press Export."
        self.status.setText((self._source_problem() or ready) if self._source else "Choose a source to begin.")
        self._refresh()
        return True

    def cancel(self):
        """Kill the owned child. Files that were already finished are kept."""
        if self._process is not None and not self._cancelled:
            self._cancelled = True
            self.status.setText("Cancelling…")
            self._refresh()
            self._process.kill()

    # --- validation and planning ---------------------------------------
    def _source_problem(self):
        if not self._source:
            return "Choose a source first."
        want = ".owd" if self._solve else ".owr"
        path = Path(self._source)
        if path.suffix.lower() != want:
            return f"Expected a {want} source file."
        if not path.is_file():
            return f"Source file not found: {path.name}"
        return ""

    def _plan(self):
        """Return (steps, folder). Raises ValueError with a message for the user."""
        problem = self._source_problem()
        if problem:
            raise ValueError(problem)
        if not (self.want_raos.isChecked() or self.want_pressures.isChecked()):
            raise ValueError("Select RAOs, panel pressures or both.")
        text = self.folder.text().strip()
        if not text:
            raise ValueError("Choose an output folder.")
        folder = Path(text).expanduser()
        if folder.exists() and not folder.is_dir():
            raise ValueError("The output folder path is an existing file.")
        folder = folder.resolve()
        headings = body = None
        composition = self.composition.currentData()
        if self.want_pressures.isChecked():
            headings = parse_headings(self.headings.text())
            if not headings:
                raise ValueError("Enter at least one pressure heading or use Read headings.")
            body = self.body.value()
            if self._scan_ids and body not in self._scan_ids:
                raise ValueError(f"Body ID {body} is not in the file. Available: "
                                 + ", ".join(map(str, self._scan_ids)))
        source = Path(self._source).resolve()
        stem = source.stem
        reserved, steps = set(), []
        owr = source
        if self._solve:
            owr = _unique(folder, f"{stem}.owr", reserved)
            steps.append(dict(kind="solve", label="Solving model", output=owr,
                              args=["solve", str(source), str(owr)]))
        if self.want_raos.isChecked():
            out = _unique(folder, f"{stem}_raos.json", reserved)
            steps.append(dict(kind="raos", label="Reading RAOs", output=out,
                              args=["raos", str(owr), str(out)]))
        if self.want_pressures.isChecked():
            tag = "total" if composition == "total_with_source_motion" else "fixed"
            for heading in headings:
                token = format_heading(heading).replace("-", "m").replace(".", "p").replace("+", "")
                out = _unique(folder, f"{stem}_pressure_b{body}_h{token}_{tag}.json", reserved)
                steps.append(dict(kind="pressure", label=f"Reading pressures at {format_heading(heading)}°",
                                  output=out,
                                  args=["pressures", str(owr), str(out), "--body-id", str(body),
                                        "--heading-deg", repr(heading), "--composition", composition]))
        return steps, folder

    # --- child process plumbing ----------------------------------------
    def _command(self, module_args):
        """Program and arguments. Tests replace this to avoid launching OrcaWave."""
        return sys.executable, ["-P", "-X", "utf8", "-m", *module_args]

    def _spawn(self, module_args, mode):
        program, arguments = self._command(module_args)
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", os.pathsep.join(p for p in sys.path if p and os.path.isdir(p)))
        process.setProcessEnvironment(env)
        self._process, self._mode, self._out, self._err = process, mode, b"", b""
        process.readyReadStandardOutput.connect(self._read_out)
        process.readyReadStandardError.connect(self._read_err)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        process.start(program, arguments)

    def _read_out(self):
        if self._process is not None:
            self._out += bytes(self._process.readAllStandardOutput())

    def _read_err(self):
        if self._process is not None:
            self._err += bytes(self._process.readAllStandardError())

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self._process is not None:
            self._end_process(-1, self._process.errorString())

    def _finished(self, code, status):
        if self._process is None:
            return
        self._read_out()
        self._read_err()
        crashed = status != QProcess.ExitStatus.NormalExit
        self._end_process(code, "The process stopped unexpectedly." if crashed else "")

    def _end_process(self, code, reason):
        process, mode = self._process, self._mode
        self._process = None  # also makes a second end notification harmless
        out = self._out.decode("utf-8", "replace")
        err = self._err.decode("utf-8", "replace")
        process.deleteLater()
        if mode == "scan":
            self._scan_done(code, reason, out, err)
        else:
            self._step_done(code, reason, err or out)

    def _set_busy(self, value):
        if value == self._busy:
            return
        self._busy = value
        self._refresh()
        self.busy_changed.emit(value)

    # --- scan ----------------------------------------------------------
    def scan(self):
        if self._busy:
            return
        problem = self._source_problem()
        if problem or self._solve:
            self.status.setText(problem or "Headings can only be read from a solved .owr file.")
            return
        self._cancelled = False
        self.status.setText("Reading headings from the results file…")
        self._set_busy(True)
        self._spawn(["anymarine.workflow_job", "scan", str(Path(self._source).resolve())], "scan")

    def _scan_done(self, code, reason, out, err):
        try:
            if self._cancelled:
                self.status.setText("Cancelled. Nothing was changed.")
                return
            if code or reason:
                raise ValueError(_last_line(err) or reason or f"Scan failed (exit {code})")
            headings, bodies = parse_scan(out)
            self._scan_ids = bodies
            if bodies:
                self.body.setValue(bodies[0])
            if headings:
                self.headings.setText(", ".join(format_heading(h) for h in headings))
            self.status.setText(f"Found {len(headings)} headings; body IDs: "
                                + (", ".join(map(str, bodies)) or "none") + ".")
        except ValueError as exc:
            self.status.setText(f"Could not read headings. {exc}")
        finally:
            self._cancelled = False
            self._set_busy(False)

    # --- export --------------------------------------------------------
    def start(self):
        if self._busy:
            return
        try:
            steps, folder = self._plan()
            folder.mkdir(parents=True, exist_ok=True)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self._steps, self._index, self._done, self._errors = steps, 0, [], []
        self._rao_path = None
        self._export_folder = folder
        self._cancelled = False
        self.results.clear()
        self._set_busy(True)
        self._run_step()

    def _run_step(self):
        step = self._steps[self._index]
        self.status.setText(f"Step {self._index + 1} of {len(self._steps)}: {step['label']}…")
        self._spawn(["anymarine", "orcawave", *step["args"]], "export")

    def _step_done(self, code, reason, text):
        step = self._steps[self._index]
        path = step["output"]
        stop = False
        if self._cancelled:
            stop = True
        else:
            try:
                if code or reason:
                    raise ValueError(_last_line(text) or reason or f"exit code {code}")
                if step["kind"] == "solve":
                    if not path.is_file() or path.stat().st_size == 0:
                        raise ValueError(f"{path.name} was not written")
                else:
                    check_json_file(path)
                self._done.append(path)
                if step["kind"] == "solve":
                    self.solved.emit(str(path))
                if step["kind"] == "raos":
                    self._rao_path = path
                self.results.appendPlainText(str(path))
            except (ValueError, OSError) as exc:
                self._errors.append(f"{step['label']}: {exc}")
                self.results.appendPlainText(f"FAILED  {step['label']}: {exc}")
                stop = step["kind"] == "solve"  # nothing can be read without the solved file
        self._index += 1
        if not stop and self._index < len(self._steps):
            self._run_step()
            return
        self._finish(stop)

    def _finish(self, stopped):
        n = len(self._done)
        files = f"{n} file{'s' if n != 1 else ''}"
        if self._cancelled:
            text = f"Cancelled. {files} finished and kept."
        elif self._errors:
            skipped = len(self._steps) - self._index
            text = f"Finished with {len(self._errors)} error(s); {files} written. " + self._errors[0]
            if stopped and skipped > 0:
                text += f" {skipped} later step(s) skipped."
        else:
            text = f"Done. {files} written."
        self._cancelled = False
        self.status.setText(text)
        self._set_busy(False)

    # --- buttons -------------------------------------------------------
    def select_pressures(self):
        self.want_pressures.setChecked(True)
        self.want_raos.setChecked(False)
        self.headings.setFocus()

    def _refresh(self, *_):
        busy = self._busy
        pressures = self.want_pressures.isChecked()
        source_ok = not self._source_problem()
        for control in (self.folder, self.choose_folder, self.new_folder, self.want_raos, self.want_pressures, self.pressure_only):
            control.setEnabled(not busy)
        for control in (self.body, self.composition, self.headings):
            control.setEnabled(not busy and pressures)
        self.read_headings.setEnabled(not busy and pressures and source_ok and not self._solve)
        self.read_headings.setToolTip("Headings can be read once the model has been solved to a .owr file"
                                      if self._solve else
                                      "Read the headings and body IDs stored in the .owr file")
        self.export.setText("Solve and export" if self._solve else "Export")
        self.export.setEnabled(not busy and source_ok
                               and (self.want_raos.isChecked() or pressures))
        self.stop.setEnabled(busy and not self._cancelled)
        self.view.setEnabled(not busy and self._rao_path is not None)
        self.open_button.setEnabled(self._target_folder() is not None)

    def _target_folder(self):
        folder = self._export_folder
        if folder is None and self.folder.text().strip():
            folder = Path(self.folder.text().strip()).expanduser()
        return folder if folder is not None and folder.is_dir() else None

    def _folder_edited(self, _text):
        self._folder_touched = True
        self._export_folder = None
        self._refresh()

    def _choose_existing(self):
        start = self.folder.text().strip() or (str(Path(self._source).parent) if self._source else "")
        chosen = QFileDialog.getExistingDirectory(self, "Choose output folder", start)
        if chosen:
            self.folder.setText(chosen)
            self._folder_edited(chosen)

    def _choose_new(self):
        start = str(Path(self._source).parent) if self._source else ""
        parent = QFileDialog.getExistingDirectory(self, "Choose where the new folder goes", start)
        if not parent:
            return
        name, ok = QInputDialog.getText(self, "New output folder", "Folder name",
                                        text=f"{Path(self._source).stem}_exchange" if self._source else "")
        name = name.strip()
        if not ok or not name:
            return
        if Path(name).name != name or name in (".", ".."):
            self.status.setText("Use a plain folder name without path separators.")
            return
        target = Path(parent) / name
        if target.exists():
            self.status.setText(f"{name} already exists. Pick another name or use Existing folder.")
            return
        self.folder.setText(str(target))
        self._folder_edited(str(target))  # created when Export starts

    def _view_clicked(self):
        path = self._rao_path
        if path is None or self._busy:
            return
        try:
            check_json_file(path)
        except ValueError as exc:
            self.status.setText(f"Cannot open RAOs. {exc}")
            self._rao_path = None
            self._refresh()
            return
        self.view_raos.emit(str(path))

    def _open_folder(self):
        folder = self._target_folder()
        if folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        self.cancel()
        super().closeEvent(event)
