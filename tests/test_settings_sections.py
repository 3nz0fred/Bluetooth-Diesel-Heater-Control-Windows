"""Where each heater setting goes on the Settings page (heater_app/web/sections.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "heater_app" / "web"
HEATERS = ROOT / "android" / "app" / "src" / "androidTest" / "resources" / "heaters.json"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def js(expression, *args):
    code = f"const S = require({json.dumps(str(WEB / 'sections.js'))}); const a = {json.dumps(args)}; console.log(JSON.stringify({expression}))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)


def test_turbo_choice_belongs_to_one_live_heater():
    live = dict(device={"address": "A"}, link="connected", fresh=True, status_age=0,
                state={"phase": "running"}, programmes_supported=True)
    cases = [live] + [dict(live, **change) for change in (
        {"device": {"address": "B"}}, {"fresh": False}, {"link": "reconnecting"},
        {"stop_only": "restricted"}, {"controls_locked": "locked"}, {"programmes_supported": False})]
    assert js("a.map(s => S.canPickTurbo(s, 'A'))", *cases) == [True] + [False] * 6


def test_held_shortcut_and_delayed_target_cannot_follow_a_switch():
    source = (WEB / "app.js").read_text(encoding="utf-8")
    hold = source[source.index("function bindHoldButton"):source.index("function openTurboSheet")]
    nudge = source[source.index("function nudgeTarget"):source.index("$('tMinus').addEventListener")]
    code = """
    const events = {}, sent = [], timers = [];
    const S = {snap:{device:{address:'A'}}, pending:{}, targetDraft:null};
    const st=()=>({set_temp:20}), countsF=()=>false, dialRange=()=>[5,35], safeRender=()=>{};
    const free=()=>true, sendTarget=v=>sent.push(v);
    const setTimeout=f=>timers.push(f), clearTimeout=()=>{}, requestAnimationFrame=()=>0;
    const btn={style:{setProperty(){}},classList:{add(){},remove(){}},setPointerCapture(){},
        addEventListener(k,f){events[k]=f}};
    """ + hold + nudge + """
    bindHoldButton(btn,()=>true,()=>sent.push('hold'));
    events.pointerdown({button:0});
    nudgeTarget(1);
    S.snap.device.address='B';
    timers.splice(0).forEach(f=>f());
    const stale=sent.splice(0);
    events.pointerdown({button:0});
    nudgeTarget(1);
    timers.splice(0).forEach(f=>f());
    events.keydown({key:'Enter',preventDefault(){}});
    events.keydown({key:'Enter',repeat:true,preventDefault(){}});
    console.log(JSON.stringify([stale,sent]));
    """
    result = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    stale, current = json.loads(result.stdout)
    assert stale == []
    assert current == ["hold", 21, "hold"]


def test_every_action_on_a_heater_names_the_heater_it_was_meant_for():
    source = (WEB / "app.js").read_text(encoding="utf-8")
    action = source[source.index("async function runAction"):source.index("$('estopBtn').addEventListener")]
    code = """
    const sent = [], S = {snap:{device:{address:'A'}}}, toast=()=>{}, safeRender=()=>{};
    const bridge = {call: async (...a) => { sent.push(a); return {ok:true}; }};
    """ + action + """
    (async () => {
      for (const m of ['turbo','reset_soot','set_tank','scene','factory_reset','set_fuel_type']) await runAction(m, [1], 'x');
      await runAction('change_pin', ['1'], 'x', 'B');
      console.log(JSON.stringify(sent));
    })();
    """
    sent = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert sent == [["heater_action", "A", m, [1]] for m in ("turbo", "reset_soot", "set_tank", "scene", "factory_reset")] \
        + [["set_fuel_type", 1], ["heater_action", "B", "change_pin", ["1"]]]         # the fuel type is this app's setting
    assert "bridge.call('change_pin'" not in source


def test_a_timer_draft_belongs_to_one_heater():
    code = "global.window = {}; global.Fmt = {key: () => ''}; (function (module) {" + (WEB / "timers.js").read_text(encoding="utf-8") + """
    })();
    const nodes = {}, calls = [];
    const node = () => ({querySelector: () => node(), hidden:false, dataset:{}, append(){}, addEventListener(k,f){this[k]=f}, setAttribute(){}, style:{}, classList:{add(){},toggle(){}}});
    const $ = (id) => nodes[id] ||= node();
    global.document = {createElement: node};
    const spec = {count:4, modes:[], fixed:false, per_day:false, reported:true, run_time:true, run_step:30};
    const S = {deviceKey:'A', snap:{family:'CBFF', device:{address:'A'}}};
    Fmt.timeField = node;
    window.Timers.init({$, S, caps:()=>({timers:spec}), st:()=>({timers:[]}), live:()=>true, controllable:()=>true, unit:()=>'C',
      toast(){}, bridge:{call: async (...a) => { calls.push(a); return {ok:true}; }}});
    (async () => {
      window.Timers.render();
      nodes.timerAdd.click();
      const dirty = !nodes.timerUndo.hidden;
      await nodes.timerSave.click();
      S.deviceKey = 'B'; S.snap.device.address = 'B';
      nodes.timerAdd.click();
      await nodes.timerSave.click();
      window.Timers.render();
      console.log(JSON.stringify([dirty, calls.map(c => [c[0], c[1], c[2]]), nodes.timerUndo.hidden]));
    })();
    """
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    dirty, calls, clean = json.loads(out.stdout)
    assert dirty and clean                                       # the new heater starts from its own timers
    assert calls == [["heater_action", "A", "set_timers"]] * 2


def specs(*keys):
    return [{"key": k, "group": "installer" if k == "pump_type" else ""} for k in keys]


def placed(settings, *keys):
    r = js("S.of(a[0], a[1])", specs(*keys), settings)
    return {k: [("  " if x["sub"] else "") + x["spec"]["key"] for x in v] for k, v in r.items()}


def test_settings_that_depend_on_another_follow_it():
    got = placed({"auto_start_stop": 1, "co_shutoff": 1}, "temp_unit", "startup_temp_diff", "co_limit", "language",
                 "auto_start_stop", "co_shutoff", "shutdown_temp_diff", "pump_type", "timer_enabled", "altitude_correction", "high_altitude")
    assert got == {
        "main": ["auto_start_stop", "  startup_temp_diff", "  shutdown_temp_diff", "high_altitude", "  altitude_correction",
                 "co_shutoff", "  co_limit"],
        "display": ["temp_unit", "language"], "timer": ["timer_enabled"], "installer": ["pump_type"]}


def test_they_go_while_the_other_is_off():
    got = placed({"auto_start_stop": 0, "co_shutoff": 0, "high_altitude": 0}, "auto_start_stop", "startup_temp_diff", "shutdown_temp_diff",
                 "co_shutoff", "co_limit", "high_altitude", "altitude_correction")
    assert got["main"] == ["auto_start_stop", "high_altitude", "  altitude_correction", "co_shutoff"]


def test_they_stay_when_the_switch_itself_is_not_offered():
    """A Sunster V2.1 lists the switch only in thermostat mode; the demo heater has a heating mode instead."""
    assert placed({"auto_start_stop": 0}, "startup_temp_diff", "shutdown_temp_diff")["main"] == ["startup_temp_diff", "shutdown_temp_diff"]


def test_a_difference_without_its_switch_stands_alone():
    assert placed({}, "startup_temp_diff")["main"] == ["startup_temp_diff"]      # HeatGenie


def test_a_setting_nobody_placed_is_still_shown():
    assert placed({}, "something_new", "auto_start_stop")["main"] == ["auto_start_stop", "something_new"]


def test_the_heaters_tank():
    aa = [{"key": "tank_volume", "options": [[0, "Off"], [1, "5 L"], [4, "20 L"]]}]
    assert js("S.tank(a[0], a[1])", aa, {"tank_volume": 4}) == {"sizes": [5, 20], "now": 20}
    assert js("S.tank(a[0], a[1])", aa, {"tank_volume": 0}) == {"sizes": [5, 20], "now": None}
    assert js("S.tank(a[0], a[1])", specs("temp_unit"), {}) is None


@pytest.mark.skipif(not HEATERS.is_file(), reason="needs the Android project")
def test_no_heater_loses_a_setting():
    """Every setting of every make is on the page, or is one that has its place elsewhere, or waits for its switch."""
    moved = {"tank_volume", "neo_tank", "reset_fuel", "sync_clock", "fuel_pump"}
    waits = {"startup_temp_diff": "auto_start_stop", "shutdown_temp_diff": "auto_start_stop", "co_limit": "co_shutoff"}

    def snapshots(o):
        if isinstance(o, dict):
            if isinstance(o.get("caps"), dict):
                yield o
            for v in o.values():
                yield from snapshots(v)
        elif isinstance(o, list):
            for v in o:
                yield from snapshots(v)
    found = list(snapshots(json.loads(HEATERS.read_text(encoding="utf-8"))))
    assert len(found) >= 10
    for snap in found:
        have, now = snap["caps"].get("settings") or [], (snap.get("state") or {}).get("settings") or {}
        shown = {x["spec"]["key"] for part in js("S.of(a[0], a[1])", have, now).values() for x in part}
        missing = {x["key"] for x in have} - shown - moved
        assert all(now.get(waits.get(k)) == 0 and waits[k] in shown for k in missing), missing
