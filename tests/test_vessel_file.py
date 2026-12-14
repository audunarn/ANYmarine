"""Offline vessel document checks using a synthetic diagonal frequency response."""
import json

import numpy as np
import pytest

pytest.importorskip("anystability.reference.bulker")
from anymarine import vessel_file as vf
from anymarine.services import ApplicationService


def make_run(s, pose, controls):
    inputs = vf.run_inputs(s, controls)
    rot, _, centre, offset = vf.body_frame(s, pose, 96.5)
    mass = vf.loading_mass(s, inputs, rot, offset)
    n = len(vf.PERIODS)
    eye = np.tile(np.eye(6), (n, 1, 1))
    q = np.ones((n, 6), dtype=complex)*(1+2j)
    k = 1.e6*np.eye(6)
    omega = 2*np.pi/np.asarray(vf.PERIODS)[:, None, None]
    z = k-omega**2*(mass+eye)-1j*omega*eye
    f = (z@q[..., None])[..., 0]
    return dict(inputs=inputs, dofs=list(vf.DOFS), periods=list(vf.PERIODS),
                mesh_profile="original", panels=640, wet_panels=448, lid_panels=192,
                response=np.stack((q.real, q.imag), -1).tolist(), centre=centre.tolist(),
                spatial_mass_si=mass.tolist(), mesh="a"*64, dataset="b"*64, backend="fixture",
                coefficients=dict(added_mass=eye.tolist(), radiation_damping=eye.tolist(),
                                  stiffness=k.tolist(), excitation=np.stack((f.real, f.imag), -1).tolist()),
                reciprocity=dict(threshold=.02, scale_floor=.001, exceeds=False,
                                 added_mass=dict(max=0.), radiation_damping=dict(max=0.)),
                convention="x(t) = Re{X * exp(-i*omega*t)}", units="m/m, rad/m",
                status="unqualified training response")


@pytest.fixture
def vessel(tmp_path):
    svc = ApplicationService()
    a = svc.training_bulker("ore")[0]
    layout = (*a.layout[:2], (*a.layout[2], ("Equipment", 85., 0., 18., 25000.)))
    s, pose = svc.training_bulker("ore", layout=layout, allow_reference=True)
    auto = dict(vf.settings(), mesh="original")
    manual = dict(auto, heading=90, auto=False, radii=[12., 48., 49.], phase=True)
    runs = tuple(make_run(s, pose, c) for c in (auto, manual))
    states = dict(ore=vf.Condition(s, pose, manual, runs, 1),
                  grain=vf.Condition(svc.training_bulker("grain")[0]))
    path = tmp_path/"Vessel ø.anyvessel"
    vf.write_vessel(path, "ore", False, states, svc)
    return path, states, svc


def test_all_results_round_trip(vessel):
    path, states, svc = vessel
    assert vf.read_vessel(path, svc) == ("ore", False, states)
    saved = vf.read_vessel(path, svc)[2]["ore"]
    for run in saved.runs:
        spec = run["inputs"]
        controls = dict(saved.controls, mesh=spec["mesh"], heading=spec["heading"],
                        auto="inertia" in spec, radii=spec.get("radii", [0., 0., 0.]))
        repeated = make_run(saved.study, saved.result, controls)
        assert not vf.rerun_differences(run, repeated)
        repeated["response"][0][0][1] += 1e-13
        assert vf.rerun_differences(run, repeated) == ["response"]


@pytest.mark.parametrize("bad", ["checksum", "format", "layout", "stability", "response",
                                  "mesh", "active", "coefficients", "inertia", "selected"])
def test_corrupt_or_mismatched_vessel_refused(vessel, bad):
    path, _, svc = vessel
    doc = json.loads(path.read_bytes())
    payload = doc["payload"]
    row = payload["conditions"]["ore"]
    run = row["runs"][0]
    if bad == "checksum":
        doc["sha256"] = "0"*64
    elif bad == "format":
        doc["format"] = "unknown"
    elif bad == "layout":
        row["layout"][2][-1][4] += 1
    elif bad == "stability":
        row["stability"]["gz"][0][1] += .1
    elif bad == "response":
        run["response"][0][0][0] += 1
    elif bad == "mesh":
        run["mesh_profile"] = "section3"
    elif bad == "active":
        payload["active"] = "missing"
    elif bad == "coefficients":
        run["coefficients"]["excitation"][0][0][0] *= 2
    elif bad == "inertia":
        run["inputs"]["inertia"]["mass_kg"] += 1
    else:
        row["selected"] = 0
    if bad != "checksum":
        doc["sha256"] = vf._digest(payload)
    path.write_text(json.dumps(doc), encoding="utf8")
    with pytest.raises(ValueError):
        vf.read_vessel(path, svc)


