"""Adapter: retained native ANYhydro refined-lid L01 band -> ANYmarine L01 coefficient inputs; Qt-free.

The 32-frequency, heading-0 coefficients of recipe ``native_direct_owner_gf_6rad_1diff_internal_lid_v1``
(``coherent-raw.npz`` plus its ``AUDIT.json``) are converted, never recomputed: no BEM solve happens here.
Three steps, because the reference artifact embeds the RAOs and the binding embeds the artifact hash:

1. :func:`convert_coefficients` - coefficient NPZ (``omegas``, ``headings_deg``, ``dofs``, ``A``, ``B``, ``F``).
2. :func:`rao_source` - the ANYhydro RAO source NPZ for ``tools/reference_comparison.py`` (same linear solve as
   :func:`anymarine.l01_rao.solve`, so the two agree to round-off).
3. :func:`write_binding` - the ``anymarine_l01_coefficient_binding_v1`` sidecar, after the reference artifact exists.

Licensed or evidence inputs stay outside the repository; every output is written beside the reference artifact.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .linear_fd import continuous_reference
from .reference_comparison import DOFS, as_object, finite_array, json_object, load

RECIPE = 'native_direct_owner_gf_6rad_1diff_internal_lid_v1'
GRID = 'native_anyhydro_head_sea'
SCHEMA = 'anymarine_l01_coefficient_binding_v1'
SOURCE_LABEL = 'ANYhydro refined lid'


def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_hash(data) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode('utf-8')).hexdigest()


def read_audit(path) -> dict:
    """The AUDIT.json, refused unless it is the passed, solve-free, full-band audit of the expected recipe."""
    audit = json_object(Path(path).read_bytes(), 'refined-lid audit')
    request = as_object(audit.get('request', {}), 'refined-lid audit request')
    problems = []
    if audit.get('status') != 'passed' or audit.get('full_band_passed') is not True:
        problems.append('audit did not pass the full band')
    if audit.get('new_BEM_solves') != 0:
        problems.append('audit records new BEM solves')
    if audit.get('errors') or audit.get('missing_indices') or audit.get('unrun_indices'):
        problems.append('audit lists errors or missing frequencies')
    if request.get('recipe') != RECIPE:
        problems.append(f"recipe is {request.get('recipe')!r}, expected {RECIPE!r}")
    if request.get('heading') != 0.0:
        problems.append('only heading 0 is retained')
    frequencies = audit.get('frequencies') or []
    if not isinstance(frequencies, list) or not all(isinstance(f, dict) for f in frequencies):
        raise ValueError('refined-lid audit refused: frequencies must be a list of objects')
    if not frequencies or not all(f.get('passed') and f.get('receipt_passed') and f.get('cache_roundtrip')
                                  for f in frequencies):
        problems.append('a frequency failed its audit')
    if problems:
        raise ValueError('refined-lid audit refused: ' + '; '.join(problems))
    return audit


def environment_of(audit: dict) -> dict:
    request = audit['request']
    return dict(water_depth_m=float(request['water_depth']), water_density_kg_m3=float(request['rho']),
                g_m_s2=float(request['gravity']))


def convert_coefficients(raw_path, audit_path, out_path, *, expected_raw_sha256, expected_panels=2988) -> dict:
    """Write the coefficient NPZ; returns a summary (shapes, hashes, panel count).

    AUDIT.json carries no hash of ``coherent-raw.npz``, so the audit approves only the exact raw file whose SHA-256
    the caller pins (``expected_raw_sha256``, taken from the audited preparation); any other A/B/F on the same grid
    is refused.
    """
    audit = read_audit(audit_path)
    raw_sha = sha256_file(raw_path)
    if raw_sha != expected_raw_sha256:
        raise ValueError('raw coefficients differ from the pinned audited raw file (raw sha256 mismatch)')
    with np.load(raw_path, allow_pickle=False) as raw:
        omega = np.asarray(raw['omega'], dtype=float)
        a, b = np.asarray(raw['A'], dtype=float), np.asarray(raw['B'], dtype=float)
        f = np.asarray(raw['F'], dtype=complex)
        panels = int(raw['pressure_incident_diffraction'].shape[1])
    n = len(omega)
    if (omega.ndim != 1 or n < 2 or np.any(np.diff(omega) <= 0) or a.shape != (n, 6, 6) or b.shape != a.shape
            or f.shape != (n, 6)):
        raise ValueError('coherent-raw shapes or frequency order are invalid')
    if not all(np.isfinite(x).all() for x in (omega, a, b, f)):
        raise ValueError('coherent-raw coefficients are not finite')
    audited = np.array([fr['omega'] for fr in audit['frequencies']], dtype=float)
    if audited.shape != omega.shape or not np.allclose(audited, omega, rtol=1e-12, atol=0.0):
        raise ValueError('coherent-raw frequencies differ from the audited frequencies')
    if panels != expected_panels:
        raise ValueError(f'coherent-raw has {panels} hull panels, expected {expected_panels}')
    out = Path(out_path)
    with out.open('xb') as stream:
        np.savez(stream, omegas=omega, headings_deg=np.array([0.0]), dofs=np.array(DOFS), A=a, B=b, F=f[None])
    return dict(frequencies=n, panels=panels, raw_sha256=raw_sha, coefficient_sha256=sha256_file(out),
                audit_sha256=sha256_file(audit_path), request_hash=canonical_hash(audit['request']),
                profile_hash=audit.get('profile_hash'), omega_min=float(omega[0]), omega_max=float(omega[-1]))


def source_meta(audit: dict, summary: dict) -> dict:
    env = environment_of(audit)
    return dict(
        label=SOURCE_LABEL, program='ANYhydro', version='native direct (Capytaine 3.0 direct internal lid)',
        method='Native direct 6-radiation + 1-diffraction BEM, refined internal lid, Gauss-Legendre 2; '
               'displacement RAOs from the L01 mass, restoring and external damping, head sea only',
        details=dict(recipe=RECIPE, quadrature=audit['request']['source_quadrature'],
                     hull_panels=summary['panels'], lid='internal lid z=-0.1 m (mathematical, inset)',
                     water_depth_m=env['water_depth_m'], water_density_kg_m3=env['water_density_kg_m3'],
                     g_m_s2=env['g_m_s2'], audit_status=audit['status'], new_bem_solves=audit['new_BEM_solves'],
                     request_hash=summary['request_hash'][:16], audit_sha256=summary['audit_sha256'][:16],
                     coefficient_sha256=summary['coefficient_sha256'][:16],
                     convention='x = Re{X exp(-i w t)}, body origin',
                     acceptance=audit['acceptance']))


def compute_raos(coefficients_path, extraction_path):
    """``(periods ascending, raos[1][P][6] complex)`` from the coefficient NPZ and the extraction's matrices."""
    body = as_object(json_object(Path(extraction_path).read_bytes(), 'mass extraction').get('body'), 'mass extraction body')
    try:
        m, k, c, ke = (np.array(finite_array(body[key], (6, 6), key)) for key in
                       ('inertia_matrix_si', 'restoring_matrix_si', 'external_damping_si', 'external_stiffness_si'))
    except KeyError as error:
        raise ValueError(f'mass extraction lacks {error}') from error
    with np.load(coefficients_path, allow_pickle=False) as co:
        omega, a, b, f = co['omegas'], co['A'], co['B'], co['F'][0]
    order = np.argsort(-omega)                                   # ascending period
    raos = np.empty((1, len(omega), 6), dtype=complex)
    for out_index, i in enumerate(order):
        raos[0, out_index] = continuous_reference(m, a[i], b[i], c, k + ke, float(omega[i]), f[i])
    if not np.isfinite(raos).all():
        raise ValueError('non-finite RAO')
    return 2 * np.pi / omega[order], raos


