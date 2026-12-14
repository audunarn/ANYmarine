"""Small public contract checks, no BEM execution."""
import json
from dataclasses import replace

import numpy as np
import pytest

from anymarine import bulker_rao as r


@pytest.mark.parametrize("case", ["ore", "grain"])
@pytest.mark.parametrize("profile", list(r.MESHES))
def test_inclined_wet_mesh_and_rotation(case, profile):
    pytest.importorskip("anyhydro")
    owner = pytest.importorskip("anystability.reference.bulker")
    study = owner.load(case, ballast_fractions=[.2,0,0,.5,0,0])
    pose = owner.calculate(study, allow_reference=True)
    body, rot, arm = r.panel_body(study, pose, mesh=profile)
    assert len(body.mesh.faces)+len(body.lid_mesh.faces) == r.panel_count(profile)
    assert np.max(body.mesh.vertices[:,2]) == 0
    assert np.all(body.lid_mesh.vertices[:,2] == 0)
    assert np.linalg.det(rot) == pytest.approx(1.)
    assert np.linalg.norm(arm) == pytest.approx(study.total.fsm_kg_m/study.total.kg)
    m = r.rigid_mass(study.total.kg, [12,48,49], rot, arm)
    assert np.linalg.eigvalsh(m).min() > 0
    velocity, omega = np.array([1,2,3]), np.array([.4,-.1,.8])
    cg = velocity+np.cross(omega,arm)
    q = np.r_[velocity,omega]
    assert q@m@q == pytest.approx(study.total.kg*(cg@cg+np.linalg.norm((rot.T@omega)*[12,48,49])**2))
    with pytest.raises(ValueError,match="balance"):
        r.panel_body(study,replace(pose,draft=pose.draft+.1))


def test_heading_table_validation():
    assert r.parse_headings(["180", 22.5, 90.0, " 0 "]) == (180, 22.5, 90, 0)
    assert all(type(h) is int for h in r.parse_headings([90.0, "45"]))
    for bad in ([], [360], [-1], [float("nan")], [float("inf")], ["x"], [True], [90, 90.0],
                [None], "90", [0]*0, list(range(73))):
        with pytest.raises(ValueError):
            r.parse_headings(bad)
    assert r.valid_heading(10) and r.valid_heading(22.5) and r.valid_heading(0)
    assert not any(r.valid_heading(h) for h in (360, -1, 90.0, True, "90", float("nan"), 359.5+1))


def test_batch_is_sequential_ordered_and_all_or_nothing(monkeypatch):
    calls = []
    def fake(spec):
        calls.append(spec["heading"])
        if spec["heading"] == 45:
            raise ValueError("boom")
        return dict(inputs=spec)
    monkeypatch.setattr(r, "solve", fake)
    base = dict(case="ore", holds=[1.], ballast=[0.], mesh="original", radii=[1., 2., 2.])
    ok = r.solve_batch(dict(base, headings=[180, 22.5, 0]))
    assert calls == [180, 22.5, 0] and ok["headings"] == [180, 22.5, 0]
    assert [run["inputs"]["heading"] for run in ok["runs"]] == [180, 22.5, 0]
    assert all("headings" not in run["inputs"] for run in ok["runs"])
    calls.clear()
    with pytest.raises(ValueError, match="boom"):
        r.solve_batch(dict(base, headings=[180, 45, 0]))
    assert calls == [180, 45]
    for bad in (dict(base, heading=90), dict(base, headings=[90.0]), dict(base, headings=[90, 90])):
        with pytest.raises(ValueError):
            r.solve_batch(bad)


@pytest.mark.parametrize("radii", [None, [0,1,1], [1,2,3], [1,2], [True,1,1], [np.nan,2,2]])
def test_no_default_inertia(radii):
    with pytest.raises(ValueError):
        r.rigid_mass(1000,radii,np.eye(3),np.zeros(3))


def test_auto_tensor_transport_and_stale_refusal():
    owner = pytest.importorskip("anystability.reference.bulker")
    s = owner.load("grain", ballast_fractions=[.7,0.,0.,.1,0.,0.])
    auto = r.automatic_inertia(s)
    spec = json.loads(json.dumps(dict(inertia=auto)))
    rotation = np.array([[0,1,0],[-1,0,0],[0,0,1]])
    offset = np.array([.02,-.01,-.2])
    m = r.loading_mass(s,spec,rotation,offset)
    q = np.array([.1,-.4,.2,.3,-.2,.7])
    velocity = q[:3]+np.cross(q[3:], offset)
    omega = rotation.T@q[3:]
    tensor = np.array(auto["tensor_kg_m2"])
    assert abs(tensor[0,1]) > 0
    assert q@m@q == pytest.approx(s.total.kg*(velocity@velocity)+omega@tensor@omega)
    assert not np.allclose(m,r.rigid_mass(s.total.kg,auto["radii_m"],rotation,offset))
    with pytest.raises(ValueError, match="does not match"):
        r.loading_mass(owner.load("grain"), spec, rotation, offset)
    with pytest.raises(ValueError, match="does not match"):
        r.loading_mass(s,dict(spec,radii=auto["radii_m"]),rotation,offset)
    spec["inertia"]["tensor_kg_m2"][0][2] = 0
    with pytest.raises(ValueError, match="does not match"):
        r.loading_mass(s,spec,rotation,offset)


def test_stale_or_bad_output_refused(tmp_path):
    pytest.importorskip("PySide6")
    from anymarine.qtapp.bulker_rao import read_response
    path = tmp_path/"out.json"
    spec = dict(heading=180)
    data = dict(inputs=spec, periods=r.PERIODS, dofs=r.DOFS, panels=r.PANEL_COUNT,
                response=np.zeros((len(r.PERIODS),6,2)).tolist(),reciprocity={})
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_response(path,dict(heading=90))
    data["mesh_profile"] = "section2"
    data["inputs"] = dict(spec, mesh="graded3")
    data["panels"] = r.panel_count("graded3")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_response(path, data["inputs"])
    data.update(inputs=spec, mesh_profile="original", panels=r.PANEL_COUNT)
    data["response"][0][2][1] = float("nan")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_response(path,spec)


@pytest.mark.parametrize("axis", range(3))
@pytest.mark.parametrize("amplitude", [0., 1., 3.5])
def test_motion_about_offset_solver_centre(axis, amplitude):
    from anymarine.bulker_scene import motion_frame
    centre = np.array([2., -3., -5.])
    q = np.array([1j, -2j, 3j, 0j, 0j, 0j])
    q[axis+3] = .1j
    matrix, offsets = motion_frame(q, centre, np.pi/2, amplitude=amplitude)
    np.testing.assert_allclose(offsets, amplitude*q.imag)
    point = centre + np.eye(3)[(axis+1)%3]
    target = (centre + amplitude*q.imag[:3] + np.cos(.1*amplitude)*np.eye(3)[(axis+1)%3]
              + np.sin(.1*amplitude)*np.eye(3)[(axis+2)%3])
    np.testing.assert_allclose(matrix[:3,:3]@point+matrix[:3,3], target)
    np.testing.assert_allclose(matrix[:3,:3].T@matrix[:3,:3], np.eye(3), atol=1e-12)
