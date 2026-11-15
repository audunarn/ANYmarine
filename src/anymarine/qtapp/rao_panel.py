"""RAO dock: register cases, compute FD tables and TD campaigns, view verified results.

All numerical work runs in a child process through the reviewed headless CLI
(``rao-prepare``, ``rao-table``, ``rao-run``) with the parent's import path, so the
child runs the same code; the GUI thread only starts the process, streams its
progress and displays artifacts after verifying the case artifact, the table and
report hashes and their bindings. Development evidence only; never a qualification.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from ..persistence import ProjectError

from PySide6.QtCore import QPointF, QProcess, QRectF, QProcessEnvironment, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QGridLayout, QStackedLayout, QHBoxLayout, QLabel,
                               QPushButton, QRadioButton, QTabWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

_TABLE_KEYS = ('artifact', 'case_hash', 'project_input_hash', 'dof_keys', 'entries', 'table_hash')
_REPORT_KEYS = ('artifact', 'case_hash', 'table_hash', 'category', 'checks', 'runs', 'verdict', 'report_hash')
_SUCCESS = {'rao-prepare': (0,), 'rao-table': (0,), 'rao-run': (0, 3)}   # 3 = nogo (2 = usage error)
_CASE_ID_CHARACTERS = frozenset('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-')
_CHECK_KEYS = ('name', 'value', 'limit', 'passed')


class RaoResultError(ValueError):
    """A results directory that is incomplete or fails its verification."""


def _read_json(path, what):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise RaoResultError(f'{what} is not readable JSON: {error}') from error
    if not isinstance(data, dict):
        raise RaoResultError(f'{what} is not a JSON object')
    return data


def load_results(directory):
    """Verified ``(case, table, report or None)`` of an RAO output directory.

    The directory must hold the case artifact the CLI copied there (``case.json``,
    re-validated against its own hash), a ``rao_table.json`` whose hash verifies and
    that is bound to that case and its project inputs, and optionally a
    ``rao_report.json`` whose hash (which covers its table and case hashes) verifies.
    """
    from ..rao_case import RaoCaseError, read_case_artifact
    from ..rao_report import _hash
    try:
        return _load_results(directory, read_case_artifact, RaoCaseError, _hash)
    except RaoResultError:
        raise
    except (TypeError, KeyError, AttributeError, ValueError, OverflowError) as error:
        raise RaoResultError(f'RAO artifacts are malformed: {error!r}') from error


def _finite_number(x):
    if type(x) not in (int, float):          # bool is refused (type(True) is bool)
        return False
    try:
        return math.isfinite(float(x))
    except OverflowError:
        return False


def _positive(x):
    return _finite_number(x) and x > 0


def _is_vector(value, length):
    return isinstance(value, list) and len(value) == length and all(
        isinstance(p, list) and len(p) == 2 and all(_finite_number(x) for x in p) for p in value)


def _load_results(directory, read_case_artifact, RaoCaseError, _hash):
    root = Path(directory)
    try:
        case = read_case_artifact(root / 'case.json')
    except RaoCaseError as error:
        raise RaoResultError(f'the case artifact does not verify: {error}') from error
    table = _read_json(root / 'rao_table.json', 'rao_table.json')
    if any(k not in table for k in _TABLE_KEYS) or table['artifact'] != 'anymarine_rao_table':
        raise RaoResultError('rao_table.json lacks required fields')
    if _hash(table) != table['table_hash']:
        raise RaoResultError('rao_table.json fails its hash verification')
    if table['case_hash'] != case.case_hash or table['project_input_hash'] != case.project_input_hash:
        raise RaoResultError('rao_table.json is not bound to this case')
    n = len(table['dof_keys']) if isinstance(table['dof_keys'], list) else -1
    if n < 0 or not all(isinstance(k, str) and '::' in k for k in table['dof_keys']):
        raise RaoResultError('rao_table.json dof_keys are malformed')
    n_body = sum(1 for k in table['dof_keys'] if k.rsplit('::', 1)[1] in ('surge', 'sway', 'heave', 'roll', 'pitch', 'yaw'))
    grid = {(w, h) for w in case.omegas for h in case.headings_degrees}
    if not isinstance(table['entries'], list) or not table['entries'] or not all(
            isinstance(e, dict) and _is_vector(e.get('rao'), n) and isinstance(e.get('forces'), dict)
            and all(isinstance(c, str) and _is_vector(f, n) for c, f in e['forces'].items())
            and _positive(e.get('omega')) and _finite_number(e.get('heading_degrees'))
            and (e.get('omega'), e.get('heading_degrees')) in grid and isinstance(e.get('source'), str)
            and (e.get('amplitude') is None or _positive(e.get('amplitude'))) for e in table['entries']):
        raise RaoResultError('rao_table.json entries are malformed')
    report = None
    if (root / 'rao_report.json').exists():
        report = _read_json(root / 'rao_report.json', 'rao_report.json')
        if any(k not in report for k in _REPORT_KEYS) or report['artifact'] != 'anymarine_rao_report':
            raise RaoResultError('rao_report.json lacks required fields')
        if _hash(report) != report['report_hash']:
            raise RaoResultError('rao_report.json fails its hash verification')
        if report['table_hash'] != table['table_hash'] or report['case_hash'] != case.case_hash:
            raise RaoResultError('rao_report.json is not bound to this table and case')
        runs, checks = report['runs'], report['checks']
        expected = len(case.omegas) * len(case.headings_degrees) * len(case.amplitudes)
        grid = sorted((w, h, a) for w in case.omegas for h in case.headings_degrees for a in case.amplitudes)
        if not isinstance(runs, list) or len(runs) != expected or not all(
                isinstance(r, dict) and _is_vector(r.get('rao'), n) and _positive(r.get('omega'))
                and _finite_number(r.get('heading_degrees')) and _positive(r.get('amplitude'))
                and isinstance(r.get('forces', {}), dict)
                and all(isinstance(c, str) and isinstance(f, dict) and _is_vector(f.get('phasor'), n_body)
                        for c, f in r.get('forces', {}).items()) for r in runs):
            raise RaoResultError(f'rao_report.json runs do not cover the case grid ({expected} runs expected)')
        if sorted((r.get('omega'), r.get('heading_degrees'), r.get('amplitude')) for r in runs) != grid:
            raise RaoResultError('rao_report.json runs do not match the case grid point for point')
        if not isinstance(checks, list) or not checks or not all(
                isinstance(c, dict) and all(k in c for k in _CHECK_KEYS) for c in checks):
            raise RaoResultError('rao_report.json checks are missing or malformed')
        if not isinstance(report['verdict'], str) or not isinstance(report['category'], str):
            raise RaoResultError('rao_report.json verdict/category are malformed')
    return case, table, report


def _nice_ticks(lo, hi, count=5):
    """Round tick values covering [lo, hi] (1, 2, 5 x 10^k steps)."""
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return [lo]
    raw = (hi - lo) / max(count - 1, 1)
    power = 10.0 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1.0, 2.0, 5.0, 10.0) if m * power >= raw)
    first = math.floor(lo / step) * step
    # 12 decimals for ordinary ranges (unchanged); more when the step itself is below 1e-10
    decimals = max(12, 3 - int(math.floor(math.log10(step))))
    ticks, value = [], first
    while value <= hi + 0.5 * step and len(ticks) < 50:
        ticks.append(round(value, decimals))
        value += step
    return ticks


def format_tick_labels(ticks):
    """Labels for axis ticks: precision follows the tick spacing so distinct ticks never share a label.

    Plain decimals for ordinary magnitudes; scientific notation (with enough mantissa digits) only
    when the plain form would need more than 10 decimals or 15 integer digits.  No float noise,
    never '-0'.
    """
    ticks = [float(t) for t in ticks]
    if not ticks:
        return []
    gaps = [b - a for a, b in zip(ticks, ticks[1:]) if b - a > 0]
    if not gaps:
        return [('0' if t == 0 else f'{t:.6g}') for t in ticks]
    step = min(gaps)
    top = max(abs(t) for t in ticks)
    zero = step * 1e-6
    vals = [0.0 if abs(t) < zero else t for t in ticks]

    def clean(text):
        return '0' if float(text) == 0.0 else text

    decimals = max(0, math.ceil(-math.log10(step) - 1e-9))
    if decimals <= 10 and top < 1e15:
        while True:
            labels = [clean(f'{t:.{decimals}f}'.rstrip('0').rstrip('.') if decimals else f'{t:.0f}') for t in vals]
            if len(set(labels)) == len(labels) or decimals >= 12:
                return labels
            decimals += 1
    for mant in range(0, 18):
        labels = [clean(f'{t:.{mant}e}') for t in vals]
        if len(set(labels)) == len(labels) and all(abs(float(l) - t) <= 0.5 * step for l, t in zip(labels, vals)):
            return labels
    return [clean(f'{t:.17e}') for t in vals]


class RaoAxes(QWidget):
    """One RAO graph: FD lines (dark red), TD markers (blue crosses), labelled axes and grid."""

    LINE_COLORS = ('#8b0000', '#d1801f', '#3a9a3a', '#9a3a9a')
    MARKER_COLORS = ('#1f4fb5', '#0f8f8f', '#5a5a5a', '#b51f8f')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(150, 150)
        self._title, self._xlabel, self._ylabel, self._series = '', '', '', []

    def set_data(self, title, xlabel, ylabel, series):
        """``series``: rao_view.Series items (kind 'line' or 'marker')."""
        self._title, self._xlabel, self._ylabel, self._series = title, xlabel, ylabel, list(series)
        self.update()

    def series(self):
        return list(self._series)

    def title(self):
        return self._title

    def labels(self):
        return self._xlabel, self._ylabel

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#ffffff'))
        font = QFont(painter.font().family(), 8)
        painter.setFont(font)
        width, height = self.width(), self.height()
        metrics = QFontMetrics(font)
        left, right, top, bottom = 30 + metrics.horizontalAdvance('-00000.0'), 10, 10, 46
        bold = QFont(font)
        bold.setBold(True)
        lines = [item for item in self._series if item.kind == 'line']
        markers = [item for item in self._series if item.kind != 'line']
        legend_rows = self._legend_rows(lines + markers, metrics, QFontMetrics(bold).horizontalAdvance(self._title),
                                        width - right) if len(self._series) > 1 else []
        bottom += 14 * max(len(legend_rows) - 1, 0)
        x0, x1, y0, y1 = left, width - right, top, height - bottom
        painter.setPen(QColor('#202020'))
        painter.setFont(bold)
        painter.drawText(6, height - 6, self._title)
        painter.setFont(font)
        xs = [x for item in self._series for x in item.xs]
        ys = [y for item in self._series for y in item.ys]
        if not xs:
            painter.setPen(QPen(QColor('#d5dce5')))
            painter.drawRect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
            painter.setPen(QColor('#8592a3'))
            painter.drawText(QRectF(x0 + 4, y0, max(x1 - x0 - 8, 1), y1 - y0),
                             int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), 'no data for this selection')
            return
        painter.setPen(QPen(QColor('#000000')))
        painter.drawRect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        xlo, xhi = min(xs), max(xs)
        if xhi <= xlo:
            xlo, xhi = xlo - 0.5, xhi + 0.5
        ylo, yhi = min(min(ys), 0.0), max(ys)
        if yhi <= ylo:
            yhi = ylo + 1.0
        xt, yt = _nice_ticks(xlo, xhi), _nice_ticks(ylo, yhi)
        xlo, xhi = min(xlo, xt[0]), max(xhi, xt[-1])
        ylo, yhi = min(ylo, yt[0]), max(yhi, yt[-1])
        fx = lambda v: x0 + (v - xlo) / (xhi - xlo) * (x1 - x0)
        fy = lambda v: y1 - (v - ylo) / (yhi - ylo) * (y1 - y0)
        grid = QPen(QColor('#a0a0a0'), 1.0, Qt.PenStyle.DashLine)
        x_texts, y_texts = format_tick_labels(xt), format_tick_labels(yt)
        for v, xtext in zip(xt, x_texts):
            painter.setPen(grid)
            painter.drawLine(QPointF(fx(v), y0), QPointF(fx(v), y1))
            painter.setPen(QColor('#202020'))
            painter.drawText(QPointF(fx(v) - 10, y1 + 13), xtext)
        for v, text in zip(yt, y_texts):
            painter.setPen(grid)
            painter.drawLine(QPointF(x0, fy(v)), QPointF(x1, fy(v)))
            painter.setPen(QColor('#202020'))
            painter.drawText(QPointF(x0 - 4 - metrics.horizontalAdvance(text), fy(v) + 4), text)
        painter.drawText(QPointF((x0 + x1 - metrics.horizontalAdvance(self._xlabel)) / 2, y1 + 27), self._xlabel)
        painter.save()
        painter.translate(12, (y0 + y1 + metrics.horizontalAdvance(self._ylabel)) / 2)
        painter.rotate(-90)
        painter.drawText(0, 0, self._ylabel)
        painter.restore()
        for i, item in enumerate(lines):
            painter.setPen(QPen(QColor(self.LINE_COLORS[i % len(self.LINE_COLORS)]), 1.4))
            points = [QPointF(fx(x), fy(y)) for x, y in zip(item.xs, item.ys)]
            for j, (a, b) in enumerate(zip(points, points[1:]), start=1):
                if j not in item.breaks:
                    painter.drawLine(a, b)
            for j, point in enumerate(points):                 # a point with no line on either side stays visible
                if (j == 0 or j in item.breaks) and (j == len(points) - 1 or j + 1 in item.breaks):
                    painter.drawEllipse(point, 2.5, 2.5)
        for i, item in enumerate(markers):
            painter.setPen(QPen(QColor(self.MARKER_COLORS[i % len(self.MARKER_COLORS)]), 1.6))
            for x, y in zip(item.xs, item.ys):
                pnt = QPointF(fx(x), fy(y))
                painter.drawLine(pnt + QPointF(-4, -4), pnt + QPointF(4, 4))
                painter.drawLine(pnt + QPointF(-4, 4), pnt + QPointF(4, -4))
        # Legend in the bottom strip, right of the DOF title, wrapped upwards (never over the curves).
        for row_index, row in enumerate(legend_rows):
            legend_x = x1
            baseline = height - 6 - 14 * row_index
            for i, item, text in reversed(row):
                color = (self.LINE_COLORS[i % len(self.LINE_COLORS)] if item.kind == 'line'
                         else self.MARKER_COLORS[(i - len(lines)) % len(self.MARKER_COLORS)])
                legend_x -= metrics.horizontalAdvance(text) + 26
                painter.setPen(QPen(QColor(color), 1.6))
                if item.kind == 'line':
                    painter.drawLine(QPointF(legend_x, baseline - 4), QPointF(legend_x + 14, baseline - 4))
                else:
                    centre = QPointF(legend_x + 7, baseline - 4)
                    painter.drawLine(centre + QPointF(-3, -3), centre + QPointF(3, 3))
                    painter.drawLine(centre + QPointF(-3, 3), centre + QPointF(3, -3))
                painter.setPen(QColor('#202020'))
                painter.drawText(QPointF(legend_x + 18, baseline), text)

    @staticmethod
    def _legend_rows(items, metrics, title_width, right_edge):
        """Pack (index, item, text) into rows: the bottom row starts after the title, upper rows at the left.

        An entry wider than an empty row is elided to fit, so no legend text leaves the widget.
        """
        rows, row, used = [], [], 0.0
        for index, item in enumerate(items):
            capacity = right_edge - (6 + title_width + 12 if not rows else 6)
            needed = metrics.horizontalAdvance(item.label) + 26
            if row and used + needed > capacity:
                rows.append(row)
                row, used = [], 0.0
                capacity = right_edge - 6
            text = item.label
            if needed > capacity:
                text = metrics.elidedText(item.label, Qt.TextElideMode.ElideRight, max(int(capacity) - 26, 10))
                needed = metrics.horizontalAdvance(text) + 26
            row.append((index, item, text))
            used += needed
        if row:
            rows.append(row)
        return rows


class RaoGrid(QWidget):
    """3 rows x 2 columns of RAO graphs: translations left, rotations right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.axes = [[RaoAxes(), RaoAxes()] for _ in range(3)]
        for r, row in enumerate(self.axes):
            for c, axes in enumerate(row):
                layout.addWidget(axes, r, c)

    def show_series(self, grid, data, xlabel, ylabel_for):
        """``grid``: rao_view grid of DOF names (None = empty cell); ``data``: {dof: [Series]}."""
        for r, row in enumerate(grid):
            for c, dof in enumerate(row):
                axes = self.axes[r][c]
                if dof is None:
                    axes.set_data('', xlabel, '', [])
                    axes.setVisible(False)
                    continue
                axes.setVisible(True)
                axes.set_data(dof.capitalize(), xlabel, ylabel_for(dof), data.get(dof, []))

    def cell(self, dof):
        for row in self.axes:
            for axes in row:
                if axes.title().lower() == dof.lower():
                    return axes
        return None


