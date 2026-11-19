from heater_app.protocols.aa import AAProtocol, build, xor_password
from heater_app.simulator import SimHeater


def _state(sim: SimHeater):
    p = AAProtocol()
    assert p.parse(sim.frame()) is True
    assert p.family == "AA66-enc"
    return p.state


def test_sim_power_cycle():
    sim = SimHeater(cabin=10.0)
    assert _state(sim).phase == "standby"
    sim.handle(build(3, 1))
    sim.advance(2)
    assert _state(sim).phase == "self_test"
    sim.advance(10)
    assert _state(sim).phase == "ignition"
    sim.advance(30)
    s = _state(sim)
    assert s.phase == "running" and s.power_on is True
    sim.advance(120)
    assert _state(sim).cabin_temp > 12
    hot_case = _state(sim).case_temp
    assert hot_case > 80
    sim.handle(build(3, 0))
    sim.advance(5)
    assert _state(sim).phase == "cooldown"
    sim.advance(60)
    s = _state(sim)
    assert s.phase == "standby" and s.power_on is False
    assert s.case_temp < hot_case


def test_sim_mode_and_setpoints():
    sim = SimHeater()
    sim.handle(build(2, 2))
    sim.handle(build(4, 27))
    s = _state(sim)
    assert s.mode == "temperature" and s.set_temp == 27
    sim.handle(build(2, 1))
    sim.handle(build(4, 7))
    s = _state(sim)
    assert s.mode == "level" and s.set_level == 7


def test_sim_settings_and_bad_pin():
    sim = SimHeater()
    sim.handle(build(16, 6))
    sim.handle(build(20, -3))
    assert _state(sim).settings["tank_volume"] == 6
    assert _state(sim).settings["temp_offset"] == -3
    sim.handle(build(3, 1, pin=9999))      # wrong PIN is ignored
    assert _state(sim).power_on is False


def test_sim_only_answers_status_requests():
    sim = SimHeater()
    assert sim.handle(build(1, 0)) == [sim.frame()]
    assert sim.handle(build(3, 1)) == []
    assert sim.handle(b"\x01\x02") == []
    assert len(xor_password(sim.frame())) == 48


def test_sim_fan_only_from_standby():
    sim = SimHeater()
    sim.handle(build(2, 3))
    s = _state(sim)
    assert s.phase == "ventilation" and s.mode == "ventilation" and s.power_on is True
    sim.advance(30)
    assert _state(sim).case_temp < 40                 # no fuel burned
    sim.handle(build(3, 0))
    assert _state(sim).phase == "standby"