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
