"""No licence or native solver required."""
import os
from types import SimpleNamespace
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from anymarine.qtapp.study_start import StudyStart
from anymarine import workflow_job


@pytest.fixture
def dialog():
    app = QApplication.instance() or QApplication([])
    d = StudyStart(None)
    d.show()
    app.processEvents()
    yield d
    d.reject()
    d.deleteLater()
    app.processEvents()


def test_mass_path_is_explicit_and_edit_invalidates_output(dialog, monkeypatch):
    d = dialog
    d.routes.setCurrentRow(1)
    calls = []
    monkeypatch.setattr(d, "_run", lambda mode, **kw: calls.append((mode, kw)))
    d.set_source("hull.gdf")
    assert not calls and d.known.isVisible() and not d.mass.isVisible()
    d.prepare.click()
    assert not calls and "radius" in d.message.text()
    d.routes.setCurrentRow(2)
    d.set_source("hull.gdf")
    assert calls == [("mass", {"density": 1025., "triangles": False})]
    d.mode = "prepare"
    d._report(dict(model="hull.owd", headings_deg=[12.5], panels=80, mass_kg=8000))
    assert d.out.isVisible() and not d.form.isVisible()
    d.edit_model.click()
    assert not d.out.isVisible() and d.form.isVisible()
    d.routes.setCurrentRow(3)
    assert d.vessel_actions.isVisible()


def test_result_routes_separate_sim_and_pressure(dialog, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(dialog, "_run", lambda mode, **kw: calls.append((mode, kw)))
    dialog.routes.setCurrentRow(4)
    dialog.set_source("ship.sim")
    assert calls[-1][0] == "vessels" and dialog.out.isHidden()
    dialog.mode = "vessels"
    dialog._report(dict(vessels=["One", "Two"]))
    assert not dialog.flex.isEnabled()
    dialog.ship.setCurrentIndex(1)
    assert dialog.flex.isEnabled()
    p = tmp_path / "results.owr"
    p.touch()
    monkeypatch.setattr(dialog.exchange, "scan", lambda: None)
    dialog.set_source(p)
    dialog.pressure_only.click()
    assert dialog.exchange.want_pressures.isChecked() and not dialog.exchange.want_raos.isChecked()
    dialog.routes.setCurrentRow(5)
    dialog.set_source(p)
    assert dialog.out.isHidden()
    dialog.check.click()
    assert calls[-1][0] == "restoring"


def test_wrong_mass_and_mismatched_ledger_refuse_before_native_call(monkeypatch, tmp_path):
    pytest.importorskip("anystability.hydro_inputs")
    pytest.importorskip("anyfileio.panel_mesh")
    monkeypatch.setattr(workflow_job, "panels", lambda *a, **k: (None, dict(volume_m3=5, cb_m=[0,0,-1])))
    target = tmp_path/"model.owd"
    opts = dict(output=str(target), density=1000)
    with pytest.raises(ValueError, match="Known mass"):
        workflow_job.prepare("body", dict(opts, expected=4000))
    with pytest.raises(ValueError, match="does not balance"):
        workflow_job.prepare("body", dict(opts, loading=[[5000,1,0,0,3,2,1]]))
    assert not list(tmp_path.iterdir())


def test_scan_does_not_touch_wave_ordinates_or_pressures(tmp_path):
    import numpy as np
    reader = pytest.importorskip("anyfileio.marine_inputs")
    f = tmp_path / "source.owr"
    f.touch()
    d = SimpleNamespace(state=3, LoadResults=lambda _: None, headings=[22.5, 90],
                        panelGeometry={"objectId": np.array([-1, 2, 2])})
    api = SimpleNamespace(Diffraction=lambda **kwargs: d, DiffractionState=SimpleNamespace(CalculationComplete=3),
                          DLLVersion=lambda: "fixture")
    data = reader.orcina_data(f, mode="scan", api=api)
    assert data["body_ids"] == [2] and data["headings_deg"] == [22.5, 90]

def test_loading_converts_baseline_to_waterline():
    pytest.importorskip("anystability.hydro_inputs")
    from anymarine.qtapp.study_start import LoadingDialog
    app = QApplication.instance() or QApplication([])
    form = LoadingDialog([[100., 2., 0., 6., 10., 4., 2.]], None)
    form.datum.setCurrentIndex(1)
    form.draft.setText("8")
    form.accept()
    assert form.mass["cg_m"] == [2., 0., -2.]
    form.deleteLater()
    app.processEvents()


def test_blank_start_and_clear(dialog, monkeypatch):
    d = dialog
    calls = []
    monkeypatch.setattr(d, "_run", lambda mode, **kw: calls.append(mode))
    for _ in range(2):
        assert d.route is None and d.vessel_actions.isVisible()
        assert not any(field.text() for field in d.fields.values())
        assert not d.path.text() and not d.periods.text() and not d.mass_check.text()
        assert not d.exchange.folder.text() and not d.exchange.headings.text()
        assert not d.exchange.want_raos.isChecked() and not d.exchange.want_pressures.isChecked()
        assert d.headings.columnCount() == 1 and not d.headings.item(0, 0).text()
        assert d.ledger.isEnabled() and d.loading is None and not d.triangles.isChecked()
        d.fields["cg"].setText("2")
        d.mass_check.setText("1000")
        d.periods.setText("10")
        d.headings.item(0, 0).setText("30")
        d._column(1)
        d.triangles.setChecked(True)
        d.set_source("hull.gdf")
        assert d.fields["cg"].text() == "2" and d.mass_check.text() == "1000"
        assert d.known.isVisible() and d.mass.isVisible() and d.prepare.isEnabled()
        d.clear_inputs.click()
    assert calls == []


def test_blank_study_accepts_models_and_results(dialog, monkeypatch):
    d = dialog
    calls = []
    monkeypatch.setattr(d, "_run", lambda mode, **kw: calls.append(mode))
    monkeypatch.setattr(d.exchange, "scan", lambda: calls.append("scan"))
    d.set_source("hull.owd")
    assert d.out.isVisible() and not d.form.isVisible()
    d._solved("hull.owr")
    assert d.check.isVisible()
    d.set_source("ship.sim")
    assert d.sim_controls.isVisible() and d.check.isVisible() and d.solved is None
    d.mode = "vessels"
    d._report(dict(vessels=["One"]))
    assert d.flex.isEnabled() and d.check.isEnabled()
    d.set_source("ship.owr")
    assert d.check.isEnabled() and d.out.isVisible() and d.check.isVisible()
    d.pressure_only.click()
    assert d.exchange.want_pressures.isChecked() and not d.exchange.want_raos.isChecked()
    assert calls == ["grid", "vessels"]
    d.routes.setCurrentRow(1)
    assert d.fields["density"].text() == "1025" and d.headings.columnCount() == 5
    d.routes.setCurrentRow(0)
    assert not d.fields["density"].text() and not d.exchange.want_pressures.isChecked()
