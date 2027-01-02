"""The report to share when something is wrong: what the heater is and did, and nothing that identifies it or its owner."""
import json
import re
from datetime import timezone
from pathlib import Path

import pytest

from heater_app import support
from heater_app.api import PUBLIC, Api
from test_controller import _connected, make_ctrl, wait_for  # noqa: F401

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = json.loads((FIXTURES / "support-report.json").read_text(encoding="utf-8"))
SECRETS = ("AABBCCDDEEFF", "AA:BB:CC", "EE:FF", "aa-bb-cc", "0011223344556677", "12 34 56 78", "Jane")


def report(snap=None, history=None, events=None, recording=True):
    return support.report(snap or SAMPLE["snapshot"], SAMPLE["history"] if history is None else history,
                          SAMPLE["events"] if events is None else events, "3.4.0", "abc", "Windows 11", 1800003600.0, recording, timezone.utc)


def test_the_report_matches_the_one_both_apps_write():
    assert report() == (FIXTURES / "support-report.txt").read_text(encoding="utf-8")


def test_nothing_in_it_identifies_the_heater_or_its_owner():
    text = report()
    assert [s for s in SECRETS if s.lower() in text.lower()] == []
    assert "0000ffe0-0000-1000-8000-00805f9b34fb" in text                 # a service id says what kind of heater it is


@pytest.mark.parametrize("name,shown", [("BYD-AABBCCDDEEFF", "BYD"), ("HeatGenie", "not shown"), ("Jane's van", "not shown"), ("", "not shown")])
def test_only_a_makers_prefix_of_the_name_is_shown(name, shown):
    snap = {**SAMPLE["snapshot"], "device": {"address": "AA:BB:CC:DD:EE:FF", "name": name}}
    assert f"Name starts with: {shown}\n" in report(snap)


def test_a_custom_name_is_hidden_in_the_events_too():
    snap = {**SAMPLE["snapshot"], "device": {"address": "AA:BB:CC:DD:EE:FF", "name": "Jane's van"}}
    text = report(snap, events=[[1800000000, "Connecting to Jane's van (AA:BB:CC:DD:EE:FF)…"], [1800000001, "Trying Jane's van again in 2s"]])
    assert "Jane" not in text and "Trying [heater] again" in text


def test_the_name_of_an_earlier_heater_is_hidden_as_well(make_ctrl):
    c, t = _connected(make_ctrl)
    c._device = {**c._device, "name": "Jane's van"}
    c._info("Trying Jane's van again in 2s")
    c._device = {**c._device, "name": "Another"}
    assert any("Trying [heater] again" in e[1] for e in c.report_events()) and "Jane" not in str(c.report_events())


def test_without_a_heater_or_a_log():
    snap = {**SAMPLE["snapshot"], "device": None, "state": None, "caps": None, "family": None, "family_label": None, "link": "idle", "status_age": None}
    text = report(snap, [], [], recording=False)
    assert "Type: not identified" in text and "Not recorded" in text
    assert "Nothing yet" in report(snap, [], [])


def test_old_events_give_way_to_new_ones():
    text = report(events=[[1800000000 + i, f"Sent: number {i}."] for i in range(support.SHOWN_EVENTS + 5)])
    assert "(5 earlier events left out)" in text and "number 4." not in text and "number 5." in text


def test_every_extra_reading_has_been_judged_safe_or_private():
    """A new kind of reading must be put in one of the two lists before it can appear in a report."""
    found = set()
    for p in (Path(support.__file__).parent / "protocols").glob("*.py"):
        text = p.read_text(encoding="utf-8")
        found |= set(re.findall(r'info\["([^"]+)"\]', text)) | set(re.findall(r'^ +"([A-Z][^"]+)": str\(', text, re.M))
        found |= set(re.findall(r'\("([A-Z][^"]+)", [A-Z]+, \d\)', text))
    assert len(found) > 25 and found - support.SAFE_INFO - support.PRIVATE_INFO == set()


def test_the_controller_keeps_events_without_polls_or_bytes(make_ctrl):
    c, t = _connected(make_ctrl)
    assert c.set_level(4)["ok"]
    texts = [e[1] for e in c.report_events()]
    assert any(x.startswith("Connecting to") for x in texts)
    assert sum(x.startswith("Heater: running") for x in texts) >= 1
    assert any(x == "Sent: level 4" for x in texts)
    assert not any("status request" in x or "handshake" in x for x in texts)
    n = len(texts)
    assert wait_for(lambda: c.snapshot(0)["status_age"] < 0.5)
    c.clear_log()
    assert n and c.report_events() == []


def test_a_blank_voltage_is_an_event_once(make_ctrl):
    c, t = _connected(make_ctrl)
    p = c._proto
    p.parse = lambda data: True
    def see(v):
        p.state.voltage = v
        c._handle_frame(b"\0")
    c.clear_log()
    for v in (12.6, 0.0, 0.0, 12.6):
        see(v)
    got = [e[1] for e in c.report_events() if e[1].startswith("Heater:")]
    assert len(got) in (2, 3) and "no voltage reading" in got[-2] and "no voltage reading" not in got[-1]


def test_nothing_is_kept_while_the_log_is_off(make_ctrl):
    c, t = _connected(make_ctrl)
    c.config["diagnostics_log"] = False
    c.apply_options()
    c._info("something")
    assert c.report_events() == []


def test_what_is_saved_is_what_was_shown(make_ctrl, tmp_path):
    c, t = _connected(make_ctrl)
    api = Api(c, c.config, save=lambda cfg: None, export_dir=tmp_path)
    assert {"support_report", "save_support_report"} <= set(PUBLIC)
    assert api.save_support_report()["ok"] is False                       # nothing has been looked at yet
    text = api.support_report()["text"]
    c._info("later")
    res = api.save_support_report()
    assert res["ok"] and Path(res["path"]).read_text(encoding="utf-8") == text
