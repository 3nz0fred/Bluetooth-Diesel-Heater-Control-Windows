import os
from datetime import datetime

import pytest

from heater_app.protocols.cbff import CBFFProtocol, build_feaa, crypt, normalize_mac

H = bytes.fromhex
MAC = "DC32623528D3"
CAPTURED = H("feaa00002f00800001000100000000000000130001e40c7f00000000006e010000000000"
             "ffff0a020201000094816d")


def _fix_checksum(f: bytearray) -> bytes:
    f[-1] = sum(f[:-1]) & 0xFF
    return bytes(f)


def test_normalize_mac():
    assert normalize_mac("dc:32:62:35:28:d3") == MAC
    assert normalize_mac("DC-32-62-35-28-D3") == MAC


def test_crypt_vectors():
    assert crypt(H("feaa000009000000b1"), MAC) == H("ca884041485d4151c2")
    assert crypt(H("feaa00000d000101010affffc0"), MAC) == H("ca8840414c5d405072008ffcbd")
    assert crypt(crypt(CAPTURED, MAC), MAC) == CAPTURED


def test_status_request_encrypted_with_mac():
    assert CBFFProtocol(mac="dc:32:62:35:28:d3").status_request() == H("ca884041485d4151c2")


def test_handshake_and_power_frames():
    p = CBFFProtocol(pin=1234)
    assert p.handshake() == [H("feaa00000b000600220ce7")]
    p.state.mode, p.state.set_temp, p.state.power_on = "temperature", 26, True
    assert p.cmd_power(False) == [H("feaa00000d000100021affffd0")]
    p.state.power_on = False
    assert p.cmd_power(True) == [H("feaa00000d000101021affffd1")]


def test_set_level_encrypted_vector():
    p = CBFFProtocol(mac=MAC)
    p.state.power_on, p.state.mode = True, "level"
    assert p.cmd_level(10) == [H("ca8840414c5d405072008ffcbd")]


def test_set_level_while_off_keeps_heater_off():
    p = CBFFProtocol()
    p.state.power_on = False
    frame = p.cmd_level(4)[0]
    assert frame[6:8] == b"\x01\x00"
    assert frame[8:10] == b"\x01\x04"


def test_parse_captured_status():
    p = CBFFProtocol()
    assert p.parse(CAPTURED) is True
    s = p.state
    assert s.cabin_temp == 19
    assert s.altitude == 330
    assert s.altitude_unit == "ft"
    assert s.voltage == pytest.approx(12.7)
    assert s.power_on is False
    assert s.temp_unit == "C"
    assert s.settings["backlight"] == 10
    assert s.settings["startup_temp_diff"] == 2
    assert s.settings["shutdown_temp_diff"] == 2
    assert "tank_volume" not in s.settings  # reported as 255 = unsupported
    assert s.remaining_min is None
    assert s.error_code == 0 and s.error_text == ""


def test_parse_encrypted_status_switches_to_encrypted_tx():
    p = CBFFProtocol(mac=MAC)
    p.encrypt = False
    assert p.parse(crypt(CAPTURED, MAC)) is True
    assert p.encrypt is True
    assert p.state.cabin_temp == 19


def test_settings_write_keeps_unsupported_fields():
    p = CBFFProtocol()
    p.parse(CAPTURED)
    frame = p.cmd_setting("language", 2)[0]
    assert frame[6:8] == b"\x03\x01"
    payload = frame[8:21]
    assert len(payload) == 13
    assert payload[5] == 2       # language changed
    assert payload[6] == 255     # tank untouched (unsupported)
    assert payload[8] == 10      # backlight preserved
    assert payload[2:4] == b"\0\0"  # no clock: the 0x8000 flag would turn this into a clock write
    assert frame[-1] == sum(frame[:-1]) & 0xFF


def test_clock_sync_sends_the_date_in_place_of_four_settings():
    p = CBFFProtocol(clock=lambda: datetime(2026, 10, 14, 9, 30))   # a Wednesday
    p.parse(CAPTURED)
    before = p.cmd_setting("language", 2)
    frame = p.cmd_setting("sync_clock", 0)[0]
    payload = frame[8:21]
    assert frame[6:8] == b"\x03\x01"
    assert payload[2] | payload[3] << 8 == 0x8000 + 9 * 60 + 30
    assert list(payload[4:8]) == [2026 & 0xFF, 10, 14, 3]          # year (low byte), month, day, weekday from Sunday 0
    assert payload[8:] == before[0][16:21]                         # the other settings are echoed
    assert p.cmd_setting("language", 2) == before                  # and nothing of the date is kept


