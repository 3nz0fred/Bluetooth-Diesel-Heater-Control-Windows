from heater_app.config import DEFAULTS
from heater_app.controller import HeaterController
from heater_app.protocols.base import HeaterState
from heater_app.usage import UsageTracker


def test_sync_tank_scales_full_and_burned_and_preserves_manual():
    u = UsageTracker(None, "AA:BB:CC:DD:EE:FF")
    u.update(HeaterState(phase="standby", settings={"tank_volume": 1}), now=0.0)
    assert u.tank_l == 5.0 and u.fuel_left_l == 5.0

    # Full tank scales up when user raises tank size
    HeaterController._sync_tank(u, 20.0)
    assert u.tank_l == 20.0 and u.fuel_left_l == 20.0

    # Burn 0.52 L at level 10 (1 hour = 3600 s at 0.52 L/h, in 10 s steps)
    now = 10.0
    u.update(HeaterState(phase="running", gear=10), now=now)
    for _ in range(360):
        now += 10.0
        u.update(HeaterState(phase="running", gear=10), now=now)
    assert abs(u.used_since_refill - 0.52) < 0.01

    # Unmodified burn preserves burned amount against new tank size
    HeaterController._sync_tank(u, 10.0)
    assert u.tank_l == 10.0
    assert abs(u.fuel_left_l - (10.0 - u.used_since_refill)) < 0.01

    # Manual fuel_left override is preserved (clamped only) when tank grows
    u.set_fuel_left(3.0)
    HeaterController._sync_tank(u, 25.0)
    assert u.tank_l == 25.0 and u.fuel_left_l == 3.0


def test_set_tank_and_rates_and_snapshot_last_device():
    cfg = dict(DEFAULTS)
    cfg["last_device"] = "11:22:33:44:55:66"
    cfg["last_device_name"] = "My Heater"
    c = HeaterController(cfg)
    try:
        u = UsageTracker(None, "11:22:33:44:55:66")
        u.update(HeaterState(phase="running", gear=10), now=0.0)
        c.usage = u
        c.set_tank(25.0)
        assert c.usage.tank_l == 25.0
        assert c.usage.fuel_left_l == 25.0

        from heater_app.protocols.aa import AAProtocol
        c._proto = AAProtocol()
        c._proto.state = HeaterState(phase="running", gear=10)
        c.set_rates(0.20, 0.80)
        assert abs(c.usage.rate_lph - 0.80) < 1e-6

        snap = c.snapshot(0)
        assert snap["last_device"] == "11:22:33:44:55:66"
        assert snap["last_device_name"] == "My Heater"
    finally:
        c.shutdown()
