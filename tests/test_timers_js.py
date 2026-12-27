"""The timer card's own logic (web/timers.js). Needs Node; skipped without it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
SPEC = {"count": 7, "per_day": True, "fixed": False, "choose_days": False, "once": True, "run_time": False,
        "run_step": 1, "minute_step": 1, "modes": [], "reported": True}


def node(code):
    out = subprocess.run(["node", "-e", "const T=require('./heater_app/web/timers.js');console.log(JSON.stringify(" + code + "))"],
                         cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_nothing_is_made_up_before_the_heater_reports():
    assert node(f"T.starting({json.dumps(SPEC)}, null)") is None
    week = node(f"T.starting({json.dumps(dict(SPEC, reported=False))}, null)")
    assert len(week) == 7 and not any(t["enabled"] for t in week)


def test_overnight_rule_is_specific_to_bd39():
    args = f"{json.dumps(SPEC)}, [{{enabled:true,on:1320,off:360}}]"
    assert "same day" in node(f"T.problem({args}, 'HCALORY2')")
    assert node(f"T.problem({args}, 'HCALORY12')") == ""


def test_an_unfinished_timer_cannot_be_saved():
    on = {"enabled": True, "on": 60, "off": 60, "mode": None, "value": None}
    assert "differ" in node(f"T.problem({json.dumps(SPEC)}, [{json.dumps(on)}])")
    assert node(f"T.problem({json.dumps(SPEC)}, [{json.dumps(dict(on, enabled=False))}])") == ""
    modes = json.dumps(dict(SPEC, modes=["level"], run_time=True, per_day=False))
    assert "choose" in node(f"T.problem({modes}, [{json.dumps(on)}])")
    assert "level" in node(f"T.problem({modes}, [{json.dumps(dict(on, mode='level'))}])")
    assert node(f"T.problem({modes}, [{json.dumps(dict(on, mode='level', value=5))}])") == ""
