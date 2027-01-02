"""What the heater picture claims: a part the heater reports is drawn as reported, and one it doesn't is not made up."""
import json
import math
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
             dict(phase="running", gear=5), dict(phase="running", gear=5, pump_on=False), dict(phase="standby"), dict(phase="priming"), dict(phase="unknown"), dict(phase="unknown", pump_on=True)]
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
        [False, False, False, "Not reported", "Not reported", "Not reported"],      # Webasto Cronus never says what it is doing
        [True, False, False, "Running", "Not reported", "Not reported"],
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


def test_the_air_only_ever_moves_forward():
    """Its place is added up picture by picture: running time times the fan's present speed throws it about whenever that changes."""
    js = (ROOT / "heater_app/web/scene.js").read_text(encoding="utf-8")
    out = subprocess.run(["node", "-e", re.search(r"^  const AIR_ROUND = .*;$", js, re.M)[0] + re.search(r"^  const airMove = .*;$", js, re.M)[0] + """
      const moves = []; let at = 0;
      for (let i = 0; i < 40000; i++) {                       // twenty minutes with the fan always changing
        const next = airMove(at, 1 / 30, 0.5 + 0.5 * Math.sin(i / 50)); moves.push((next - at + AIR_ROUND) % AIR_ROUND); at = next;
      }
      console.log(JSON.stringify([Math.min(...moves), Math.max(...moves), AIR_ROUND]));"""], capture_output=True, text=True, check=True).stdout
    least, most, round_ = json.loads(out)
    assert least >= 0 and most <= 3.2 / 30 + 1e-6
    for shader in (js, (ROOT / "android/app/src/main/assets/scene/heater.frag").read_text(encoding="utf-8")):
        air = shader[shader.index("// Air: cool in"):shader.index("vec3 bc=vec3(")]
        assert "uFlow" in air and not re.search(r"\bT\b", air)      # no clock in it, so nothing jumps when the clock starts again
        assert f"mod(i.x,{round_}.)" in shader                      # and the pattern joins up where the place starts again


def _shaders():
    js = (ROOT / "heater_app/web/scene.js").read_text(encoding="utf-8")
    return re.search(r"const FS_SCENE = `([^`]*)`", js)[1], (ROOT / "android/app/src/main/assets/scene/heater.frag").read_text(encoding="utf-8")


def test_both_apps_draw_the_same_heater():
    """Run node tools/gen_looks.js from the android folder after changing scene.js."""
    windows, android = _shaders()
    assert windows.strip() == android.strip()


def test_the_burner_fan_would_pump():
    """Both wheels turn the same way, on one shaft. The burner wheel's blades trail that turn at a steady 30 degrees from eye to rim, and the
    slots of the burner head lean the way the air comes round, so the corkscrew between them runs with the wheel and not against it."""
    shader, _ = _shaders()
    wheel = shader[shader.index("// Burner fan:"):shader.index("// Burner head:")]
    assert "th=atan(p.z,p.y)-uFan" in wheel and "a=atan(p.z,p.y)-uFan" in shader
    lean = float(re.search(r"mod\(th\+([\d.]+)\*log\(", wheel)[1])
    assert 25 < math.degrees(math.atan(1 / lean)) < 35
    head = shader[shader.index("// Burner head:"):shader.index("// Slotted plate")]
    assert re.search(r"mod\(a\+l\*[\d.]+\+", head)
    assert re.search(r"atan\(p\.z,p\.y\)-s\*[\d.]+", shader[shader.index("vec2 cork("):])
    # eight blades: the most a frame may turn the fan is far below half their gap
    js = (ROOT / "heater_app/web/scene.js").read_text(encoding="utf-8")
    blades = int(re.search(r"BLADE_GAP = Math\.PI / (\d+)", js)[1])
    assert "k=.7853982" in wheel and math.pi / blades * 0.3 < 0.7853982 * 0.3


def test_the_burner_air_joins_up_where_its_place_starts_again():
    shader, _ = _shaders()
    parts = shader[shader.index("vec2 cork("):]
    steps = [float(x) for x in re.findall(r"6\.2832\*\([^;]*?-uFlow\*([\d.]+)", parts)]
    assert len(steps) == 2 and all((64 * x).is_integer() for x in steps)


def test_labels_point_at_the_same_parts_in_both_apps():
    js = (ROOT / "heater_app/web/scene.js").read_text(encoding="utf-8")
    kt = (ROOT / "android/app/src/main/kotlin/com/dieselheater/app/ui/scene/SceneMath.kt").read_text(encoding="utf-8")
    win = {k: [float(x) for x in v.split(",")] for k, v in re.findall(r"(\w+): \[([-\d., ]+)\]", re.search(r"const PARTS = \{(.*?)\};", js)[1])}
    app = {k: [float(x.strip().rstrip("f")) for x in v.split(",")] for k, v in re.findall(r'"([\w ]+)" to floatArrayOf\(([^)]*)\)', kt)}
    app["Soot"] = [float(x.strip().rstrip("f")) for x in re.search(r"SOOT_MARK = floatArrayOf\(([^)]*)\)", kt)[1].split(",")]
    names = dict(fan="Fan", plug="Glow plug", burner="Burner", exchanger="Exchanger", pump="Fuel pump", soot="Soot")
    assert {n: win[k] for k, n in names.items()} == {n: app[n] for n in names.values()}
    # on the burner tube, whose radius is 0.41
    assert abs(win["burner"][1]) < 0.45 and abs(win["soot"][1]) < 0.45


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_calm_mode_draws_the_same_parts():
    """The housing round the burner fan, the two ports and the slotted plate; air going round only while the fan turns."""
    src = (ROOT / "heater_app/web/app.js").read_text(encoding="utf-8")
    fn = src[(i := src.index("function renderStill(")):src.index("\n}\n", i) + 3]
    js = ("const el={dataset:{}};const $=()=>el,lookKey=()=>'',esc=String,heatColor=()=>'red',FUEL_PROFILES={diesel:{mid:'gold'}};"
          "const partWords=()=>({fan:'a',burner:'b',pump:'c',plug:'d'});" + fn
          + "const at=(fan)=>{renderStill({},null,{fan,flame:fan,glow:0,pump:fan,heat:fan});return el.innerHTML};console.log(JSON.stringify([at(1),at(0)]))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    on, off = json.loads(out.stdout)
    for part in ("housing", "intake", "exhaust", "plate"):
        assert f'data-p="{part}"' in on and f'data-p="{part}"' in off
    assert 'data-p="air"' in on and 'data-p="air"' not in off