def test_clock_sync_counts_sunday_as_zero():
    p = CBFFProtocol(clock=lambda: datetime(2026, 10, 18, 0, 0))
    p.parse(CAPTURED)
    assert p.cmd_setting("sync_clock", 0)[0][15] == 0


def test_unit_markers_are_dropped_when_written_back():
    status = bytearray(CAPTURED)
    status[17], status[20] = 0xF1, 0xF0                            # °F and metres, each with the marker
    status[-1] = sum(status[:-1]) & 0xFF
    p = CBFFProtocol()
    assert p.parse(bytes(status)) is True
    assert list(p.cmd_setting("language", 2)[0][8:10]) == [0, 1]
    assert list(p.cmd_setting("temp_unit", 0)[0][8:10]) == [0, 0]
    assert list(p.cmd_setting("altitude_unit", 1)[0][8:10]) == [1, 1]


def test_clock_sync_refused_before_any_status():
    # the settings write is read-modify-write; without a status it would zero pump type etc.
    with pytest.raises(ValueError):
        CBFFProtocol().cmd_setting("sync_clock", 0)


def test_unsupported_setting_raises():
    p = CBFFProtocol()
    p.parse(CAPTURED)
    with pytest.raises(ValueError):
        p.cmd_setting("tank_volume", 3)


def test_capabilities_hide_unsupported_settings():
    p = CBFFProtocol()
    p.parse(CAPTURED)
    keys = {s["key"] for s in p.capabilities().to_dict()["settings"]}
    assert "backlight" in keys and "language" in keys
    assert "tank_volume" not in keys


def test_locked_beacon_queues_handshake():
    p = CBFFProtocol(pin=1234)
    assert p.parse(H("aa77") + bytes(8)) is False
    assert p.take_pending() == [H("feaa00000b000600220ce7")]
    assert p.take_pending() == []


def test_locked_beacons_do_not_flood_handshakes():
    p = CBFFProtocol(pin=1234)
    beacon = H("aa77") + bytes(8)
    sent = []
    for _ in range(5):
        p.parse(beacon)
        sent += p.take_pending()
    assert len(sent) == 1                       # rate limited, not one per beacon
    assert "PIN" in (p.problem or "")           # gives up and explains after repeated refusals
    p.parse(CAPTURED)
    assert p.problem is None                    # a real status clears it


def test_rejected_pin_reply_sets_problem():
    reply = bytearray(H("feaa00000b0086000000"))
    reply.append(sum(reply) & 0xFF)
    p = CBFFProtocol()
    p.parse(bytes(reply))
    assert p.authenticated is False and "PIN" in p.problem


@pytest.mark.parametrize("family,raw,expected", [
    (129, 2, "Out of fuel"),
    (128, 8, "Out of fuel"),
    (130, 14, "Flame-out"),
    (130, 33, "Combustion sensor open"),
])
def test_fault_families(family, raw, expected):
    f = bytearray(CAPTURED)
    f[15], f[16] = raw, family
    p = CBFFProtocol()
    assert p.parse(_fix_checksum(f)) is True
    assert p.state.error_text == expected


@pytest.mark.parametrize("display,detail,code,text", [
    (0x05, 0, 5, "Overheating"),                       # top two bits 0: XMZ
    (0x40 | 5, 0, 5, "Intake sensor fault"),           # 1: TY
    (0x80 | 5, 0, 5, "Unknown fault (code 5)"),        # families we have no list for
    (0, 0, 0, ""),
])
def test_fault_in_the_display_byte_is_not_missed(display, detail, code, text):
    f = bytearray(CAPTURED)
    f[15], f[16] = display, detail
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    assert p.parse(bytes(f))
    assert (p.state.error_code, p.state.error_text) == (code, text)


def test_languages_are_the_v21_ones():
    p = CBFFProtocol()
    f = bytearray(CAPTURED)
    f[35] = 1
    f[-1] = sum(f[:-1]) & 0xFF
    p.parse(bytes(f))
    spec = next(s for s in p.capabilities().settings if s.key == "language")
    assert dict(spec.options) == {0: "Off", 1: "English", 2: "Chinese", 3: "Russian", 4: "German",
                                  5: "Turkish", 6: "Korean", 7: "French", 8: "Polish"}


def test_remote_control_state_is_not_a_pump_type():
    f = bytearray(CAPTURED)
    f[37] = 21
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    p.parse(bytes(f))
    assert "pump_type" not in p.state.settings
    with pytest.raises(ValueError):
        p.cmd_setting("pump_type", 1)
    assert p.cmd_setting("backlight", 5)[0][8:21][7] == 21        # still echoed when something else changes


