"""Native refined-lid L01 band adapter, binding and load/solve route; synthetic fixtures only (no Orcina data)."""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from anymarine import l01_native_adapter as adapter
from anymarine.l01_rao import _hash, load_inputs, solve
from anymarine.reference_comparison import DOFS, artifact_hash, load, motion_rao, series, write, ReferenceComparisonError
from test_reference_comparison import _write_extract

ROOT = Path(__file__).resolve().parents[1]
OMEGA = np.array([0.8, 1.2, 1.6])          # T = 7.85, 5.24, 3.93 s: the last lies below the synthetic OrcaWave 4-8 s


def _audit(omega=OMEGA, **override):
    audit = dict(status='passed', full_band_passed=True, new_BEM_solves=0, errors=[], missing_indices=[],
                 unrun_indices=[], profile_hash='p' * 64, acceptance='synthetic',
                 request=dict(recipe=adapter.RECIPE, heading=0.0, water_depth=100.0, rho=1025.0, gravity=9.81,
                              source_quadrature='Gauss-Legendre 2'),
                 frequencies=[dict(omega=float(w), passed=True, receipt_passed=True, cache_roundtrip=True) for w in omega])
    audit.update(override)
    return audit


@pytest.fixture
def band(tmp_path):
    extract = tmp_path / 'extract'
    _write_extract(extract, [4.0, 8.0], [0.0, 90.0])
    path = extract / 'orcawave_reference.json'
    ref = json.loads(path.read_text())
    for key, diagonal in [('inertia_matrix_si', 2.), ('restoring_matrix_si', 10.),
                          ('external_damping_si', .3), ('external_stiffness_si', 1.)]:
        ref['body'][key] = (diagonal * np.eye(6)).tolist()
    ref['body']['name'] = 'L01 default vessel'
    ref['body']['external_damping_origin'] = ref['body']['external_stiffness_origin'] = 'Body origin'
    ref['layout'] = dict(dofs=list(DOFS))
    ref['environment'] = dict(water_depth_m=400., water_density_kg_m3=1025., g_m_s2=9.80665)
    path.write_text(json.dumps(ref))
    out = tmp_path / 'native'
    out.mkdir()
    n = len(OMEGA)
    raw = tmp_path / 'coherent-raw.npz'
    off = np.ones((6, 6)) - np.eye(6)                   # frequency-dependent, coupled A, B and F
    a = np.array([(.5 + .1 * i) * np.eye(6) + .02 * (i + 1) * off for i in range(n)])
    b = np.array([(.2 + .05 * i) * np.eye(6) + .01 * (i + 1) * off for i in range(n)])
    f = np.array([(3. + 2.j) * np.arange(1, 7) * (1 + .3 * i) + .1j * i * np.arange(6) for i in range(n)])
    np.savez(raw, component_index=np.arange(n), omega=OMEGA, A=a, B=b, F=f,
             pressure_radiation=np.zeros((n, 6, 4), complex), pressure_incident_diffraction=np.zeros((n, 4), complex))
    audit = tmp_path / 'AUDIT.json'
    audit.write_text(json.dumps(_audit()))
    return dict(tmp=tmp_path, extract=extract, extraction=path, out=out, raw=raw, audit=audit)


def _build(band):
    out = band['out']
    summary = adapter.convert_coefficients(band['raw'], band['audit'], out / 'c.npz', expected_panels=4, expected_raw_sha256=_raw_sha(band))
    adapter.rao_source(out / 'c.npz', band['extraction'], band['audit'], summary, out / 'raos.npz')
    subprocess.run([sys.executable, str(ROOT / 'tools' / 'reference_comparison.py'), '--orcawave', str(band['extract']),
                    '--source', str(out / 'raos.npz'), '--native-grid', '--title', 'T',
                    '--out', str(out / 'reference_comparison.json')], check=True, cwd=ROOT)
    binding = adapter.write_binding(coefficients_path=out / 'c.npz', extraction_path=band['extraction'],
                                    reference_path=out / 'reference_comparison.json', audit_path=band['audit'],
                                    summary=summary)
    return summary, binding


