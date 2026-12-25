import os
import struct

import pytest

from heater_app.protocols.aa import AAProtocol, build, xor_password
from heater_app.protocols.base import f_to_c

H = bytes.fromhex


def test_command_vectors():
    assert build(1, 0, 1234) == H("aa550c220100002f")
    assert build(3, 1, 1234) == H("aa550c2203010032")
    assert build(3, 0, 1234) == H("aa550c2203000031")
    assert build(2, 1, 1234) == H("aa550c2202010031")
    assert build(2, 2, 1234) == H("aa550c2202020032")
    assert build(4, 25, 1234) == H("aa550c220419004b")
    assert build(10, 510, 1234) == H("aa550c220afe0137")


def test_status_request_uses_pin():
    assert AAProtocol(pin=1234).status_request() == H("aa550c220100002f")


def test_parse_aa55_plain():
    p = AAProtocol()
    assert p.parse(H("aa5500010303e8030108007e00c800190000")) is True
    s = p.state
    assert p.family == "AA55"
    assert s.power_on is True
    assert s.error_code == 3
    assert s.error_text == "Supply voltage overrun"
    assert s.phase == "running"
    assert s.altitude == 1000
    assert s.mode == "level"
    assert s.set_level == 8
    assert s.voltage == pytest.approx(12.6)
    assert s.case_temp == 200
    assert s.cabin_temp == 25


def test_parse_aa66_plain():
    p = AAProtocol()
    assert p.parse(H("aa6600010003e8030108007e00c8001900030000")) is True
    assert p.family == "AA66"
    assert p.state.error_code == 3
    assert p.state.error_text == "Ignition unit fault"
    assert p.state.cabin_temp == 25


def _enc_plain_frame(header=0x66):
    f = bytearray(48)
    f[0], f[1] = 0xAA, header
    f[3] = 1          # running
    f[5] = 2          # ignition
    f[6:8] = struct.pack(">H", 15000)   # altitude /10 -> 1500
    f[8] = 2          # temperature mode
    f[9] = 22         # set temp
    f[10] = 6         # set level
    f[11:13] = struct.pack(">H", 124)   # 12.4 V
    f[13:15] = struct.pack(">h", 85)    # case 85
    f[19:21] = struct.pack(">H", 510)   # clock 08:30
    f[26] = 2         # language German
    f[27] = 0         # celsius
    f[28] = 4         # tank 20 L
    f[29] = 1         # pump 22 ul
    f[30] = 1         # feet
    f[31] = 1         # auto start/stop on
    f[32:34] = struct.pack(">h", 187)   # cabin 18.7
    f[34] = struct.pack(">b", -2)[0]    # offset -2
    f[35] = 0         # AA66-enc error
    f[36] = 5         # backlight
    f[37] = 1         # CO sensor present
    f[38:40] = struct.pack(">H", 3)     # CO 3 ppm
    f[44] = 1         # mb version
    return bytes(f)


def test_encrypted_roundtrip():
    raw = xor_password(_enc_plain_frame())
    assert raw[1] == 0x07
    p = AAProtocol()
    assert p.parse(raw) is True
    s = p.state
    assert p.family == "AA66-enc"
    assert s.power_on is True
    assert s.phase == "ignition"
    assert s.altitude == 1500
    assert s.mode == "temperature"
    assert s.set_temp == 22
    assert s.set_level == 6
    assert s.voltage == pytest.approx(12.4)
    assert s.case_temp == 85
    assert s.cabin_temp == pytest.approx(18.7)
    assert s.co_ppm == 3
    assert s.altitude_unit == "ft"
    assert s.temp_unit == "C"
    assert s.settings["language"] == 2
    assert s.settings["tank_volume"] == 4
    assert s.settings["pump_type"] == 1
    assert s.settings["auto_start_stop"] == 1
    assert s.settings["temp_offset"] == -2
    assert s.settings["backlight"] == 5
    assert s.error_code == 0
    assert s.error_text == ""


def test_encrypted_fahrenheit_set_temp_converted():
    f = bytearray(_enc_plain_frame())
    f[27] = 1
    f[9] = 72  # 72 F -> 22.2 C
    p = AAProtocol()
    p.parse(xor_password(bytes(f)))
    assert p.state.temp_unit == "F"
    assert p.state.set_temp == pytest.approx(22.2, abs=0.1)