def test_the_other_unit_markers():
    f = bytearray(CAPTURED)
    f[17], f[20] = 0xF2, 0xF3
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    p.parse(bytes(f))
    assert "temp_unit" not in p.state.settings
    assert p.state.settings["altitude_unit"] == 1 and p.state.altitude_unit == "ft"
    assert list(p.cmd_setting("backlight", 5)[0][8:10]) == [3, 2]


def test_fan_level_is_read_in_ventilation():
    f = bytearray(CAPTURED)
    f[10], f[11], f[12] = 2, 3, 7
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    p.parse(bytes(f))
    assert p.state.set_level == 7


def test_a_low_byte16_is_no_fault_without_a_family():
    f = bytearray(CAPTURED)
    f[15], f[16] = 0, 7
    p = CBFFProtocol()
    p.parse(_fix_checksum(f))
    assert p.state.error_code == 0 and p.state.error_text == ""


def test_parse_garbage_returns_false():
    p = CBFFProtocol(mac=MAC)
    bad_checksum = bytearray(CAPTURED)
    bad_checksum[-1] ^= 0xFF
    for junk in (b"", b"\x00" * 9, os.urandom(47), bytes(bad_checksum)):
        assert p.parse(junk) is False


def test_cooldown_and_shutdown_steps_are_not_heating():
    for step, phase in ((4, "cooldown"), (5, "shutting_down")):
        f = bytearray(CAPTURED)
        f[10], f[14] = 2, step                     # run state still 'on', step says cooling
        p = CBFFProtocol()
        p.parse(_fix_checksum(f))
        assert p.state.phase == phase and p.state.power_on is False


def test_setpoint_frames_after_a_stop_never_say_power_on():
    f = bytearray(CAPTURED)
    f[10], f[11], f[12] = 2, 1, 5                   # running, level 5
    p = CBFFProtocol()
    p.parse(_fix_checksum(f))
    assert p.cmd_power(False)[0][6:8] == b"\x01\x00"
    assert p.cmd_level(4)[0][6:8] == b"\x01\x00"     # state still says 'on' until the next status
    assert p.cmd_power(True)[0][6:8] == b"\x01\x01"
    assert p.cmd_level(4)[0][6:8] == b"\x01\x01"


def test_cmd_level_preserves_ventilation_mode():
    f = bytearray(CAPTURED)
    f[10], f[11], f[12] = 2, 3, 5                     # running, mode 3 (ventilation), level 5
    p = CBFFProtocol()
    p.parse(_fix_checksum(f))
    frame = p.cmd_level(8)[0]
    assert frame[6:10] == b"\x01\x01\x03\x08"         # stays mode 3 (ventilation), level 8


def test_cmd_mode_ventilation_from_standby_turns_power_on():
    f = bytearray(CAPTURED)
    f[10], f[11], f[12] = 0, 1, 5                     # standby/off
    p = CBFFProtocol()
    p.parse(_fix_checksum(f))
    p.allow_ventilation = True
    frame = p.cmd_mode("ventilation")[0]
    assert frame[6:9] == b"\x01\x01\x03"              # power=1, mode=3 (ventilation)


def _on_board(board, state=2, mode=1, param=7):
    f = bytearray(CAPTURED)
    f[8], f[10], f[11], f[12], f[14] = board, state, mode, param, 3
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    assert p.parse(bytes(f))
    return p


def test_modes_by_board():
    want = {1: ["ventilation", "boost"], 10: ["boost"], 11: ["ventilation"], 21: ["ventilation"], 2: []}
    for board, extra in want.items():
        assert _on_board(board).capabilities().modes == ["level", "temperature"] + extra
    assert _on_board(10).cmd_mode("boost")[0][6:12] == bytes((1, 1, 4, 7, 0xFF, 0xFF))   # keeps the last value
    with pytest.raises(ValueError):
        _on_board(2).cmd_mode("boost")
    with pytest.raises(ValueError):
        _on_board(10, state=1).cmd_mode("boost")                                         # only while it is on


def test_metadata_gives_the_languages_and_the_highest_level():
    p = _on_board(2)
    assert build_feaa(0, 3) in p.take_pending()
    assert p.capabilities().level_range == (1, 10)
    reply = bytearray(28)
    reply[:8] = bytes((0xFE, 0xAA, 0, 0, 29, 0, 0x80, 3))
    reply[16], reply[27] = 0b1001, 2                                                      # English and German, 5 levels
    assert not p.parse(bytes(reply) + bytes((sum(reply) & 0xFF,)))
    assert p.capabilities().level_range == (1, 5)
    p.state.settings["language"] = 3
    lang = next(s for s in p.capabilities().settings if s.key == "language")
    assert lang.options == [(0, "Off"), (1, "English"), (3, "Russian"), (4, "German")]    # and the one in use
    p.parse(CAPTURED)
    assert p.take_pending() == []


