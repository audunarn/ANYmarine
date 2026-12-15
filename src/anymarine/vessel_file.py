"""Portable Training BULKER documents. No Qt, pickle, external paths or solver jobs."""
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from .bulker_rao import (DOFS, MAX_HEADINGS, PERIODS, automatic_inertia, body_frame,
                         heading_spec, loading_mass, mesh_parameters, mesh_topology, panel_count, valid_heading)

FORMAT = "anymarine.training-bulker.v1"
MAX_BYTES = 32 * 1024 * 1024
CASES = ("ore", "grain")
DEFAULT_HEADINGS = (180, 135, 90, 45, 0)


def settings():
    return dict(mesh="section3", heading=180, auto=True, radii=[0., 0., 0.], phase=False)


def table_settings():
    return dict(settings(), headings=list(DEFAULT_HEADINGS))


@dataclass
class Condition:
    study: object
    result: object = None
    controls: dict = field(default_factory=table_settings)
    runs: tuple = ()
    selected: int = -1


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf8")


def _digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _model_id(study):
    # Preset masses can be integer kg. The editor reloads them as SI floats.
    values = _json([asdict(study), asdict(study.arrangement)])
    return _digest(json.loads(values, parse_int=float))


def _require(ok, message="Invalid or incompatible vessel document"):
    if not ok:
        raise ValueError(message)


def _unique(items):
    record = dict(items)
    _require(len(items) == len(record), "Duplicate vessel field")
    return record


def run_inputs(study, controls):
    spec = dict(case=study.case, holds=[h.kg for h in study.holds],
                ballast=list(study.fractions), mesh=controls["mesh"])
    # Optional ordered table: batch inputs carry headings instead of heading.
    if "headings" in controls:
        spec["headings"] = list(controls["headings"])
    else:
        spec["heading"] = controls["heading"]
    if getattr(study, "custom", False):
        spec["layout"] = json.loads(_json(study.layout))
    if controls["auto"]:
        spec["inertia"] = automatic_inertia(study)
    else:
        spec["radii"] = controls["radii"]
    return spec


def validate_controls(c):
    keys = set(settings())
    _require(type(c) is dict and set(c) in (keys, keys | {"headings"}))
    mesh_parameters(c["mesh"])
    _require(valid_heading(c["heading"]))
    if "headings" in c:
        table = c["headings"]
        _require(type(table) is list and 1 <= len(table) <= MAX_HEADINGS
                 and all(valid_heading(h) for h in table) and len(set(table)) == len(table)
                 and c["heading"] in table, "Invalid heading table")
    _require(type(c["auto"]) is bool and type(c["phase"]) is bool)
    r = c["radii"]
    _require(type(r) is list and len(r) == 3 and all(
        type(v) in (int, float) and 0 <= v <= 193 and v == round(v, 3) for v in r))


def response_data(data, spec):
    profile = spec.get("mesh", "original")
    _require(isinstance(data, dict) and data.get("inputs") == spec and
             data.get("periods") == list(PERIODS) and data.get("dofs") == list(DOFS)
             and data.get("mesh_profile", "original") == profile
             and data.get("panels") == panel_count(profile), "Stale or incompatible BULKER result")
    q = np.asarray(data["response"], dtype=float)
    _require(q.shape == (len(PERIODS), 6, 2) and np.all(np.isfinite(q)), "Invalid complex RAO data")
    diag = data["reciprocity"]
    maxima = [diag[key]["max"] for key in ("added_mass", "radiation_damping")]
    _require(all(type(x) in (int, float) and 0 <= x and np.isfinite(x) for x in maxima)
             and diag["exceeds"] is (max(maxima) > .02), "Invalid reciprocity diagnostic")
    return q[:,:,0] + 1j*q[:,:,1], diag


