"""Tests for Windows ProgramStore persistence and Engine time-shift."""
import time
from pathlib import Path
from unittest import mock

from heater_app.program_store import MAX_AGE_S, ProgramStore, deserialize_engine
from heater_app.programs import ProgramEngine
from heater_app.protocols.base import HeaterState


def test_program_store_roundtrip_and_clear(tmp_path):
    path = tmp_path / "programme.json"
    store = ProgramStore(path)
    eng = ProgramEngine(lambda: {"burn_off_minutes": 10})
    s = HeaterState(power_on=True, phase="running", mode="level", set_level=4)
    eng.start_turbo(s, now=100.0, minutes=15.0)
    store.save("AA:BB:CC:DD:EE:FF", "Test Heater", eng.save_state())

    loaded = store.load()
    assert loaded is not None
    assert loaded["address"] == "AA:BB:CC:DD:EE:FF"
    restored = deserialize_engine(loaded["engine"])
    eng2 = ProgramEngine(lambda: {"burn_off_minutes": 10})
    eng2.load_state(restored)
    eng2.shift_times(50.0)
    assert eng2.active is not None
    assert eng2.active.started_at == 150.0
    assert eng2.active.ends_at == 1050.0

    store.clear()
    assert store.load() is None


def test_program_store_drops_stale_or_corrupt(tmp_path):
    path = tmp_path / "programme.json"
    path.write_text("{not json", encoding="utf-8")
    assert ProgramStore(path).load() is None

    store = ProgramStore(path)
    eng = ProgramEngine(lambda: {"burn_off_minutes": 10})
    eng.start_turbo(HeaterState(power_on=True, phase="running"), now=10.0, minutes=15.0)
    store.save("AA:BB:CC:DD:EE:FF", "Old", eng.save_state())
    # Age past 12h limit
    store._mem["saved_at_wall"] = time.time() - (MAX_AGE_S + 60)
    assert store.load() is None


def test_program_store_clear_skips_repeated_unlink(tmp_path, monkeypatch):
    from pathlib import Path

    path = tmp_path / "programme.json"
    store = ProgramStore(path)
    calls = []
    orig_unlink = Path.unlink

    def tracked_unlink(self, missing_ok=False):
        if self == path:
            calls.append(1)
        return orig_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", tracked_unlink)
    store.clear()
    store.clear()
    store.clear()
    assert len(calls) == 1

    eng = ProgramEngine(lambda: {"burn_off_minutes": 10})
    eng.start_turbo(HeaterState(power_on=True, phase="running"), now=10.0, minutes=15.0)
    store.save("AA:BB:CC:DD:EE:FF", "Test", eng.save_state())
    store.clear()
    store.clear()
    assert len(calls) == 2


def test_a_file_that_was_in_use_is_cleared_on_the_next_try(tmp_path):
    """Antivirus or a backup can hold the file just then: left behind, the next start would resume a finished programme."""
    path = tmp_path / "programme.json"
    store = ProgramStore(path)
    store.save("AA", "Heater", {"active": None})
    with mock.patch.object(Path, "unlink", side_effect=PermissionError("in use")):
        store.clear()
    assert path.exists() and store.load() is None
    store.clear()
    assert not path.exists()


def test_a_programme_that_could_not_be_saved_is_saved_on_the_next_try(tmp_path):
    path = tmp_path / "programme.json"
    store = ProgramStore(path)
    with mock.patch.object(Path, "replace", side_effect=PermissionError("in use")):
        assert store.save("AA", "Heater", {"active": None}) is False
    assert not path.exists()
    assert store.save("AA", "Heater", {"active": None}) is True and path.exists()