def test_metadata_is_asked_for_three_times_at_most():
    p = CBFFProtocol()
    asked = 0
    for _ in range(50):
        p.parse(CAPTURED)
        asked += p.take_pending().count(build_feaa(0, 3))
    assert asked == 3


def test_an_air_conditioner_is_not_a_heater():
    f = bytearray(CAPTURED)
    f[2] = 0x0A
    f[-1] = sum(f[:-1]) & 0xFF
    if f[0] == 0xFE:
        assert not CBFFProtocol().parse(bytes(f))


def _cb(mac=None, **at):
    f = bytearray(CAPTURED)
    for k, v in at.items():
        f[int(k[1:])] = v
    p = CBFFProtocol()
    assert p.parse(_fix_checksum(f))
    return p


def _spec(p, key):
    return next((s for s in p.capabilities().settings if s.key == key), None)


def test_a_dangerous_co_reading_is_never_hidden():
    for raw, ppm in ((500, 50.0), (6553, 655.3), (20000, 2000.0), (65529, 6552.9)):
        assert _cb(b27=raw & 0xFF, b28=raw >> 8).state.co_ppm == ppm
    assert _cb(b27=0xFF, b28=0xFF).state.co_ppm is None         # no sensor


def test_a_fahrenheit_heater_reports_every_temperature_in_fahrenheit():
    s = _cb(b17=1, b18=68, b19=0, b25=212 * 10 & 0xFF, b26=212 * 10 >> 8).state
    assert (s.temp_unit, s.cabin_temp, s.case_temp) == ("F", 20.0, 100.0)
    s = _cb(b17=0, b18=20, b19=0, b25=0xE8, b26=3).state
    assert (s.cabin_temp, s.case_temp) == (20, 100.0)


def test_offsets_and_differences_use_the_heaters_unit():
    c, f = _cb(b17=0), _cb(b17=1)
    for key, in_c, in_f in (("temp_offset", (-15, 15), (-27, 27)), ("startup_temp_diff", (1, 10), (2, 18)),
                            ("shutdown_temp_diff", (0, 10), (0, 18))):
        for p, (lo, hi), unit in ((c, in_c, "\u00b0C"), (f, in_f, "\u00b0F")):
            spec = _spec(p, key)
            assert (spec.min, spec.max) == (lo, hi) and unit in spec.label + spec.help


def test_run_stages():
    for state, step, phase, on in ((2, 1, "self_test", True), (2, 2, "ignition", True), (2, 3, "running", True),
                                   (3, 0, "cooldown", False), (4, 0, "priming", False), (6, 3, "fault", True),
                                   (6, 4, "cooldown", False), (5, 0, "waiting", True)):
        s = _cb(b10=state, b11=1, b14=step).state
        assert (s.phase, s.power_on) == (phase, on), (state, step)
    assert _cb(b10=2, b11=3, b14=1).state.phase == "ventilation"


def _metadata(p, part=0x0008A322, key_mode=0, max_gear=0):
    r = bytearray(29)
    r[:8] = bytes((0xFE, 0xAA, 0, 0, 30, 0, 0x80, 3))
    r[8:12] = part.to_bytes(4, "little")
    r[26], r[27] = key_mode, max_gear
    assert not p.parse(bytes(r) + bytes((sum(r) & 0xFF,)))
    return p


def test_the_heaters_own_list_of_modes_wins_over_the_board_type():
    p = _metadata(_cb(b8=1), key_mode=0x83)                     # level and thermostat only
    assert p.capabilities().modes == ["level", "temperature"]
    with pytest.raises(ValueError):
        p.cmd_mode("boost")
    p = _metadata(_cb(b8=0, b10=2), key_mode=0x8F)
    assert p.capabilities().modes == ["level", "temperature", "ventilation", "boost"]
    assert p.cmd_mode("boost") and p.cmd_mode("ventilation")
    assert _metadata(_cb(b8=1), key_mode=0x03).capabilities().modes[-1] == "boost"   # flag not set: by board


def test_part_number_and_the_model_without_tank_or_pump_settings():
    p = _metadata(_cb())
    assert p.state.info["Part number"] == "0008A322"
    p = _metadata(_cb(b36=2, b37=1), part=0x11240905)
    assert _spec(p, "tank_volume") is None and _spec(p, "pump_type") is None
    assert list(p.cmd_setting("backlight", 5)[0][8:21][6:8]) == [255, 255]
    assert (_spec(p, "startup_temp_diff").min, _spec(p, "shutdown_temp_diff").min) == (1, 0)
