"""PanelView and MeshDialog on the software backend. Geometry builders are faked, no solver runs."""
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("anymesher.panel_inspection")
pytest.importorskip("anyfileio.panel_mesh")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("any3dview")

from PySide6.QtWidgets import QApplication  # noqa: E402

from anymarine import bulker_rao  # noqa: E402
from anymarine.qtapp.panel_model import MeshDialog, PanelView  # noqa: E402


class Mesh:
    def __init__(self, vertices, faces, face_sizes, mesh_hash="abc", outward_normals_verified=True):
        self.vertices, self.faces, self.face_sizes = vertices, faces, face_sizes
        self.mesh_hash, self.outward_normals_verified = mesh_hash, outward_normals_verified


# bottom quad, side quad and a triangle sharing edges
HULL = Mesh(np.array([[0, 0, -1], [0, 1, -1], [1, 1, -1], [1, 0, -1], [0, 0, 0], [1, 0, 0]], float),
            np.array([[0, 1, 2, 3], [4, 0, 3, 5], [4, 0, 1, -1]]), np.array([4, 4, 3]))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def strip(n, z, hash_, verified=True):
    xs = np.arange(n + 1, dtype=float)
    vertices = np.array([[x, y, z] for x in xs for y in (0., 1.)])
    faces = [[2*i, 2*i + 1, 2*i + 3, 2*i + 2] for i in range(n)]
    return Mesh(vertices, np.array(faces), np.full(n, 4), hash_, verified)


LID = strip(1, 0., "lid", False)


def test_view_shows_hull_and_lid_and_inspects_panels(app, tmp_path):
    view = PanelView(backend="software")
    view.resize(900, 650)
    view.set_mesh(HULL, LID)
    assert view.stats["hull"]["panels"] == 3 and view.stats["lid"]["panels"] == 1
    assert "Hull panel 1" in view.details.toPlainText() and "Mesh hash abc" in view.summary.toPlainText()
    seen = []
    view.selection_changed.connect(lambda role, i: seen.append((role, i)))
    view.select_panel("hull", 3)
    assert seen[-1] == ("hull", 3) and "3 sides" in view.details.toPlainText()
    view.id_box.setValue(2)
    assert view.index == 1
    view.role_box.setCurrentIndex(view.role_box.findData("lid"))
    assert view.role == "lid" and view.id_box.maximum() == 1
    with pytest.raises(ValueError):
        view.select_panel("hull", 4)
    for box in (view.hull_check, view.lid_check, view.edges_check, view.normals_check):
        box.toggle()
        box.toggle()
    view.normals_check.setChecked(True)
    for name in ("Top", "Side"):
        next(b for b in view.findChildren(type(view.gdf_button)) if b.text() == name).click()
    view.fit()


def test_view_exports_wet_only_and_refuses_overwrite(app, tmp_path):
    view = PanelView(backend="software")
    view.set_mesh(HULL, LID)
    gdf = view.export_gdf(tmp_path/"hull.gdf")
    assert gdf.read_text().splitlines()[3].split()[0] == "3"
    data = json.loads(view.export_data(tmp_path/"both.json").read_text())
    assert data["hull"]["mesh_hash"] == "abc" and data["lid"]["mesh_hash"] == "lid"
    for action, name in ((view.export_gdf, "hull.gdf"), (view.export_data, "both.json")):
        before = (tmp_path/name).read_bytes()
        with pytest.raises(FileExistsError):
            action(tmp_path/name)
        assert (tmp_path/name).read_bytes() == before


def test_bad_mesh_keeps_previous_view(app):
    view = PanelView(backend="software")
    view.set_mesh(HULL)
    with pytest.raises(ValueError):
        view.set_mesh(Mesh(np.eye(3), np.array([[0, 1, 7, -1]]), np.array([3])))
    assert view.stats["hull"]["panels"] == 3 and not view.lid_check.isEnabled()
    with pytest.raises(ValueError):
        view.set_mesh(None)


# --- remesh dialog with fake bulker builders -----------------------------------
def fake_key(e, m, a, v, g):
    return f"{'g' if g else 'u'}-{e}-{m}-{a}-{v}"


