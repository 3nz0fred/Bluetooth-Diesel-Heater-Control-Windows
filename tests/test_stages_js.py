"""One scroll moves one stage of the live picture (web/stages.js). Needs Node; skipped without it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")

TOPS, FLAT, TALL = [0, 800, 1600, 2400], [0, 0, 0, 0], [500, 0, 0, 0]


def node(code):
    out = subprocess.run(["node", "-e", "const S=require('./heater_app/web/stages.js');console.log(JSON.stringify(" + code + "))"],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def stops(*cases):
    return node("[" + ",".join(f"S.next({json.dumps(c)[1:-1]})" for c in cases) + "]")


def test_one_scroll_goes_to_the_next_stage_and_stops_at_the_ends():
    assert stops((0, 1, 800, TOPS, FLAT), (800, 1, 800, TOPS, FLAT), (1600, -1, 800, TOPS, FLAT),
                 (0, -1, 800, TOPS, FLAT), (2400, 1, 800, TOPS, FLAT)) == [800, 1600, 800, 0, 2400]


def test_from_between_two_stages_it_goes_to_the_one_ahead():
    assert stops((300, 1, 800, TOPS, FLAT), (300, -1, 800, TOPS, FLAT)) == [800, 0]


def test_a_stage_taller_than_the_window_is_scrolled_to_its_end_first():
    tops = [0, 1300, 2100, 2900]
    assert stops((0, 1, 800, tops, TALL), (500, 1, 800, tops, TALL), (1300, -1, 800, tops, TALL),
                 (500, -1, 800, tops, TALL)) == [500, 1300, 500, 0]


def test_one_burst_of_wheel_events_counts_once():
    # a notched wheel, a trackpad with a long tail, then a new scroll after a pause
    assert node("(()=>{const f=S.gate(); return [0,30,90,200,340,480,700].map((t)=>f(t))})()") == \
        [True, False, False, False, False, False, True]
