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
    if w._stability_host and w._stability_host.bulker:
        monkeypatch.setattr(w._stability_host.bulker, "confirm_replace", lambda: True)
    w.close()
    app.processEvents()


def test_first_entry_presets_live_and_retention(window):
    project = window._project
    window._mode_actions["stability"].trigger()
    host = window._stability_host
    assert host.bulker is None and host.reference is None
    window._examples_menu.actions()[0].trigger()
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
    host.open_bulker()
    host.retry()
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
    d._set_table([180])
    d._table_edited()
    assert d.run.text() == "Run 1 heading"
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
    original = d.runs[0]
    window._set_mode("rao")
    view = window._loading_views
    assert view.heading.count() == 1 and view.heading.currentData() == 180
    assert not view.heading.isEnabled()
    assert view.grid.cell("heave").series()[0].ys[0] == 5
    d.heading.setCurrentIndex(1)
    assert not d.rerun.isEnabled()
    assert d.response is None and "135" in d.status.text()
    d.heading.setCurrentIndex(0)
    assert d.selected == 0 and d.process is None and d.runs == (original,)
    assert view.grid.cell("heave").series()[0].ys[0] == 5
    d.heading.setCurrentIndex(1)
    d.history.setCurrentIndex(1)
    assert d.rerun.isEnabled() and d.heading.currentData() == 180
    fixture["backend"] = "different"
    d.rerun.click()
    assert not d.rerun.isEnabled() and not pane.case.isEnabled()
    wait()
    assert d.runs == (original, d.runs[1]) and d.spec == original["inputs"]
    assert "differs" in d.status.text() and "backend" in d.status.text()
    flow = window._workflow
    assert "exceeds 2%" in flow.hint.text()
    d.view_rao.click()
    assert window._mode == "rao" and flow.target == "animate"
    flow.next.click()
    assert window._mode == "waves" and window._loading_views.timer.isActive()
    flow.buttons["loading"].click()
    assert not window._loading_views.timer.isActive()
    d.mode.setCurrentIndex(1)
    assert d.grid.cell("roll").series()[0].ys[0] == pytest.approx(53.130102)
    # Separate solves at non-adjacent angles must use the angle, not the combo index.
    d.heading.setCurrentIndex(2)
    fixture["response"] = [[[6, 8]]*6]*len(model.PERIODS)
    d.run.click()
    wait()
    window._set_mode("rao")
    assert [view.heading.itemData(i) for i in range(view.heading.count())] == [180, 90]
    assert view.heading.isEnabled() and view.heading.currentIndex() == 1
    for row, angle, run, amplitude in [(0, 180, 1, 5), (1, 90, 2, 10), (0, 180, 1, 5)]:
        view.heading.setCurrentIndex(row)
        assert d.heading.currentData() == angle and d.selected == run
        assert d.process is None and len(d.runs) == 3
        assert view.grid.cell("heave").series()[0].ys[0] == amplitude
    fixture["response"] = [[[3, 4]]*6]*len(model.PERIODS)
    d.mesh.setCurrentIndex(d.mesh.findData("original"))
    d.heading.setCurrentIndex(2)
    assert d.response is None
    d.mesh.setCurrentIndex(d.mesh.findData("section3"))
    d.heading.setCurrentIndex(1)
    assert d.response is None
    d.run.click()
    assert not d.mesh.isEnabled()
    d.stop.click()
    wait()
    assert d.response is None and d.status.text() == "Cancelled"
    assert not d.animate.isEnabled() and not d.view_rao.isEnabled()
    assert flow.target == "hydro" and pane.case.isEnabled()
    pane.inputs[1].setValue(100)
    assert all(r.value() == 0 for r in d.radii)
    d.inertia_mode.setCurrentIndex(0)
    pane.reset.click()
    d.run.click()
    wait()
    assert "radii" not in d.spec and d.spec["inertia"] == d.estimate
    assert d.response is not None
    window._set_mode("rao")
    view = window._loading_views
    assert view.grid.cell("heave").series()[0].ys[0] == 5
    view.quantity.setCurrentIndex(1)
    assert view.grid.cell("pitch").series()[0].ys[0] == pytest.approx(53.130102)
    import numpy as np
    view.animate.click()
    assert view.mode == "waves" and view.timer.isActive()
    saved = d.response.copy()
    view.height_slider.setValue(60)
    assert view.wave_height.value() == 6 and view.timer.isActive()
    view.reset_height.click()
    assert view.wave_height.value() == 2 and view.height_slider.value() == 20
    view.slider.setValue(250)
    assert not view.timer.isActive()
    # Fixture RAO is 3+4i on every axis. A quarter period gives +4.
    for part in view.parts.values():
        matrix = part.transform
        np.testing.assert_allclose(matrix[:3,:3]@view.centre+matrix[:3,3], view.centre+4)
    np.testing.assert_allclose(view.points[:,2], np.sin(view.phase), atol=1e-12)
    view.wave_height.setValue(5)
    assert not view.timer.isActive() and view.fraction == .25
    np.testing.assert_allclose(view.points[:,2], 2.5*np.sin(view.phase), atol=1e-12)
    assert "Heave +10.000 m" in view.offsets.text()
    for part in view.parts.values():
        matrix = part.transform
        np.testing.assert_allclose(matrix[:3,:3]@view.centre+matrix[:3,3], view.centre+10)
    view.height_slider.setValue(0)
    assert not view.points[:,2].any()
    for part in view.parts.values():
        np.testing.assert_allclose(part.transform, np.eye(4))
    np.testing.assert_array_equal(d.response, saved)
    view.reset_height.click()
    view.slider.setValue(500)
    hull = view.parts["hull", "Hull"].transform
    np.testing.assert_allclose(hull[:3,:3]@view.centre+hull[:3,3], view.centre-3)
    window.open_training_bulker()
    before = d.estimate
    pane.inputs[5].setValue(30)
    assert d.estimate != before and d.response is None
    assert not view.grid.cell("heave").series()
    pane.case.setCurrentIndex(1)
    assert d.radius_labels[0].text() == "9.085"
    assert d.radius_labels[0].isVisibleTo(d)
    d.close()


