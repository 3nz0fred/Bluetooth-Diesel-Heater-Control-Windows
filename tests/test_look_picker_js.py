"""The look picker's click handler (web/app.js), run against a tiny stand-in page. Needs Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")

# Elements know their attributes and parent; the root carries data-look, as the real page's <html> does.
PAGE = r"""
const fs = require('fs'), Looks = require('./heater_app/web/looks.js');
const src = fs.readFileSync('./heater_app/web/app.js', 'utf8');
const from = src.indexOf('function buildLook(box)'), to = src.indexOf('function paintLook(');
class El {
  constructor(tag, attrs, parent) { this.tag = tag; this.attrs = attrs; this.parent = parent; this.on = {}; }
  get dataset() { return new Proxy({}, { get: (_, k) => this.attrs['data-' + k.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase())] }); }
  matches(s) { const m = /^(\w*)\[([\w-]+)\]$/.exec(s); return (!m[1] || m[1] === this.tag) && m[2] in this.attrs; }
  closest(s) { return this.matches(s) ? this : this.parent ? this.parent.closest(s) : null; }
  addEventListener(k, f) { this.on[k] = f; }
  querySelector() { return new El('input', {}, this); }
}
const saved = [], saveConfig = (p) => saved.push(p), applyTheme = () => {};
const LOOK_MODES = [['dark', 'Dark']];
eval(src.slice(from, to) + ';globalThis.build = buildLook');
const html = new El('html', { 'data-look': 'dark-ember-glass-' }), box = new El('div', {}, html);
build(box);
const click = (tag, attrs) => box.on.click({ target: new El('span', {}, new El(tag, attrs, box)) });
click('button', { 'data-look-random': '' });
click('button', { 'data-look': 'look_mode', 'data-value': 'dark' });
click('div', {});
console.log(JSON.stringify(saved));
"""


def test_each_click_in_the_look_picker_does_what_it_says():
    out = subprocess.run(["node", "-e", PAGE], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    surprise, *rest = json.loads(out.stdout)
    assert surprise.get("look_colour") == "custom" and surprise["look_custom"].startswith("#")
    assert rest == [{"look_mode": "dark"}]          # and a click on the background saves nothing