def test_xor_is_symmetric():
    data = os.urandom(48)
    assert xor_password(xor_password(data)) == data


def test_clamps_out_of_range():
    p = AAProtocol()
    p.parse(H("aa5500010303e8030108007e00c800190000"))  # level mode
    assert p.cmd_level(11)[-1] == build(4, 10, 1234)
    assert p.cmd_level(0)[-1] == build(4, 1, 1234)
    frames = p.cmd_temp(50)
    assert frames[0] == build(2, 2, 1234)  # switches to temperature mode first
    assert frames[-1] == build(4, 36, 1234)


def test_value_commands_always_restate_the_mode():
    # cmd 4 means "level" or "target" depending on the heater's mode, so never rely on a cached mode
    p = AAProtocol()
    p.parse(H("aa5500010303e8030108007e00c800190000"))  # level mode
    assert p.cmd_level(5) == [build(2, 1, 1234), build(4, 5, 1234)]
    assert p.cmd_temp(22) == [build(2, 2, 1234), build(4, 22, 1234)]


def test_setting_commands():
    p = AAProtocol()
    assert p.cmd_setting("temp_unit", 1) == [build(15, 1, 1234)]
    assert p.cmd_setting("temp_offset", -3) == [build(20, -3, 1234)]
    assert p.cmd_power(True) == [build(3, 1, 1234)]
    assert p.cmd_mode("temperature") == [build(2, 2, 1234)]


# Captured 2026-11-18 from a real heater while running at level 5.
REAL_AA66_ENC = H("da077272776c726471787673f56faa6415617077f56e386470617073766e8d6470a9737313"
                  "6f726470617373776f7264")


def test_real_heater_capture():
    p = AAProtocol()
    assert p.parse(REAL_AA66_ENC) is True
    s = p.state
    assert p.family == "AA66-enc"
    assert s.power_on is True and s.phase == "running"
    assert s.mode == "level" and s.set_level == 5
    assert s.cabin_temp == pytest.approx(20.0)
    assert s.case_temp == 216
    assert s.voltage == pytest.approx(13.0)
    assert s.error_code == 0 and s.co_ppm is None
    assert s.info["Heater clock"] == "19:14"
    assert s.settings["backlight"] == 100
    assert s.settings["timer_start"] == 330


def test_unsupported_255_settings_are_hidden():
    p = AAProtocol()
    p.parse(REAL_AA66_ENC)  # altitude unit byte is 0xFF on this heater
    assert "altitude_unit" not in p.state.settings
    assert p.state.altitude_unit is None
    keys = {s["key"] for s in p.capabilities().to_dict()["settings"]}
    assert "altitude_unit" not in keys


def _capture_with(changes):
    f = bytearray(xor_password(REAL_AA66_ENC))
    for at, value in changes.items():
        f[at] = value
    p = AAProtocol()
    assert p.parse(xor_password(bytes(f))) is True
    return p


def test_a_timer_value_of_255_minutes_is_not_mistaken_for_unsupported():
    p = _capture_with({21: 0, 22: 255, 23: 0, 24: 255, 25: 1})   # 04:15, for 4 h 15 min
    assert (p.state.settings["timer_start"], p.state.settings["timer_duration"]) == (255, 255)
    assert {"timer_start", "timer_duration", "timer_enabled"} <= {s.key for s in p.capabilities().settings}


def test_a_heater_without_a_timer_shows_no_timer_rows():
    p = _capture_with({25: 255})
    assert not {k for k in p.state.settings if k.startswith("timer_")}


def test_unset_timer_and_clock_fields():
    p = _capture_with({19: 255, 20: 255, 21: 255, 22: 255, 23: 255, 24: 255, 25: 0})
    assert "timer_start" not in p.state.settings and "Heater clock" not in p.state.info
    assert p.state.settings["timer_duration"] == 65535           # runs with no time limit
    assert p.state.settings["timer_enabled"] == 0


def test_timer_warns_it_starts_unattended():
    spec = {s["key"]: s for s in AAProtocol().capabilities().to_dict()["settings"]}
    assert "by itself" in spec["timer_enabled"]["help"]


