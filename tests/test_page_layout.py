"""The page in small windows and with large Windows text (which narrows the page the same way)."""
import json
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "heater_app" / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
APP = (WEB / "app.js").read_text(encoding="utf-8")


def part(start, end):
    return APP[APP.index(start):APP.index(end, APP.index(start))]


def run(code):
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)


def test_the_stale_mark_never_takes_room_from_the_name_of_a_reading():
    html = run(part("function _readingHtml", "function renderReadings") +
               "console.log(JSON.stringify(_readingHtml(['Time left (est.)', '3', 'h', 'i', 'c'], true)))")
    label, value = html.split('<div class="reading-value">')
    assert "STALE" not in label and "Time left (est.)" in label
    assert "STALE" in value


@pytest.mark.parametrize("calm,gl,narrow,live", [
    (False, True, False, True), (True, True, False, False), (False, False, False, False), (False, True, True, False)])
def test_the_moving_picture_needs_a_wide_enough_window(calm, gl, narrow, live):
    got = run(f"const S = {{sceneOk: {json.dumps(gl)}}}, isCalm = () => {json.dumps(calm)}, narrow = {{matches: {json.dumps(narrow)}}};"
              "const $ = () => ({append(){}, prepend(){}, dataset: {}});" + part("function arrange", "const stageEl") +
              "arrange(); console.log(JSON.stringify(S.scene))")
    assert got is live


EDGE = next((p for p in (Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
                         Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")) if p.exists()), None)


@pytest.mark.skipif(not EDGE, reason="needs Edge")
def test_nothing_scrolls_under_the_emergency_stop_in_a_narrow_window(tmp_path):
    """The real page and styles at several sizes, with a page full of buttons: at every scroll position, what is under the button?"""
    html = re.sub(r"<script.*?</script>", "", (WEB / "index.html").read_text(encoding="utf-8"), flags=re.S)
    html = html.replace("<head>", f'<head><base href="{WEB.as_uri()}/">', 1)
    probe = """
      const wait = (f) => new Promise((r) => { f.onload = r; });
      (async () => { const got = [];
        for (const [w, h] of [[640, 720], [640, 547], [427, 547]]) for (const shown of [true, false]) {
          const f = document.createElement('iframe'); f.style.cssText = `width:${w}px;height:${h}px;border:0`; f.srcdoc = PAGE;
          const ready = wait(f); document.body.append(f); await ready;
          const d = f.contentDocument, stop = d.getElementById('estopBtn'), stage = d.querySelector('.stage'); stop.hidden = !shown;
          for (let i = 0; i < 40; i++) { const b = d.createElement('button'); b.className = 'filler'; b.textContent = i; b.style.cssText = 'display:block;width:100%;height:40px'; stage.append(b); }
          const box = [d.body, d.documentElement].find((n) => { n.scrollTop = 50; const moves = n.scrollTop > 0; n.scrollTop = 0; return moves; });
          const under = new Set(); let whole = true;
          for (let y = 0; shown && y < box.scrollHeight; y += 15) {
            box.scrollTop = y; const r = stop.getBoundingClientRect();
            whole &&= r.width > 100 && r.top >= 0 && r.bottom <= h && r.right <= w;
            for (const px of [r.left + 2, (r.left + r.right) / 2, r.right - 2]) for (const py of [r.top + 2, r.bottom - 2])
              for (const n of d.elementsFromPoint(px, py)) if (n.matches('.filler, .rail button:not(#estopBtn)')) under.add(n.id || n.textContent);
          }
          box.scrollTop = 1e6; const last = [...d.querySelectorAll('.filler')].pop().getBoundingClientRect();
          got.push({ size: `${w}x${h}`, shown, whole, under: [...under], end: last.bottom <= (shown ? stop.getBoundingClientRect().top : h),
                     room: box === d.body ? d.body.clientHeight : h });
          f.remove(); }
        const p = document.createElement('pre'); p.id = 'got'; p.textContent = JSON.stringify(got); document.body.append(p); })();"""
    page = tmp_path / "page.html"
    page.write_text("<!doctype html><meta charset=utf-8><body><script>const PAGE = " + json.dumps(html).replace("</", "<\\/") + ";" + probe + "</script>",
                    encoding="utf-8")
    dom = subprocess.run([str(EDGE), "--headless=new", "--disable-gpu", "--no-first-run", "--allow-file-access-from-files", f"--user-data-dir={tmp_path / 'edge'}",
                          "--virtual-time-budget=10000", "--dump-dom", page.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    got = json.loads(unescape(re.search(r'<pre id="got">(.*?)</pre>', dom, re.S)[1]))
    assert len(got) == 6
    for g in got:
        assert g["whole"] and g["end"] and not g["under"], g
        if not g["shown"]:
            assert g["room"] == int(g["size"].split("x")[1]), g      # no gap kept for a button that is not there