def test_coefficient_npz_layout(band):
    summary = adapter.convert_coefficients(band['raw'], band['audit'], band['out'] / 'c.npz', expected_panels=4, expected_raw_sha256=_raw_sha(band))
    with np.load(band['out'] / 'c.npz', allow_pickle=False) as c:
        assert c['A'].shape == (3, 6, 6) and c['F'].shape == (1, 3, 6) and list(c['headings_deg']) == [0.0]
        assert list(c['dofs']) == list(DOFS) and np.array_equal(c['omegas'], OMEGA)
    assert summary['frequencies'] == 3 and summary['panels'] == 4


@pytest.mark.parametrize('override, message', [
    (dict(status='failed'), 'did not pass'), (dict(new_BEM_solves=1), 'new BEM solves'),
    (dict(errors=['x']), 'errors'), (dict(frequencies=[]), 'failed its audit'),
    (dict(request=dict(_audit()['request'], recipe='other')), 'recipe'),
    (dict(request=dict(_audit()['request'], heading=90.0)), 'heading 0'),
])
def test_unsound_audit_refused(band, override, message):
    band['audit'].write_text(json.dumps(_audit(**override)))
    with pytest.raises(ValueError, match=message):
        adapter.convert_coefficients(band['raw'], band['audit'], band['out'] / 'c.npz', expected_panels=4, expected_raw_sha256=_raw_sha(band))
    assert not (band['out'] / 'c.npz').exists()


def test_frequency_or_panel_mismatch_refused(band):
    band['audit'].write_text(json.dumps(_audit(omega=OMEGA + 0.01)))
    with pytest.raises(ValueError, match='differ from the audited'):
        adapter.convert_coefficients(band['raw'], band['audit'], band['out'] / 'c.npz', expected_panels=4, expected_raw_sha256=_raw_sha(band))
    band['audit'].write_text(json.dumps(_audit()))
    with pytest.raises(ValueError, match='hull panels'):
        adapter.convert_coefficients(band['raw'], band['audit'], band['out'] / 'c.npz', expected_panels=2988, expected_raw_sha256=_raw_sha(band))


def test_head_sea_artifact_flags_interpolated_orcawave(band):
    _build(band)
    data = load(band['out'] / 'reference_comparison.json')
    assert data['headings_deg'] == [0.0] and len(data['periods_s']) == 3
    assert data['environment'] == {'water_depth_m': 100.0}
    orca, hydro = data['sources']
    assert orca['valid_periods'] == [False, True, True]            # periods ascend: 3.93 s is below the 4-8 s run
    assert orca['details']['interpolated'] is True and 'valid_periods' not in hydro
    assert hydro['label'] == adapter.SOURCE_LABEL and hydro['details']['recipe'] == adapter.RECIPE
    assert hydro['details']['hull_panels'] == 4 and hydro['details']['water_depth_m'] == 100.0
    assert hydro['details']['new_bem_solves'] == 0 and 'Gauss-Legendre 2' in hydro['details']['quadrature']
    # the masked period is neither plotted nor animated for OrcaWave, but is for ANYhydro
    plotted = series(data, heading=0.0)['heave']
    assert len(plotted[0].xs) == 2 and len(plotted[1].xs) == 3
    bad = data['periods_s'][0]
    with pytest.raises(ReferenceComparisonError):
        motion_rao(data, source=0, heading=0.0, period=bad)
    assert len(motion_rao(data, source=1, heading=0.0, period=bad)) == 6


