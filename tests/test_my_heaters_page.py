"""Naming a heater in the real page, run in Edge against a stand-in for the app."""
import json
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from heater_app import config
from tests.test_unsupported import EDGE, ROOT, SAMPLES, gen_heaters

pytestmark = pytest.mark.skipif(not EDGE, reason="needs Edge")
A, B = "AA:BB:CC:DD:EE:FF", "AA:BB:CC:DD:EE:02"
PROBE = """
addEventListener('load', async () => {
  const $ = (id) => document.getElementById(id), out = {}, wait = async (ok) => { for (let i = 0; i < 200 && !ok(); i++) await new Promise((r) => setTimeout(r, 50)); return ok(); };
  const show = (m) => fetch('/show?' + m), mine = (x) => [...x.querySelectorAll('.device')].map((b) => b.innerText.replace(/\\s+/g, ' ').trim()), list = () => [...document.querySelectorAll('#deviceList .device')].map((x) => x.innerText.replace(/\\s+/g, ' ').trim());
  try {
    await wait(() => $('linkTitle').textContent === 'BYD-1');
    out.before = [$('linkTitle').textContent, $('renameBtn').checkVisibility()];
    const seg = document.createElement('div'); seg.className = 'segmented'; seg.innerHTML = '<button>a</button><button disabled>b</button><button disabled aria-checked="true">c</button>';
    document.body.append(seg); out.dim = [...seg.children].map((b) => getComputedStyle(b).opacity); seg.remove();
    out.tags = [...document.querySelectorAll('#tags .tag')].map((t) => t.firstChild.textContent).filter((t) => t.includes('('));
    $('renameBtn').click(); out.says = $('modalBody').innerText; out.value = $('nameNew').value;
    $('nameNew').value = '  Fred <b>van</b> '; $('nameNew').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    await wait(() => $('linkTitle').textContent !== 'BYD-1');
    out.after = [$('linkTitle').textContent, $('modalBackdrop').hidden, $('linkTitle').children.length];
    out.wide = document.documentElement.scrollWidth - innerWidth;
    out.switch = [$('switchBtn').checkVisibility(), $('switchBtn').textContent];
    $('switchBtn').click(); out.picker = mine($('modalBody')); out.warns = $('modalBody').innerText;
    $('modalBody').querySelector('.device').click(); await wait(() => $('modalBackdrop').hidden); out.picked = $('modalBackdrop').hidden;
    await show('turbo'); await wait(() => S.snap.program && S.snap.program.program); $('switchBtn').click(); out.turbo = $('modalBody').innerText; closeModal();
    await show('burnoff'); await wait(() => S.snap.program.program === 'burn_off'); $('switchBtn').click(); out.stops = $('modalBody').innerText;
    for (const m of ['stopping', 'restoring', 'away']) { closeModal(); await show(m); await wait(() => S.snap.mode === m); $('switchBtn').click(); out[m] = $('modalBody').innerText; }
    await show('other'); out.pickerDropped = await wait(() => $('modalBackdrop').hidden);
    out.fromOther = ($('switchBtn').click(), mine($('modalBody'))); closeModal();
    const pin = () => [$('cfgPin').value, $('detailsFor').textContent];
    await wait(() => $('cfgPin').value === '4321'); out.pinOther = pin();
    $('cfgPin').value = '77'; $('cfgPin').dispatchEvent(new Event('change')); await wait(() => S.cfg.heater_details[S.snap.device.address].pin === 77); out.pinSaved = pin();
    await show('idle'); await wait(() => list().length === 2);
    await wait(() => $('cfgPin').value === '1234'); out.pinBack = pin();
    out.list = list(); out.ready = mine($('myHeaters')); out.readyShown = $('myHeaters').checkVisibility();
    $('myHeaters').querySelector('.link-name').click(); out.renames = [$('modalBody').innerText, $('nameNew').value];
    $('nameNew').value = ''; [...$('modalFoot').children].pop().click(); out.forgotten = await wait(() => !$('myHeaters').checkVisibility());
    out.reconnect = $('reconnectBtn').textContent; out.sub = $('linkSub').textContent; out.hidden = !$('renameBtn').checkVisibility();
    await show('on'); await wait(() => $('renameBtn').checkVisibility()); out.noSwitch = !$('switchBtn').checkVisibility(); await wait(() => $('renameBtn').checkVisibility());
    $('renameBtn').click(); out.again = $('nameNew').value; $('nameNew').value = ''; [...$('modalFoot').children].pop().click();
    await wait(() => $('linkTitle').textContent === 'BYD-1'); out.cleared = $('linkTitle').textContent;
    $('renameBtn').click(); await show('other'); out.dropped = await wait(() => $('modalBackdrop').hidden);
    await show('demo'); out.demo = await wait(() => !$('renameBtn').checkVisibility());
  } catch (e) { out.error = String(e.stack || e); }
  await fetch('/got', { method: 'POST', body: JSON.stringify(out) });
});
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    heater = gen_heaters.snap(*SAMPLES["fdik"])
    near = [{"address": a, "name": "BYD-1", "rssi": -50, "heater_hint": True} for a in (A, B)]
    now, cfg, got, done = {"m": "on", "seq": 1}, {**config.DEFAULTS, "last_device": A, "last_device_name": "BYD-1", "heater_names": {B: "Workshop"}, "bluetooth_names": {B: "BYD-1"}, "heater_details": {B: {"pin": 4321}}}, {"calls": []}, threading.Event()

    class Page(SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(ROOT / "heater_app/web"))

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/show?"):
                now["m"] = self.path[6:]
                return self.out(b"{}")
            if self.path == "/":
                html = (ROOT / "heater_app/web/index.html").read_text(encoding="utf-8")
                return self.out(html.replace("</body>", f"<script>{PROBE}</script></body>").encode(), "text/html; charset=utf-8")
            super().do_GET()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
            name = self.path.rsplit("/", 1)[-1]
            if name == "got":
                got.update(body)
                done.set()
            if name == "connect":
                got["calls"].append(body["args"])
            if name == "set_config":
                config.change(cfg, *body["args"])
            now["seq"] += 1
            s = {**heater, "device": {"address": B if now["m"] == "other" else A, "name": "BYD-1"}, "demo": now["m"] == "demo", "notice": None, "seq": now["seq"],
                 "burn_off_on_start": False, "burn_off_on_stop": False, "last_device": A, "last_device_name": "BYD-1",
                 "details_for": B if now["m"] == "other" else A}
            if now["m"] in ("turbo", "burnoff"):
                kind, then = {"turbo": ("turbo", "restore"), "burnoff": ("burn_off", "stop")}[now["m"]]
                s["state"] = {**s["state"], "power_on": True, "phase": "running"}
                s["program"] = {**dict.fromkeys(("reason", "emergency", "finishing", "cooldown")), "then": then, "program": kind, "remaining_s": 900, "total_s": 1800}
            if now["m"] in ("stopping", "restoring", "away"):
                s["mode"] = now["m"]
                s["program"] = {**dict.fromkeys(("reason", "emergency", "then", "remaining_s", "total_s", "cooldown")), "program": None,
                                "finishing": "stop" if now["m"] == "stopping" else "restore"}
                if now["m"] == "away":
                    s["link"] = "reconnecting"
            if now["m"] == "idle":
                s.update(link="idle", device=None, state=None, caps=None, family=None, family_label=None, fresh=False, devices=near)
            self.out(json.dumps({"get_snapshot": s, "get_config": cfg, "set_config": cfg, "app_info": {"version": "test"}}.get(name, {"ok": True})).encode())

        def out(self, body, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # no 3D: without a graphics chip, preparing the heater picture takes seconds on all the cores
    edge = subprocess.Popen([str(EDGE), "--headless=new", "--disable-gpu", "--disable-3d-apis", "--no-first-run", "--window-size=1100,800",
                             f"--user-data-dir={tmp_path_factory.mktemp('edge')}", "--remote-debugging-port=0",
                             f"http://127.0.0.1:{server.server_port}/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert done.wait(90), "the page never finished"
    finally:
        edge.kill()
        edge.wait()
        server.shutdown()
    assert "error" not in got, got
    return got


def test_a_heater_gets_your_name(page):
    assert page["before"] == ["BYD-1", True] and page["value"] == ""
    assert "BYD-1" in page["says"]                                 # says what it is called underneath
    assert page["after"] == ["Fred <b>van</b>", True, 0]           # shown as typed, never as markup
    assert page["wide"] <= 0


def test_the_list_tells_two_heaters_with_one_name_apart(page):
    assert page["list"][0].startswith("Fred <b>van</b>") and page["list"][1].startswith("Workshop")
    assert all("BYD-1" in x for x in page["list"]) and A in page["list"][0] and B in page["list"][1]
    assert page["reconnect"] == "Reconnect to Fred <b>van</b>" and page["sub"] == "Last used: Fred <b>van</b>"


def test_an_empty_name_goes_back_to_the_bluetooth_one(page):
    assert page["again"] == "Fred <b>van</b>" and page["cleared"] == "BYD-1"


def test_naming_is_only_offered_for_a_connected_real_heater(page):
    assert page["hidden"] and page["demo"]
    assert page["dropped"]                                         # another heater took its place: the question is no longer about it


def test_switching_offers_your_other_heaters(page):
    assert page["switch"] == [True, "Switch"]
    assert page["picker"] == [f"Workshop BYD-1 · {B}"]             # not the one that is connected
    assert "Fred <b>van</b> carries on" in page["warns"] and "emergency stop" in page["warns"].lower()
    assert page["picked"] and page["calls"] == [[B]]               # by address, never under your name for it
    assert "Turbo ends first" in page["turbo"] and "Turbo" not in page["warns"]
    assert "Fred <b>van</b> is turned off first. The switch waits until it confirms that." in page["stops"] and "carries on" not in page["stops"]
    assert "Fred <b>van</b> hasn’t confirmed that it is off yet. You can switch once it has." in page["stopping"]
    assert "Fred <b>van</b> hasn’t confirmed its previous setting yet. You can switch once it has." in page["restoring"]
    assert "Fred <b>van</b> is out of reach with something still to finish, so you may have to reconnect to it before you can switch." in page["away"]
    assert page["pickerDropped"] and page["fromOther"] == [f"Fred <b>van</b> BYD-1 · {A}"]


def test_your_heaters_are_ready_to_pick_and_can_be_taken_off_the_list(page):
    assert page["readyShown"] and page["ready"] == [f"Workshop BYD-1 · {B}"]      # the last one has its own Reconnect button
    assert page["renames"][1] == "Workshop" and "off your list" in page["renames"][0]
    assert page["forgotten"] and page["noSwitch"]


def test_the_pin_shown_is_the_one_of_this_heater(page):
    assert page["pinOther"][0] == "4321" and "Workshop" in page["pinOther"][1]
    assert page["pinSaved"][0] == "0077"
    assert page["pinBack"][0] == "1234" and "Fred <b>van</b>" in page["pinBack"][1]     # the other one's is untouched


def test_a_mode_that_cannot_be_picked_looks_it(page):
    assert page["dim"] == ["1", "0.45", "1"]          # the mode in use stays clear


def test_the_picture_labels_read_as_on_android(page):
    assert page["tags"] == ["Fuel (est.)", "Soot (est.)"]