def test_fan_only_needs_opt_in_or_a_supporting_board():
    import pytest as _pt
    p = AAProtocol()
    assert "ventilation" not in p.capabilities().modes
    with _pt.raises(ValueError):
        p.cmd_mode("ventilation")
    p.allow_ventilation = True                        # user opted in
    assert "ventilation" in p.capabilities().modes
    assert p.cmd_mode("ventilation") == [build(2, 3, 1234)]
    f = bytearray(_enc_plain_frame())
    f[44] = 4                                         # mainboard v4 supports it
    q = AAProtocol()
    q.parse(xor_password(bytes(f)))
    assert "ventilation" in q.capabilities().modes


def test_fan_only_status_is_decoded():
    f = bytearray(_enc_plain_frame())
    f[5], f[8] = 6, 3                                 # step 6, mode 3
    p = AAProtocol()
    p.parse(xor_password(bytes(f)))
    assert p.state.phase == "ventilation" and p.state.mode == "ventilation"
    assert "ventilation" in p.capabilities().modes


def test_backlight_goes_up_to_100_until_the_heater_says_otherwise():
    spec = {s["key"]: s for s in AAProtocol().capabilities().to_dict()["settings"]}
    assert tuple(spec["backlight"]["options"][-1]) == (100, "100")


def test_parse_garbage_returns_false():
    p = AAProtocol()
    for junk in (b"", b"\x00" * 5, os.urandom(30), H("aa55"), H("aa66001122")):
        assert p.parse(junk) is False


def test_capabilities_lists_settings():
    caps = AAProtocol().capabilities().to_dict()
    keys = {s["key"] for s in caps["settings"]}
    assert {"language", "temp_unit", "tank_volume", "pump_type", "temp_offset", "sync_clock"} <= keys
    assert caps["modes"] == ["level", "temperature"]


def test_cmd_level_preserves_ventilation_mode():
    f = bytearray(_enc_plain_frame())
    f[5], f[8] = 6, 3                                 # step 6, mode 3 (ventilation)
    p = AAProtocol()
    p.parse(xor_password(bytes(f)))
    assert p.cmd_level(7) == [build(2, 3, 1234), build(4, 7, 1234)]


def test_language_codes():
    """The maker's app lists English, Chinese, Russian, off (then German, in its later version)."""
    spec = next(s for s in AAProtocol().capabilities().settings if s.key == "language")
    assert dict(spec.options) == {0: "English", 1: "Chinese", 2: "Russian", 3: "Silent", 4: "German",
                                  5: "Turkish", 6: "Korean"}


@pytest.mark.parametrize("raw,code,text", [
    (3, 3, "Ignition unit fault"),
    (64 + 13, 13, "Ignition failure"),                 # top bits 1: the JW family
    (64 + 33, 0, "Combustion sensor open"),
    (128 + 3, 3, "Unknown fault (code 3)"),
])
def test_aa66_fault_family(raw, code, text):
    f = bytearray(H("aa6600010003e8030108007e00c8001900030000"))
    f[17] = raw
    p = AAProtocol()
    assert p.parse(bytes(f))
    assert (p.state.error_code, p.state.error_text) == (code, text)


def _board(version, mode=1, marker=0, on=1):
    f = bytearray(48)
    f[0], f[1], f[3], f[5], f[8], f[9], f[10] = 0xAA, 0x66, on, 3, mode, 20, 3
    f[12], f[17], f[44] = 125, marker, version
    p = AAProtocol()
    assert p.parse(xor_password(bytes(f)))
    return p


def test_level_limit_by_board():
    assert _board(6).capabilities().level_range == (1, 5)
    assert _board(6, marker=0xF0).capabilities().level_range == (1, 5)
    assert _board(2, marker=0xF0).capabilities().level_range == (1, 4)
    assert _board(2).capabilities().level_range == (1, 10)
    assert _board(6).cmd_level(10)[-1] == build(4, 5)


def test_max_heat_on_board_5():
    p = _board(5)
    assert "boost" in p.capabilities().modes and "boost" not in _board(4).capabilities().modes
    assert p.cmd_mode("boost") == [build(2, 4)]
    assert _board(5, mode=4).state.mode == "boost"
    with pytest.raises(ValueError):
        _board(5, on=0).cmd_mode("boost")
    with pytest.raises(ValueError):
        _board(4).cmd_mode("boost")