def rao_source(coefficients_path, extraction_path, audit_path, summary, out_path) -> Path:
    """ANYhydro RAO source NPZ (periods ascending) for tools/reference_comparison.py --source.

    Records the extraction and RAO-source identities in ``summary`` so the final binding can check them.
    """
    periods, raos = compute_raos(coefficients_path, extraction_path)
    meta = source_meta(read_audit(audit_path), summary)
    with Path(out_path).open('xb') as stream:
        np.savez(stream, periods_s=periods, headings_deg=np.array([0.0]), raos=raos, meta=json.dumps(meta))
    summary['extraction_sha256'] = sha256_file(extraction_path)
    summary['rao_source_sha256'] = sha256_file(out_path)
    return Path(out_path)


def _verify_preparation(summary, coefficients_path, extraction_path, audit_path, reference) -> None:
    """Refuse unless every input is the one the earlier steps used and the artifact holds exactly its RAOs."""
    for key, path in (('coefficient_sha256', coefficients_path), ('extraction_sha256', extraction_path),
                      ('audit_sha256', audit_path)):
        if summary.get(key) != sha256_file(path):
            raise ValueError(f'{key} changed since preparation (identity check failed)')
    if summary.get('raw_sha256') is None or summary.get('rao_source_sha256') is None:
        raise ValueError('preparation summary lacks raw/RAO-source identities')
    sources = [x for x in reference['sources'] if x['label'] == SOURCE_LABEL]
    if len(sources) != 1:
        raise ValueError('reference artifact has no single ANYhydro refined-lid source (identity check failed)')
    periods, raos = compute_raos(coefficients_path, extraction_path)
    stored = np.array(sources[0]['raos'], dtype=float)
    expected = np.stack((raos.real, raos.imag), axis=-1)
    if (not np.allclose(reference['periods_s'], periods, rtol=1e-12, atol=0.0) or stored.shape != expected.shape
            or not np.allclose(stored, expected, rtol=1e-12, atol=1e-15)):
        raise ValueError('reference artifact RAOs differ from the coefficients and matrices (identity check failed)')


