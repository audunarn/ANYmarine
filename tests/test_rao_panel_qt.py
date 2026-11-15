"""RAO slice 9: Qt dock drives the headless CLI in child processes and shows verified results."""
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from conftest import requires_qt, requires_solver
from anymarine.services import ApplicationService
from test_rao_report import oscillator_with_cylinder, spec


def wait(app, panel, seconds=180):
    deadline = time.monotonic() + seconds
    while panel.process is not None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert panel.process is None, 'child process did not finish'


@pytest.fixture
def window(tmp_path):
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'project'
    ApplicationService(root).save(oscillator_with_cylinder())
    (tmp_path / 'spec.json').write_text(json.dumps(spec()), encoding='utf-8')
    w = MainWindow(viewer_backend='software')
    w.load_project(str(root))
    yield app, w, root, tmp_path
    if w._rao.busy:
        w._rao.cancel()
    w._dirty = False
    w.close()
    app.processEvents()


@requires_qt
@requires_solver
def test_run_rao_prepares_calculates_and_displays(window, monkeypatch):
    from anymarine.native_inputs import NativeMechanicalInputs
    from anymarine.qtapp import rao_panel
    from anymarine.rao_report import _hash
    app, w, root, tmp_path = window
    panel = w._rao
    assert panel.table_button.isEnabled() and panel.table_button.text() == 'Run RAO'
    monkeypatch.setattr(rao_panel.QFileDialog, 'getOpenFileName',
                        lambda *a: (str(tmp_path / 'spec.json'), ''))
    panel.table_button.click()
    wait(app, panel)
    root = panel._run_root
    assert panel.case_path is not None and panel.case_path.exists(), panel.status.text()
    assert list((root / 'rao' / 'cases').glob('*.json'))
    assert panel.table is not None and panel.report is None, panel.status.text()
    assert 'FD table only' in panel.case_label.text() and 'DETACHED' not in panel.case_label.text()
    surge = panel.grid.cell('surge').series()
    assert surge and all(x.kind == 'line' for x in surge) and panel.forces.rowCount() >= 3
    assert not panel.source_buttons['time'].isEnabled() and panel.source_buttons['frequency'].isChecked()
    assert panel.point.count() == 1 and 'omega=1' in panel.point.currentText()
    out = next((root / 'rao').glob('table-*'))
    # tampered table, or a table re-hashed but no longer bound to its case: refused
    bad = tmp_path / 'bad'
    shutil.copytree(out, bad)
    data = json.loads((out / 'rao_table.json').read_text(encoding='utf-8'))
    data['entries'][0]['rao'][0][0] += 1.0
    (bad / 'rao_table.json').write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(rao_panel.RaoResultError, match='hash'):
        rao_panel.load_results(bad)
    data['table_hash'] = _hash(data)
    data['case_hash'] = 'f' * 64
    data['table_hash'] = _hash(data)
    (bad / 'rao_table.json').write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(rao_panel.RaoResultError, match='bound'):
        rao_panel.load_results(bad)
    (bad / 'case.json').unlink()
    with pytest.raises(rao_panel.RaoResultError, match='case artifact'):
        rao_panel.load_results(bad)
    # an edit makes the open results DETACHED without reopening them
    data = w._project.native_inputs.to_dict()
    data['links'][0]['stiffness'][0][0] = 11.0
    w._mark_edited(w._project.with_edits(native_inputs=NativeMechanicalInputs.from_dict(data)))
    assert 'DETACHED' in panel.case_label.text()
    panel.register_case(str(tmp_path / 'spec.json'))                     # unsaved edits: refused
    assert 'Save the project first' in panel.status.text() and not panel.busy


@requires_qt
def test_run_rao_cancelled_input_dialog_does_not_launch(window, monkeypatch):
    from anymarine.qtapp import rao_panel
    app, w, root, tmp_path = window
    monkeypatch.setattr(rao_panel.QFileDialog, 'getOpenFileName', lambda *a: ('', ''))
    monkeypatch.setattr(w._rao, '_launch', lambda *a: pytest.fail('cancelled input dialog launched a process'))
    w._rao.run_rao()
    assert not w._rao.busy and w._rao._after_prepare is None


@requires_qt
def test_run_rao_snapshots_unsaved_inputs_without_save_prompt(window, monkeypatch):
    from anymarine.qtapp import rao_panel
    app, w, root, tmp_path = window
    w._project_root = None
    w._dirty = True
    monkeypatch.setattr(w, '_save_project', lambda: pytest.fail('Run requested Save'))
    monkeypatch.setattr(rao_panel.QFileDialog, 'getOpenFileName', lambda *a: ('', ''))
    w._rao.run_rao()
    assert w._project_root is None and w._dirty
    assert (w._rao._run_root / 'project.json').exists()


