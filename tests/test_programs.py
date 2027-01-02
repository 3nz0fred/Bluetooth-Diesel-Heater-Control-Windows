import pytest

from heater_app.programs import ProgramEngine
from heater_app.protocols.base import HeaterState

T0 = 1_000_000.0


def st(phase="running", mode="level", level=5, temp=None, power=None, case=150.0, cabin=18.0):
    on = phase in ("self_test", "ignition", "running", "ventilation") if power is None else power
    return HeaterState(power_on=on, phase=phase, mode=mode, set_level=level, set_temp=temp,
                       case_temp=case, cabin_temp=cabin)


def engine(**cfg):
    base = {"burn_off_minutes": 10, "burn_off_on_start": False, "burn_off_on_stop": False}
    base.update(cfg)
    return ProgramEngine(lambda: base)


def test_turbo_goes_to_max_and_restores_thermostat():
    e = engine()
    s = st(mode="temperature", temp=22)
    assert e.start_turbo(s, T0, minutes=15) == [("level", 10)]
    assert e.tick(st(level=10), T0 + 899) == []
    assert e.tick(st(level=10), T0 + 900) == [("temp", 22)]
    assert e.status(st(), T0 + 901)["program"] is None


def test_turbo_from_off_starts_heater_and_counts_from_running():
    e = engine()
    assert e.start_turbo(st(phase="standby", level=4), T0, minutes=30) == [("level", 10), ("power", True)]
    assert e.tick(st(phase="ignition", level=10), T0 + 60) == []
    assert e.status(st(phase="ignition"), T0 + 60)["remaining_s"] == 1800
    assert e.tick(st(level=10), T0 + 120) == []                       # timer starts now
    assert e.tick(st(level=10), T0 + 120 + 1799) == []
    assert e.tick(st(level=10), T0 + 120 + 1800) == [("level", 4)]


def test_turbo_until_changed_has_no_end():
    e = engine()
    e.start_turbo(st(), T0, minutes=None)
    assert e.tick(st(level=10), T0 + 10_000) == []
    assert e.status(st(), T0 + 10_000)["remaining_s"] is None


def test_burn_off_now_when_off_stops_afterwards():
    e = engine()
    assert e.start_burn_off(st(phase="standby"), T0) == [("level", 10), ("power", True)]
    e.tick(st(level=10), T0 + 100)
    assert e.tick(st(level=10), T0 + 100 + 600) == [("level", 5), ("power", False)]   # restore first, then stop


def test_burn_off_on_start_runs_once_per_heating_cycle():
    e = engine(burn_off_on_start=True)
    assert e.tick(st(phase="standby"), T0) == []
    assert e.tick(st(phase="ignition"), T0 + 30) == []
    assert e.tick(st(level=5), T0 + 90) == [("level", 10)]
    assert e.status(st(), T0 + 91)["reason"] == "start"
    assert e.tick(st(level=10), T0 + 90 + 600) == [("level", 5)]
    assert e.tick(st(level=5), T0 + 700) == []                         # not again this cycle
    e.tick(st(phase="cooldown", power=False), T0 + 800)
    e.tick(st(phase="standby", power=False), T0 + 900)
    assert e.tick(st(level=5), T0 + 1000) == [("level", 10)]           # next start: again


def test_restricted_heater_skips_both_automatic_burns_but_stops():
    e = engine(burn_off_on_start=True, burn_off_on_stop=True)
    s = st(mode="temperature", temp=22)
    assert e.tick(st(phase="standby"), T0) == []
    assert e.tick(s, T0 + 1, allow_burn=False) == []
    assert not e.busy()
    assert e.tick(s, T0 + 2, allow_burn=True) == []  # no delayed start
    assert e.request_stop(s, T0 + 3, skip_burn_off=True) == [("power", False)]


def test_stop_runs_burn_off_first_when_enabled():
    e = engine(burn_off_on_stop=True, burn_off_minutes=5)
    assert e.request_stop(st(level=3), T0) == [("level", 10)]
    assert e.status(st(), T0)["program"] == "shutdown"
    assert e.tick(st(level=10), T0 + 299) == []
    assert e.tick(st(level=10), T0 + 300) == [("level", 3), ("power", False)]


