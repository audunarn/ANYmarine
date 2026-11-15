"""Synthetic coefficient regressions for the direct, unsaved L01 response route."""
import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from anymarine.l01_rao import load_inputs, solve, _hash
from anymarine.reference_comparison import artifact_hash, write, DOFS
from test_reference_comparison import synthetic
from conftest import requires_qt


@pytest.fixture
def inputs(tmp_path):
    data = synthetic(periods=(4., 8.), headings=(0., 90.))
    data['body']['name'] = 'L01 default vessel'
    data['artifact_hash'] = artifact_hash(data)
    reference = tmp_path / 'reference.json'
    write(data, reference)
    body = copy.deepcopy(data['body'])
    for key, diagonal in [('inertia_matrix_si', 2.), ('restoring_matrix_si', 10.),
                          ('external_damping_si', .3), ('external_stiffness_si', 1.)]:
        body[key] = (diagonal * np.eye(6)).tolist()
    body['external_damping_origin'] = body['external_stiffness_origin'] = 'Body origin'
    raw = dict(body=body, periods_s=data['periods_s'], headings_deg=data['headings_deg'],
               layout=dict(dofs=list(DOFS)), environment=dict(water_depth_m=400., water_density_kg_m3=1025., g_m_s2=9.80665))
    extraction = tmp_path / 'mass.json'
    extraction.write_text(json.dumps(raw))
    coefficients = tmp_path / 'coefficients.npz'
    omega = np.sort(2 * np.pi / np.array(data['periods_s']))
    np.savez(coefficients, omegas=omega, headings_deg=data['headings_deg'], dofs=list(DOFS),
             A=np.tile(.5 * np.eye(6), (2, 1, 1)), B=np.tile(.2 * np.eye(6), (2, 1, 1)),
             F=np.ones((2, 2, 6), dtype=complex) * (3. + 2.j))
    binding = dict(schema='anymarine_l01_coefficient_binding_v1',
                   coefficient_sha256=hashlib.sha256(coefficients.read_bytes()).hexdigest(),
                   extraction_sha256=hashlib.sha256(extraction.read_bytes()).hexdigest(),
                   reference_artifact_hash=data['artifact_hash'], phasor='exp(-i omega t)',
                   rotation_center_m=[0., 0., 0.], environment=raw['environment'],
                   amplitude_basis='unit incident wave amplitude', dofs=list(DOFS),
                   coefficient_program='ANYhydro / Capytaine')
    coefficients.with_suffix('.binding.json').write_text(json.dumps(binding))
    return load_inputs(reference, extraction, coefficients, 'a' * 64)


def test_fresh_response_matches_analytic_impedance(inputs):
    result = solve(inputs)
    computed = np.array(result['sources'][0]['raos'])
    computed = computed[..., 0] + 1j * computed[..., 1]
    omega = 2 * np.pi / np.array(result['periods_s'])
    expected = (3. + 2.j) / (11. - omega**2 * 2.5 - 1j * omega * .5)
    np.testing.assert_allclose(computed, np.broadcast_to(expected[None, :, None], computed.shape), rtol=1e-13)
    assert len(result['sources']) == 1
    assert inputs['comparison']['sources'][0]['program'] != 'ANYmarine'
    assert 'comparison' not in result['title'].lower()
    assert len(result['notes']) == 1
    assert result['sources'][0]['details']['maximum_relative_residual'] < 1e-14


def test_corrupt_snapshot_refused(inputs):
    inputs['added_mass'][0][0][0] += 1
    with pytest.raises(ValueError, match='hash mismatch'):
        solve(inputs)


@pytest.mark.parametrize('field', ['coefficient_sha256', 'phasor', 'rotation_center_m', 'environment', 'reference_artifact_hash'])
def test_wrong_coefficient_binding_refused(inputs, tmp_path, field):
    path = tmp_path / 'coefficients.binding.json'
    binding = json.loads(path.read_text())
    binding[field] = 'incompatible'
    path.write_text(json.dumps(binding))
    with pytest.raises(ValueError, match='binding mismatch'):
        load_inputs(tmp_path / 'reference.json', tmp_path / 'mass.json', tmp_path / 'coefficients.npz', 'a' * 64)


def test_singular_solve_is_not_completed(inputs):
    for name in inputs['matrices']:
        inputs['matrices'][name] = np.zeros((6, 6)).tolist()
    inputs['added_mass'] = np.zeros((2, 6, 6)).tolist()
    inputs['radiation_damping'] = np.zeros((2, 6, 6)).tolist()
    inputs['input_hash'] = _hash({k: v for k, v in inputs.items() if k != 'input_hash'})
    with pytest.raises(np.linalg.LinAlgError):
        solve(inputs)