# From a public report: this board sends the same clock value for as long as it runs,
# 208 for its brightest backlight, and 21 ("Bluetooth on") in place of a tank size.
FROZEN_CLOCK = H("da077172776c7e08712c7073e16ff964456171739d6e1c6470607372627a8d648f978c73a76f"
                 "72647361516277627264")


def _clock_frame(minutes):
    f = bytearray(xor_password(FROZEN_CLOCK))
    f[19:21] = struct.pack(">H", minutes)
    return xor_password(bytes(f))


def _sync_help(p):
    return next(s.help for s in p.capabilities().settings if s.key == "sync_clock")


def test_a_clock_that_never_moves_is_not_shown_as_the_time():
    now = [1000.0]
    p = AAProtocol(now=lambda: now[0])
    assert p.parse(FROZEN_CLOCK) and p.state.info["Heater clock"] == "03:54"
    now[0] += 75
    p.parse(FROZEN_CLOCK)
    assert p.state.info["Heater clock"] == "03:54"           # a minute can pass between two readings
    now[0] += 20
    p.parse(FROZEN_CLOCK)
    assert "Heater clock" not in p.state.info and p.state.info["Clock last set"] == "03:54"
    assert "last set" in _sync_help(p)
    p.parse(_clock_frame(8 * 60))                              # a sync moves it once: still not a clock
    assert "Heater clock" not in p.state.info and p.state.info["Clock last set"] == "08:00"
    now[0] += 60
    p.parse(_clock_frame(8 * 60 + 1))                          # ticking on by a minute is a clock
    assert p.state.info["Heater clock"] == "08:01" and "Clock last set" not in p.state.info
    assert "last set" not in _sync_help(p)


def _timed(sent_at="22:26"):
    now, h_m = [1000.0], [tuple(map(int, sent_at.split(":")))]
    p = AAProtocol(clock=lambda: h_m[0], now=lambda: now[0], wall=lambda: 5e8 + now[0])
    return p, now, h_m


def _clock_info(p):
    return {k: v for k, v in p.state.info.items() if "clock" in k.lower()}


def test_a_heater_that_hides_its_time_is_counted_on_from_our_sync():
    p, now, _ = _timed()
    p.parse(_clock_frame(600))
    p.cmd_setting("sync_clock", 0)
    p.parse(_clock_frame(600))                                  # not taken yet: nothing to count from
    assert p.clock_set is None
    p.parse(_clock_frame(22 * 60 + 26))
    assert _clock_info(p) == {"Heater clock": "22:26"}          # it may still turn out to run
    now[0] += 125
    p.parse(_clock_frame(22 * 60 + 26))
    assert _clock_info(p) == {"Heater clock (est.)": "22:28"}
    assert "last set" in _sync_help(p)
    now[0] += 2 * 3600
    p.parse(_clock_frame(22 * 60 + 26))
    assert _clock_info(p) == {"Heater clock (est.)": "00:28"}   # past midnight
    p.parse(_clock_frame(8 * 60))                               # set by something else: we can't know its time
    assert _clock_info(p) == {"Clock last set": "08:00"}


def test_a_failed_sync_keeps_the_estimate():
    p, now, h_m = _timed()
    p.cmd_setting("sync_clock", 0)
    p.parse(_clock_frame(22 * 60 + 26))
    now[0] += 3600
    h_m[0] = (23, 26)
    p.cmd_setting("sync_clock", 0)                              # never arrives
    p.parse(_clock_frame(22 * 60 + 26))
    assert _clock_info(p) == {"Heater clock (est.)": "23:26"}


def test_syncing_again_a_minute_later_is_not_a_running_clock():
    p, now, h_m = _timed()
    p.cmd_setting("sync_clock", 0)
    p.parse(_clock_frame(22 * 60 + 26))
    now[0] += 100
    p.parse(_clock_frame(22 * 60 + 26))
    h_m[0] = (22, 27)
    p.cmd_setting("sync_clock", 0)
    p.parse(_clock_frame(22 * 60 + 27))
    assert _clock_info(p) == {"Heater clock (est.)": "22:27"}


