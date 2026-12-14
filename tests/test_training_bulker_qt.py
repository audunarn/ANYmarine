"""Main-window loading route with the installed optional owner."""
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("anystability.reference.bulker")
from PySide6.QtWidgets import QApplication

from anymarine.qtapp.mainwindow import MainWindow
from anymarine.services import ApplicationService, ServiceError
from anymarine import stability_service


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.delenv("ANYMARINE_REFERENCE_BARGE_DIR", raising=False)
    w = MainWindow(viewer_backend="software")
    w.load_example()
    w.resize(1024, 720)
    w.show()
    yield w
    w._dirty = False
    w.close()
    app.processEvents()


def test_first_entry_presets_live_and_retention(window):
    project = window._project
    window._mode_actions["stability"].trigger()
    host = window._stability_host
    pane = host.bulker
    assert pane is host.tabs.currentWidget()
    assert pane.result is None and pane.study.case == "ore"
    assert pane.study.total.kg == 65573200
    assert pane.cargo.rowCount() == 5 and pane.tanks.rowCount() == 6
    assert not pane.ship.grab().isNull()
    pane.run.click()
    assert pane.result.gm == pytest.approx(6.091607778)
    assert not pane.plot.grab().isNull()
    pane.inputs[0].setValue(8000)
    assert pane.result is None and pane.metrics[3].text() == "—"
    pane.case.setCurrentIndex(1)
    assert pane.study.case == "grain" and pane.result is None
    pane.live.click()
    old = pane.result
    pane.inputs[5].setValue(50)
    assert pane.result != old and pane.study.fractions[0] == .5
    assert pane.study.reference.gm == 3.148
    pane.case.setCurrentIndex(0)
    assert pane.inputs[0].value() == 8000
    pane.reset.click()
    assert pane.inputs[0].value() == 11000
    pane.case.setCurrentIndex(1)
    assert pane.inputs[5].value() == 50
    host.back_button.click()
    assert host.open_button.isVisibleTo(host)
    window.open_stability_example()
    assert host.study is not None
    window._set_mode("model")
    window.open_training_bulker()
    assert pane is host.tabs.currentWidget() and pane.inputs[5].value() == 50
    assert window._project is project


def test_loading_drawing_uses_geometry_and_edits(window):
    from dataclasses import replace
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from anystability.reference import bulker
    from anymarine.qtapp.bulker import draw_loading

    def render(model):
        image = QImage(640, 250, QImage.Format.Format_RGB32)
        image.fill(0xffffff)
        with QPainter(image) as painter:
            draw_loading(painter, QRectF(image.rect()), model)
        return image

    model = bulker.load("ore").arrangement
    box = model.cargo[0]
    single = replace(model, cargo=(box,), ballast=())
    moved = replace(box, load=replace(box.load, x=60))
    assert render(single) != render(replace(single, cargo=(moved,)))
    assert render(single) != render(replace(single, plan=((0, 0), (90, 15), (193, 0), (90, -15))))
    window.open_training_bulker()
    pane = window._stability_host.bulker
    before = pane.ship.grab().toImage()
    pane.inputs[0].setValue(0)
    empty = pane.ship.grab().toImage()
    assert before != empty
    pane.inputs[len(model.cargo)].setValue(75)
    assert pane.ship.grab().toImage() != empty


def test_refused_calculation_clears_curve_and_recovers(window):
    window.open_training_bulker()
    p = window._stability_host.bulker
    p.live.click()
    assert p.result
    for spin in p.inputs[:4]:
        spin.setValue(0)
    assert p.result is None and p.compare.item(6,1).text() == "—"
    assert "deck or keel" in p.status.text()
    assert p.study.holds[4].kg == 10e6
    p.reset.click()
    assert p.result and "QUERY_DEGENERATE" not in p.status.text()


def test_invalid_edit_rolls_back(window, monkeypatch):
    window.open_training_bulker()
    p = window._stability_host.bulker
    p.run.click()
    old = p.study
    def refuse(*args, **kwargs):
        raise ServiceError("Unavailable")
    monkeypatch.setattr(p.service, "training_bulker", refuse)
    p.inputs[0].setValue(0)
    assert p.inputs[0].value() == 11000 and p.study is old
    assert p.result is None and p.status.text() == "Unavailable"