@requires_qt
def test_loading_single_l01_clears_previous_comparison_and_results(inputs, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow
    app = QApplication.instance() or QApplication([])
    reference = tmp_path / 'study.json'
    write(inputs['comparison'], reference)
    w = MainWindow(viewer_backend='software')
    monkeypatch.setattr(w, '_confirm_discard', lambda: True)
    monkeypatch.setattr(w, '_l01_reference_candidates', lambda: [reference])
    monkeypatch.setattr(w, '_l01_native_dir', lambda: None)          # hermetic: never the local licensed folder
    monkeypatch.setattr(w, '_remember_l01_reference', lambda *args: None)
    monkeypatch.setattr('anymarine.study_examples.l01_mass_properties', lambda *args: None)
    monkeypatch.setattr('anymarine.l01_rao.load_inputs', lambda *args: inputs)
    monkeypatch.setattr(w._rao, '_launch', lambda *args: pytest.fail('loading launched a calculation'))
    try:
        w._rao.show_reference(inputs['comparison'])
        w._rao._calculated_l01 = solve(inputs)
        w.load_l01_study_example()
        assert w._rao.reference_view is None and w._rao._calculated_l01 is None
        assert w._rao.table is None and w._rao.case_path is None
        assert w._rao.graphs_stack.currentWidget() is w._rao.graphs_empty
        assert w._reference_binding is None
        assert not w._rao.save_results_button.isEnabled()
        assert w._rao.table_button.isEnabled() and w._mode == 'rao'
        assert w._project_root is None and w._dirty
    finally:
        w._dirty = False
        w.close()
        app.processEvents()


@requires_qt
@pytest.mark.parametrize('outcome', ['success', 'cancel', 'change'])
def test_unsaved_l01_run_uses_loaded_inputs_and_displays_results(inputs, monkeypatch, tmp_path, outcome):
    from PySide6.QtWidgets import QApplication, QFileDialog
    from anymarine.qtapp.mainwindow import MainWindow
    from anymarine.study_examples import l01_study
    from anymarine.hashing import input_hash
    from test_rao_panel_qt import wait
    app = QApplication.instance() or QApplication([])
    inputs['comparison']['sources'][0]['mean_drift'] = [dict(
        label='Synthetic drift', method='test fixture', values=np.zeros((2, 2, 3)).tolist())]
    inputs['comparison']['artifact_hash'] = artifact_hash(inputs['comparison'])
    reference = tmp_path / 'study.json'
    write(inputs['comparison'], reference)
    w = MainWindow(viewer_backend='software')
    w._set_project(l01_study(reference).project)
    w._project_root = None
    w._dirty = True
    inputs['project_input_hash'] = input_hash(w._project)
    inputs['input_hash'] = _hash({k: v for k, v in inputs.items() if k != 'input_hash'})
    w._l01_rao_inputs = inputs
    w._rao.show_reference(inputs['comparison'])
    w._rao.reference_view.display_buttons['drift'].setChecked(True)
    def forbidden(*args): pytest.fail('Run opened a save/input dialog')
    monkeypatch.setattr(w, '_save_project', forbidden)
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', forbidden)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', forbidden)
    try:
        w._set_mode('rao')
        w._toolbar_run.trigger()
        if outcome == 'cancel':
            w._rao.cancel()
        elif outcome == 'change':
            w._mark_edited(w._project.with_edits(settings=w._project.settings.with_edits(duration=2.)))
        wait(app, w._rao, seconds=20)
        assert w._project_root is None and w._dirty
        result = w._rao._calculated_l01
        if outcome != 'success':
            assert result is None and not w._rao.save_results_button.isEnabled()
            if outcome == 'change':
                assert 'project changed' in w._rao.status.text()
            return
        assert result is not None, w._rao.status.text()
        assert w._rao.save_results_button.isEnabled()
        assert w._rao.reference_view.data['sources'][0]['program'] == 'ANYmarine'
        assert len(w._rao.reference_view.data['sources']) == 1
        assert 'Calculated frequency-domain' in w._rao.reference_view.banner.text()
        assert w._rao.reference_view.display_buttons['amplitude'].isChecked()
        # Saving is an independent action after results exist.
        target = tmp_path / 'saved-results.json'
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(target), ''))
        w._rao.save_results_button.click()
        from anymarine.reference_comparison import load
        assert load(target) == result
        assert w._project_root is None and w._dirty
    finally:
        if w._rao.busy:
            w._rao.cancel()
            wait(app, w._rao, seconds=5)
        w._dirty = False
        w.close()


