"""How units and times are shown (web/format.js): only the wording changes, never what is sent. Needs Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
METRIC = {"temp_unit": "C", "altitude_unit": "m", "volume_unit": "L"}
UK = {"temp_unit": "F", "altitude_unit": "ft", "volume_unit": "gal_uk"}
US = dict(UK, volume_unit="gal_us")


def node(units, code, h12=False):
    out = subprocess.run(["node", "-e", f"const F=require('./heater_app/web/format.js');F.use({json.dumps(units)},{json.dumps(h12)});"
                          "console.log(JSON.stringify(" + code + "))"],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_metric_figures_are_unchanged():
    assert node(METRIC, "[F.volume(3.14), F.size(5), F.size(7.5), F.rate(0.52), F.weight(4.2)]") == ["3.1 L", "5 L", "7.5 L", "0.52 L/h", "4.2 kg"]


def test_fuel_in_uk_and_us_gallons():
    assert node(UK, "[F.volume(4.54609), F.size(20), F.weight(1), F.rate(0.52)]") == ["1.00 gal", "4.4 gal", "2.2 lb", "0.114 gal/h"]
    assert node(US, "[F.volume(3.785411784), F.size(20)]") == ["1.00 gal", "5.3 gal"]


def test_typed_volumes_go_back_to_litres_and_the_limits_shown_are_always_accepted():
    for units in (METRIC, UK, US):
        lo, hi, back = node(units, "[...F.limits(0.5, 200), F.toVolume(F.fromVolume(12.5))]")
        assert back == pytest.approx(12.5)
        a, b = node(units, f"[F.fromVolume({lo}), F.fromVolume({hi})]")
        assert 0.5 <= a < 1 and 199 < b <= 200


def test_readings_the_heater_sends_as_text():
    code = "['21.5 °C','70 °F','12.34 L','20 L','450 m','2450 rpm','16 µl','22 ml','3 h 20 min','2.1 Hz','E10'].map(F.text)"
    assert node(UK, code) == ["70.7 °F", "70 °F", "2.71 gal", "4.4 gal", "1476 ft", "2450 rpm", "16 µl", "22 ml", "3 h 20 min", "2.1 Hz", "E10"]
    assert node(METRIC, code)[:5] == ["21.5 °C", "21.1 °C", "12.34 L", "20 L", "450 m"]


def test_heater_settings_with_a_unit():
    diff = {"label": "Stop above target by", "unit": "C", "scale": 1}
    alt = {"label": "Altitude correction", "unit": "m", "scale": 1}
    hz = {"label": "Lowest pump speed (Hz)", "unit": "", "scale": 10}
    code = f"[F.label({json.dumps(diff)}), F.value({json.dumps(diff)}, 3), F.value({json.dumps(diff)}, -2), " \
           f"F.label({json.dumps(alt)}), F.value({json.dumps(alt)}, 300), F.label({json.dumps(hz)}), F.value({json.dumps(hz)}, 14)]"
    # a difference of 3 °C is 5.4 °F, not 37.4
    assert node(UK, code) == ["Stop above target by (°F)", "5.4", "-3.6", "Altitude correction (ft)", "984", "Lowest pump speed (Hz)", "1.4"]
    assert node(METRIC, code) == ["Stop above target by (°C)", "3", "-2", "Altitude correction (m)", "300", "Lowest pump speed (Hz)", "1.4"]
    f = {"label": "x", "unit": "F", "scale": 1}
    assert node(METRIC, f"[F.value({json.dumps(f)}, 9), F.label({json.dumps(f)})]") == ["5", "x (°C)"]


def test_targets_kept_in_the_heaters_unit():
    # what a timer or scene holds is a whole number in the heater's own unit
    assert node(UK, "[F.target(20,'C'), F.fromTarget(68,'C'), F.fromTarget(69,'C'), F.target(68,'F'), F.fromTarget(68,'F')]") == [68, 20, 21, 68, 68]
    assert node(METRIC, "[F.target(68,'F'), F.fromTarget(20,'F'), F.target(20,'C'), F.fromTarget(20,'C')]") == [20, 68, 20, 20]
    assert node(UK, "[F.gap(3,'C'), F.fromGap(5.4,'C'), F.gap(3,'F')]") == [5.4, 3, 3]


@pytest.mark.parametrize("h12, want", [
    (False, ["00:00", "00:05", "09:07", "11:59", "12:00", "12:30", "13:00", "23:59"]),
    (True, ["12:00 AM", "12:05 AM", "9:07 AM", "11:59 AM", "12:00 PM", "12:30 PM", "1:00 PM", "11:59 PM"])])
def test_times_of_day(h12, want):
    assert node(METRIC, "[0,5,547,719,720,750,780,1439].map((m) => F.time(m))", h12) == want
    # the heater's own clock arrives as text
    assert node(METRIC, "['00:00','00:05','09:07','11:59','12:00','12:30','13:00','23:59'].map(F.text)", h12) == want


def test_times_of_the_log_and_the_charts():
    at = "new Date(2026, 0, 2, 13, 5, 9, 42)"
    assert node(METRIC, f"[F.stamp({at}), F.stamp({at}, 's'), F.stamp({at}, 'ms')]") == ["13:05", "13:05:09", "13:05:09.042"]
    assert node(METRIC, f"[F.stamp({at}), F.stamp({at}, 's'), F.stamp({at}, 'ms')]", True) == ["1:05 PM", "1:05:09 PM", "1:05:09.042 PM"]


@pytest.mark.parametrize("h12", [False, True])
def test_every_minute_picked_is_the_minute_sent(h12):
    code = "Array.from({length:1440},(_,m)=>m).filter((m)=>{const p=F.parts(m);return F.minutes(p.h,p.m,p.pm)!==m||(F.h12?p.h<1||p.h>12:p.h<0||p.h>23)}).length"
    assert node(METRIC, code, h12) == 0


def test_a_setting_never_offers_an_unknown_choice():
    code = "[F.missing([[0,'°C'],[1,'°F']], 1), F.missing([[0,'°C']], 0), F.missing([[0,'°C']], null), F.missing([[0,'°C']], 7)]"
    assert node(METRIC, code) == ["", "", "Not reported yet", "Other (7)"]


def test_labels_on_the_heater_picture():
    u = '{"tracking":true,"fuel_pct":62.4,"fuel_left_l":3.12,"soot_pct":11.6}'
    assert node(METRIC, f"[F.fuelTag({u}), F.sootTag({u})]") == ["62 % · 3.1 L", "12 %"]
    assert node(UK, f"F.fuelTag({u})") == "62 % · 0.69 gal"
    off = u.replace("true", "false")
    assert node(METRIC, f"[F.fuelTag({off}), F.sootTag({off}), F.fuelTag(null), F.sootTag(null)]") == ["", "", "", ""]
