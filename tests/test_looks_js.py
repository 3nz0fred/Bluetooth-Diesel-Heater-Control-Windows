"""The theme engine (web/looks.js): every look must stay readable. Needs Node; skipped without it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


def node(code):
    out = subprocess.run(["node", "-e", "const L=require('./heater_app/web/looks.js');" + code],
                         cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_every_look_is_readable():
    bad = node("""
      const bad=[], customs=['#ff0000','#00ff00','#0000ff','#ffff00','#ff00ff','#00ffff','#000000','#ffffff','#808080','#123456'];
      for (const mode of ['light','dark','black']) for (const surface of ['glass','flat'])
        for (const [colour, custom] of [...Object.keys(L.COLOURS).map(c=>[c,'']), ...customs.map(c=>['custom',c])]) {
          const t=L.make({mode,colour,surface,custom});
          for (const r of L.check(t)) if (r.ratio < r.need) bad.push([mode,surface,colour,custom,r]);
        }
      console.log(JSON.stringify(bad))""")
    assert bad == []


def test_black_is_black_and_the_modes_differ():
    b, d, l = node("console.log(JSON.stringify(['black','dark','light'].map(mode=>L.make({mode,colour:'ocean',surface:'flat'}))))")
    assert b["bg"] == "#000000"
    assert len({b["bg"], d["bg"], l["bg"]}) == 3
    assert (b["dark"], d["dark"], l["dark"]) == (True, True, False)


def test_the_scene_colour_survives_the_tone_curve():
    # inverseTone() feeds the shader; the shader's own curve must bring back the colour asked for
    r = node("""const c=[.9,.5,.02], x=c.map(L.inverseTone);
      console.log(JSON.stringify(x.map(v=>(v*(2.51*v+.03))/(v*(2.43*v+.59)+.14))))""")
    assert r == pytest.approx([.9, .5, .02], abs=1e-6)