def _batch_state(svc, headings=(180, 22.5, 90)):
    a = svc.training_bulker("ore")[0]
    s, pose = svc.training_bulker("ore", layout=a.layout, allow_reference=True)
    base = dict(vf.settings(), mesh="original", headings=list(headings))
    single = {k: v for k, v in base.items() if k != "headings"}
    runs = [make_run(s, pose, dict(single, heading=h)) for h in headings]
    wrapper = dict(inputs=vf.run_inputs(s, base), headings=list(headings), runs=runs)
    return s, pose, base, wrapper


def _save_batch(tmp_path, svc, wrapper, s, pose, base):
    states = dict(ore=vf.Condition(s, pose, dict(base, heading=22.5), (wrapper,), 0),  # selection only
                  grain=vf.Condition(svc.training_bulker("grain")[0]))
    path = tmp_path/"batch.anyvessel"
    vf.write_vessel(path, "ore", False, states, svc)
    return path, states


def test_batch_round_trip_and_exact_comparison(tmp_path):
    svc = ApplicationService()
    s, pose, base, wrapper = _batch_state(svc)
    path, states = _save_batch(tmp_path, svc, wrapper, s, pose, base)
    assert vf.read_vessel(path, svc) == ("ore", False, states)
    assert "heading" not in wrapper["inputs"] and wrapper["inputs"]["headings"] == [180, 22.5, 90]
    responses, diag = vf.batch_data(wrapper, wrapper["inputs"])
    assert list(responses) == [180, 22.5, 90] and not diag["exceeds"]
    assert not vf.rerun_differences(wrapper, json.loads(json.dumps(wrapper)))
    other = json.loads(json.dumps(wrapper))
    other["runs"][1]["backend"] = "different"
    assert vf.rerun_differences(wrapper, other) == ["22.5°:backend"]
    other["headings"] = [180, 90, 22.5]
    assert "headings" in vf.rerun_differences(wrapper, other)
    assert vf.rerun_differences(wrapper, wrapper["runs"][0]) == ["inputs"]


@pytest.mark.parametrize("bad", ["reordered", "missing", "stale", "residual", "duplicate",
                                 "wrong_heading", "extra_key", "bad_selection"])
def test_corrupt_batch_refused(tmp_path, bad):
    svc = ApplicationService()
    s, pose, base, wrapper = _batch_state(svc)
    path, _ = _save_batch(tmp_path, svc, wrapper, s, pose, base)
    doc = json.loads(path.read_bytes())
    payload = doc["payload"]
    row = payload["conditions"]["ore"]
    run = row["runs"][0]
    if bad == "reordered":
        run["runs"][0], run["runs"][1] = run["runs"][1], run["runs"][0]
    elif bad == "missing":
        run["runs"].pop()
    elif bad == "stale":
        run["runs"][0]["inputs"]["mesh"] = "section3"
    elif bad == "residual":
        run["runs"][2]["response"][0][0][0] += 1
    elif bad == "duplicate":
        run["inputs"]["headings"][2] = 180
        run["headings"][2] = 180
    elif bad == "wrong_heading":
        run["runs"][1]["inputs"]["heading"] = 23.5
    elif bad == "extra_key":
        run["note"] = 1
    else:
        row["controls"]["heading"] = 10
    doc["sha256"] = vf._digest(payload)
    path.write_text(json.dumps(doc), encoding="utf8")
    with pytest.raises(ValueError):
        vf.read_vessel(path, svc)


def test_legacy_single_controls_still_accepted():
    for heading in (0, 45, 90, 135, 180):
        vf.validate_controls(dict(vf.settings(), heading=heading))
    with pytest.raises(ValueError):
        vf.validate_controls(dict(vf.settings(), headings=[90]))


def test_failed_replace_preserves_original(vessel, monkeypatch):
    path, states, svc = vessel
    before = path.read_bytes()
    def fail(*args):
        raise OSError("simulated write failure")
    monkeypatch.setattr(vf.os, "replace", fail)
    with pytest.raises(OSError):
        vf.write_vessel(path, "grain", False, states, svc)
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def test_retained_runs_selectable(vessel):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.bulker import BulkerPane
    app = QApplication.instance() or QApplication([])
    path, states, svc = vessel
    pane = BulkerPane(svc)
    assert pane.open_from(path)
    d = pane.hydro
    assert d.history.count() == 3 and d.selected == 1
    assert d.heading.currentData() == 90 and d.inertia_mode.currentIndex() == 1
    d.history.setCurrentIndex(1)
    assert d.inertia_mode.currentIndex() == 0 and d.heading.currentData() == 180
    assert d.response[0, 0] == 1+2j
    d.mesh.setCurrentIndex(d.mesh.findData("section2"))
    assert d.response is None and len(d.runs) == 2
    pane.inputs[0].setValue(9000)
    assert d.runs == () and pane.result is None
    pane.close()
    app.processEvents()


@pytest.mark.parametrize("key", ["mesh", "lid_mesh"])
def test_batch_refuses_different_panels_per_heading(key):
    _, _, _, wrapper = _batch_state(ApplicationService())
    wrapper["runs"][1][key] = "c"*64
    with pytest.raises(ValueError, match="different panel meshes"):
        vf.batch_data(wrapper, wrapper["inputs"])