@requires_qt
def test_snapshot_failure_does_not_launch_or_adopt_partial_inputs(window, monkeypatch):
    from anymarine.persistence import ProjectSaveError
    app, w, root, tmp_path = window
    def fail(*args):
        raise ProjectSaveError('snapshot write failed')
    monkeypatch.setattr(ApplicationService, 'save', fail)
    monkeypatch.setattr(w._rao, '_launch', lambda *a: pytest.fail('failed snapshot launched a process'))
    w._rao.run_rao()
    assert 'snapshot write failed' in w._rao.status.text()
    assert w._rao._run_root is None and w._project_root == root


@requires_qt
@pytest.mark.parametrize('outcome', ['failure', 'cancel', 'start_failure', 'success'])
def test_prepare_chains_only_on_success(window, monkeypatch, outcome):
    from PySide6.QtCore import QProcess
    app, w, root, tmp_path = window
    panel = w._rao
    class Child:
        def readAllStandardOutput(self): return b''
        def kill(self): pass
    panel.process, panel._command = Child(), 'rao-prepare'
    panel._pending_case = tmp_path / 'case.json'
    panel._pending_case.write_text('{}')
    panel._after_prepare = 'rao-table'
    started = []
    monkeypatch.setattr(panel, 'start', started.append)
    if outcome == 'start_failure':
        panel._error(QProcess.ProcessError.FailedToStart)
    else:
        if outcome == 'cancel':
            panel.cancel()
        panel._finished(2 if outcome == 'failure' else 0, QProcess.ExitStatus.NormalExit)
    assert started == (['rao-table'] if outcome == 'success' else [])
    assert panel._after_prepare is None and not panel.busy


@requires_qt
def test_toolbar_runs_rao_in_rao_workspace(window, monkeypatch):
    app, w, root, tmp_path = window
    calls = []
    monkeypatch.setattr(w._rao, 'run_rao', lambda: calls.append('rao'))
    monkeypatch.setattr(w, '_run_linear_job', lambda: calls.append('linear'))
    w._set_mode('rao')
    assert w._toolbar_run.text() == 'Run RAO'
    w._toolbar_run.trigger()
    w._set_mode('model')
    w._toolbar_run.trigger()
    assert calls == ['rao', 'linear']


@requires_qt
def test_run_rao_rebinds_declared_settings_from_unsaved_edits(window, monkeypatch):
    from anymarine.rao_case import prepare_rao_case, write_case_artifact
    from anymarine.hashing import input_hash
    app, w, root, tmp_path = window
    settings = spec(radiation_source='none')
    features = dict(potential_flow=False, any_drag=False, current=False, links=True,
                    mooring=False, mooring_taut=None, contact_branch_risk=False,
                    small_motion=True, linearization_audited=True)
    case = prepare_rao_case(settings, project_input_hash='a' * 64, features=features)
    target = tmp_path / 'old-case.json'
    write_case_artifact(case, target)
    w._rao.case_path = target
    w._dirty = True
    calls = []
    monkeypatch.setattr(w, '_save_project', lambda: pytest.fail('Run requested Save'))
    monkeypatch.setattr(w._rao, '_launch', calls.append)
    w._rao.run_rao()
    assert w._dirty and len(calls) == 1
    command = calls[0]
    assert command[0] == 'rao-prepare' and w._rao._after_prepare == 'rao-table'
    copied = json.loads(Path(command[command.index('--spec') + 1]).read_text())
    assert copied == settings and target.exists()
    assert case.project_input_hash != input_hash(w._project)


def test_report_hash_binds_its_table():
    from anymarine.rao_report import _hash
    report = dict(artifact='anymarine_rao_report', case_hash='c' * 64, table_hash='a' * 64, verdict='pass')
    report['report_hash'] = _hash(report)
    moved = dict(report, table_hash='b' * 64)
    assert _hash(moved) != report['report_hash']


@requires_qt
def test_child_environment_start_failure_and_exit_codes(window):
    import anymarine
    from PySide6.QtCore import QProcess
    app, w, root, tmp_path = window
    panel = w._rao
    package_root = str(Path(anymarine.__file__).resolve().parents[1])
    panel._launch(['rao-prepare', '--help'])
    env = panel.process.processEnvironment().value('PYTHONPATH')
    assert any(os.path.normcase(os.path.abspath(p)) == os.path.normcase(package_root) for p in env.split(os.pathsep))
    wait(app, panel)
    # a failed start does not leave the dock busy
    executable = sys.executable
    try:
        sys.executable = str(tmp_path / 'missing-python.exe')
        panel._launch(['rao-prepare', '--help'])
        deadline = time.monotonic() + 10
        while panel.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.02)
    finally:
        sys.executable = executable
    assert not panel.busy and 'could not start' in panel.status.text()
    # rao-run: 0 pass, 3 nogo are outcomes; 2 is an argparse usage error. Registration
    # without its file fails.
    class Finished:                                       # stands in for a child that already exited
        def readAllStandardOutput(self):
            return b'usage: error'
    panel._command, panel.process, panel._pending_case = 'rao-prepare', Finished(), tmp_path / 'never.json'
    panel._finished(2, QProcess.ExitStatus.NormalExit)
    assert panel.case_path is None and 'failed' in panel.status.text()


