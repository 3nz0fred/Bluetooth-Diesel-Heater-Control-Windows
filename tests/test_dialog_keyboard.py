"""Dialogs worked from the keyboard, in the real page's markup and the real dialog code, run in Edge."""
import json
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "heater_app" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
EDGE = next((p for p in (Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
                         Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")) if p.exists()), None)
pytestmark = pytest.mark.skipif(not EDGE, reason="needs Edge")


def part(start, end):
    return APP[APP.index(start):APP.index(end, APP.index(start))]


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("dialog")
    html = re.sub(r"<script.*?</script>", "", (WEB / "index.html").read_text(encoding="utf-8"), flags=re.S)
    html = html.replace("<head>", f'<head><base href="{WEB.as_uri()}/">', 1)
    probe = """
      const $ = (id) => document.getElementById(id), S = { settingsSig: 'x' }, safeRender = () => {}, out = {};
      """ + part("function openModal(", "function bindHoldButton(") + """
      const key = (k, shiftKey = false) => { const e = new KeyboardEvent('keydown', { key: k, shiftKey, bubbles: true, cancelable: true });
        document.activeElement.dispatchEvent(e); return e.defaultPrevented; };
      const inside = () => $('modalBackdrop').contains(document.activeElement), at = () => document.activeElement.textContent.trim() || document.activeElement.id;
      const open = () => { from.focus(); openModal({ title: 'T', bodyHtml: '<input id="field">', buttons: [{ label: 'Cancel', onClick: closeModal }, { label: 'Go', onClick: () => { out.went = true; closeModal(); } }] }); };
      const from = document.createElement('button'); from.id = 'from'; document.body.prepend(from);
      open(); out.opens_inside = inside(); key('Enter'); out.enter_did_nothing = !out.went && !$('modalBackdrop').hidden;
      const foot = $('modalFoot').lastElementChild;
      foot.focus(); out.tab_held = key('Tab'); out.after_last = at();
      $('modalClose').focus(); out.back_held = key('Tab', true); out.before_first = at();
      $('field').focus(); out.middle_left_alone = !key('Tab');
      from.focus(); key('Tab'); out.pulled_back = inside();
      $('field').focus(); key('Escape'); out.escape_closes = $('modalBackdrop').hidden; out.returns = at();
      open(); dropModal(); out.dropped = $('modalBackdrop').hidden && document.activeElement !== from;
      from.focus(); out.closed_tab_free = !key('Tab');
      const row = document.createElement('div'); row.dataset.key = 'unit'; row.innerHTML = '<select><option>a<option>b</select>'; document.body.append(row);
      row.firstChild.focus(); openModal({ title: 'T', bodyHtml: '' }); key('Escape');
      out.setting = [S.settingsSig, document.activeElement === row];
      const p = document.createElement('pre'); p.id = 'got'; p.textContent = JSON.stringify(out); document.body.append(p);"""
    page = tmp / "page.html"
    page.write_text(html.replace("</body>", f"<script>{probe}</script></body>"), encoding="utf-8")
    dom = subprocess.run([str(EDGE), "--headless=new", "--disable-gpu", "--no-first-run", "--allow-file-access-from-files", f"--user-data-dir={tmp / 'edge'}",
                          "--virtual-time-budget=5000", "--dump-dom", page.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    found = re.search(r'<pre id="got">(.*?)</pre>', dom, re.S)
    assert found, "the dialog code stopped with an error"
    return json.loads(unescape(found[1]))


def test_an_open_dialog_takes_the_keyboard_from_the_page_behind_it(got):
    assert got["opens_inside"] and got["pulled_back"], got


def test_opening_a_dialog_does_not_answer_it(got):
    assert got["enter_did_nothing"], got


def test_tab_goes_round_inside_the_dialog(got):
    assert got["tab_held"] and got["after_last"] == "modalClose" and got["back_held"] and got["before_first"] == "Go" and got["middle_left_alone"], got


def test_escape_closes_and_goes_back_to_the_button_that_opened_it(got):
    assert got["escape_closes"] and got["returns"] == "from" and got["closed_tab_free"], got


def test_a_dialog_the_app_closes_leaves_the_keyboard_on_no_button(got):
    """The heater changed: the next Enter must not press whatever opened the dialog, now meant for another heater."""
    assert got["dropped"], got


def test_a_change_of_heater_closes_a_dialog_without_going_back():
    assert "dropModal()" in part("function apply(snap)", "const s = snap.state") and "closeModal()" not in part("function apply(snap)", "const s = snap.state")


def test_a_setting_not_sent_goes_back_to_what_the_heater_says(got):
    """The page leaves a control alone while it has the keyboard, so the keyboard goes to the row beside it."""
    assert got["setting"] == ["", True], got


def test_a_drag_the_system_takes_away_sends_nothing():
    code = ("const on = {}, sent = [], S = {}, mark = {addEventListener: (k, f) => { on[k] = f; }, setPointerCapture() {}, classList: {add() {}, remove() {}}};"
            "const $ = () => mark, controllable = () => true, safeRender = () => {}, sendTarget = (v) => sent.push(v), dialPointerTemp = (e) => e.v;"
            + part("$('targetMark').addEventListener('pointerdown'", "function _wob") +
            "const ev = (v) => ({v, preventDefault() {}}); on.pointerdown(ev(20)); on.pointermove(ev(25)); if (on.pointercancel) on.pointercancel(ev(25));"
            "on.pointermove(ev(30)); on.pointerup(ev(30)); const lost = sent.length; on.pointerdown(ev(20)); on.pointerup(ev(20)); console.log(JSON.stringify([lost, sent]))")
    assert json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout) == [0, [20]]