@pytest.fixture
def fake_bulker(monkeypatch):
    presets = {"original": (5, 22, 6, 4, False), "graded1": (5, 22, 8, 6, True)}
    monkeypatch.setattr(bulker_rao, "MESHES", presets)

    def parameters(key):
        if key in presets:
            return presets[key]
        kind, *numbers = key.split("-")
        return (*map(int, numbers), kind == "g")

    def profile(e, m, a, v, g):
        if not (1 <= e <= 256 and 1 <= m <= 256 and 2 <= a <= 256 and 1 <= v <= 256):
            raise ValueError("Strips out of range")
        if 2*(2*e + m)*(a + v) > 12288:
            raise ValueError("Total panels exceed 12,288")
        for key, value in presets.items():
            if value == (e, m, a, v, g):
                return key
        return fake_key(e, m, a, v, g)

    def count(key):
        e, m, a, v, _ = parameters(key)
        return 2*(2*e + m)*(a + v)

    built = []

    def body(study, pose, key):
        built.append(key)
        total = count(key)
        lid = (total//2)//(1 + (parameters(key)[3]/parameters(key)[2]))
        lid = max(1, int(round(lid)))
        return (SimpleNamespace(mesh=strip(total - lid, -1., "hull-" + key),
                                lid_mesh=strip(lid, 0., "lid-" + key, False)), None, None)

    monkeypatch.setattr(bulker_rao, "mesh_parameters", parameters, raising=False)
    monkeypatch.setattr(bulker_rao, "mesh_profile", profile, raising=False)
    monkeypatch.setattr(bulker_rao, "panel_count", count)
    monkeypatch.setattr(bulker_rao, "panel_body", body)
    return built


def test_dialog_stages_builds_and_applies_only_matching_preview(app, fake_bulker):
    dialog = MeshDialog(object(), object(), "original", backend="software")
    assert dialog.profile == "original" and dialog.view.stats["hull"]["panels"] > 0
    assert not dialog.remesh_button.isEnabled() and not dialog.apply_button.isEnabled()
    original = dialog.body
    dialog.spins[2].setValue(9)  # beam strips
    assert dialog.preset.currentData() is None and dialog.remesh_button.isEnabled()
    assert not dialog.apply_button.isEnabled() and "not meshed" in dialog.message.text()
    dialog.accept()
    assert not dialog.result()
    assert dialog.profile == "original" and dialog.body is original
    assert dialog.remesh()
    assert dialog.profile == "u-5-22-9-4" and dialog.apply_button.isEnabled()
    assert "Change +" in dialog.comparison.text()
    dialog.spins[3].setValue(5)  # edit after meshing makes the preview stale
    assert not dialog.apply_button.isEnabled()
    dialog.spins[3].setValue(4)
    assert dialog.apply_button.isEnabled()
    applied = []
    dialog.applied.connect(applied.append)
    dialog.apply_button.click()
    assert dialog.result() and applied == ["u-5-22-9-4"]
    assert dialog.body.mesh.mesh_hash == "hull-u-5-22-9-4"


def test_dialog_presets_reset_and_invalid_recipes(app, fake_bulker):
    dialog = MeshDialog(object(), object(), "original", backend="software")
    dialog.preset.setCurrentIndex(dialog.preset.findData("graded1"))
    assert [s.value() for s in dialog.spins] == [5, 22, 8, 6] and dialog.spacing.currentData()
    assert dialog.remesh() and dialog.profile == "graded1"
    dialog.reset()
    assert dialog.profile == "original" and not dialog.spacing.currentData()
    assert [s.value() for s in dialog.spins] == [5, 22, 6, 4]
    for spin in dialog.spins:
        spin.setValue(256)
    assert not dialog.remesh_button.isEnabled() and not dialog.apply_button.isEnabled()
    assert "exceed" in dialog.message.text() and not dialog.remesh()
    assert dialog.profile == "original"
    dialog.reject()
    assert not dialog.result()


def test_dialog_refusal_keeps_last_good_preview(app, fake_bulker, monkeypatch):
    dialog = MeshDialog(object(), object(), "original", backend="software")
    good = bulker_rao.panel_body
    monkeypatch.setattr(bulker_rao, "panel_body",
                        lambda *a: (_ for _ in ()).throw(ValueError("Mesh does not balance")))
    dialog.spins[1].setValue(30)
    assert not dialog.remesh()
    assert "does not balance" in dialog.message.text() and not dialog.apply_button.isEnabled()
    assert dialog.profile == "original"
    monkeypatch.setattr(bulker_rao, "panel_body", good)
    assert dialog.remesh() and dialog.apply_button.isEnabled()


def test_project_preview_and_binding_guard(app):
    pytest.importorskip("anyhydro")
    from anymarine.domain import Body, BodyMesh, ProjectModel
    from anymarine.qtapp.panel_model import ProjectMeshDialog

    def triangle(z):
        return BodyMesh([(0, 0, z), (0, 1, z), (1, 0, z)], [(0, 1, 2)])

    body = Body("demo", "Demo", (0, 0, 0), 5., triangle(-1), hydro_lid=triangle(0))
    project = ProjectModel("Panels", (body,))
    d = ProjectMeshDialog(project)
    d.refine.click()
    assert d.candidate is not None, d.message.text()
    changed = d.candidate.bodies[0]
    assert len(changed.mesh.triangles) == len(changed.hydro_lid.triangles) == 4
    assert len(body.mesh.triangles) == 1
    d.reset.click()
    assert d.candidate is None and not d.apply.isEnabled()
    d.reject()
    bound = ProjectMeshDialog(project.with_edits(bodies=(body.with_edits(hydro_sidecar="data.json"),)))
    assert not bound.refine.isEnabled() and not bound.apply.isEnabled()
    bound.reject()