def test_three_level_hash_binding_and_fresh_solve_agree(band):
    _, binding_path = _build(band)
    out = band['out']
    data = load_inputs(out / 'reference_comparison.json', band['extraction'], out / 'c.npz', 'a' * 64)
    reference = load(out / 'reference_comparison.json')
    binding = json.loads(binding_path.read_text())
    # 1: artifact_hash, bound by the binding   2: binding sha256 in the run provenance   3: run input_hash
    assert artifact_hash(reference) == reference['artifact_hash'] == binding['reference_artifact_hash']
    assert data['provenance']['coefficient_binding_sha256'] == hashlib.sha256(binding_path.read_bytes()).hexdigest()
    assert binding['coefficient_sha256'] == hashlib.sha256((out / 'c.npz').read_bytes()).hexdigest()
    assert data['input_hash'] == _hash({k: v for k, v in data.items() if k != 'input_hash'})
    result = solve(data)
    assert result['sources'][0]['details']['run_input_hash'] == data['input_hash']
    assert result['sources'][0]['details']['recipe'] == adapter.RECIPE
    assert result['sources'][0]['details']['new_bem_solves'] == 0
    np.testing.assert_allclose(np.array(result['sources'][0]['raos']), np.array(reference['sources'][1]['raos']),
                               rtol=0, atol=1e-13)
    # independent per-frequency solve, matched by frequency (not by position): catches reordering errors
    with np.load(band['raw']) as raw:
        a, b, f = raw['A'], raw['B'], raw['F']
    got = np.array(result['sources'][0]['raos'])[0]
    got = got[..., 0] + 1j * got[..., 1]
    for t, row in zip(result['periods_s'], got):
        w = 2 * np.pi / t
        i = int(np.argmin(abs(OMEGA - w)))
        assert abs(OMEGA[i] - w) < 1e-12
        z = 11. * np.eye(6) - w**2 * (2. * np.eye(6) + a[i]) - 1j * w * (b[i] + .3 * np.eye(6))
        np.testing.assert_allclose(row, np.linalg.solve(z, f[i]), rtol=1e-12)


@pytest.mark.parametrize('mutate', [
    lambda b: b.__setitem__('recipe', 'other'), lambda b: b.__setitem__('audit_status', 'failed'),
    lambda b: b.__setitem__('new_bem_solves', 1), lambda b: b.__setitem__('request_hash', 'short'),
    lambda b: b['environment'].__setitem__('water_depth_m', 400.0),
    lambda b: b.__setitem__('coefficient_sha256', '0' * 64),
    lambda b: b.__setitem__('reference_artifact_hash', '0' * 64),
    lambda b: b.__setitem__('extraction_sha256', '0' * 64),
])
def test_native_binding_tampering_refused(band, mutate):
    _, binding_path = _build(band)
    binding = json.loads(binding_path.read_text())
    mutate(binding)
    binding_path.write_text(json.dumps(binding))
    with pytest.raises(ValueError, match='binding mismatch'):
        load_inputs(band['out'] / 'reference_comparison.json', band['extraction'], band['out'] / 'c.npz', 'a' * 64)


def test_tampered_run_snapshot_or_artifact_refused(band):
    _build(band)
    out = band['out']
    data = load_inputs(out / 'reference_comparison.json', band['extraction'], out / 'c.npz', 'a' * 64)
    corrupt = copy.deepcopy(data)
    corrupt['added_mass'][0][0][0] += 1
    with pytest.raises(ValueError, match='hash mismatch'):
        solve(corrupt)
    reference = json.loads((out / 'reference_comparison.json').read_text())
    reference['sources'][1]['raos'][0][0][0][0] += 1
    (out / 'reference_comparison.json').write_text(json.dumps(reference))
    with pytest.raises(ReferenceComparisonError, match='hash'):
        load_inputs(out / 'reference_comparison.json', band['extraction'], out / 'c.npz', 'a' * 64)


def test_native_binding_refused_on_a_multi_heading_reference(band):
    # a native-grid binding must not be accepted for an artifact that is not head-sea only
    _, binding_path = _build(band)
    out = band['out']
    reference = load(out / 'reference_comparison.json')
    for source in reference['sources']:
        source['raos'] = source['raos'] * 2
    reference['headings_deg'] = [0.0, 90.0]
    reference['artifact_hash'] = artifact_hash(reference)
    write(reference, out / 'other.json')
    binding = json.loads(binding_path.read_text())
    binding['reference_artifact_hash'] = reference['artifact_hash']
    binding_path.write_text(json.dumps(binding))
    with pytest.raises(ValueError, match='binding mismatch'):
        load_inputs(out / 'other.json', band['extraction'], out / 'c.npz', 'a' * 64)


def _raw_sha(band):
    return hashlib.sha256(band['raw'].read_bytes()).hexdigest()