def test_heading_table_batch_run_display_and_all_or_nothing(window, monkeypatch, tmp_path):
    import json
    import numpy as np
    from PySide6.QtCore import QElapsedTimer, QProcess
    from anymarine.qtapp import bulker_rao as ui
    from anymarine import bulker_rao as model

    window._examples_menu.actions()[0].trigger()
    pane = window._stability_host.bulker
    window._workflow.buttons["rao"].click()
    window._loading_views.edit_headings.click()
    d = pane.hydro
    assert d.isVisible() and d.table.isVisible()
    assert window._mode == "hydro" and window._hydro_action.isChecked()
    assert window._central_stack.currentWidget() is d and not d.isWindow()
    assert window._vessel_visible() and window._vessel_save.isEnabled()
    assert d.table.rowCount() == 5 and d.controls()["headings"] == [180, 135, 90, 45, 0]
    assert d.run.text() == "Run all 5 headings"
    assert d.directions.isVisible() and "45 wave cases" in d.summary.text()
    assert d.panels.text() == "Mesh" and d.panels.isVisible()
    script = tmp_path/"fixture.py"
    script.write_text("""import json,sys,pathlib
p=pathlib.Path(sys.argv[1])
data=json.loads((p/'inputs.json').read_text())
cfg=json.loads(sys.argv[2])
if data['heading']==cfg.get('fail'):
    sys.exit('solver failed')
out=dict(cfg['base'])
out['inputs']=data
out['mesh_profile']=data['mesh']
out['response']=[[[data['heading'],1]]*6]*len(out['periods'])
if data['heading']==cfg.get('wrong'):
    out['inputs']=dict(data,heading=0)
(p/'response.json').write_text(json.dumps(out))
""")
    cfg = dict(base=dict(periods=model.PERIODS, dofs=model.DOFS, panels=model.panel_count("section3"),
                         reciprocity=dict(exceeds=False, added_mass=dict(max=.01),
                                          radiation_damping=dict(max=.01))))
    launched = []
    class Child(QProcess):
        def start(self, exe, args):
            launched.append(args[-1])
            return super().start(exe, [str(script), args[-1], json.dumps(cfg)])
    monkeypatch.setattr(ui, "QProcess", Child)

    def wait():
        timer = QElapsedTimer()
        timer.start()
        while d.process is not None and timer.elapsed() < 20000:
            QApplication.processEvents()
        assert d.process is None

    d.inertia_mode.setCurrentIndex(1)
    for control, x in zip(d.radii, (12, 48, 49)):
        control.setValue(x)
    # Picking a row before Run controls the displayed result, never the solve scope.
    d.table.setCurrentCell(2, 0)
    assert d.directions.selected == 90
    d.run.click()
    assert d.progress.isVisible() and d.progress.maximum() == 5
    assert not window._mesh_action.isEnabled() and d.directions.selected == 180
    wait()
    assert window._mesh_action.isEnabled() and not d.progress.isVisible()
    assert d.grid.isVisible() and not d.directions.isVisible()
    assert len(launched) == 5 and d.selected == 0
    window._workflow.buttons["rao"].click()
    window._hydro_action.trigger()
    assert d.isVisible() and d.selected == 0 and window._mode == "hydro"
    assert [r["inputs"]["heading"] for r in d.runs[0]["runs"]] == [180, 135, 90, 45, 0]
    for row in (2, 0, 1, 2, 3, 4, 0):
        d.table.setCurrentCell(row, 0)
        assert d.heading.currentIndex() == row and d.selected == 0
        assert d.response[0, 0] == complex(d.table_headings[row], 1)
    assert len(launched) == 5
    launched.clear()
    d.table.item(0, 0).setText("nan")
    assert not d.run.isEnabled() and "below 360" in d.status.text()
    with pytest.raises(ValueError, match="heading table"):
        pane.save_to(tmp_path/"invalid.anyvessel")
    d.table.item(0, 0).setText("22.5")
    d.table.item(1, 0).setText("22.5")
    assert not d.run.isEnabled() and "twice" in d.status.text()
    d.table.item(1, 0).setText("135")
    assert d.run.isEnabled()
    assert [d.heading.itemData(i) for i in range(d.heading.count())] == [22.5, 135, 90, 45, 0]
    d.run.click()
    assert d.process is not None and not d.table.isEnabled() and not d.add_heading.isEnabled()
    wait()
    assert launched[0] != launched[1] and len(launched) == 5
    assert len(d.runs) == 2 and d.runs[1]["headings"] == [22.5, 135, 90, 45, 0]
    assert "heading" not in d.runs[1]["inputs"] and d.selected == 1
    first = d.response.copy()
    assert d.grid.cell("heave").series()[0].ys[0] == pytest.approx(np.hypot(22.5, 1))
    # Every calculated heading is displayed without a rerun or invalidation.
    d.table.setCurrentCell(2, 0)
    assert d.heading.currentData() == 90
    assert d.selected == 1 and len(d.runs) == 2 and not np.array_equal(d.response, first)
    assert d.grid.cell("heave").series()[0].ys[0] == pytest.approx(np.hypot(90, 1))
    assert d.controls()["headings"] == [22.5, 135, 90, 45, 0] and d.controls()["heading"] == 90
    window._set_mode("waves")
    view = window._loading_views
    assert [view.heading.itemData(i) for i in range(view.heading.count())] == [22.5, 135, 90, 45, 0]
    view.heading.setCurrentIndex(view.heading.findData(22.5))
    assert d.table.currentRow() == 0 and len(launched) == 5
    assert d.selected == 1 and d.heading.currentData() == 22.5 and d.response is not None
    assert view.motion is not None
    window._leave_loading()
    # A failed, wrong or cancelled heading keeps no partial result.
    count = len(d.runs)
    for key, value in (("fail", 90), ("wrong", 45)):
        cfg[key] = value
        d.run.click()
        wait()
        assert d.response is None and d.batch is None and len(d.runs) == count and d.selected == -1
        cfg.pop(key)
    d.run.click()
    d.stop.click()
    wait()
    assert d.response is None and len(d.runs) == count and d.status.text() == "Cancelled"
    d.history.setCurrentIndex(1)
    assert d.selected == 0 and d.response is not None and d.table.rowCount() == 5
    assert d.controls()["headings"] == [180, 135, 90, 45, 0]
    d.history.setCurrentIndex(2)
    assert d.selected == 1 and d.controls()["headings"][0] == 22.5
    d.presets.activated.emit(2)
    assert d.table.rowCount() == 8 and d.response is None
    d.close()


