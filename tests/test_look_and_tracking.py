"""The fuel and soot tracking switch, and the theme settings."""
import json

from heater_app import config
from heater_app.controller import HeaterController
from heater_app.usage import UsageTracker
from tests.test_usage import run


def burn(t, start=0, steps=720, level=2):
    for i in range(steps):
        t.update(run(level), now=start + i * 10)
    return start + steps * 10


def test_tracking_off_shows_a_full_tank_and_a_clean_burner(tmp_path):
    t = UsageTracker(tmp_path / "u.json", "a", low_pct=15)
    t.set_tank(5)
    t.set_fuel_left(0.5)
    now = burn(t)
    used, soot, run_s = t.used_since_refill, t.soot_pct, t.total_run_s
    assert t.snapshot()["low"] and soot > 0
    t.tracking = False
    burn(t, now)
    s = t.snapshot()
    assert (s["fuel_left_l"], s["fuel_pct"], s["soot_pct"]) == (5.0, 100.0, 0.0)
    assert not s["low"] and not s["soot_due"] and s["tracking"] is False
    assert s["rate_lph"] is None and s["hours_left"] is None
    assert t.used_since_refill == used and t.soot_pct == soot      # nothing worked out meanwhile
    assert t.total_run_s > run_s                                   # run time is not an estimate
    t.tracking = True
    assert t.snapshot()["fuel_left_l"] < 5 and t.snapshot()["soot_pct"] > 0


def test_tracking_follows_the_setting():
    c = HeaterController(dict(config.DEFAULTS, track_fuel_soot=False))
    try:
        c.start_demo()
        for _ in range(100):
            if c.usage:
                break
            import time
            time.sleep(0.02)
        assert c.usage.tracking is False
        c.config["track_fuel_soot"] = True
        c.apply_options()
        assert c.usage.tracking is True
    finally:
        c.shutdown()


def load(tmp_path, data):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return config.load(p)


def look(cfg):
    return cfg["look_mode"], cfg["look_colour"], cfg["look_surface"]


def test_new_install_gets_the_glass_heater_in_system_slate_and_calm():
    assert look(config.DEFAULTS) == ("system", "slate", "glass")
    assert config.DEFAULTS["calm_visuals"] is True


def test_old_themes_carry_over(tmp_path):
    assert look(load(tmp_path, {"theme": "glass"})) == ("dark", "ember", "glass")
    assert look(load(tmp_path, {"theme": "glass_light"})) == ("light", "ember", "glass")
    assert look(load(tmp_path, {"theme": "light"})) == ("light", "slate", "flat")
    assert look(load(tmp_path, {"theme": "system"})) == ("system", "slate", "flat")
    assert look(load(tmp_path, {"theme": "colourful_light"})) == ("light", "colourful", "flat")
    c = load(tmp_path, {"theme": "neon", "neon_accent": "#12ab34"})
    assert look(c) == ("black", "custom", "glass") and c["look_custom"] == "#12ab34"


def test_a_chosen_look_is_not_overwritten_by_the_old_theme(tmp_path):
    c = load(tmp_path, {"theme": "light", "look_mode": "black", "look_colour": "ocean", "look_surface": "flat"})
    assert look(c) == ("black", "ocean", "flat")


def test_look_settings_are_validated():
    for key, good, bad in (("look_mode", "black", "purple"), ("look_colour", "forest", "neon"),
                           ("look_surface", "flat", "wood"), ("look_custom", "#00aaff", "blue")):
        cur = config.DEFAULTS[key]
        assert config.coerce(key, good, cur) == good and config.coerce(key, bad, cur) == cur
    assert config.coerce("track_fuel_soot", False, True) is False


def test_the_clock_sync_is_on_until_switched_off():
    from heater_app.config import DEFAULTS
    assert DEFAULTS["auto_sync_clock"] is True