def test_second_stop_during_shutdown_stops_now():
    e = engine(burn_off_on_stop=True)
    e.request_stop(st(), T0)
    assert e.request_stop(st(level=10), T0 + 20) == [("level", 5), ("power", False)]   # not a restarted burn-off
    assert e.status(st(), T0 + 21)["program"] is None


def test_stop_now_skips_burn_off():
    e = engine(burn_off_on_stop=True)
    assert e.request_stop(st(), T0, skip_burn_off=True) == [("power", False)]
    e2 = engine(burn_off_on_stop=True)
    e2.request_stop(st(), T0)
    assert e2.cancel(st(level=10), T0 + 10) == [("level", 5), ("power", False)]   # restores, then stops


def test_plain_stop_when_burn_off_disabled_or_not_heating():
    assert engine().request_stop(st(), T0) == [("power", False)]
    assert engine(burn_off_on_stop=True).request_stop(st(phase="ignition"), T0) == [("power", False)]


def test_emergency_cancels_everything_and_retries_until_off():
    e = engine()
    e.start_turbo(st(), T0, minutes=30)
    assert e.emergency_stop(T0) == [("power", False)]
    assert e.status(st(), T0)["program"] is None
    assert e.tick(st(level=10), T0 + 0.5) == []
    assert e.tick(st(level=10), T0 + 1.1) == [("power", False)]
    assert e.status(st(), T0 + 1.2)["emergency"] == "sending"
    assert e.tick(st(phase="cooldown", power=False), T0 + 2) == []
    assert e.status(st(phase="cooldown", power=False), T0 + 3)["emergency"] == "sending"   # still watching
    assert e.tick(st(phase="cooldown", power=False), T0 + 9) == []
    assert e.status(st(phase="cooldown", power=False), T0 + 9)["emergency"] == "confirmed"


def test_emergency_gives_up_after_ten_attempts():
    e = engine()
    e.emergency_stop(T0)
    sent = sum(len(e.tick(st(), T0 + i * 1.1)) for i in range(1, 30))
    assert sent == 9                                                    # 10 attempts in total
    assert e.status(st(), T0 + 40)["emergency"] == "failed"


def test_heater_stopped_elsewhere_drops_restore_programs():
    e = engine()
    e.start_turbo(st(), T0, minutes=30)
    assert e.tick(st(phase="cooldown", power=False), T0 + 60) == []
    assert e.status(st(), T0 + 61)["program"] is None


def test_user_override_cancels_program():
    e = engine()
    e.start_burn_off(st(), T0)
    e.user_override()
    assert e.status(st(), T0)["program"] is None
    assert e.tick(st(level=10), T0 + 10_000) == []


def test_new_program_keeps_the_original_setting_to_restore():
    e = engine()
    e.start_burn_off(st(level=3), T0)
    e.start_turbo(st(level=10), T0 + 5, minutes=15)                   # 10 is the burn-off's level
    assert e.tick(st(level=10), T0 + 5 + 900) == [("level", 3)]


def test_on_exit_finishes_programs_safely():
    e = engine(burn_off_on_stop=True)
    e.request_stop(st(), T0)
    assert e.on_exit(st(level=10), T0 + 5) == [("level", 5), ("power", False)]
    e2 = engine()
    e2.start_turbo(st(mode="temperature", temp=21), T0, minutes=30)
    assert e2.on_exit(st(level=10), T0 + 5) == [("temp", 21)]
    assert engine().on_exit(st(), T0) == []


def test_cooldown_progress_from_heat_exchanger():
    e = engine()
    e.tick(st(phase="cooldown", power=False, case=200, cabin=20), T0)
    assert e.status(st(phase="cooldown", power=False, case=200, cabin=20), T0)["cooldown"] == 0.0
    s = st(phase="cooldown", power=False, case=120, cabin=20)
    e.tick(s, T0 + 60)
    assert e.status(s, T0 + 60)["cooldown"] == 0.5                     # 200 -> 40 target
    assert e.status(st(phase="standby", power=False), T0 + 600)["cooldown"] is None


def test_busy_while_programme_or_emergency_runs():
    e = engine()
    assert e.busy() is False
    e.start_turbo(st(), T0, minutes=15)
    assert e.busy() is True
    e.emergency_stop(T0 + 1)
    assert e.busy() is True