class RaoPanel(QWidget):
    """Dock content; the window supplies ``_project_root``, ``_project`` and ``_dirty``."""

    results_loaded = Signal(str)
    reference_animate = Signal(dict)
    reference_stop = Signal()
    reference_changed = Signal(str)        # artifact hash of the newly shown reference comparison

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.process = None
        self.case = self.table = self.report = None
        self.case_path = None
        self._pending_case = self._pending_open = None
        self._after_prepare = None
        self._run_root = None
        self._snapshot_hash = None
        self._pending_l01 = None
        self._cancelled = False
        self._calculated_l01 = None
        self._process_log = None
        self._command = None
        self._directory = None
        layout = QVBoxLayout(self)
        self.register_button = QPushButton('Load RAO inputs…')
        self.table_button = QPushButton('Run RAO')
        self.run_button = QPushButton('Run TD campaign')
        self.open_button = QPushButton('Open results…')
        self.cancel_button = QPushButton('Cancel')
        self.reference_button = QPushButton('Open saved RAOs…')
        self.save_results_button = QPushButton('Save RAO results…')
        self.save_results_button.setEnabled(False)
        self.save_results_button.clicked.connect(self.save_calculated_results)
        self.reference_button.setToolTip('Open a saved RAO result file')
        self.reference_view = None
        self.table_button.setProperty('primary', True)
        self.table_button.setToolTip('Calculate frequency-domain RAOs and show the graphs')
        # Two columns keep the panel readable in a narrow context panel.
        buttons = QGridLayout()
        for i, b in enumerate((self.table_button, self.open_button, self.register_button, self.run_button,
                               self.cancel_button, self.reference_button, self.save_results_button)):
            buttons.addWidget(b, i // 2, i % 2)
        layout.addLayout(buttons)
        self.case_label = QLabel('Run RAO calculates the frequency-domain response. Load RAO inputs if needed.')
        self.case_label.setWordWrap(True)
        layout.addWidget(self.case_label)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        # Graphs: OrcaWave-style RAO grid; frequency (FD table), time (TD runs) or both.
        graphs_page = QWidget()
        graphs_page_layout = QVBoxLayout(graphs_page)
        graphs_page_layout.setContentsMargins(0, 0, 0, 0)
        # Without a case there is nothing to select: one clear card replaces the selector grid and empty plots.
        self.graphs_empty = QLabel('Press Run RAO to calculate and show the graphs. If RAO inputs are missing, select a specification first. Open results… displays a previous calculation.')
        self.graphs_empty.setObjectName('EmptyState')
        self.graphs_empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.graphs_empty.setWordWrap(True)
        graphs = QWidget()
        graphs_layout = QVBoxLayout(graphs)
        self.graphs_stack = QStackedLayout()
        self.graphs_stack.addWidget(self.graphs_empty)
        self.graphs_stack.addWidget(graphs)
        graphs_page_layout.addLayout(self.graphs_stack)
        controls = QGridLayout()
        self.owner = QComboBox()
        self.quantity = QComboBox()
        self.quantity.addItem('Displacement RAOs', 'displacement')
        self.quantity.addItem('Contribution forces', 'force')
        self.contribution = QComboBox()
        self.heading = QComboBox()
        self.amplitude = QComboBox()
        self.x_axis = QComboBox()
        self.x_axis.addItem('Period (s)', 'period')
        self.x_axis.addItem('Frequency (rad/s)', 'frequency')
        for i, (label, combo) in enumerate((('Body', self.owner), ('Graph type', self.quantity),
                                            ('Contribution', self.contribution), ('Wave heading (deg)', self.heading),
                                            ('Wave amplitude', self.amplitude), ('X axis', self.x_axis))):
            controls.addWidget(QLabel(label), i // 2 * 2, i % 2)
            controls.addWidget(combo, i // 2 * 2 + 1, i % 2)
            combo.setMinimumContentsLength(8)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        graphs_layout.addLayout(controls)
        options = QHBoxLayout()
        options.addWidget(QLabel('Data'))
        self.source_group, self.display_group = QButtonGroup(self), QButtonGroup(self)
        self.source_buttons = {}
        for key, text in (('frequency', 'Frequency'), ('time', 'Time'), ('compare', 'Compare')):
            button = QRadioButton(text)
            self.source_buttons[key] = button
            self.source_group.addButton(button)
            options.addWidget(button)
        options.addStretch(1)
        graphs_layout.addLayout(options)
        display = QHBoxLayout()
        display.addWidget(QLabel('Part'))
        self.display_buttons = {}
        for key, text in (('amplitude', 'Amplitude'), ('phase', 'Phase')):
            button = QRadioButton(text)
            self.display_buttons[key] = button
            self.display_group.addButton(button)
            display.addWidget(button)
        display.addStretch(1)
        self.display_buttons['amplitude'].setChecked(True)
        graphs_layout.addLayout(display)
        self.grid = RaoGrid()
        graphs_layout.addWidget(self.grid, 1)
        self.tabs.addTab(graphs_page, 'Graphs')
        # Details: one exact table entry, its contribution forces, and the report checks.
        details = QWidget()
        details_layout = QVBoxLayout(details)
        self.dof = QComboBox()
        self.point = QComboBox()        # one exact table entry: omega, heading, source, amplitude
        for label, combo in (('DOF', self.dof), ('Point', self.point)):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            row.addWidget(combo, 1)
            details_layout.addLayout(row)
        self.forces = QTableWidget(0, 4)
        self.forces.setHorizontalHeaderLabels(['contribution', '|F| per m', 'phase deg', 'mean power W'])
        details_layout.addWidget(self.forces, 1)
        self.checks = QTableWidget(0, 4)
        self.checks.setHorizontalHeaderLabels(['check', 'value', 'limit', 'passed'])
        details_layout.addWidget(self.checks, 1)
        self.tabs.addTab(details, 'Details')
        self.note = QLabel('RAO reporting is development evidence only (docs/RAO_REPORTING.md); unqualified.')
        self.note.setWordWrap(True)
        self.note.setProperty('role', 'hint')
        layout.addWidget(self.note)
        self.register_button.clicked.connect(lambda: self.register_case())
        self.table_button.clicked.connect(self.run_rao)
        self.run_button.clicked.connect(lambda: self.start('rao-run'))
        self.open_button.clicked.connect(self.open_results_dialog)
        self.cancel_button.clicked.connect(self.cancel)
        self.reference_button.clicked.connect(self.open_reference_dialog)
        self.dof.currentIndexChanged.connect(self.refresh)
        self.point.currentIndexChanged.connect(self.refresh)
        for combo in (self.owner, self.quantity, self.contribution, self.heading, self.amplitude, self.x_axis):
            combo.currentIndexChanged.connect(self.refresh_graphs)
        self.source_group.buttonToggled.connect(lambda *_: self.refresh_graphs())
        self.display_group.buttonToggled.connect(lambda *_: self.refresh_graphs())
        self._enable()

    @property
    def busy(self):
        return self.process is not None

    # ------------------------------------------------------------- processes
    def _root(self):
        if self._run_root is not None:
            from ..hashing import input_hash
            current = getattr(self.window, '_project', None)
            if current is not None and input_hash(current) == self._snapshot_hash:
                return self._run_root
        root = getattr(self.window, '_project_root', None)
        if root is None:
            raise RuntimeError('Save the project first: RAO artifacts live in <project>/rao/')
        if getattr(self.window, '_dirty', False):
            raise RuntimeError('Save the project first: the CLI works on the saved project inputs')
        return Path(root)

    def _enable(self):
        for b in (self.register_button, self.open_button, self.table_button):
            b.setEnabled(not self.busy)
        self.run_button.setEnabled(not self.busy and self.case_path is not None)
        self.save_results_button.setEnabled(not self.busy and self._calculated_l01 is not None)
        self.cancel_button.setEnabled(self.busy)

    def run_rao(self):
        """One action prepares missing inputs, calculates FD RAOs and opens the graphs."""
        if self.busy:
            return
        if getattr(self.window, '_project', None) is None:
            self.status.setText('Open or create a project before running RAOs.')
            return
        l01 = getattr(self.window, '_l01_rao_inputs', None)
        if l01 is not None:
            self._run_l01(l01)
            return
        problem = getattr(self.window, '_l01_rao_problem', None)
        if problem:
            self.status.setText(f'L01 RAO inputs unavailable: {problem}')
            return
        try:
            # Export a private execution snapshot, without adopting a project folder
            # or changing the user's dirty state. Save remains an explicit user action.
            from ..services import ApplicationService
            from ..hashing import input_hash
            root = Path(tempfile.mkdtemp(prefix='anymarine-rao-'))
            ApplicationService().save(self.window._project, root)
            self._run_root = root
            self._snapshot_hash = input_hash(self.window._project)
            from ..rao_case import read_case_artifact
            from ..hashing import input_hash
            case = read_case_artifact(self.case_path) if self.case_path is not None else self.case
            if case is not None and case.project_input_hash == input_hash(self.window._project) \
                    and self.case_path is not None:
                self.start('rao-table')
            elif case is not None:
                # Reuse declared settings, but bind a new artifact to the current saved inputs.
                # The existing case and results remain immutable historical evidence.
                spec = case.to_dict()
                for key in ('schema_version', 'project_input_hash', 'features', 'category', 'scope', 'created_utc'):
                    spec.pop(key, None)
                directory = root / 'rao' / 'inputs'
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / f'inputs-{_stamp()}.json'
                with path.open('x', encoding='utf-8') as stream:
                    json.dump(spec, stream, indent=2)
                self.register_case(path, after_prepare='rao-table')
            else:
                self.register_case(after_prepare='rao-table')
        except (OSError, ValueError, RuntimeError, ProjectError) as error:
            self.status.setText(f'RAO run refused: {error}')

    def _run_l01(self, inputs):
        from ..hashing import input_hash
        if input_hash(self.window._project) != inputs['project_input_hash']:
            self.status.setText('L01 inputs changed: reload the single-vessel example to use its bound coefficients.')
            return
        try:
            folder = Path(tempfile.mkdtemp(prefix='anymarine-l01-rao-'))
            snapshot = folder / 'inputs.json'
            snapshot.write_text(json.dumps(inputs, allow_nan=False), encoding='utf-8')
            self._pending_l01 = (folder / 'results.json', inputs['project_input_hash'], inputs['input_hash'])
            self._launch(['l01-rao', '--input', str(snapshot), '--out', str(folder / 'results.json')])
        except (OSError, ValueError) as error:
            self._pending_l01 = None
            self.status.setText(f'L01 RAO run refused: {error}')

    def save_calculated_results(self):
        if self._calculated_l01 is None or self.busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Save calculated RAO results', 'l01-rao.json', 'JSON (*.json)')
        if path:
            try:
                # Existing evidence is never silently overwritten.
                with Path(path).open('x', encoding='utf-8') as stream:
                    json.dump(self._calculated_l01, stream, indent=2, allow_nan=False)
                self.status.setText(f'RAO results saved: {path}')
            except (OSError, ValueError) as error:
                self.status.setText(f'Could not save RAO results: {error}')

    def register_case(self, spec_path=None, *, after_prepare=None):
        if self.busy:
            return
        try:
            root = self._root()
            if not spec_path:
                spec_path, _ = QFileDialog.getOpenFileName(self, 'Load RAO inputs (JSON specification)', str(root),
                                                           'JSON (*.json)')
            if not spec_path:
                return
            case_id = str(json.loads(Path(spec_path).read_text(encoding='utf-8'))['case_id'])
            if not case_id or not all(c in _CASE_ID_CHARACTERS for c in case_id) or case_id[0] in '.-':
                raise ValueError('case_id must use letters, digits, ".", "_" or "-" only')
            cases = (root / 'rao' / 'cases').resolve()
            target = (cases / f'{case_id}-{_stamp()}.json').resolve()
            if target.parent != cases:
                raise ValueError('case artifacts stay inside <project>/rao/cases')
            cases.mkdir(parents=True, exist_ok=True)
            self._pending_case = target
            self._after_prepare = after_prepare
            self._launch(['rao-prepare', '--project', str(root), '--spec', str(spec_path), '--out', str(target)])
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            self._after_prepare = None
            self.status.setText(f'RAO inputs refused: {error}')

    def start(self, command):
        if self.busy:
            return
        try:
            root = self._root()
            if self.case_path is None:
                raise RuntimeError('register or select an RAO case first')
            out = root / 'rao' / f"{'table' if command == 'rao-table' else 'run'}-{_stamp()}"
            self._pending_open = out
            self._launch([command, '--project', str(root), '--case', str(self.case_path), '--out-dir', str(out)])
        except (RuntimeError, OSError) as error:
            self.status.setText(f'{command} refused: {error}')

    def _launch(self, arguments):
        process = QProcess(self)
        process.setProgram(sys.executable)
        # -P: the working directory is not prepended to sys.path, so it cannot shadow the package.
        module = 'anymarine.l01_rao' if arguments[0] == 'l01-rao' else 'anymarine.cli'
        args = arguments[1:] if arguments[0] == 'l01-rao' else arguments
        process.setArguments(['-P', '-X', 'utf8', '-m', module, *args])
        environment = QProcessEnvironment.systemEnvironment()
        # The child must import exactly what this process imported (a source checkout
        # started through run_gui.py extends sys.path without PYTHONPATH).
        paths = [p for p in sys.path if p and os.path.isdir(p)]
        existing = environment.value('PYTHONPATH', '')
        environment.insert('PYTHONPATH', os.pathsep.join(paths + ([existing] if existing else [])))
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._output)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        self.process, self._command = process, arguments[0]
        self._cancelled = False
        self._process_log = (self._pending_l01[0].parent / 'worker.log' if self._pending_l01 else
                             self._run_root / f'{arguments[0]}-{_stamp()}.log' if self._run_root else None)
        self.status.setText(f'Running {arguments[0]} in a child process…')
        self._enable()
        process.start()

    def _output(self):
        if self.process is None:
            return
        text = bytes(self.process.readAllStandardOutput()).decode('utf-8', 'replace').strip()
        if text and self._process_log is not None:
            try:
                with self._process_log.open('a', encoding='utf-8') as stream:
                    stream.write(text + '\n')
            except OSError:
                pass
        if text:
            self.status.setText(text.splitlines()[-1])

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.process is not None:
            self.process = None
            self._pending_case = self._pending_open = None
            self._after_prepare = None
            self._pending_l01 = None
            self.status.setText(f'{self._command} could not start: {error.name}')
            self._enable()

    def _finished(self, code, status):
        if self.process is None:
            return
        command = self._command
        self._output()
        self.process = None
        ok = not self._cancelled and status == QProcess.ExitStatus.NormalExit and code in _SUCCESS.get(command, (0,))
        if ok and command == 'rao-prepare' and not (self._pending_case and self._pending_case.exists()):
            ok = False
        if not ok:
            self.status.setText(f'{command} failed (exit {code}, {status.name}); any evidence stays in its '
                                f'output directory. {self.status.text()}')
            self._pending_case = self._pending_open = None
            self._after_prepare = None
            self._pending_l01 = None
            self._enable()
            return
        if command == 'l01-rao':
            try:
                from ..reference_comparison import load
                from ..hashing import input_hash
                path, expected, run_hash = self._pending_l01
                data = load(path)
                details = data['sources'][0]['details']
                if details.get('project_input_hash') != expected or details.get('run_input_hash') != run_hash:
                    raise ValueError('calculated RAOs do not match the submitted inputs')
                if self.window._project is None or input_hash(self.window._project) != expected:
                    raise ValueError('project changed during calculation; results retained at '+str(path))
                self.show_reference(data)
                self.reference_view.display_buttons['amplitude'].setChecked(True)
                self._calculated_l01 = data
                self.window._reference_binding = (self.window._project, data['artifact_hash'])
                self.tabs.setTabText(self.tabs.indexOf(self.reference_view), 'RAO results')
                self.reference_view.banner.setText('Calculated frequency-domain RAOs from imported ANYhydro coefficients. Development, unqualified.')
                self.case_label.setText('L01 RAO calculation complete. Saving is optional.')
                self.status.setText('RAOs calculated and displayed. Save RAO results… keeps a copy.')
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.status.setText(f'Calculated RAOs refused: {error}')
            self._pending_l01 = None
        elif command == 'rao-prepare':
            self.case_path, self._pending_case = self._pending_case, None
            self.case_label.setText(f'RAO inputs ready: {self.case_path.name}')
            next_command, self._after_prepare = self._after_prepare, None
            if next_command is not None:
                self.start(next_command)
                return
        elif self._pending_open is not None:
            self.open_results(self._pending_open)
            self._pending_open = None
        self._enable()

    def cancel(self):
        """Kill the child without blocking the GUI thread; ``finished`` resets the dock."""
        if self.process is not None:
            self._after_prepare = None
            self._cancelled = True
            self.process.kill()
            self.status.setText('Cancelling; partial evidence stays in the output directory.')

    # --------------------------------------------------------------- results
    def open_results_dialog(self):
        start = str(getattr(self.window, '_project_root', '') or '')
        directory = QFileDialog.getExistingDirectory(self, 'Open RAO results directory', start)
        if directory:
            self.open_results(directory)

    def open_results(self, directory):
        try:
            case, table, report = load_results(directory)
        except RaoResultError as error:
            self.status.setText(str(error))
            return
        self.case, self.table, self.report, self._directory = case, table, report, Path(directory)
        self.case_path = self._directory / 'case.json'
        try:
            self.dof.blockSignals(True)
            self.point.blockSignals(True)
            self.dof.clear()
            self.dof.addItems(table['dof_keys'])
            self.point.clear()
            for e in table['entries']:
                amplitude = '' if e.get('amplitude') is None else f", a={e['amplitude']:g} m"
                self.point.addItem(f"omega={e['omega']:g}, heading={e['heading_degrees']:g}, {e['source']}{amplitude}")
            self.dof.blockSignals(False)
            self.point.blockSignals(False)
            self._fill_graph_controls()
            self.project_changed()
            self.refresh()
            self._fill_checks()
        except (KeyError, TypeError, ValueError, IndexError, ArithmeticError) as error:
            self._clear()
            self.status.setText(f'results could not be displayed: {error}')
            return
        self.results_loaded.emit(str(directory))
        self._enable()

    def open_reference_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open saved RAOs', '',
                                              'RAO results (*.json)')
        if path:
            self.open_reference(path)

    def open_reference(self, path) -> bool:
        """Load and show an ``anymarine_reference_comparison_v1`` file; False (with a status) if refused."""
        from ..reference_comparison import ReferenceComparisonError, load
        try:
            data = load(path)
        except ReferenceComparisonError as error:
            self.status.setText(f'reference comparison refused: {error}')
            return False
        self.show_reference(data)
        return True

    def show_reference(self, data) -> None:
        self._calculated_l01 = None
        from .reference_view import ReferenceComparisonView
        if self.reference_view is None:
            self.reference_view = ReferenceComparisonView()
            self.reference_view.animate_requested.connect(self.reference_animate.emit)
            self.reference_view.stop_requested.connect(self.reference_stop.emit)
            self.tabs.addTab(self.reference_view, 'Reference')
        self.reference_view.set_artifact(data)
        from .reference_view import BANNER
        calculated = len(data['sources']) == 1 and data['sources'][0]['program'] == 'ANYmarine'
        self.reference_view.banner.setText('Calculated frequency-domain RAOs. Development, unqualified.' if calculated else BANNER)
        self.tabs.setTabText(self.tabs.indexOf(self.reference_view), 'RAO results' if calculated else 'Reference')
        self.tabs.setCurrentWidget(self.reference_view)
        self.reference_changed.emit(data['artifact_hash'])
        self.status.setText(f"{'RAO results' if calculated else 'Reference comparison'}: {data['title']} (unqualified)")
        self._enable()

    def reset_results(self):
        """Start a new study with no previous curves or result selections."""
        self.reference_stop.emit()
        if self.reference_view is not None:
            self.tabs.removeTab(self.tabs.indexOf(self.reference_view))
            self.reference_view.deleteLater()
            self.reference_view = None
        self._calculated_l01 = None
        self.case_path = None
        self._clear()
        self.tabs.setCurrentIndex(0)
        self.status.clear()
        self._enable()

    def _clear(self):
        self.case = self.table = self.report = self._directory = None
        for combo in (self.dof, self.point):
            combo.blockSignals(True)
            combo.clear()
            combo.blockSignals(False)
        self._fill_graph_controls()
        self.forces.setRowCount(0)
        self.checks.setRowCount(0)
        self.case_label.setText('No RAO results shown.')

    def project_changed(self):
        """Recompute the detached label for the window's current project inputs."""
        if self._calculated_l01 is not None:
            from ..hashing import input_hash
            expected = self._calculated_l01['sources'][0]['details']['project_input_hash']
            current = getattr(self.window, '_project', None)
            if current is None or input_hash(current) != expected:
                self.case_label.setText('DETACHED: calculated L01 RAOs belong to previous project inputs.')
        if self.table is None:
            return
        current = getattr(self.window, '_project', None)
        detached = ''
        if current is None:
            detached = ' DETACHED: no project open.'
        else:
            from ..hashing import input_hash
            if input_hash(current) != self.table['project_input_hash']:
                detached = ' DETACHED: produced from different project inputs.'
        verdict = 'FD table only' if self.report is None else (
            f"category {self.report['category']}, verdict {self.report['verdict'].upper()}"
            + (f", demoted: {'; '.join(self.report['demoted'])}" if self.report.get('demoted') else ''))
        self.case_label.setText(f"Results {self._directory.name}: {verdict}.{detached}")

    def _entry(self):
        i = self.point.currentIndex()
        return None if self.table is None or i < 0 else self.table['entries'][i]

    def _graph_combos(self):
        return (self.owner, self.quantity, self.contribution, self.heading, self.amplitude, self.x_axis)

    def _fill_graph_controls(self):
        """Selectors from the open artifacts; a source without data is disabled, not hidden."""
        from .. import rao_view
        combos = self._graph_combos()
        for combo in combos:
            combo.blockSignals(True)
        for button in list(self.source_buttons.values()) + list(self.display_buttons.values()):
            button.blockSignals(True)
        info = rao_view.available(self.table, self.report)
        for combo, values, text in ((self.owner, info['owners'], rao_view.owner_label),
                                    (self.contribution, info['contributions'], str),
                                    (self.heading, info['headings'], lambda v: f'{v:g}')):
            combo.clear()
            for v in values:
                combo.addItem(text(v), v)
        self.amplitude.clear()
        self.amplitude.addItem('All', None)
        for a in info['amplitudes']:
            self.amplitude.addItem(rao_view.amplitude_label(a), a)
        self.source_buttons['frequency'].setEnabled(info['has_frequency'])
        self.source_buttons['time'].setEnabled(info['has_time'])
        self.source_buttons['compare'].setEnabled(info['has_frequency'] and info['has_time'])
        preferred = 'compare' if info['has_frequency'] and info['has_time'] else (
            'time' if info['has_time'] else 'frequency')
        self.source_buttons[preferred].setChecked(True)
        self.contribution.setEnabled(self.quantity.currentData() == 'force')
        for combo in combos:
            combo.blockSignals(False)
        for button in list(self.source_buttons.values()) + list(self.display_buttons.values()):
            button.blockSignals(False)
        self.refresh_graphs()

    def graph_selection(self):
        source = next((k for k, b in self.source_buttons.items() if b.isChecked()), 'frequency')
        display = next((k for k, b in self.display_buttons.items() if b.isChecked()), 'amplitude')
        return dict(owner=self.owner.currentData(), heading=self.heading.currentData(),
                    quantity=self.quantity.currentData(), contribution=self.contribution.currentData(),
                    source=source, display=display, x_axis=self.x_axis.currentData(),
                    amplitude=self.amplitude.currentData())

    def refresh_graphs(self):
        from .. import rao_view
        self.contribution.setEnabled(self.quantity.currentData() == 'force')
        self.graphs_stack.setCurrentIndex(0 if self.table is None else 1)
        selection = self.graph_selection()
        if self.table is None or selection['owner'] is None or selection['heading'] is None or (
                selection['quantity'] == 'force' and selection['contribution'] is None):
            self.grid.show_series(rao_view.GRID, {}, '', lambda dof: '')
            return
        try:
            data = rao_view.series(self.table, self.report, **selection)
        except (KeyError, TypeError, ValueError, IndexError, ArithmeticError) as error:
            self.status.setText(f'graphs could not be drawn: {error}')
            self.grid.show_series(rao_view.GRID, {}, '', lambda dof: '')
            return
        xlabel = 'Period (s)' if selection['x_axis'] == 'period' else 'Frequency (rad/s)'
        kind = 'Amplitude' if selection['display'] == 'amplitude' else 'Phase'
        self.grid.show_series(rao_view.grid_for(selection['owner'], self.table['dof_keys']), data, xlabel,
                              lambda dof: f"{kind} ({rao_view.unit(dof, selection['quantity'], selection['display'])})")

    def refresh(self):
        entry = self._entry()
        if entry is None or self.dof.currentIndex() < 0:
            return
        self._fill_forces(entry, self.dof.currentIndex())

    def _fill_forces(self, entry, k):
        rows = sorted(entry['forces'].items())
        self.forces.setRowCount(len(rows))
        for i, (cid, values) in enumerate(rows):
            z = complex(*values[k])
            for j, text in enumerate((cid, f'{abs(z):.4g}', f'{math.degrees(math.atan2(z.imag, z.real)):.1f}',
                                      f"{entry['power_fd'].get(cid, 0.0):.4g}")):
                self.forces.setItem(i, j, QTableWidgetItem(text))

    def _fill_checks(self):
        checks = [] if self.report is None else self.report['checks']
        self.checks.setRowCount(len(checks))
        for i, c in enumerate(checks):
            for j, text in enumerate((c['name'], f"{c['value']:.4g}", f"{c['limit']:.4g}", 'yes' if c['passed'] else 'NO')):
                item = QTableWidgetItem(text)
                if not c['passed']:
                    item.setForeground(QColor('#c0392b'))
                self.checks.setItem(i, j, item)


def _stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