def test_variable_rows_switch_reset_and_empty(window):
    from anymarine.qtapp.bulker import AddLoadDialog
    window.open_training_bulker()
    pane = window._stability_host.bulker
    pane.live.click()
    original = pane.study
    for kind, name in enumerate(("Spare", "Trim tank", "Crane")):
        pane.tabs.setCurrentIndex(kind)
        dlg = AddLoadDialog(pane, kind)
        dlg.name.setText(name)
        dlg.fields["value"].setValue((30, 50, 25)[kind])
        dlg._submit()
        assert dlg.result(), dlg.error.text()
        assert pane.tables[kind].item(pane.tables[kind].rowCount()-1, 0).text() == name
    assert pane.result and pane.study.total.kg == pytest.approx(original.total.kg+30000+76500+25000)
    changed = pane.study
    pane.case.setCurrentIndex(1)
    assert not pane.study.custom
    pane.case.setCurrentIndex(0)
    assert pane.study == changed
    duplicate = AddLoadDialog(pane, 2)
    duplicate.name.setText("Crane")
    duplicate._submit()
    assert not duplicate.result() and duplicate.error.text() and pane.study == changed
    for i in (2, 1, 0):
        pane.tabs.setCurrentIndex(i)
        widget = pane.tables[i]
        widget.selectRow(widget.rowCount()-1)
        pane.remove_button.click()
    assert pane.study == original
    pane.change_rows(0, remove=0)
    assert pane.study.holds[0].name == "Hold 2"
    for kind in (0, 1):
        while pane.tables[kind].rowCount():
            pane.change_rows(kind, remove=0)
    assert not pane.inputs and not pane.study.ballast and not pane.study.holds
    pane.tabs.setCurrentIndex(2)
    pane.fixed.selectRow(0)
    assert not pane.remove_button.isEnabled()
    pane.reset.click()
    assert pane.study == original