def batch_data(data, spec):
    """Validate one ordered multi-heading wrapper. Returns {heading: complex RAO}, diagnostic."""
    headings = spec.get("headings")
    _require(type(headings) is list and "heading" not in spec and isinstance(data, dict)
             and set(data) == {"inputs", "headings", "runs"} and data["inputs"] == spec
             and data["headings"] == headings and type(data["runs"]) is list
             and len(data["runs"]) == len(headings) and headings, "Stale or incompatible BULKER batch")
    _require(all(valid_heading(h) for h in headings) and len(set(headings)) == len(headings),
             "Invalid heading table")
    responses, diagnostics = {}, []
    for heading, run in zip(headings, data["runs"]):
        # Each record must answer exactly its own heading, in table order.
        responses[heading], diag = response_data(run, heading_spec(spec, heading))
        first = data["runs"][0]
        _require(all(run.get(k) == first.get(k) for k in ("mesh", "lid_mesh")),
                 "Headings use different panel meshes")
        diagnostics.append(diag)
    maxima = {key: max(d[key]["max"] for d in diagnostics) for key in ("added_mass", "radiation_damping")}
    combined = dict(exceeds=any(d["exceeds"] for d in diagnostics),
                    added_mass=dict(max=maxima["added_mass"]),
                    radiation_damping=dict(max=maxima["radiation_damping"]))
    return responses, combined


def rerun_differences(original, current):
    """Exact comparison of solver records, including provenance, with no new tolerance."""
    if "runs" in original or "runs" in current:
        if "runs" not in original or "runs" not in current:
            return ["inputs"]
        found = {key for key in ("inputs", "headings") if original.get(key) != current.get(key)}
        first, second = original["runs"], current["runs"]
        if len(first) != len(second):
            found.add("runs")
        else:
            for heading, a, b in zip(original["headings"], first, second):
                found.update(f"{heading}°:{key}" for key in rerun_differences(a, b))
        return sorted(found)
    required = {"inputs", "backend", "mesh", "dataset", "centre", "spatial_mass_si",
                "coefficients", "response", "reciprocity", "periods", "dofs"}
    return sorted(key for key in required | original.keys() | current.keys()
                  if key not in original or key not in current or original[key] != current[key])


def _check_run(study, pose, data):
    spec = data["inputs"]
    if "headings" in spec:
        c = dict(mesh=spec["mesh"], heading=spec["headings"][0], headings=list(spec["headings"]),
                 auto="inertia" in spec, radii=spec.get("radii", [0., 0., 0.]), phase=False)
        validate_controls(c)
        expected = run_inputs(study, c)
        _require(spec == expected, "Hydro inputs do not match loading")
        batch_data(data, expected)
        for run in data["runs"]:
            _check_single(study, pose, run)
        return
    _check_single(study, pose, data)


def _check_single(study, pose, data):
    spec = data["inputs"]
    c = dict(mesh=spec["mesh"], heading=spec["heading"], auto="inertia" in spec,
             radii=spec.get("radii", [0., 0., 0.]), phase=False)
    validate_controls(c)
    expected = run_inputs(study, c)
    q, diag = response_data(data, expected)
    _require(spec == expected, "Hydro inputs do not match loading")
    _require(diag["threshold"] == .02 and diag["scale_floor"] == .001)
    _require(data["status"] == "unqualified training response" and data["units"] == "m/m, rad/m")
    _require(data["convention"] == "x(t) = Re{X * exp(-i*omega*t)}")
    ends, middle, beam, _, _ = mesh_parameters(c["mesh"])
    lid_count = (2*ends+middle)*beam
    if mesh_topology(c["mesh"]) == "triangles":
        lid_count = 2*(lid_count-beam)
    _require(data["lid_panels"] == lid_count and
             data["wet_panels"]+data["lid_panels"] == data["panels"])
    for key in ("dataset", "mesh", "lid_mesh") if "lid_mesh" in data else ("dataset", "mesh"):
        _require(isinstance(data[key], str) and len(data[key]) == 64
                 and all(ch in "0123456789abcdef" for ch in data[key]))
    mid = max(x for x, _ in study.arrangement.plan)/2
    rot, _, centre, offset = body_frame(study, pose, mid)
    mass = loading_mass(study, expected, rot, offset)
    _require(np.array_equal(data["centre"], centre) and
             np.allclose(_array(data["spatial_mass_si"], (6, 6)), mass, rtol=1e-12, atol=1e-8),
             "Hydro reference or inertia mismatch")
    coeff = data["coefficients"]
    n = len(PERIODS)
    a = _array(coeff["added_mass"], (n, 6, 6))
    b = _array(coeff["radiation_damping"], (n, 6, 6))
    k = _array(coeff["stiffness"], (6, 6))
    f = _array(coeff["excitation"], (n, 6, 2))
    for i, period in enumerate(PERIODS):
        omega = 2*np.pi/period
        z = k - omega**2*(mass+a[i]) - 1j*omega*b[i]
        force = f[i,:,0]+1j*f[i,:,1]
        scale = np.linalg.norm(z)*np.linalg.norm(q[i])+np.linalg.norm(force)
        _require(np.isfinite(scale) and np.linalg.norm(z@q[i]-force) <= 1e-10*scale,
                 "Stored response does not match hydro coefficients")


