"""Fresh L01 FD response from local retained coefficients, without a saved project.

The BEM coefficients are imported, not recomputed. All six response components are
solved anew with the declared body-origin matrices and exp(-i omega t) convention.
Licensed inputs stay local and are never packaged with the application.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path

import numpy as np

from .linear_fd import continuous_reference
from .reference_comparison import (DOFS, artifact_hash, as_object, finite_array, finite_number,
                                   json_object, load, validate)


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode('utf-8')).hexdigest()


def _array(value, shape, name, *, complex_pairs=False):
    try:
        a = np.asarray(value, dtype=float)
    except (TypeError, ValueError) as error:
        raise ValueError(f'{name}: not a numeric array') from error
    if complex_pairs:
        if a.shape != (*shape, 2):
            raise ValueError(f'{name}: invalid complex array shape')
        a = a[..., 0] + 1j * a[..., 1]
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError(f'{name}: invalid shape or non-finite values')
    return a


NATIVE_GRID = 'native_anyhydro_head_sea'
NATIVE_RECIPE = 'native_direct_owner_gf_6rad_1diff_internal_lid_v1'


def _check_native_binding(binding, comparison):
    """Typed refusal unless the binding records the audited, solve-free native band for this reference."""
    env = binding.get('environment')
    if (binding.get('recipe') != NATIVE_RECIPE or binding.get('audit_status') != 'passed'
            or type(binding.get('new_bem_solves')) is not int or binding['new_bem_solves'] != 0 or not isinstance(env, dict)
            or env.get('water_depth_m') != comparison.get('environment', {}).get('water_depth_m')
            or not all(isinstance(binding.get(key), str) and len(binding[key]) == 64
                       for key in ('request_hash', 'audit_sha256'))
            or comparison['headings_deg'] != [0.0]):
        raise ValueError('L01 coefficient binding mismatch: native band recipe, audit, solves, depth or heading')


def _extraction(raw_bytes):
    """Parse and schema-check the local mass extraction; every defect is a typed ValueError."""
    raw = json_object(raw_bytes, 'L01 mass extraction')
    body = as_object(raw.get('body'), 'L01 mass extraction body')
    layout = as_object(raw.get('layout'), 'L01 mass extraction layout')
    as_object(raw.get('environment'), 'L01 mass extraction environment')
    if not isinstance(layout.get('dofs'), list):
        raise ValueError('L01 mass extraction layout lacks a dofs list')
    missing = [k for k in ('mass_kg', 'centre_of_mass_m', 'inertia_matrix_si', 'restoring_matrix_si',
                           'external_damping_si', 'external_stiffness_si', 'external_damping_origin',
                           'external_stiffness_origin') if k not in body]
    if missing:
        raise ValueError(f'L01 mass extraction body lacks {missing}')
    # Convert once; downstream code uses only these checked values (strings, bools, inf and nan are refused).
    mass = finite_number(body['mass_kg'], 'L01 mass extraction mass_kg')
    if mass <= 0:
        raise ValueError('L01 mass extraction mass_kg must be positive')
    vessel = dict(mass_kg=mass, centre_of_mass_m=finite_array(body['centre_of_mass_m'], (3,), 'L01 mass extraction centre_of_mass_m'))
    for key in ('inertia_matrix_si', 'restoring_matrix_si', 'external_damping_si', 'external_stiffness_si'):
        vessel[key] = finite_array(body[key], (6, 6), f'L01 mass extraction {key}')
    return raw, vessel


def load_inputs(reference_path, extraction_path, coefficients_path, project_hash):
    """Bind the explicitly prepared local L01 data; never infer coefficients from mesh."""
    comparison = load(reference_path)
    raw_bytes = Path(extraction_path).read_bytes()
    raw, vessel = _extraction(raw_bytes)
    body, expected = raw['body'], comparison['body']
    if (expected['name'].strip().casefold() != 'l01 default vessel'
            or vessel['mass_kg'] != float(expected['mass_kg'])
            or not np.allclose(vessel['centre_of_mass_m'], expected['centre_of_mass_m'], rtol=0, atol=1e-12)):
        raise ValueError('L01 coefficient mass/CG does not match the loaded reference vessel')
    if body['external_damping_origin'] != 'Body origin' or body['external_stiffness_origin'] != 'Body origin':
        raise ValueError('L01 external matrices must be about the body origin')
    periods = np.asarray(comparison['periods_s'], dtype=float)
    headings = comparison['headings_deg']
    coefficient_bytes = Path(coefficients_path).read_bytes()
    # Retained NPZ files have no embedded vessel/frame/convention metadata. A
    # separately prepared binding must identify these exact bytes and sources;
    # matching frequency grids alone never establishes compatibility.
    binding_bytes = Path(coefficients_path).with_suffix('.binding.json').read_bytes()
    binding = json_object(binding_bytes, 'L01 coefficient binding')
    environment = raw['environment']
    native = binding.get('grid') == NATIVE_GRID
    if native:
        # Native ANYhydro band on its own (head-sea) grid: the extraction supplies the vessel only, and the
        # environment is the one the coefficients were computed in, which must be the reference's depth.
        environment = binding.get('environment')
        _check_native_binding(binding, comparison)
        if list(raw['layout']['dofs']) != list(DOFS):
            raise ValueError('L01 reference DOF order mismatch')
    elif (list(raw['layout']['dofs']) != list(DOFS)
            or raw['periods_s'] != comparison['periods_s'] or raw['headings_deg'] != headings):
        raise ValueError('L01 reference DOF order or frequency/heading grid mismatch')
    required = dict(schema='anymarine_l01_coefficient_binding_v1',
                    coefficient_sha256=hashlib.sha256(coefficient_bytes).hexdigest(),
                    extraction_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    reference_artifact_hash=comparison['artifact_hash'],
                    phasor='exp(-i omega t)', rotation_center_m=[0., 0., 0.],
                    environment=environment, amplitude_basis='unit incident wave amplitude',
                    dofs=list(DOFS), coefficient_program='ANYhydro / Capytaine')
    if any(binding.get(key) != value for key, value in required.items()):
        raise ValueError('L01 coefficient binding mismatch: vessel, environment, frame or phasor identity differs')
    with np.load(io.BytesIO(coefficient_bytes), allow_pickle=False) as coefficients:
        order = np.argsort(2 * np.pi / periods)
        if (not np.allclose(coefficients['omegas'], (2 * np.pi / periods)[order], rtol=1e-12, atol=1e-12)
                or list(coefficients['headings_deg']) != headings
                or [str(d).split('::')[-1] for d in coefficients['dofs']] != list(DOFS)):
            raise ValueError('L01 ANYhydro coefficients have a different grid or DOF order')
        back = np.argsort(order)
        a = coefficients['A'][back]
        b = coefficients['B'][back]
        f = coefficients['F'][:, back, :]
    n, h = len(periods), len(headings)
    # Complex NPZ data are converted to explicit JSON pairs for the child snapshot.
    if a.shape != (n, 6, 6) or b.shape != a.shape or f.shape != (h, n, 6):
        raise ValueError('L01 coefficient shapes must cover the full six-DOF grid')
    if not all(np.isfinite(x).all() for x in (a, b, f)):
        raise ValueError('L01 coefficients contain non-finite values')
    matrices = {key: vessel[key] for key in
                ('inertia_matrix_si', 'restoring_matrix_si', 'external_damping_si', 'external_stiffness_si')}
    data = dict(project_input_hash=project_hash, comparison=comparison, matrices=matrices,
                added_mass=a.tolist(), radiation_damping=b.tolist(),
                excitation=np.stack((f.real, f.imag), axis=-1).tolist(),
                provenance=dict(coefficients_sha256=hashlib.sha256(coefficient_bytes).hexdigest(),
                                body_extraction_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                                coefficient_binding_sha256=hashlib.sha256(binding_bytes).hexdigest(),
                                environment=environment, rotation_center_m=[0., 0., 0.],
                                coefficient_file=Path(coefficients_path).name,
                                method='Retained ANYhydro / Capytaine BEM coefficients; fresh ANYmarine FD response'))
    if native:
        data['provenance'].update({key: binding[key] for key in (
            'grid', 'recipe', 'request_hash', 'audit_sha256', 'audit_status', 'new_bem_solves',
            'source_quadrature', 'hull_panels')})
        data['provenance']['method'] = ('Retained native ANYhydro refined-lid BEM coefficients (head sea); '
                                        'fresh ANYmarine FD response')
    data['input_hash'] = _hash(data)
    return data


def solve(data):
    """Recompute the response; stored reference curves stay out of run results."""
    as_object(data, 'L01 run input')
    unsigned = {k: v for k, v in data.items() if k != 'input_hash'}
    if data['input_hash'] != _hash(unsigned):
        raise ValueError('L01 run input hash mismatch')
    comparison = copy.deepcopy(data['comparison'])
    validate(comparison)
    periods, headings = comparison['periods_s'], comparison['headings_deg']
    n, h = len(periods), len(headings)
    if n * h > 10000:
        raise ValueError('L01 response grid exceeds 10000 samples')
    matrices = data['matrices']
    m, k, c, ke = (_array(matrices[key], (6, 6), key) for key in
                   ('inertia_matrix_si', 'restoring_matrix_si', 'external_damping_si', 'external_stiffness_si'))
    a = _array(data['added_mass'], (n, 6, 6), 'added mass')
    b = _array(data['radiation_damping'], (n, 6, 6), 'radiation damping')
    forces = _array(data['excitation'], (h, n, 6), 'excitation', complex_pairs=True)
    response = np.empty((h, n, 6), dtype=complex)
    residuals = []
    for j, period in enumerate(periods):
        omega = 2 * np.pi / period
        z = k + ke - omega**2 * (m + a[j]) - 1j * omega * (b[j] + c)
        for i in range(h):
            q = continuous_reference(m, a[j], b[j], c, k + ke, omega, forces[i, j])
            if not np.isfinite(q).all():
                raise ValueError('L01 response is non-finite')
            response[i, j] = q
            scale = np.linalg.norm(z) * np.linalg.norm(q) + np.linalg.norm(forces[i, j])
            residuals.append(float(np.linalg.norm(z @ q - forces[i, j]) / max(scale, np.finfo(float).tiny)))
    source = dict(label='ANYmarine — calculated RAOs', program='ANYmarine', version='0.1.0',
                  method='Frequency-domain response solve from imported ANYhydro coefficients',
                  details={**data['provenance'], 'project_input_hash': data['project_input_hash'],
                           'run_input_hash': data['input_hash'], 'maximum_relative_residual': max(residuals),
                           'convention': 'x = Re{X exp(-i omega t)}, body origin'},
                  raos=np.stack((response.real, response.imag), axis=-1).tolist())
    comparison['sources'] = [source]
    comparison['title'] = 'L01 — calculated RAOs'
    comparison['notes'] = ['Fresh FD response from retained local coefficients; no new BEM solve. Development, unqualified.']
    comparison['artifact_hash'] = artifact_hash(comparison)
    validate(comparison)
    return comparison


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    result = solve(json_object(Path(args.input).read_bytes(), 'L01 run input'))
    with Path(args.out).open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    print(f"Calculated {len(result['periods_s']) * len(result['headings_deg'])} six-DOF RAO samples", flush=True)


if __name__ == '__main__':
    main()
