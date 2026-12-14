import json
from types import SimpleNamespace

import pytest

from anymarine import cli, orcawave, reference_comparison
from conftest import requires_qt


@pytest.fixture
def bridge(monkeypatch):
    body = dict(name="Box", mass_kg=10., centre_of_mass_m=[0., 0., 0.],
                display_mesh=dict(positions=[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]], triangles=[[0, 1, 2]]))
    data = dict(body=body, periods_s=[4., 6.], headings_deg=[0.], raos=[[[1., -2.]]*6]*2,
                provider_version="12.0a", water_depth_m=None, source_sha256="a"*64,
                phasor="exp(-i omega t)", reporting_origin_m=[0.]*3, units=["m/m"]*3+["rad/m"]*3)
    data["raos"] = [data["raos"]]
    api = SimpleNamespace(read_raos=lambda path: data)
    monkeypatch.setattr(orcawave, "_bridge", lambda: api)
    return api


def test_reference_and_pressure_commands(bridge, tmp_path):
    path = tmp_path / "ref.json"
    command = ["orcawave", "raos", "test.owr", str(path)]
    assert cli.main(command) == 0
    data = reference_comparison.load(path)
    assert reference_comparison.motion_rao(data, source=0, heading=0., period=6.) == [1-2j]*6
    assert cli.main(command) == 1
    assert reference_comparison.load(path) == data
    bridge.read_pressures = lambda path, **kw: SimpleNamespace(to_dict=lambda: kw)
    out = tmp_path / "pressure.json"
    assert cli.main(["orcawave", "pressures", "test.owr", str(out), "--body-id", "2",
                     "--heading-deg", "90", "--composition", "total_with_source_motion"]) == 0
    assert json.loads(out.read_text()) == dict(body_id=2, heading_degrees=90, composition="total_with_source_motion")


@requires_qt
def test_open_reference_and_preserve_on_failure(bridge, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow(viewer_backend="software")
    try:
        monkeypatch.setattr(window, "_confirm_discard", lambda: True)
        monkeypatch.setattr(window, "_ask_open_file", lambda *_: "box.owr")
        window.open_orcawave_raos()
        data = window._rao.reference_view.data
        assert data["sources"][0]["program"] == "OrcaWave"
        binding = window._reference_binding
        warnings = []
        monkeypatch.setattr(window, "_notify_warning", lambda *args: warnings.append(args))
        bridge.read_raos = lambda _: (_ for _ in ()).throw(ValueError("invalid"))
        window.open_orcawave_raos()
        assert warnings and window._reference_binding is binding
        monkeypatch.setattr(window, "_ask_open_file", lambda *_: "")
        window.open_orcawave_raos()
        assert len(warnings) == 1 and window._reference_binding is binding
    finally:
        window._dirty = False
        window.close()
        app.processEvents()