def _array(value, shape):
    a = np.asarray(value)
    _require(a.shape == shape and a.dtype.kind in "fiu" and np.isfinite(a).all())
    return a


def _record(state):
    s = state.study
    return dict(holds=[h.kg for h in s.holds], ballast=s.fractions, layout=s.layout,
                model=_model_id(s),
                stability=asdict(state.result) if state.result is not None else None,
                controls=state.controls, runs=state.runs, selected=state.selected)


def _decode(payload, service):
    _require(set(payload) == {"active", "conditions", "live"} and payload["active"] in CASES
             and type(payload["live"]) is bool and set(payload["conditions"]) == set(CASES))
    states = {}
    for key in CASES:
        row = payload["conditions"][key]
        _require(set(row) == {"holds", "ballast", "layout", "model", "stability", "controls",
                              "runs", "selected"})
        # Only the inexpensive analytical reference is checked. No hydro solver is invoked.
        study, preview = service.training_bulker(key, row["holds"], row["ballast"],
                                                layout=row["layout"], allow_reference=row["stability"] is not None)
        _require(row["model"] == _model_id(study),
                 "Loading or vessel model has changed")
        if preview is not None:
            _require(_json(row["stability"]) == _json(asdict(preview)),
                     "Stored stability result does not match this loading")
        controls, runs, index = row["controls"], row["runs"], row["selected"]
        validate_controls(controls)
        _require(type(runs) is list and (not runs or preview is not None))
        _require(type(index) is int and -1 <= index < len(runs))
        for run in runs:
            _check_run(study, preview, run)
        if index >= 0:
            _require(runs[index]["inputs"] == run_inputs(study, controls), "Stale active hydro result")
        states[key] = Condition(study, preview, controls, tuple(runs), index)
    return payload["active"], payload["live"], states


def read_vessel(path, service):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_BYTES+1)
    _require(len(raw) <= MAX_BYTES, "Vessel file exceeds 32 MiB")
    try:
        doc = json.loads(raw.decode("utf8"), object_pairs_hook=_unique)
        _require(type(doc) is dict and set(doc) == {"format", "payload", "sha256"}
                 and doc["format"] == FORMAT, "Unsupported vessel format")
        _require(doc["sha256"] == _digest(doc["payload"]), "Vessel file checksum mismatch")
        return _decode(doc["payload"], service)
    except (KeyError, TypeError, IndexError, AttributeError, RecursionError, OverflowError) as exc:
        raise ValueError("Malformed vessel document") from exc


def write_vessel(path, active, live, states, service):
    path = Path(path)
    payload = dict(active=active, live=live, conditions={k: _record(states[k]) for k in CASES})
    raw = _json(dict(format=FORMAT, payload=payload, sha256=_digest(payload)))
    _require(len(raw) <= MAX_BYTES, "Vessel file exceeds 32 MiB")
    _decode(json.loads(raw)["payload"], service)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".vessel-", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