def test_linked_modes_and_project_isolation(window):
    import numpy as np
    original = window._project
    window.open_training_bulker()
    pane = window._stability_host.bulker
    pane.change_rows(2, entry=("Deck cargo", 85, 0, 22, 10000))
    window._set_mode("model")
    view = window._loading_views
    assert ("fixed", "Deck cargo") in view.parts and view.surface is None
    view.calculate.click()
    assert pane.result and view.surface is not None
    window._set_mode("waves")
    old = view.points.copy()
    view.wave_height.setValue(4)
    np.testing.assert_allclose(view.points[:,2], 2*old[:,2])
    assert view.motion is None
    view.reset_height.click()
    view.heading.setCurrentIndex(1)
    assert pane.hydro.heading.currentData() == 135
    assert not np.allclose(old, view.points)
    view.play.click()
    assert view.timer.isActive()
    window._set_mode("rao")
    assert not view.timer.isActive() and not view.grid.cell("heave").series()
    window._leave_loading()
    assert window._project is original and window._central_stack.currentWidget() == window._viewport
    window.open_training_bulker()
    window._set_mode("model")
    window.load_example()
    assert window._central_stack.currentWidget() == window._viewport
    assert window._loading_views.mode is None


def test_vessel_edit_save_cancel_and_restore(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    window.open_training_bulker()
    p = window._stability_host.bulker
    p.change_rows(0, remove=0)
    p.change_rows(1, entry=("Tank", 105, 2, 0, 5, 3, 2), amount=50)
    p.run.click()
    ore = p._snapshot()
    p.case.setCurrentIndex(1)
    p.change_rows(2, entry=("Deck cargo", 90, 0, 20, 10000))
    p.run.click()
    grain = p._snapshot()
    project = window._project
    path = tmp_path/"edited.anyvessel"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    assert window._vessel_save.shortcut().toString() == "Ctrl+S"
    window._vessel_save.trigger()
    assert path.exists() and p.path == path and p.confirm_replace()
    p.inputs[0].setValue(3000)
    edited = p._snapshot()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    assert not p.open_from(path) and p._snapshot() == edited
    assert not window.close()
    bad = tmp_path/"bad.anyvessel"
    bad.write_text('{"broken": 0}')
    with pytest.raises(ValueError):
        p.open_from(bad)
    assert p._snapshot() == edited
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    window._vessel_open.trigger()
    assert p._snapshot() == grain
    p.case.setCurrentIndex(0)
    assert p._snapshot() == ore
    assert window._project is project
    window._leave_loading()
    assert window._actions["save"].shortcut().toString() == "Ctrl+S"


def test_blank_start_and_untouched_vessel_roundtrip(window, tmp_path):
    window.open_training_bulker()
    pane = window._stability_host.bulker
    path = tmp_path/"preset.anyvessel"
    pane.save_to(path)
    assert pane.open_from(path)
    assert pane.confirm_replace()
    assert not pane.study.custom and pane.result is None
    pane.case.setCurrentIndex(1)
    assert pane.study.case == "grain" and pane.result is None
    assert pane.confirm_replace()


def test_new_study_navigation_and_replacement(window, tmp_path, monkeypatch):
    project = window._project
    window._welcome.new_loading.click()
    pane, flow = window._stability_host.bulker, window._workflow
    assert flow.isVisible() and flow.buttons["loading"].isChecked()
    assert pane.case.isVisibleTo(flow) and pane.path is None
    assert all(not state.study.holds and not state.study.ballast and len(state.study.fixed) == 1
               for state in pane.saved.values())
    assert pane.result is pane.hydro is None
    window._leave_loading()
    window._set_mode("stability")
    flow.buttons["model"].click()
    assert window._loading_views.mode == "model" and flow.isVisible()
    flow.buttons["loading"].click()
    pane.change_rows(2, entry=("Stores", 92, 0, 12, 5000))
    assert flow.save.text().endswith("*")
    flow.buttons["model"].click()
    assert pane.result is None and flow.target == "calculate"
    flow.next.click()
    assert pane.result and flow.target == "hydro" and flow.buttons["stability"].isChecked()
    flow.next.click()
    assert pane.hydro.isVisible() and pane.hydro.process is None
    assert not pane.hydro.animate.isEnabled()
    assert window._central_stack.currentWidget() is pane.hydro and not pane.hydro.isWindow()
    flow.buttons["waves"].click()
    assert "Waves only" in flow.hint.text()
    pane.case.setCurrentIndex(1)
    assert pane.result is None and flow.target == "calculate"
    pane.case.setCurrentIndex(0)
    assert pane.result and flow.target == "hydro"
    path = tmp_path / "Stores.anyvessel"
    pane.save_to(path)
    assert not flow.save.text().endswith("*") and path.name in window._loading_views.title.text()
    flow.buttons["loading"].click()
    pane.change_rows(2, remove=1)
    with monkeypatch.context() as patch:
        patch.setattr(pane, "confirm_replace", lambda: False)
        window._examples_menu.actions()[0].trigger()
        assert pane.path == path and not pane.study.holds
        patch.setattr(pane, "confirm_replace", lambda: True)
        window._examples_menu.actions()[0].trigger()
        assert pane.path is None and len(pane.study.holds) == 5
    assert pane.open_from(path) and pane.result and pane.study.fixed[-1].name == "Stores"
    assert flow.target == "hydro"
    window._leave_loading()
    assert flow.isHidden() and window._project is project
    window._set_mode("stability")
    assert flow.isVisible() and pane.path == path


def test_recalculate_preserves_undisplayed_precision(window, tmp_path):
    from anymarine.vessel_file import Condition, write_vessel
    window.open_training_bulker()
    pane = window._stability_host.bulker
    holds = [h.kg for h in pane.study.holds]
    holds[0] -= 1.125
    fractions = [0.123456] + list(pane.study.fractions[1:])
    study, result = pane.service.training_bulker("ore", holds, fractions, allow_reference=True)
    path = tmp_path / "precise.anyvessel"
    write_vessel(path, "ore", False, dict(pane.saved, ore=Condition(study, result)), pane.service)
    assert pane.open_from(path)
    pane.run.click()
    assert pane.study == study and pane.result == result
    pane.inputs[1].setValue(8000)
    assert pane.study.holds[0].kg == holds[0] and pane.study.fractions[0] == fractions[0]


@pytest.mark.parametrize("topology, prefix", [("quad_first", "prism1"), ("triangles", "tri1")])
def test_panel_manager_custom_recipe_roundtrip(window, monkeypatch, tmp_path, topology, prefix):
    pytest.importorskip("anymesher.marine_panels")
    pytest.importorskip("anyfileio.panel_mesh")
    pytest.importorskip("anyhydro")
    window._examples_menu.actions()[0].trigger()
    pane = window._stability_host.bulker
    d = pane.hydro_workspace()
    d._set_mesh_profile("original")
    d._set_table([180, 22.5])
    d._table_edited()

    mesh = window._mesh_action
    assert mesh.text() == "Mesh" and mesh in window._mode_bar.actions()
    mesh.trigger()
    page = window._mesh_host.widget()
    assert page.headings == (180, 22.5)
    page.topology.setCurrentIndex(page.topology.findData(topology))
    page.spins[2].setValue(8)
    assert page.remesh()
    window._hydro_action.trigger()
    assert d.mesh.currentData() == "original"
    d.panels.click()
    assert window._mesh_host.widget() is page and page.isVisible()
    page.apply_button.click()
    assert not page.apply_button.isEnabled() and window._mode == "mesh"
    assert d.mesh.currentData() == prefix+"-5-22-8-4-0"
    path = tmp_path / "panels.anyvessel"
    pane.save_to(path)
    d._set_mesh_profile("original")
    monkeypatch.setattr(pane, "confirm_replace", lambda: True)
    assert pane.open_from(path)
    assert pane.hydro.controls()["mesh"] == prefix+"-5-22-8-4-0"
    assert pane.hydro.controls()["headings"] == [180, 22.5]


def test_hydro_workspace_reopens_all_saved_headings(window, tmp_path):
    from test_vessel_file import _batch_state, _save_batch

    window.open_training_bulker()
    pane = window._stability_host.bulker
    study, pose, settings, run = _batch_state(window._service, (180, 22.5, 90, 45, 0))
    path, _ = _save_batch(tmp_path, window._service, run, study, pose, settings)
    assert pane.open_from(path)
    window._hydro_action.trigger()
    page = pane.hydro
    assert page.isVisible() and page.heading.currentData() == 22.5
    assert page.grid.isVisible() and page.table.rowCount() == 5
    for row, heading in enumerate(settings["headings"]):
        page.table.setCurrentCell(row, 0)
        assert page.heading.currentData() == heading and page.selected == 0
        assert page.process is None and page.response is not None
    copy = tmp_path / "reopened.anyvessel"
    pane.save_to(copy)
    assert pane.open_from(copy)
    assert page.heading.currentData() == 0 and list(page.batch) == settings["headings"]
    assert page.runs == (run,)


def test_first_mesh_click_shows_hull_before_equilibrium(window, monkeypatch):

    window._examples_menu.actions()[0].trigger()
    pane = window._stability_host.bulker
    assert pane.result is None
    calls = []

    def refuse():
        calls.append("equilibrium")
        pane.status.setText("No balanced condition")
        return False

    monkeypatch.setattr(pane, "ensure_equilibrium", refuse)
    window._mode_bar.widgetForAction(window._mesh_action).click()
    page = window._mesh_host.widget()
    assert window._mode == "mesh" and window._mesh_action.isChecked()
    assert window._central_stack.currentWidget() is window._mesh_host
    assert page.isVisible() and page.window() is window and QApplication.activeModalWidget() is None
    assert not calls and page.view.hull_geometry is not None and page.body is None
    assert not page.view.arrays and not page.view.gdf_button.isEnabled()
    assert not page.apply_button.isEnabled() and not page.orcawave.isEnabled()
    assert page.remesh_button.isEnabled() and page.remesh_button.text() == "Generate mesh"
    page.remesh_button.click()
    assert "No balanced condition" in page.message.text()
    assert page.view.hull_geometry is not None and not page.apply_button.isEnabled()
    assert calls == ["equilibrium"] and pane.result is None
    pane.case.setCurrentIndex(1)
    other = window._mesh_host.widget()
    assert other is not page and other.study is pane.study and other.study.case == "grain"


def test_generate_default_mesh_reset_and_apply(window):
    window._examples_menu.actions()[0].trigger()
    pane = window._stability_host.bulker
    hydro = pane.hydro_workspace()
    hydro._set_mesh_profile("original")
    window._workflow.buttons["mesh"].click()
    page = window._mesh_host.widget()
    assert page.body is None and page.remesh()
    assert page.view.hull_geometry is None and page.apply_button.isEnabled()
    assert page.view.stats["hull"]["panels"] == 448
    page.reset_button.click()
    assert page.view.hull_geometry is not None and page.body is None
    assert not page.apply_button.isEnabled() and not page.view.data_button.isEnabled()
    assert page.remesh()
    page.apply_button.click()
    assert hydro.preview[:3] == (pane.study, pane.result, "original")
    assert pane.result is not None and hydro.process is None
    page.preset.setCurrentIndex(page.preset.findData("size"))
    assert page.size_controls.isVisible() and QApplication.activeModalWidget() is None
    page.size_button.click()
    assert not page.size_controls.isVisible()
    window._workflow.buttons["hydro"].click()
    assert hydro.isVisible() and window._mode == "hydro"


def test_project_mesh_is_embedded_and_rechecks_edit_permission(window, monkeypatch):
    from anymarine.domain import Body, BodyMesh, ProjectModel

    def triangle(z):
        return BodyMesh([(0, 0, z), (0, 1, z), (1, 0, z)], [(0, 1, 2)])

    body = Body("demo", "Demo", (0, 0, 0), 5., triangle(-1), hydro_lid=triangle(0))
    project = ProjectModel("Panels", (body,))
    window._set_project(project)
    window._mesh_action.trigger()
    page = window._mesh_host.widget()
    assert page.window() is window and page.isVisible() and not window._vessel_visible()
    page.refine.click()
    assert page.candidate and window._project is project
    with monkeypatch.context() as locked:
        locked.setattr(window, "_mesh_locked", lambda: True)
        page.apply.click()
        assert window._project is project and "busy" in page.message.text()
    page.apply.click()
    assert len(window._project.bodies[0].mesh.triangles) == 4
    assert window._dirty and not page.apply.isEnabled()
    window._mode_actions["model"].trigger()
    assert not page.isVisible()