def test_a_remembered_sync_counts_at_once_and_a_running_clock_never_does():
    p, now, _ = _timed()
    p.clock_set = (22 * 60 + 26, 5e8 + 1000 - 7200)             # kept from an earlier connection
    p.parse(_clock_frame(22 * 60 + 26))
    assert _clock_info(p) == {"Heater clock (est.)": "00:26"}
    now[0] += 60
    p.parse(_clock_frame(22 * 60 + 27))                         # it ticked: believe the heater
    assert _clock_info(p) == {"Heater clock": "22:27"} and p.clock_set is None
    p.clock_set = (22 * 60 + 27, 5e8 + 1e6)                     # this PC's clock went backwards
    p.parse(_clock_frame(22 * 60 + 27))
    assert _clock_info(p) == {"Heater clock": "22:27"}


def _power_frame(volts10, case):
    f = bytearray(xor_password(FROZEN_CLOCK))
    f[11:15] = struct.pack(">Hh", volts10, case)
    return xor_password(bytes(f))


def test_exchanger_is_blank_when_a_resting_heater_measures_nothing():
    p = AAProtocol()
    p.parse(_power_frame(0, 0))              # standby on some boards: supply and exchanger both 0
    assert p.state.case_temp is None
    p.parse(_power_frame(124, 0))            # measuring: a real 0 degrees
    assert p.state.case_temp == 0
    p.parse(_power_frame(0, 40))
    assert p.state.case_temp == 40


def test_a_ticking_clock_stays_shown_past_midnight():
    now = [0.0]
    p = AAProtocol(now=lambda: now[0])
    for i in range(10):
        p.parse(_clock_frame((1435 + i) % 1440))
        assert p.state.info["Heater clock"] == f"{(1435 + i) % 1440 // 60:02d}:{(1435 + i) % 60:02d}"
        now[0] += 60


def test_tank_value_out_of_range_is_hidden():
    p = AAProtocol()
    p.parse(FROZEN_CLOCK)
    assert "tank_volume" not in p.state.settings
    assert "tank_volume" not in {s.key for s in p.capabilities().settings}
    p = _capture_with({28: 10, 36: 100})
    assert (p.state.settings["tank_volume"], p.state.settings["backlight"]) == (10, 100)


def _aa(**at):
    """The reported frame with some bytes changed: _aa(b27=0xF1)."""
    f = bytearray(xor_password(FROZEN_CLOCK))
    for k, v in at.items():
        f[int(k[1:])] = v
    p = AAProtocol()
    assert p.parse(xor_password(bytes(f)))
    return p


def _spec(p, key):
    return next((s for s in p.capabilities().settings if s.key == key), None)


def test_a_fixed_unit_is_read_but_cannot_be_changed():
    p = _aa(b27=0xF1, b30=0xF1, b9=77)
    assert (p.state.temp_unit, p.state.set_temp, p.state.altitude_unit) == ("F", 25.0, "ft")
    assert _spec(p, "temp_unit") is None and _spec(p, "altitude_unit") is None
    assert p.cmd_temp(25)[1] == build(4, 77)
    assert _aa(b27=0xF0).state.temp_unit == "C" and _aa(b27=255).state.temp_unit == "C"
    assert _spec(_aa(b26=0xF2), "language") is None


def test_a_fahrenheit_target_stays_in_range():
    assert _aa(b9=0).state.set_temp == f_to_c(40) and _aa(b9=200).state.set_temp == f_to_c(99)


def test_backlight_values_follow_the_heaters_own_scale():
    p = _aa()                                                   # 208: the 200-208 scale
    assert p.state.settings["backlight"] == 208
    assert _spec(p, "backlight").options == [(200, "Off")] + [(200 + n, str(n)) for n in range(1, 9)]
    assert p.cmd_setting("backlight", 203) == [build(21, 203)]
    p = _aa(b36=255)                                            # the other scale: 255 is off, not "missing"
    assert p.state.settings["backlight"] == 255
    assert _spec(p, "backlight").options == [(255, "Off")] + [(n, str(n)) for n in
                                                              [*range(1, 11), *range(20, 101, 10)]]
    for missing in (0, 150, 220):
        assert _spec(_aa(b36=missing), "backlight") is None


def test_bluetooth_switch_is_not_a_tank_size():
    for v in (20, 21):
        assert _spec(_aa(b28=v), "tank_volume") is None         # writing it could switch Bluetooth off


