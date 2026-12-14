"""ExchangeWidget with a stand-in child process. No OrcaWave, ANYhydro or licensed call is made."""
import os
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QProcess  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from anymarine.qtapp import hydro_exchange  # noqa: E402
from anymarine.qtapp.hydro_exchange import ExchangeWidget, parse_headings, parse_scan  # noqa: E402

CHILD = r"""
import json, sys, time
mode, args = sys.argv[1], sys.argv[2:]
if mode == "hang":
    time.sleep(60)
if mode == "fail":
    sys.stderr.write("trace\nOrcaWave failed: nope\n")
    sys.exit(1)
if args[0] == "anymarine.workflow_job":
    print(mode if mode.startswith("{") or mode == "junk" else json.dumps(
        {"headings_deg": [0, 90.0], "body_ids": [0, 1]}))
    sys.exit(0)
action, out = args[2], args[4]
if mode == "empty":
    open(out, "w").close()
elif mode != "nowrite":
    with open(out, "x") as stream:
        stream.write("owr" if action == "solve" else "{}")
"""


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def fake(monkeypatch):
    class Fake:
        calls = []
        modes = {}

    def command(self, module_args):
        action = module_args[2] if module_args[0] == "anymarine" else "scan"
        Fake.calls.append(list(module_args))
        return sys.executable, ["-c", CHILD, Fake.modes.get(action, "ok"), *module_args]

    monkeypatch.setattr(ExchangeWidget, "_command", command)
    return Fake


@pytest.fixture
def widget(app, fake, tmp_path):
    fake.calls.clear()
    fake.modes.clear()
    w = ExchangeWidget()
    w.source = tmp_path / "hull.owr"
    w.source.write_text("x")
    w.folder.setText(str(tmp_path / "out"))
    w.set_source(w.source, headings=(0, 45))
    w.folder.setText(str(tmp_path / "out"))
    yield w
    w.cancel()
    w.deleteLater()


def wait(w, seconds=20):
    end = time.monotonic() + seconds
    while w.busy and time.monotonic() < end:
        QTest.qWait(20)
    assert not w.busy


def actions(fake):
    return [c[2] for c in fake.calls if c[0] == "anymarine"]


def test_parse_headings():
    assert parse_headings("0, 90;180 22.5") == [0.0, 90.0, 180.0, 22.5]
    assert parse_headings("") == []
    for bad in ("nan", "inf", "0, abc", "90 90.0"):
        with pytest.raises(ValueError):
            parse_headings(bad)


def test_parse_scan():
    assert parse_scan('{"headings_deg": [0, 90], "body_ids": [0]}') == ([0.0, 90.0], [0])
    for bad in ("[]", "junk", '{"headings_deg": [0, 0], "body_ids": [0]}',
                '{"headings_deg": [0], "body_ids": [true]}', '{"headings_deg": [0]}',
                '{"headings_deg": ["x"], "body_ids": [0]}', '{"headings_deg": [0], "body_ids": [-1]}'):
        with pytest.raises(ValueError):
            parse_scan(bad)


def test_prefill_and_reset(widget):
    assert widget.headings.text() == "0, 45"
    widget.results.setPlainText("old")
    widget._rao_path = widget.source
    assert widget.set_source(widget.source)
    assert widget.headings.text() == "" and widget.results.toPlainText() == ""
    assert not widget.view.isEnabled()


def test_pressure_only_makes_no_rao_call(widget, fake):
    widget.want_raos.setChecked(False)
    states = []
    widget.busy_changed.connect(states.append)
    widget.body.setValue(1)
    widget.headings.setText("0, 22.5, -10")
    widget.start()
    assert widget.busy and states == [True]
    wait(widget)
    assert states == [True, False]
    assert actions(fake) == ["pressures"] * 3
    first = fake.calls[0]
    assert first[5:] == ["--body-id", "1", "--heading-deg", "0.0", "--composition", "fixed_diffraction"]
    files = sorted(p.name for p in (widget.source.parent / "out").iterdir())
    assert files == ["hull_pressure_b1_h0_fixed.json", "hull_pressure_b1_h22p5_fixed.json",
                     "hull_pressure_b1_hm10_fixed.json"]
    assert not widget.view.isEnabled()
    assert widget.status.text().startswith("Done. 3 files")
    assert widget.results.toPlainText().count("hull_pressure") == 3


def test_rao_view_signal_only_on_click(widget):
    widget.want_pressures.setChecked(False)
    got = []
    widget.view_raos.connect(got.append)
    widget.start()
    wait(widget)
    assert got == []
    assert widget.view.isEnabled()
    widget.view.click()
    assert got == [str((widget.source.parent / "out" / "hull_raos.json").resolve())]


def test_existing_files_are_not_overwritten(widget):
    out = widget.source.parent / "out"
    out.mkdir()
    (out / "hull_raos.json").write_text("keep")
    widget.want_pressures.setChecked(False)
    widget.start()
    wait(widget)
    assert (out / "hull_raos.json").read_text() == "keep"
    assert (out / "hull_raos-2.json").exists()


