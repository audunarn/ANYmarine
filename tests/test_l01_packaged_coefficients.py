"""The packaged ANYhydro-only L01 refined-lid coefficients and binding; no OrcaWave data, no local evidence folder."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from anymarine.reference_comparison import DOFS

FOLDER = Path(__file__).resolve().parents[1] / 'src' / 'anymarine' / 'examples' / 'l01-refined-lid'
COEFFICIENTS = FOLDER / 'l01_refined_lid_coefficients.npz'
BINDING = FOLDER / 'l01_refined_lid_coefficients.binding.json'
# Pinned identities of the packaged files and of the audited raw band they were converted from.
COEFFICIENT_SHA256 = 'bb217a67af787088f3f4d3981cc878cc25e3e0f338b5a2eda8e8b469bb555c54'
RAW_SHA256 = '9efce1307d85fbf2950040391e96ba035af15f35a3308120c8cfa78dfa473906'
HEX64 = set('0123456789abcdef')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_binding_names_the_packaged_coefficients_and_the_audited_recipe():
    binding = json.loads(BINDING.read_text(encoding='utf-8'))
    assert _sha(COEFFICIENTS) == COEFFICIENT_SHA256 == binding['coefficient_sha256']
    assert binding['schema'] == 'anymarine_l01_coefficient_binding_v1' and binding['grid'] == 'native_anyhydro_head_sea'
    assert binding['recipe'] == 'native_direct_owner_gf_6rad_1diff_internal_lid_v1'
    assert binding['audit_status'] == 'passed' and binding['new_bem_solves'] == 0
    assert binding['hull_panels'] == 2988 and binding['source_quadrature'] == 'Gauss-Legendre 2'
    assert binding['environment']['water_depth_m'] == 100.0 and binding['phasor'] == 'exp(-i omega t)'
    assert binding['raw_sha256'] == RAW_SHA256
    for key in ('request_hash', 'audit_sha256', 'extraction_sha256', 'reference_artifact_hash', 'raw_sha256'):
        assert len(binding[key]) == 64 and set(binding[key]) <= HEX64, key


def test_packaged_coefficient_layout_is_the_head_sea_six_dof_band():
    with np.load(COEFFICIENTS, allow_pickle=False) as c:
        omega, a, b, f = c['omegas'], c['A'], c['B'], c['F']
        assert list(c['headings_deg']) == [0.0] and list(c['dofs']) == list(DOFS)
    assert omega.shape == (32,) and np.all(np.diff(omega) > 0) and 0.56 < omega[0] < omega[-1] < 3.11
    assert a.shape == b.shape == (32, 6, 6) and f.shape == (1, 32, 6) and f.dtype.kind == 'c'
    assert all(np.isfinite(x).all() for x in (a, b, f))
    # radiation damping passes the audit's passivity gate: no eigenvalue of its symmetric part below -1e-9 relative
    for k in range(32):
        sym = 0.5 * (b[k] + b[k].T)
        assert np.linalg.eigvalsh(sym).min() >= -1e-9 * np.abs(sym).max()


def test_packaging_ships_the_coefficients_but_no_licensed_files():
    names = {p.name for p in FOLDER.iterdir()}
    assert {'l01_refined_lid_coefficients.npz', 'l01_refined_lid_coefficients.binding.json'} <= names
    assert not {'reference_comparison.json', 'orcawave_reference.json'} & names
    assert sum(p.stat().st_size for p in FOLDER.iterdir()) < 100_000
    pyproject = (FOLDER.parents[3] / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'examples/l01-refined-lid/*.npz' in pyproject and 'examples/l01-refined-lid/*.json' in pyproject
