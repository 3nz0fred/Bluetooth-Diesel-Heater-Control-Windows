import os
import struct

import pytest

from heater_app.protocols.aa import AAProtocol, build, xor_password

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


def test_backlight_range_is_percent():
    spec = {s["key"]: s for s in AAProtocol().capabilities().to_dict()["settings"]}
    assert spec["backlight"]["max"] == 100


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
    assert dict(spec.options) == {0: "English", 1: "Chinese", 2: "Russian", 3: "Silent", 4: "German"}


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