def test_solve_runs_first_then_reads_new_owr(widget, fake):
    owd = widget.source.parent / "hull.owd"
    owd.write_text("x")
    assert widget.set_source(owd, solve=True, headings=(90,))
    assert widget.export.text() == "Solve and export"
    assert not widget.read_headings.isEnabled()
    widget.folder.setText(str(widget.source.parent / "out"))
    widget.start()
    wait(widget)
    assert actions(fake) == ["solve", "raos", "pressures"]
    owr = str((widget.source.parent / "out" / "hull.owr").resolve())
    assert fake.calls[0][3:] == [str(owd.resolve()), owr]
    assert fake.calls[1][3] == owr and fake.calls[2][3] == owr


def test_wrong_suffix_refused(widget, fake):
    widget.set_source(widget.source, solve=True)
    assert not widget.export.isEnabled()
    widget.start()
    assert fake.calls == [] and not widget.busy and ".owd" in widget.status.text()


def test_failure_is_collected_and_others_continue(widget, fake):
    fake.modes["pressures"] = "fail"
    widget.headings.setText("0, 90")
    widget.start()
    wait(widget)
    assert actions(fake) == ["raos", "pressures", "pressures"]
    assert "2 error(s)" in widget.status.text() and "OrcaWave failed: nope" in widget.status.text()
    assert (widget.source.parent / "out" / "hull_raos.json").exists()
    assert widget.view.isEnabled()
    assert "FAILED" in widget.results.toPlainText()


def test_solve_failure_skips_rest(widget, fake):
    owd = widget.source.parent / "hull.owd"
    owd.write_text("x")
    widget.set_source(owd, solve=True, headings=(0,))
    widget.folder.setText(str(widget.source.parent / "out"))
    fake.modes["solve"] = "fail"
    widget.start()
    wait(widget)
    assert actions(fake) == ["solve"]
    assert "skipped" in widget.status.text()


@pytest.mark.parametrize("mode", ["empty", "nowrite"])
def test_missing_or_empty_output_is_an_error(widget, fake, mode):
    widget.want_pressures.setChecked(False)
    fake.modes["raos"] = mode
    widget.start()
    wait(widget)
    assert "1 error(s)" in widget.status.text()
    assert not widget.view.isEnabled()


def test_cancel_kills_child_and_keeps_finished(widget, fake):
    fake.modes["pressures"] = "hang"
    widget.headings.setText("0, 90")
    widget.start()
    deadline = time.monotonic() + 20
    while "pressures" not in actions(fake) and time.monotonic() < deadline:
        QTest.qWait(20)
    while (widget._process is None or widget._process.state() != QProcess.ProcessState.Running) \
            and time.monotonic() < deadline:
        QTest.qWait(20)
    assert widget.stop.isEnabled()
    widget.cancel()
    wait(widget)
    assert widget.status.text().startswith("Cancelled. 1 file")
    assert actions(fake) == ["raos", "pressures"]
    assert widget.view.isEnabled()


def test_set_source_ignored_while_busy(widget, fake):
    fake.modes["raos"] = "hang"
    widget.start()
    assert not widget.set_source("")
    assert widget.busy
    assert not widget.folder.isEnabled() and not widget.export.isEnabled()
    widget.cancel()
    wait(widget)
    assert widget.set_source("") and widget.status.text() == "Choose a source to begin."


def test_validation_launches_nothing(widget, fake):
    widget.headings.setText("0, 0")
    widget.start()
    assert "twice" in widget.status.text()
    widget.headings.setText("")
    widget.start()
    assert "at least one" in widget.status.text()
    widget.headings.setText("0")
    widget.want_raos.setChecked(False)
    widget.want_pressures.setChecked(False)
    widget.start()
    assert "Select RAOs" in widget.status.text()
    widget.want_raos.setChecked(True)
    widget.folder.setText("")
    widget.start()
    assert "output folder" in widget.status.text()
    assert fake.calls == [] and not widget.busy


def test_scan_populates_and_checks_body(widget, fake):
    widget.read_headings.click()
    assert widget.busy
    wait(widget)
    assert fake.calls == [["anymarine.workflow_job", "scan", str(widget.source.resolve())]]
    assert widget.headings.text() == "0, 90"
    widget.body.setValue(5)
    widget.start()
    assert "Body ID 5" in widget.status.text() and actions(fake) == []


def test_scan_garbage_reported(widget, fake):
    fake.modes["scan"] = "junk"
    widget.headings.setText("7")
    widget.read_headings.click()
    wait(widget)
    assert "Could not read headings" in widget.status.text()
    assert widget.headings.text() == "7"


def test_scan_not_needed_when_typed(widget, fake):
    widget.want_raos.setChecked(False)
    widget.headings.setText("30")
    widget.start()
    wait(widget)
    assert actions(fake) == ["pressures"] and not any(c[0] == "anymarine.workflow_job" for c in fake.calls)


def test_start_failure_reported(widget, monkeypatch):
    monkeypatch.setattr(ExchangeWidget, "_command",
                        lambda self, args: (str(widget.source.parent / "no-such-program"), []))
    widget.want_pressures.setChecked(False)
    widget.start()
    wait(widget)
    assert "1 error(s)" in widget.status.text()


def test_heading_format_helper():
    assert hydro_exchange.format_heading(22.5) == "22.5" and hydro_exchange.format_heading(90.0) == "90"


def test_preserve_exact_pressure_headings_and_refuse_wrapped_duplicates():
    value = 22.51234567890123
    assert parse_headings(hydro_exchange.format_heading(value)) == [value]
    with pytest.raises(ValueError):
        parse_headings("-10 350")
