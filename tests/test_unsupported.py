"""Every heater type against everything it lacks: no command for it may be sent, and no button for it may show."""
import json
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from heater_app.config import DEFAULTS
from heater_app.controller import HeaterController
from heater_app.usage import UsageTracker

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "android" / "tools")]
import gen_heaters  # noqa: E402

SAMPLES = gen_heaters.samples()
SETTINGS = {s.key: s for p, _, _ in SAMPLES.values() for s in p.capabilities().settings}
MODES = {m for p, _, _ in SAMPLES.values() for m in p.capabilities().modes}
EDGE = next((p for p in (Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
                         Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")) if p.exists()), None)


class Listener:
    mac = "AA:BB:CC:DD:EE:FF"

    def __init__(self):
        self.writes = []

    async def write(self, uuid, data):
        self.writes.append(bytes(data).hex(" "))

    async def disconnect(self):
        pass


def lacking(c, p):
    """What this heater doesn't have, as calls the page, a programme or a stale window could still make."""
    caps, limited = p.capabilities(), p.controls_locked or p.stop_only
    own = set() if limited else {s.key for s in caps.settings}
    calls = {f"setting {k}": lambda k=k: c.set_setting(k, SETTINGS[k].min or 0) for k in sorted(SETTINGS.keys() - own)}
    calls.update({f"mode {m}": lambda m=m: c.set_mode(m) for m in sorted(MODES - set(() if limited else caps.modes))})
    if limited or not caps.supports_priming:
        calls["prime"] = lambda: c.prime_pump(True)
    if limited or not p.supports_programmes():
        calls.update({"turbo": lambda: c.turbo(5), "burn-off": lambda: c.burn_off_now(5)})
    if limited:
        calls.update({"start": lambda: c.power(True), "level": lambda: c.set_level(3), "temperature": lambda: c.set_temp(20)})
    if limited or not caps.timers:
        calls["timers"] = lambda: c.set_timers([])
    if limited or not caps.scenes:
        calls["scene"] = lambda: c.scene("start", 1)
    if limited or not caps.pin_change:
        calls["new PIN"] = lambda: c.change_pin("4321")
    if limited or not caps.factory_reset:
        calls["factory reset"] = lambda: c.factory_reset()
    return calls


@pytest.mark.parametrize("name", SAMPLES)
def test_nothing_is_sent_for_what_the_heater_lacks(name):
    p, label, cfg = gen_heaters.samples()[name]
    t = Listener()
    c = HeaterController(dict(DEFAULTS, **cfg, auto_sync_clock=False), transport_factory=lambda a: t)
    try:
        c._transport, c._proto, c._link, c._fresh = t, p, "connected", True
        c._device = {"address": t.mac, "name": label}
        calls = lacking(c, p)
        assert "prime" in calls or name == "hg"
        for what, call in calls.items():
            res = call()
            sent, t.writes = t.writes, []
            assert not sent and not res["ok"], f"{label}: {what} sent {sent}, answered {res}"
    finally:
        c._transport = None
        c.shutdown()


PROBE = """
window.addEventListener('load', async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms)), out = {}, names = %s;
  const shown = (e) => !!e && e.checkVisibility();
  await wait(1500);
  for (const name of names) {
    await fetch('/show?' + name); await wait(900);
    const $ = (id) => document.getElementById(id);
    out[name] = {
      type: S.snap.family_label, width: document.documentElement.scrollWidth - innerWidth,
      buttons: ['primeBtn', 'pumpBtn', 'turboBtn', 'burnBtn', 'estopBtn'].filter((id) => shown($(id))),
      start: shown($('powerBtn')) && !$('powerBtn').disabled,
      modes: [...document.querySelectorAll('#modeSeg button')].filter((b) => shown(b) && !b.disabled).length,
    };
  }
  await fetch('/got', { method: 'POST', body: JSON.stringify(out) });
});
"""


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    heaters = {k: gen_heaters.snap(*v) for k, v in SAMPLES.items()}
    now, got, done = {"m": "plain"}, {}, threading.Event()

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
                return self.out(html.replace("</body>", f"<script>{PROBE % json.dumps(list(heaters))}</script></body>").encode(), "text/html; charset=utf-8")
            super().do_GET()

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            name = self.path.rsplit("/", 1)[-1]
            if name == "got":
                got.update(json.loads(body))
                done.set()
            s = {**heaters[now["m"]], "usage": UsageTracker(None, "a").snapshot(), "notice": None, "seq": 1,
                 "burn_off_on_start": False, "burn_off_on_stop": False}
            self.out(json.dumps({"get_snapshot": s, "get_config": {**DEFAULTS, "calm_visuals": True},
                                 "app_info": {"version": "test"}}.get(name, {"ok": True})).encode())

        def out(self, body, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    edge = subprocess.Popen([str(EDGE), "--headless=new", "--disable-gpu", "--no-first-run", "--window-size=1100,800",
                             f"--user-data-dir={tmp_path_factory.mktemp('edge')}", "--remote-debugging-port=0",
                             f"http://127.0.0.1:{server.server_port}/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert done.wait(90), "the page never finished"
    finally:
        edge.kill()
        edge.wait()
        server.shutdown()
    return got


@pytest.mark.skipif(not EDGE, reason="needs Edge")
@pytest.mark.parametrize("name", SAMPLES)
def test_the_page_shows_a_button_only_for_what_the_heater_has(pages, name):
    p, label, _ = SAMPLES[name]
    caps, page = p.capabilities(), pages[name]
    free = not p.controls_locked and not p.stop_only
    want = {"primeBtn": caps.supports_priming, "pumpBtn": any(s.key == "fuel_pump" for s in caps.settings),
            "turboBtn": free and p.supports_programmes(), "burnBtn": free and p.supports_programmes(), "estopBtn": not p.controls_locked}
    assert page["type"] == label
    assert set(page["buttons"]) == {k for k, v in want.items() if v}
    assert free or not page["start"]
    assert page["modes"] <= (len(caps.modes) if free else 0)
    assert page["width"] <= 0                     # nothing pushes the page wider than the window