def test_older_owner_retains_other_examples(window, monkeypatch):
    previous = stability_service.importlib.import_module
    def missing(name, *args, **kwargs):
        if name == "anystability.reference.bulker":
            raise ModuleNotFoundError(name)
        return previous(name, *args, **kwargs)
    monkeypatch.setattr(stability_service.importlib, "import_module", missing)
    window._set_mode("stability")
    host = window._stability_host
    assert host.bulker is None and host.open_button.isVisibleTo(host)
    assert "PROVIDER_UNAVAILABLE" in host.bulker_button.toolTip()
    host.open_legacy_box()
    assert host.study is not None
    with pytest.raises(ServiceError):
        ApplicationService().training_bulker("ore", allow_reference=True)


def test_hydro_completion_and_cancellation(window, monkeypatch, tmp_path):
    """Exercise the actual Qt signal path with a disposable fixture child."""
    from PySide6.QtCore import QProcess, QElapsedTimer
    from anymarine.qtapp import bulker_rao as ui
    from anymarine import bulker_rao as model
    import json

    window.open_training_bulker()
    pane = window._stability_host.bulker
    pane.open_hydro()
    d = pane.hydro
    assert d.estimate and d.inertia_mode.currentIndex() == 0
    assert d.radius_labels[0].text() == "8.583"
    d.inertia_mode.setCurrentIndex(1)
    d.run.click()
    assert d.process is None and "positive" in d.status.text()
    script = tmp_path/"fixture.py"
    script.write_text("""import json,sys,pathlib
p=pathlib.Path(sys.argv[1])
data=json.loads((p/'inputs.json').read_text())
out=json.loads(sys.argv[2])
out['inputs']=data
out['mesh_profile']=data['mesh']
(p/'response.json').write_text(json.dumps(out))
""")
    assert d.mesh.currentData() == "section3"
    fixture = dict(periods=model.PERIODS, dofs=model.DOFS, panels=model.panel_count("section3"),
                   response=[[[3,4]]*6]*len(model.PERIODS),
                   reciprocity=dict(exceeds=True,added_mass=dict(max=.01),radiation_damping=dict(max=.03)))
    class Child(QProcess):
        def start(self, exe, args):
            assert args[-2] == "anymarine.bulker_rao"
            return super().start(exe, [str(script), args[-1], json.dumps(fixture)])
    monkeypatch.setattr(ui, "QProcess", Child)

    def wait():
        timer = QElapsedTimer()
        timer.start()
        while d.process is not None and timer.elapsed() < 8000:
            QApplication.processEvents()
        assert d.process is None

    for control,x in zip(d.radii,(12,48,49)):
        control.setValue(x)
    d.run.click()
    wait()
    assert "Resolution warning" in d.status.text()
    assert d.grid.cell("heave").series()[0].ys[0] == 5
    d.mode.setCurrentIndex(1)
    assert d.grid.cell("roll").series()[0].ys[0] == pytest.approx(53.130102)
    d.mesh.setCurrentIndex(d.mesh.findData("original"))
    assert d.response is None
    d.mesh.setCurrentIndex(d.mesh.findData("section3"))
    d.heading.setCurrentIndex(1)
    assert d.response is None
    d.run.click()
    assert not d.mesh.isEnabled()
    d.stop.click()
    wait()
    assert d.response is None and d.status.text() == "Cancelled"
    pane.inputs[1].setValue(100)
    assert all(r.value() == 0 for r in d.radii)
    d.inertia_mode.setCurrentIndex(0)
    pane.reset.click()
    d.run.click()
    wait()
    assert "radii" not in d.spec and d.spec["inertia"] == d.estimate
    assert d.response is not None
    before = d.estimate
    pane.inputs[5].setValue(30)
    assert d.estimate != before and d.response is None
    pane.case.setCurrentIndex(1)
    assert d.radius_labels[0].text() == "9.085"
    assert d.radius_labels[0].isVisibleTo(d)
    d.close()