NON_OBJECTS = ['[]', '"text"', '3.5', 'null', 'true']


def _load(tmp_path):
    return load_inputs(tmp_path / 'reference.json', tmp_path / 'mass.json', tmp_path / 'coefficients.npz', 'a' * 64)


@pytest.mark.parametrize('text', NON_OBJECTS)
@pytest.mark.parametrize('name', ['coefficients.binding.json', 'mass.json', 'reference.json'])
def test_every_l01_json_loader_refuses_non_objects_with_a_typed_error(inputs, tmp_path, name, text):
    (tmp_path / name).write_text(text)
    with pytest.raises(ValueError):                      # ValueError family only: never AttributeError/TypeError
        _load(tmp_path)


@pytest.mark.parametrize('mutate', [
    lambda r: r.update(body=[]), lambda r: r.update(body='x'), lambda r: r.pop('body'),
    lambda r: r.update(layout=None), lambda r: r.update(layout={}), lambda r: r['layout'].update(dofs=3),
    lambda r: r.update(environment=[]), lambda r: r['body'].update(mass_kg=None),
    lambda r: r['body'].update(centre_of_mass_m=None), lambda r: r['body'].update(inertia_matrix_si='x'),
    lambda r: r['body'].update(restoring_matrix_si={})])
def test_extraction_schema_violations_are_typed_refusals(inputs, tmp_path, mutate):
    path = tmp_path / 'mass.json'
    raw = json.loads(path.read_text())
    mutate(raw)
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        _load(tmp_path)


@pytest.mark.parametrize('field,value', [('environment', []), ('environment', 'x'), ('dofs', 3), ('rotation_center_m', None)])
def test_binding_field_type_violations_are_typed_refusals(inputs, tmp_path, field, value):
    path = tmp_path / 'coefficients.binding.json'
    binding = json.loads(path.read_text())
    binding[field] = value
    path.write_text(json.dumps(binding))
    with pytest.raises(ValueError):
        _load(tmp_path)


def _edit_extraction(tmp_path, mutate):
    path = tmp_path / 'mass.json'
    raw = json.loads(path.read_text())
    mutate(raw['body'])
    path.write_text(json.dumps(raw))


BAD_NUMBERS = [
    lambda b: b.update(centre_of_mass_m=[str(v) for v in b['centre_of_mass_m']]),   # numeric strings
    lambda b: b.update(centre_of_mass_m=[False, False, -0.5]),              # bool equals 0.0 numerically
    lambda b: b.update(centre_of_mass_m=[1., 0.]), lambda b: b.update(centre_of_mass_m=[1., 0., -1., 0.]),
    lambda b: b.update(centre_of_mass_m=[[1.], [0.], [-1.]]),
    lambda b: b.update(centre_of_mass_m=[1., 0., 1e999]),                   # inf via overflow
    lambda b: b.update(mass_kg=str(b['mass_kg'])), lambda b: b.update(mass_kg=True), lambda b: b.update(mass_kg=0),
    lambda b: b.update(mass_kg=-5.), lambda b: b.update(mass_kg=1e999), lambda b: b.update(mass_kg=[1000.]),
    lambda b: b.update(inertia_matrix_si=[['1'] * 6] * 6), lambda b: b.update(restoring_matrix_si=[[True] * 6] * 6),
    lambda b: b.update(external_damping_si=[[1e999] * 6] * 6), lambda b: b.update(external_stiffness_si=[1.] * 6)]


@pytest.mark.parametrize('mutate', BAD_NUMBERS)
def test_extraction_numeric_fields_are_strict_and_typed(inputs, tmp_path, mutate):
    _edit_extraction(tmp_path, mutate)
    with pytest.raises(ValueError):
        _load(tmp_path)


def test_native_binding_counts_must_be_integers_not_bools():
    from anymarine.l01_rao import _check_native_binding, NATIVE_RECIPE
    comparison = dict(environment=dict(water_depth_m=100.), headings_deg=[0.0])
    good = dict(recipe=NATIVE_RECIPE, audit_status='passed', new_bem_solves=0, environment=dict(water_depth_m=100.),
                request_hash='a' * 64, audit_sha256='b' * 64)
    _check_native_binding(good, comparison)
    for bad in (False, 0.0, '0'):
        with pytest.raises(ValueError):
            _check_native_binding(dict(good, new_bem_solves=bad), comparison)