def test_stop_during_turbo_keeps_the_original_setting():
    e = engine()
    e.start_turbo(st(mode="temperature", temp=21), T0, minutes=30)
    assert e.request_stop(st(level=10), T0 + 60) == [("temp", 21), ("power", False)]
    e2 = engine(burn_off_on_stop=True, burn_off_minutes=5)
    e2.start_turbo(st(mode="temperature", temp=21), T0, minutes=30)
    assert e2.request_stop(st(level=10), T0 + 60) == [("level", 10)]
    assert e2.tick(st(level=10), T0 + 60 + 300) == [("temp", 21), ("power", False)]


def test_no_burn_off_when_connecting_to_a_running_heater():
    e = engine(burn_off_on_start=True)
    assert e.tick(st(), T0) == []                      # first status ever: already running
    assert e.tick(st(), T0 + 1) == []


def test_no_auto_burn_off_after_an_emergency():
    e = engine(burn_off_on_start=True)
    e.tick(st(phase="standby"), T0)
    e.tick(st(phase="ignition"), T0 + 1)
    e.emergency_stop(T0 + 2)
    sent = []
    for i in range(3, 40):                             # heater ignores the stops and reaches running
        sent += e.tick(st(), T0 + i * 1.1)
    assert ("level", 10) not in sent


def test_emergency_watches_for_a_start_already_in_flight():
    e = engine()
    e.emergency_stop(T0)                               # pressed right after Start; heater still says off
    assert e.tick(st(phase="standby"), T0 + 1.2) == []
    assert e.status(st(phase="standby"), T0 + 2)["emergency"] == "sending"
    assert e.tick(st(phase="self_test"), T0 + 4) == [("power", False)]   # the start landed: stop it


def test_programme_whose_start_never_happens_is_dropped_and_its_level_put_back():
    e = engine()
    before = st(phase="standby")
    e.start_burn_off(before, T0)
    assert e.tick(st(phase="standby", level=10), T0 + 200) == [("level", before.set_level), ("power", False)]
    assert e.status(st(phase="standby"), T0 + 200)["program"] is None
    assert e.tick(st(phase="standby"), T0 + 201) == []
    assert e.busy() is False


def test_no_reading_proves_an_ending_that_is_still_going_out():
    e = engine()
    e.start_turbo(st(), T0, 10)
    assert e.cancel(st(level=10), T0 + 1) == [("level", 5)]
    assert e.tick(st(), T0 + 2, going_out=True) == [] and e.restore_owed()
    assert e.tick(st(level=10), T0 + 9, going_out=True) == []          # nor is it sent again meanwhile
    assert e.tick(st(level=10), T0 + 10) == [("level", 5)]
    assert e.tick(st(), T0 + 11) == [] and not e.busy()


def test_stop_at_programme_end_is_retried_until_the_heater_stops():
    e = engine(burn_off_on_stop=True, burn_off_minutes=5)
    e.request_stop(st(level=3), T0)
    assert e.tick(st(level=10), T0 + 300) == [("level", 3), ("power", False)]
    assert e.tick(st(level=3), T0 + 303) == []
    assert e.tick(st(level=3), T0 + 306) == [("power", False)]           # still burning: again
    assert e.status(st(level=3), T0 + 306)["finishing"] == "stop"
    assert e.tick(st(phase="cooldown", power=False), T0 + 312) == []
    assert e.status(st(phase="cooldown", power=False), T0 + 312)["finishing"] is None


def test_restore_at_programme_end_is_retried_and_can_fail_visibly():
    e = engine()
    e.start_turbo(st(mode="temperature", temp=22), T0, minutes=15)
    assert e.tick(st(level=10), T0 + 900) == [("temp", 22)]
    sent = []
    for i in range(1, 40):
        sent += e.tick(st(level=10), T0 + 900 + i * 5.1)                 # heater never changes back
    assert sent.count(("temp", 22)) == 4                                 # 5 attempts in total
    assert e.status(st(level=10), T0 + 1200)["finishing"] == "failed"


def test_restore_counts_as_done_when_the_heater_matches():
    e = engine()
    e.start_turbo(st(mode="temperature", temp=22), T0, minutes=15)
    e.tick(st(level=10), T0 + 900)
    assert e.tick(st(mode="temperature", temp=22), T0 + 906) == []
    assert e.status(st(mode="temperature", temp=22), T0 + 906)["finishing"] is None