def test_gear_compensation_only_where_reported():
    assert _spec(_aa(), "gear_comp") is None and _spec(_aa(b15=255), "gear_comp") is None
    p = _aa(b15=242)
    assert p.state.settings["gear_comp"] == 242
    assert _spec(p, "gear_comp").options == [(240, "0.5")] + [(240 + n, str(n)) for n in range(1, 6)]
    assert p.cmd_setting("gear_comp", 240) == [build(22, 240)]


def test_turkish_and_korean():
    assert {(5, "Turkish"), (6, "Korean")} <= set(_spec(_aa(), "language").options)


def test_a_fault_state_is_not_shown_as_heating():
    s = _aa(b3=2, b5=3).state
    assert s.phase == "fault" and s.power_on                    # still "on": a stop is still worth sending
    assert _aa(b3=2, b5=4).state.phase == "cooldown" and _aa(b3=2, b5=0).state.phase == "standby"


def _sent(frames):
    return [(f[4], f[5] | f[6] << 8) for f in frames]


def _timer_heater(**changes):
    """13:05 by the clock, with a timer for 06:06, 90 minutes, off."""
    at = {21: 1, 22: 110, 23: 0, 24: 90, 25: 0}
    at.update({int(k[1:]): v for k, v in changes.items()})
    f = bytearray(xor_password(REAL_AA66_ENC))
    for i, value in at.items():
        f[i] = value
    now = [100.0]
    p = AAProtocol(clock=lambda: (13, 5), now=lambda: now[0])
    assert p.parse(xor_password(bytes(f)))
    return p, now


def test_a_timer_change_sends_the_clock_the_start_and_the_run_time_together():
    # the maker's app sets the clock (10) on opening its timer page, then always sends 11 followed by 12
    p, _ = _timer_heater()
    assert _sent(p.cmd_setting("timer_start", 420)) == [(10, 785), (11, 420), (12, 90)]
    p, _ = _timer_heater()
    assert _sent(p.cmd_setting("timer_duration", 0)) == [(10, 785), (11, 366), (12, 0)]


def test_two_quick_timer_changes_do_not_undo_each_other():
    p, now = _timer_heater()
    p.cmd_setting("timer_start", 420)                              # no status has shown it yet
    assert _sent(p.cmd_setting("timer_duration", 30)) == [(10, 785), (11, 420), (12, 30)]
    now[0] += 60                                                   # long after, the heater's own values count
    assert _sent(p.cmd_setting("timer_duration", 60)) == [(10, 785), (11, 366), (12, 60)]


def test_switching_the_timer_on_sets_the_clock_first():
    p, _ = _timer_heater()
    assert _sent(p.cmd_setting("timer_enabled", 1)) == [(10, 785), (13, 1)]
    assert _sent(p.cmd_setting("timer_enabled", 0)) == [(13, 0)]


def test_a_timer_value_the_heater_never_told_us_is_not_made_up():
    p = AAProtocol(clock=lambda: (13, 5))                          # plain frames carry no timer
    assert p.parse(H("aa5500010303e8030108007e00c800190000"))
    assert _sent(p.cmd_setting("timer_start", 420)) == [(10, 785), (11, 420)]
    assert _sent(p.cmd_setting("timer_duration", 60)) == [(10, 785), (11, 420), (12, 60)]


def test_a_timer_without_a_run_time_is_warned_about():
    # one owner's controller starts with 0, another's (no part number) never does
    def notes(**at):
        return {s.key: s.help for s in _timer_heater(**at)[0].capabilities().settings}
    assert "No run time is set" in notes(b24=0)["timer_enabled"] and "never start" in notes(b24=0)["timer_enabled"]
    assert "No run time" not in notes(b24=90)["timer_enabled"]
    assert "by itself" in notes(b24=90)["timer_enabled"]


def test_the_run_time_has_the_makers_range_and_explains_zero():
    spec = next(s for s in _timer_heater()[0].capabilities().settings if s.key == "timer_duration")
    assert (spec.min, spec.max, spec.step) == (0, 600, 30)
    assert "Set one" in spec.help and "never start" in spec.help


def test_switched_on_but_resting_is_not_shown_as_off():
    # power state 3 is "Standby" in the maker's app, with the heater counted as on
    for step in (0, 3, 4):
        s = _capture_with({3: 3, 5: step}).state
        assert s.power_on is True and s.phase == "waiting"