def test_audit_is_bound_to_the_raw_coefficients(band):
    pin = _raw_sha(band)
    summary = adapter.convert_coefficients(band['raw'], band['audit'], band['out'] / 'c.npz', expected_panels=4,
                                           expected_raw_sha256=pin)
    assert summary['raw_sha256'] == pin
    other = band['tmp'] / 'other-raw.npz'                         # other A/B/F on the very same grid
    with np.load(band['raw']) as raw:
        data = {k: raw[k] for k in raw.files}
    data['A'] = data['A'] * 1.01
    np.savez(other, **data)
    with pytest.raises(ValueError, match='raw'):
        adapter.convert_coefficients(other, band['audit'], band['out'] / 'd.npz', expected_panels=4,
                                     expected_raw_sha256=pin)
    assert not (band['out'] / 'd.npz').exists()


def _prepared(band):
    out = band['out']
    summary = adapter.convert_coefficients(band['raw'], band['audit'], out / 'c.npz', expected_panels=4,
                                           expected_raw_sha256=_raw_sha(band))
    adapter.rao_source(out / 'c.npz', band['extraction'], band['audit'], summary, out / 'raos.npz')
    subprocess.run([sys.executable, str(ROOT / 'tools' / 'reference_comparison.py'), '--orcawave', str(band['extract']),
                    '--source', str(out / 'raos.npz'), '--native-grid', '--title', 'T',
                    '--out', str(out / 'reference_comparison.json')], check=True, cwd=ROOT)
    return summary


def _bind(band, summary):
    out = band['out']
    return adapter.write_binding(coefficients_path=out / 'c.npz', extraction_path=band['extraction'],
                                 reference_path=out / 'reference_comparison.json', audit_path=band['audit'],
                                 summary=summary)


def test_binding_accepts_unchanged_preparation_and_records_the_raw_hash(band):
    summary = _prepared(band)
    binding = json.loads(_bind(band, summary).read_text())
    assert binding['raw_sha256'] == _raw_sha(band)


@pytest.mark.parametrize('change', ['coefficients', 'restoring', 'damping', 'reference_rao'])
def test_binding_refuses_inputs_changed_between_preparation_steps(band, change):
    summary = _prepared(band)
    out = band['out']
    if change == 'coefficients':
        with np.load(out / 'c.npz') as c:
            data = {k: c[k] for k in c.files}
        data['B'] = data['B'] * 1.01
        (out / 'c.npz').unlink()
        np.savez(out / 'c.npz', **data)
    elif change in ('restoring', 'damping'):
        ref = json.loads(band['extraction'].read_text())
        ref['body']['restoring_matrix_si' if change == 'restoring' else 'external_damping_si'][2][2] += 1.0
        band['extraction'].write_text(json.dumps(ref))
    else:                                                          # a self-consistent artifact with other RAOs
        data = json.loads((out / 'reference_comparison.json').read_text())
        data['sources'][1]['raos'][0][1][2][0] += 0.01
        data['artifact_hash'] = artifact_hash(data)
        (out / 'reference_comparison.json').write_text(json.dumps(data))
    with pytest.raises(ValueError, match='changed|differ|identity'):
        _bind(band, summary)
    assert not (out / 'c.binding.json').exists()


@pytest.mark.parametrize('text', ['[]', '"x"', 'null', '3'])
def test_adapter_json_inputs_that_are_not_objects_are_typed_refusals(tmp_path, text):
    path = tmp_path / 'x.json'
    path.write_text(text)
    with pytest.raises(ValueError):
        adapter.read_audit(path)
    with pytest.raises(ValueError):
        adapter.compute_raos(tmp_path / 'absent.npz', path)


@pytest.mark.parametrize('frequencies', [[1], 'x', {'a': 1}])
def test_adapter_audit_frequencies_must_be_a_list_of_objects(tmp_path, frequencies):
    path = tmp_path / 'audit.json'
    audit = _audit()
    audit['frequencies'] = frequencies
    path.write_text(json.dumps(audit))
    with pytest.raises(ValueError):
        adapter.read_audit(path)


def test_solve_refuses_a_non_object_run_input():
    from anymarine.l01_rao import solve
    for bad in ([], 'x', None, 3):
        with pytest.raises(ValueError):
            solve(bad)