def test_no_full_power_programmes_during_fan_only_or_cooldown():
    import pytest
    for phase in ("ventilation", "cooldown"):
        with pytest.raises(ValueError):
            engine().start_turbo(st(phase=phase), T0, minutes=15)
        with pytest.raises(ValueError):
            engine().start_burn_off(st(phase=phase), T0)

# ---- third review ------------------------------------------------------------
def test_on_exit_retries_a_restore_after_wake():
    e = engine()
    e.start_turbo(st(mode="temperature", temp=21), T0, minutes=30)
    assert e.on_exit(st(level=10), T0 + 5) == [("temp", 21)]
    assert e.status(st(level=10), T0 + 6)["finishing"] == "restore"    # re-sent after wake if lost


def test_on_exit_with_a_start_in_flight_cancels_the_start():
    e = engine()
    e.start_turbo(st(phase="standby", level=4), T0, minutes=30)
    assert e.on_exit(st(phase="standby", level=4), T0 + 1) == [("level", 4), ("power", False)]


def test_new_programme_uses_the_restore_still_pending():
    e = engine()
    e.start_turbo(st(mode="temperature", temp=22), T0, minutes=15)
    e.tick(st(level=10), T0 + 900)                                    # turbo ended: restore sent
    e.start_turbo(st(level=10), T0 + 901, minutes=15)                 # pressed again before it landed
    assert e.tick(st(level=10), T0 + 901 + 900) == [("temp", 22)]
    e2 = engine()
    e2.start_turbo(st(mode="temperature", temp=22), T0, minutes=15)
    e2.tick(st(level=10), T0 + 900)
    assert e2.request_stop(st(level=10), T0 + 901) == [("temp", 22), ("power", False)]


def test_turbo_after_a_burn_off_from_off_still_stops_afterwards():
    e = engine()
    e.start_burn_off(st(phase="standby", level=5), T0)
    e.tick(st(level=10), T0 + 60)
    e.start_turbo(st(level=10), T0 + 70, minutes=15)
    assert e.tick(st(level=10), T0 + 70 + 900) == [("level", 5), ("power", False)]


def test_no_turbo_during_a_shutdown():
    import pytest
    e = engine(burn_off_on_stop=True)
    e.request_stop(st(), T0)
    with pytest.raises(ValueError):
        e.start_turbo(st(level=10), T0 + 5, minutes=15)

@pytest.mark.parametrize("phase,mode,message", [
    ("cleaning", "cleaning", "clean-out"), ("waiting", "start_stop", "automatic start"),
    ("running", "start_stop", "automatic start"),
])
def test_full_power_programmes_keep_out_of_modes_with_their_own_plan(phase, mode, message):
    e = engine()
    s = st(phase=phase, mode=mode, power=True)
    for begin in (e.start_turbo, e.start_burn_off):
        with pytest.raises(ValueError, match=message):
            begin(s, T0, 10)


def test_automatic_start_stop_gets_no_automatic_burn_off():
    e = engine(burn_off_on_start=True, burn_off_on_stop=True)
    e.tick(st(phase="waiting", mode="start_stop", power=True), T0)
    assert e.tick(st(mode="start_stop"), T0 + 60) == []
    assert e.request_stop(st(mode="start_stop"), T0 + 90) == [("power", False)]
    assert e.tick(st(phase="waiting", mode="start_stop", power=True), T0 + 100) == [("power", False)]   # still armed


def test_waiting_for_the_last_press_is_not_a_try():
    """One start/stop button: no press may go out while the last one is unanswered, and the last press gets its answer too."""
    e = ProgramEngine(lambda: {})
    e.emergency_stop(T0)
    sent = [n for n in range(1, 40) if e.tick(st(), T0 + n, toggle_waiting=n % 6 != 0)]
    assert sent == [6, 12, 18, 24] and e.status(st(), T0 + 29)["emergency"] == "failed"

    e = ProgramEngine(lambda: {})
    e.request_stop(st(), T0)
    sent = [n for n in range(1, 40) if e.tick(st(), T0 + n, toggle_waiting=n % 6 != 0)]
    assert sent == [6, 12, 18, 24] and e._finishing["state"] == "failed"
