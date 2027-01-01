"""A timed programme whose end comes while nobody is watching: out of range, the app killed, the PC restarted."""
import json
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from heater_app.protocols.aa import build
from tests.test_controller import CFG, wait_for
from tests.test_link_safety import ADDR, STOP, Heater, connected, drop, up

START, MAX, MINE = build(3, 1), build(4, 10), build(4, 5)


@pytest.fixture
def app(tmp_path):
    """Each call is a new run of the app, reading what the last one left on disk."""
    made, path = [], tmp_path / "programme.json"

    def _run(t, **cfg):
        seen = []
        c = HeaterController(dict(CFG, **cfg), transport_factory=lambda a: seen.append(a) or t, program_store=ProgramStore(path))
        c.seen = seen
        made.append(c)
        return c
    _run.path = path
    yield _run
    for c in made:
        c.shutdown()


def kill(c, t, app, away_s, reboot=False):
    """The process dies without a word; away_s later the file is all that is left."""
    saved = json.loads(app.path.read_text(encoding="utf-8"))
    c._persist_program = lambda: None
    c._program_store.clear = lambda: None
    c._program_store.save = lambda *a: None
    c._finish_programs = _nothing
    c.shutdown()
    saved["saved_at_wall"] -= away_s
    shift = 50_000 if reboot else -away_s                       # a restarted PC counts from zero again: old readings look far ahead
    saved["saved_at_mono"] += shift
    p = saved["engine"]["active"]
    p["started_at"] += shift
    p["ends_at"] += shift
    app.path.write_text(json.dumps(saved), encoding="utf-8")
    t.connected = False
    t.writes.clear()


async def _nothing():
    pass


def turbo(app, t, minutes=10, **cfg):
    c = app(t, **cfg)
    connected(c)
    assert c.turbo(minutes)["ok"] and wait_for(lambda: t.level == 10 and c.snapshot(0)["program"]["program"] == "turbo")
    assert wait_for(lambda: app.path.exists() and json.loads(app.path.read_text())["engine"]["active"]["ends_at"])
    return c


def program(c):
    return c.snapshot(0)["program"]


def settled(c):
    return lambda: program(c)["program"] is None and program(c)["finishing"] is None


def test_an_end_out_of_range_stays_open_until_the_heater_has_the_setting_back(app):
    t = Heater()
    c = turbo(app, t, 0.03)
    drop(c, t)
    time.sleep(2.5)                                            # its time is up, and nobody has told the heater
    s = program(c)
    assert s["program"] == "turbo" and s["remaining_s"] == 0 and t.level == 10
    t.fail_connect = None
    assert wait_for(settled(c), 15) and t.level == 5 and t.on
    assert START not in t.writes


@pytest.mark.parametrize("reboot", [False, True])
def test_a_killed_app_picks_up_the_time_that_is_left(app, reboot):
    t = Heater()
    kill(turbo(app, t), t, app, 240, reboot)
    c = app(t)
    assert c.resume_saved() and up(c) and wait_for(lambda: c.snapshot(0)["fresh"])
    time.sleep(0.5)
    assert program(c)["program"] == "turbo" and 340 < program(c)["remaining_s"] < 362
    assert set(c.seen) == {ADDR} and MINE not in t.writes and t.level == 10


@pytest.mark.parametrize("reboot", [False, True])
def test_a_programme_that_ended_while_the_app_was_dead_is_ended_on_return(app, reboot):
    t = Heater()
    kill(turbo(app, t), t, app, 3600, reboot)
    c = app(t)
    t.deaf = True
    assert c.resume_saved() and wait_for(lambda: MINE in t.writes, 8)
    time.sleep(1)
    assert program(c)["finishing"] == "restore"                 # sent, but the heater hasn't taken it
    t.deaf = False
    assert wait_for(settled(c), 15) and t.level == 5 and t.on
    assert START not in t.writes and wait_for(lambda: not app.path.exists())


def test_a_pc_clock_put_back_never_adds_time(app):
    t = Heater()
    kill(turbo(app, t), t, app, 240)
    saved = json.loads(app.path.read_text(encoding="utf-8"))
    saved["saved_at_wall"] += 7200
    app.path.write_text(json.dumps(saved), encoding="utf-8")
    c = app(t)
    assert c.resume_saved() and up(c) and wait_for(lambda: c.snapshot(0)["fresh"])
    assert 0 < program(c)["remaining_s"] <= 600


def test_a_heater_switched_off_by_hand_meanwhile_is_left_off(app):
    t = Heater()
    kill(turbo(app, t), t, app, 3600)
    t.on = False
    c = app(t)
    assert c.resume_saved() and up(c) and wait_for(settled(c), 8)
    time.sleep(1)
    assert not t.on and not [w for w in t.writes if w in (START, MAX, MINE)]


def test_a_burn_off_that_ends_in_a_stop_still_stops_after_a_kill(app):
    t = Heater()
    t.on = False
    c = app(t)
    connected(c)
    assert c.burn_off_now()["ok"] and wait_for(lambda: t.on and t.level == 10)
    assert wait_for(lambda: app.path.exists() and json.loads(app.path.read_text())["engine"]["active"]["ends_at"])
    kill(c, t, app, 3600)
    c = app(t)
    assert c.resume_saved() and wait_for(lambda: not t.on, 8) and wait_for(settled(c), 12)
    assert START not in t.writes


def test_a_saved_programme_never_reaches_another_heater(app):
    t = Heater()
    kill(turbo(app, t), t, app, 3600)
    c = app(t)
    assert not c.connect("11:22:33:44:55:66", "Heater")["ok"]
    time.sleep(0.5)
    assert c.seen == [] and not t.writes and app.path.exists()


def test_a_programme_file_in_use_is_written_as_soon_as_it_is_free(app, monkeypatch):
    t, real, busy = Heater(), ProgramStore.save, [True]
    monkeypatch.setattr(ProgramStore, "save", lambda *a: False if busy[0] else real(*a))
    c = app(t)
    connected(c)
    assert c.turbo(10)["ok"] and wait_for(lambda: t.level == 10)
    time.sleep(1)
    assert not app.path.exists()
    busy[0] = False
    assert wait_for(app.path.exists, 8)
