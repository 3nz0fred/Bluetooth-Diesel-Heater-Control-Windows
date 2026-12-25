"""What the heater picture claims: a part the heater reports is drawn as reported, and one it doesn't is not made up."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from heater_app.protocols.aa import AAProtocol
from heater_app.protocols.hcalory import HcaloryProtocol
from heater_app.simulator import IGNITION_S, PREHEAT_S, SELF_TEST_S
from test_demo_features import Demo
from test_neo import _status_5a25
from test_timers_and_extras import _hc

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("raw,phase,pump,glow", [
    (0x81, "self_test", False, False), (0xC1, "ignition", False, True), (0xE5, "ignition", True, True),
    (0xA5, "running", True, False),
    (0x85, "running", None, False),            # plainly heating, so a missing pump bit is no proof that it stands still
    (0x83, "ventilation", None, None), (0x00, "off", None, None), (0xFF, "fault", None, None),
])
def test_hcalory_reports_pump_and_glow_plug(raw, phase, pump, glow):
    p = HcaloryProtocol()
    p.parse(_hc(0xE5, 2))
    p.parse(_hc(raw, 3 if phase == "ventilation" else 2))
    assert (p.state.phase, p.state.pump_on, p.state.glow_on) == (phase, pump, glow)


def test_heatgenie_and_neo_report_the_pump():
    from test_supported_only import hg
    s = hg(state=1).state
    assert (s.phase, s.pump_on, s.glow_on) == ("ignition", False, False)
    from heater_app.protocols.neo import NeoProtocol
    for hz, on in ((0, False), (13, True)):
        f = bytearray(_status_5a25(state=3))
        f[16] = hz
        p = NeoProtocol()
        assert p.parse(bytes(f))
        assert (p.state.phase, p.state.pump_on, p.state.glow_on) == ("ignition", on, None)


def test_the_demo_heater_warms_its_glow_plug_before_it_pumps():
    d = Demo()
    from heater_app.protocols.aa import build
    d.sim.handle(build(3, 1))
    d.after(SELF_TEST_S + 1)
    s = d.p.state
    assert (s.phase, s.pump_on, s.glow_on, s.info["Fuel pump"]) == ("ignition", False, True, "0.0 Hz")
    d.after(PREHEAT_S)
    assert d.p.state.phase == "ignition" and d.p.state.pump_on and d.p.state.info["Fuel pump"] == "1.2 Hz"
    d.after(IGNITION_S)
    assert (d.p.state.phase, d.p.state.pump_on, d.p.state.glow_on) == ("running", True, False)


def test_a_heater_that_says_nothing_about_them_is_not_given_a_state():
    s = AAProtocol().state
    assert s.pump_on is None and s.glow_on is None


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_the_picture():
    src = (ROOT / "heater_app/web/app.js").read_text(encoding="utf-8")
    fns = "".join(src[(i := src.index(f"function {n}(")):src.index("\n}\n", i) + 3] for n in ("heaterParts", "partWords"))
    cases = [dict(phase="ignition"), dict(phase="ignition", pump_on=False, glow_on=True), dict(phase="ignition", pump_on=True, glow_on=True),
             dict(phase="ignition", pump_on=True, glow_on=False), dict(phase="self_test"), dict(phase="self_test", pump_on=False, glow_on=False),
             dict(phase="running", gear=5), dict(phase="running", gear=5, pump_on=False), dict(phase="standby"), dict(phase="priming")]
    js = ("const Readings=require('./heater_app/web/readings.js');const S={cfg:{}},Fmt={fuelTag:()=>'',sootTag:()=>''},fmtTemp=String;" + fns
          + f"console.log(JSON.stringify({json.dumps(cases)}.map(s=>{{s={{info:{{}},...s}};const p=heaterParts(s),w=partWords(s,p,null);"
            "return [p.pump>0,p.glow>0.3,p.flame>0,w.pump,w.plug,w.burner]})))")
    out = subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        [False, True, False, "Not reported", "On", "Lighting"],
        [False, True, False, "Off", "On", "Lighting"],
        [True, True, True, "Running", "On", "Lighting"],
        [True, False, True, "Running", "Off", "Lighting"],
        [False, False, False, "Off", "Not reported", "Off"],
        [False, False, False, "Off", "Off", "Off"],
        [True, False, True, "Running", "Off", "Level 5"],
        [False, False, True, "Off", "Off", "Level 5"],
        [False, False, False, "Off", "Off", "Off"],
        [True, False, False, "Running", "Off", "Off"],
    ]


def test_the_fan_never_looks_as_if_it_turns_backwards():
    """Alike blades that move half a gap or more between two pictures seem to turn the other way."""
    js = (ROOT / "heater_app/web/scene.js").read_text(encoding="utf-8")
    code = "\n".join(re.search(rf"^  const {n} = .*;$", js, re.M)[0] for n in ("BLADE_GAP", "fanTurn"))
    out = subprocess.run(["node", "-e", code + """
      const rows = [];
      for (const fps of [60, 30, 20, 10]) for (let v = 0.05; v <= 1.001; v += 0.05) rows.push([fps, v, fanTurn(1 / fps, v) / BLADE_GAP]);
      console.log(JSON.stringify({ rows, gap: BLADE_GAP }));"""], capture_output=True, text=True, check=True).stdout
    got = json.loads(out)
    assert all(0 < part <= 0.3001 for _, _, part in got["rows"])
    # at the usual 30 pictures a second or more the speed is steady and rises with the heater's fan
    for fps in (60, 30):
        speeds = [part * fps for f, v, part in got["rows"] if f == fps and v < 0.96]
        assert speeds == sorted(set(speeds))
    # the gap is the one that is drawn: six full blades and six short ones
    assert "k=1.0471976" in js and abs(got["gap"] * 2 - 1.0471976) < 1e-6