def write_binding(*, coefficients_path, extraction_path, reference_path, audit_path, summary, out_path=None) -> Path:
    audit = read_audit(audit_path)
    reference = load(reference_path)
    env = environment_of(audit)
    _verify_preparation(summary, coefficients_path, extraction_path, audit_path, reference)
    if reference.get('environment', {}).get('water_depth_m') != env['water_depth_m']:
        raise ValueError('reference artifact depth differs from the refined-lid depth')
    coefficients_path = Path(coefficients_path)
    binding = dict(
        schema=SCHEMA, grid=GRID, coefficient_sha256=sha256_file(coefficients_path),
        extraction_sha256=sha256_file(extraction_path), reference_artifact_hash=reference['artifact_hash'],
        phasor='exp(-i omega t)', rotation_center_m=[0., 0., 0.], environment=env,
        amplitude_basis='unit incident wave amplitude', dofs=list(DOFS), coefficient_program='ANYhydro / Capytaine',
        recipe=RECIPE, raw_sha256=summary['raw_sha256'], request_hash=canonical_hash(audit['request']), audit_sha256=sha256_file(audit_path),
        audit_status=audit['status'], new_bem_solves=audit['new_BEM_solves'],
        source_quadrature=audit['request']['source_quadrature'], hull_panels=summary['panels'],
        profile_hash=audit.get('profile_hash'),
        extraction_environment_note='mass, inertia, restoring and external damping come from the OrcaWave '
                                    'extraction (g=9.80665); the BEM coefficients use g=9.81')
    path = Path(out_path) if out_path else coefficients_path.with_suffix('.binding.json')
    with path.open('x', encoding='utf-8') as stream:
        json.dump(binding, stream, indent=2, allow_nan=False)
    return path


def main(argv=None) -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='step', required=True)
    p1 = sub.add_parser('coefficients')
    p1.add_argument('--raw', required=True); p1.add_argument('--raw-sha256', required=True)
    p1.add_argument('--audit', required=True)
    p1.add_argument('--extraction', required=True); p1.add_argument('--out-dir', required=True)
    p2 = sub.add_parser('binding')
    p2.add_argument('--coefficients', required=True); p2.add_argument('--audit', required=True)
    p2.add_argument('--extraction', required=True); p2.add_argument('--reference', required=True)
    args = parser.parse_args(argv)
    if args.step == 'coefficients':
        out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
        co = out / 'l01_refined_lid_coefficients.npz'
        summary = convert_coefficients(args.raw, args.audit, co, expected_raw_sha256=args.raw_sha256)
        rao = rao_source(co, args.extraction, args.audit, summary, out / 'l01_refined_lid_raos.npz')
        (out / 'summary.json').write_text(json.dumps(summary, indent=1), encoding='utf-8')
        print(f'wrote {co} and {rao}: {summary}')
    else:
        co = Path(args.coefficients)
        summary = json_object((co.parent / 'summary.json').read_bytes(), 'summary.json')
        print('wrote', write_binding(coefficients_path=co, extraction_path=args.extraction,
                                     reference_path=args.reference, audit_path=args.audit, summary=summary))


if __name__ == '__main__':
    main()