def test_incomplete_report_is_refused(tmp_path):
    from anymarine.qtapp import rao_panel
    from anymarine.rao_report import _hash
    from test_rao_review_fixes import case, table, BASE
    c = case()
    t = table(c, BASE)
    t.update(artifact='anymarine_rao_table', project_input_hash=c.project_input_hash)
    t['table_hash'] = _hash(t)
    (tmp_path / 'case.json').write_text(json.dumps(dict(case=c.to_dict(), case_hash=c.case_hash)), encoding='utf-8')
    (tmp_path / 'rao_table.json').write_text(json.dumps(t), encoding='utf-8')
    report = dict(artifact='anymarine_rao_report', case_hash=c.case_hash, table_hash=t['table_hash'],
                  category=c.category, checks=[], runs=[], verdict='pass')
    report['report_hash'] = _hash(report)
    (tmp_path / 'rao_report.json').write_text(json.dumps(report), encoding='utf-8')
    with pytest.raises(rao_panel.RaoResultError, match='case grid'):
        rao_panel.load_results(tmp_path)


@requires_qt
def test_rao_run_exit_codes(window):
    from PySide6.QtCore import QProcess
    app, w, root, tmp_path = window
    panel = w._rao

    class Finished:
        def readAllStandardOutput(self):
            return b''
    opened = []
    panel.open_results = lambda directory: opened.append(directory)
    for code, accepted in ((3, True), (0, True), (2, False), (1, False)):
        opened.clear()
        panel._command, panel.process, panel._pending_open = 'rao-run', Finished(), tmp_path / f'out-{code}'
        panel._finished(code, QProcess.ExitStatus.NormalExit)
        assert bool(opened) is accepted, code
    panel._command, panel.process, panel._pending_open = 'rao-run', Finished(), tmp_path / 'crash'
    panel._finished(0, QProcess.ExitStatus.CrashExit)
    assert not opened or opened[-1] != tmp_path / 'crash'


@requires_qt
def test_rao_graph_grid_sources_units_and_layout(tmp_path):
    """3 x 2 OrcaWave-style grid: translations left, rotations right; sources by availability."""
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.rao_panel import RaoPanel
    from test_rao_view import TABLE, REPORT
    app = QApplication.instance() or QApplication([])
    panel = RaoPanel(SimpleNamespace(_project_root=None, _project=None, _dirty=False))
    panel.resize(900, 900)
    panel.table, panel.report = TABLE, None
    panel._fill_graph_controls()
    titles = [[axes.title() for axes in row] for row in panel.grid.axes]
    assert titles == [['Surge', 'Roll'], ['Sway', 'Pitch'], ['Heave', 'Yaw']]
    assert panel.grid.cell('roll').labels() == ('Period (s)', 'Amplitude (deg/m)')
    assert not panel.source_buttons['time'].isEnabled() and not panel.source_buttons['compare'].isEnabled()
    panel.report = REPORT
    panel._fill_graph_controls()
    assert panel.source_buttons['compare'].isChecked()
    assert [x.kind for x in panel.grid.cell('heave').series()] == ['line', 'marker', 'marker']
    panel.source_buttons['time'].setChecked(True)
    assert all(x.kind == 'marker' for x in panel.grid.cell('heave').series())
    panel.source_buttons['compare'].setChecked(True)
    panel.quantity.setCurrentIndex(panel.quantity.findData('force'))
    panel.contribution.setCurrentIndex(panel.contribution.findData('potential_flow'))
    assert panel.contribution.isEnabled() and panel.grid.cell('yaw').labels()[1] == 'Amplitude (kN.m/m)'
    panel.quantity.setCurrentIndex(panel.quantity.findData('displacement'))
    panel.x_axis.setCurrentIndex(panel.x_axis.findData('frequency'))
    panel.display_buttons['phase'].setChecked(True)
    assert panel.grid.cell('surge').labels() == ('Frequency (rad/s)', 'Phase (deg)')
    panel.display_buttons['amplitude'].setChecked(True)
    panel.x_axis.setCurrentIndex(panel.x_axis.findData('period'))
    panel.show()
    app.processEvents()
    image = panel.grab()
    assert not image.isNull()
    image.save(str(tmp_path / 'rao-grid.png'))
    out = os.environ.get('ANYMARINE_RAO_GRID_PNG')
    if out:
        image.save(out)
    panel.owner.setCurrentIndex(panel.owner.findData(('node0', 'node')))
    assert [[a.isVisible() for a in row] for row in panel.grid.axes] == [[True, False]] * 3
    panel.close()
