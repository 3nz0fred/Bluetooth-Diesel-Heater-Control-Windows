"""Another program, such as antivirus or a backup, has the saved programme's file open just when the app needs it."""
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from tests.test_controller import CFG, wait_for
from tests.test_link_safety import Heater, connected


@pytest.fixture
def run(tmp_path):
    made = []

    def _run(t):
        c = HeaterController(dict(CFG), transport_factory=lambda a: t, program_store=ProgramStore(tmp_path / "programme.json"))
        made.append(c)
        return c
    _run.path = tmp_path / "programme.json"
    yield _run
    for c in made:
        c.shutdown()


def test_an_ended_turbo_is_not_picked_up_again_at_the_next_start(run):
    t = Heater()
    c = run(t)
    connected(c)
    assert c.turbo(10)["ok"] and wait_for(lambda: t.level == 10 and run.path.exists())
    with open(run.path, encoding="utf-8"):                     # Windows refuses to delete a file that is open like this
        assert c.cancel_program()["ok"]
        assert wait_for(lambda: c.snapshot(0)["program"]["program"] is None and c.snapshot(0)["program"]["finishing"] is None, 15)
        time.sleep(.5)
        assert run.path.exists()
    assert wait_for(lambda: not run.path.exists())             # free again: gone with the next reading
    c.shutdown()
    assert run(Heater()).resume_saved() is False


def test_a_programme_is_saved_as_soon_as_its_file_is_free(run):
    t = Heater()
    c = run(t)
    connected(c)
    run.path.write_text("{}", encoding="utf-8")
    with open(run.path, encoding="utf-8"):
        assert c.turbo(10)["ok"] and wait_for(lambda: t.level == 10)
        time.sleep(.5)
        assert run.path.read_text(encoding="utf-8") == "{}"
    assert wait_for(lambda: "turbo" in run.path.read_text(encoding="utf-8"), 8)
