"""Places where the makers' own apps do something ours did not (audit of 2026-12-25)."""
import pytest

from heater_app.protocols.abba import ABBAProtocol, build
from heater_app.protocols.heatgenie import HeatGenieProtocol, build_heatgenie, heatgenie_crc16

H = bytes.fromhex


# -- HeaterCC ----------------------------------------------------------------
def _cc(status=1, mode=0, value=5, auto=0, unit=0):
    """A captured status reply with these bytes changed."""
    f = bytearray(H("abba11cc01000405000c002400d2000000000000"))
    f[4], f[5], f[6], f[8], f[10] = status, mode, value, auto, unit
    return bytes(f) + bytes((sum(f) & 0xFF,))


def test_a_heater_paused_by_auto_start_stop_is_on_and_can_be_stopped():
    # AirHeaterCC 1.2.0 names status 6 "pause", apart from 0 "off", and its power button always sends A1
    p = ABBAProtocol()
    p.parse(_cc(status=6, auto=1))
    assert p.state.power_on is True and p.state.phase == "waiting"
    assert p.cmd_power(False) == [build(0xBB, 0xA1)]
    assert p.cmd_power(True) == []


def test_status_6_without_auto_start_stop_stays_standby():
    p = ABBAProtocol()
    p.parse(_cc(status=6, auto=0))
    assert p.state.power_on is False and p.state.phase == "standby"


def test_fan_only_is_ended_with_its_own_button():
    # A1 is the heat button; the maker's fan button (A4) is the one that switches the fan off again
    p = ABBAProtocol()
    p.parse(_cc(status=4))
    stop = p.cmd_power(False)
    assert stop == [build(0xBB, 0xA4)]
    p.note_sending(stop[0])
    with pytest.raises(ValueError):
        p.cmd_power(False)                       # a second press before the answer would start it again
    p.parse(_cc(status=0))
    assert p.cmd_power(True) == [build(0xBB, 0xA1)]


def test_the_differences_are_asked_for_again_when_the_unit_changes():
    p = ABBAProtocol()
    p.parse(_cc(unit=0))
    p.take_pending()
    body = H("abba04dc050500")
    p.parse(body + bytes((sum(body) & 0xFF,)))
    p.parse(_cc(unit=0))
    assert p.take_pending() == []
    p.parse(_cc(unit=1))
    assert p.take_pending() == [build(0xDC)]
    assert "startup_temp_diff" not in {s.key for s in p.capabilities().settings}     # not under the wrong unit
    p.parse(_cc(unit=1))
    assert p.take_pending() == []                # asked once


def test_heatercc_target_range_is_the_controllers_own():
    p = ABBAProtocol()
    p.parse(_cc(mode=1, value=20))
    assert p.cmd_temp(2) == [build(0xDB, 5, 0)] and p.cmd_temp(50) == [build(0xDB, 40, 0)]


# -- HeatGenie ---------------------------------------------------------------
# Captured from a real heater (Spettacolo83/homeassistant-diesel-heater). Byte 23 of its registers is 0x40:
# no altitude sensor, although the altitude bytes hold 800.
REAL_HG = H("aa09ff06000000f2332572002003d2001c08210000008b0bf87ff87f00000440b1145942000000000510000000000000af0c6409")


def _hg(**regs):
    f = bytearray(REAL_HG)
    for name, value in regs.items():
        i = 8 + int(name[1:])
        if isinstance(value, bytes):
            f[i:i + len(value)] = value
        else:
            f[i] = value
    f[48:50] = heatgenie_crc16(bytes(f[8:48])).to_bytes(2, "big")
    f[-2:] = heatgenie_crc16(bytes(f[:-2])).to_bytes(2, "big")
    return bytes(f)


def test_no_altitude_is_shown_without_the_sensor():
    p = HeatGenieProtocol()
    assert p.parse(REAL_HG)
    assert p.state.altitude is None and "Altitude sensor" not in p.state.info
    assert p.parse(_hg(r23=0xC0)) and p.state.altitude == 800


@pytest.mark.parametrize("code,shown", [(0, "2 kW"), (1, "5 kW"), (2, "8 kW")])
def test_rated_power_follows_the_makers_table(code, shown):
    # HeatGenie's own app reads codes 0, 1 and 2 as these
    p = HeatGenieProtocol()
    regs = bytes(4) + bytes((code << 2 | 0x50,)) + bytes(15)
    f = bytes((0xAA, 4, 0xFF, 1, 0, 0, 0, 0xF3)) + regs + heatgenie_crc16(regs).to_bytes(2, "big")
    p.parse(f + heatgenie_crc16(f).to_bytes(2, "big"))
    assert p.state.info["Rated power"] == shown


@pytest.mark.parametrize("fault,detail,text", [
    (4, 1, "short circuit"), (4, 2, "open circuit"), (8, 1, "short circuit"), (32, 3, "speed not sensed"),
    (256, 2, "open circuit")])
def test_a_fault_says_which_kind_it_is(fault, detail, text):
    p = HeatGenieProtocol()
    p.parse(_hg(r20=fault.to_bytes(2, "little"), r28=detail))
    assert p.state.error_code == fault and p.state.error_text.endswith(": " + text)
    p.parse(_hg(r20=fault.to_bytes(2, "little"), r28=0))
    assert ": " not in p.state.error_text


def test_the_restart_difference_has_the_makers_range():
    p = HeatGenieProtocol()
    p.parse(_hg(r1=0x40, r30=165, r31=5, r33=15))
    spec = next(s for s in p.capabilities().settings if s.key == "startup_temp_diff")
    assert (spec.min, spec.max) == (3, 15)


def test_priming_time_can_be_chosen():
    p = HeatGenieProtocol(next_nonce=lambda: 7)
    p.parse(_hg(r0=5))
    assert p.cmd_prime_setup() == build_heatgenie(0x62, 20, 7, 0)
    spec = next(s for s in p.capabilities().settings if s.key == "prime_seconds")
    assert (spec.min, spec.max) == (20, 120)
    assert p.cmd_setting("prime_seconds", 60) == []             # kept here, sent with the next priming
    assert p.state.settings["prime_seconds"] == 60
    p.parse(_hg(r0=5))
    assert p.state.settings["prime_seconds"] == 60
    assert p.cmd_prime_setup() == build_heatgenie(0x62, 60, 7, 0)


def test_priming_is_offered_after_a_flame_out_or_failed_ignition():
    # the maker's app refuses any fault except 128 (E08) and 512 (E10)
    assert HeatGenieProtocol().capabilities().prime_faults == (128, 512)


def test_button_numbers_do_not_restart_the_same_way_each_time():
    first = {HeatGenieProtocol().cmd_power(True)[0] for _ in range(40)}
    assert len(first) > 5                                       # the heater ignores a repeated number


# -- Sunster V2.1 ------------------------------------------------------------
from heater_app.protocols.cbff import CBFFProtocol, build_feaa      # noqa: E402

IDLE = H("feaa00002f00800001000100000000000000130001e40c7f00000000006e010000000000"      # captured, mode byte 0
         "ffff0a020201000094816d")


def _v21(**at):
    f = bytearray(IDLE)
    for k, v in at.items():
        f[int(k[1:])] = v
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    assert p.parse(bytes(f))
    p.take_pending()
    return p


def _set(p, key, value):
    f = p.cmd_setting(key, value)[0]
    assert f[6:8] == b"\x03\x01"
    return f[8:-1]


def test_a_heater_that_names_no_mode_is_started_and_stopped_without_one():
    # the maker's app sends the bare command when it knows no mode
    p = _v21()
    assert p.cmd_power(True) == [build_feaa(1, 1)] == [H("feaa0000090001 01b3".replace(" ", ""))]
    assert p.cmd_power(False) == [build_feaa(1, 0)]
    assert _v21(b11=1, b12=7).cmd_power(True) == [build_feaa(1, 1, bytes((1, 7, 255, 255)))]


def test_a_mode_we_do_not_know_is_repeated_not_replaced():
    assert _v21(b10=2, b11=6, b12=22, b14=3).cmd_power(False) == [build_feaa(1, 0, bytes((6, 22, 255, 255)))]
    assert _v21(b10=2, b11=4, b12=11, b14=3).cmd_power(False) == [build_feaa(1, 0, bytes((4, 11, 255, 255)))]


def test_resting_is_not_called_heating():
    # run state 5 is "Standby", with the heater counted as on
    p = _v21(b10=5, b11=2, b12=20)
    assert p.state.power_on is True and p.state.phase == "waiting"


def test_units_are_written_as_the_plain_number():
    # the maker's app never sends 128 or 129 for a fixed unit
    p = _v21(b17=0xF0, b20=0xF1)
    assert _set(p, "backlight", 3)[:2] == bytes((1, 0))
    assert p.cmd_setting("sync_clock", 0)[0][8:10] == bytes((1, 0))


def test_a_language_the_heater_lacks_is_written_as_zero():
    assert _set(_v21(b35=255), "backlight", 3)[5] == 0


def test_changing_the_unit_converts_offset_and_differences():
    p = _v21(b17=0, b34=3, b39=5, b40=5)
    out = _set(p, "temp_unit", 1)
    assert (out[1], out[4], out[9], out[10]) == (1, 5, 9, 9)
    back = _set(_v21(b17=1, b34=(-5) & 0xFF, b39=9, b40=255), "temp_unit", 0)
    assert (back[1], back[4], back[9], back[10]) == (0, (-3) & 0xFF, 5, 255)
    assert _set(_v21(b17=0, b34=3, b39=5, b40=5), "temp_unit", 0)[4] == 3      # no change, no conversion


def test_differences_have_the_makers_range():
    for unit, start, stop in ((0, (1, 10), (0, 10)), (1, (2, 18), (0, 18))):
        spec = {s.key: s for s in _v21(b17=unit).capabilities().settings}
        assert (spec["startup_temp_diff"].min, spec["startup_temp_diff"].max) == start
        assert (spec["shutdown_temp_diff"].min, spec["shutdown_temp_diff"].max) == stop


def test_a_low_number_in_byte_16_is_not_a_fault():
    assert _v21(b10=2, b11=1, b12=5, b14=3, b15=0, b16=2).state.error_code == 0
    assert _v21(b10=6, b11=1, b12=5, b15=0, b16=2).state.phase == "fault"


def _timers(p, *slots):
    body = bytes((len(slots),)) + b"".join(slots)
    p.parse(build_feaa(0x82, 0x00, body))
    return p


def test_timer_days_are_written_the_makers_way():
    off = bytes((0, 0x7F, 6, 0, 30, 0, 1, 5))
    p = _timers(_v21(), off, off)
    item = dict(enabled=True, on=360, off=0, minutes=30, mode="level", value=5)
    frames = p.cmd_timers([dict(item, days=0), dict(item, days=127)])
    assert frames[1][8:-1] == bytes((2, 0, 1, 254, 6, 0, 30, 0, 1, 5))
    assert frames[2][8:-1] == bytes((2, 1, 1, 0x7F, 6, 0, 30, 0, 1, 5))
    one = _timers(_v21(), off).cmd_timers([dict(item, days=127)])
    assert one[1][8:-1] == bytes((1, 1, 255, 6, 0, 30, 0, 1, 5))


def test_timers_can_run_the_fan_or_boost_where_the_heater_has_them():
    off = bytes((0, 0x7F, 6, 0, 30, 0, 1, 5))
    p = _timers(_v21(b8=1), off, off)
    assert p.capabilities().timers.modes == ["level", "temperature", "ventilation", "boost"]
    item = dict(enabled=True, on=360, off=0, minutes=30, days=127)
    frames = p.cmd_timers([dict(item, mode="ventilation", value=4), dict(item, mode="boost", value=1)])
    assert frames[1][-3:-1] == bytes((3, 4)) and frames[2][-3:-1] == bytes((4, 11))
    assert _timers(_v21(b8=0), off, off).capabilities().timers.modes == ["level", "temperature"]


def test_a_long_timer_list_survives_being_split():
    from heater_app.protocols.reassembler import Reassembler
    f = build_feaa(0x82, 0x00, bytes((12,)) + bytes(96))
    r, out = Reassembler(CBFFProtocol().frame_length), []
    for i in range(0, len(f), 20):
        out += r.push(f[i:i + 20])
    assert out == [f]


# -- Sunster Neo -------------------------------------------------------------
import struct                                                              # noqa: E402

from heater_app.protocols.neo import NeoProtocol, control, crc16_modbus    # noqa: E402


def _neo(head, body):
    f = bytes((head, len(body) + 2)) + body
    return f + struct.pack(">H", crc16_modbus(f))


def _neo_status(state=5, target=22, alt=1500, run=2):
    f = bytearray(37)
    f[3], f[6], f[15], f[34], f[35] = state, 126, target, run, 19
    f[32:34] = struct.pack(">H", alt)
    return _neo(0x5A, bytes(f[2:]))


def _neo_setting(run=2, target=22, alt=1):
    return _neo(0xA5, bytes((0, 0, run, target)) + struct.pack(">H", alt))


def _neo_config(auto=0):
    return _neo(0x5C, bytes((1, 1, 8, 36, 10, 55)) + struct.pack(">HH", 1500, 4500) + bytes((3, 1, auto, 1, 1, 0)))


def test_neo_repeats_the_altitude_setting_not_the_measured_one():
    # the maker's app sends back the setting from the A5 reply; the status holds the measured altitude
    p = NeoProtocol()
    p.parse(_neo_setting(alt=1))
    p.parse(_neo_status(alt=1500))
    assert p.state.altitude == 1500
    assert p.status_request() == control(0x00, 2, 22, 1)


def test_neo_keeps_the_target_when_the_mode_changes():
    p = NeoProtocol()
    p.parse(_neo_setting(run=1, target=20, alt=0))
    assert p.cmd_mode("temperature") == [control(0x51, 2, 20, 0)]
    p.parse(_neo_setting(run=2, target=25, alt=0))
    assert p.cmd_mode("level") == [control(0x51, 1, 25, 0)]


def test_neo_resting_can_be_stopped():
    p = NeoProtocol()
    p.parse(_neo_config(auto=1))
    p.parse(_neo_status(state=160))
    assert p.state.power_on is True and p.state.phase == "waiting"
    p = NeoProtocol()
    p.parse(_neo_config(auto=0))
    p.parse(_neo_status(state=160))
    assert p.cmd_power(False)                                    # its own app offers only Off in this state


def test_neo_shows_the_units_the_heater_is_set_to():
    p = NeoProtocol()
    p.parse(_neo_status(alt=1000))
    p.parse(_neo(0x5D, b"\0" + H("0102030405060708") + struct.pack(">IH", 1530, 42) + bytes((2, 2, 2, 1, 0))))
    p.parse(_neo_status(alt=1000))
    assert p.state.temp_unit == "F" and p.state.altitude_unit == "ft" and p.state.altitude == 3280      # x 3.28084, rounded down
    assert p.cmd_temp(20) == [control(0x51, 2, 20, 1000)]                  # messages stay in degrees C and metres


def test_neo_asks_for_its_slow_readings_again():
    p = NeoProtocol(now=lambda: 1)
    sent = []
    for _ in range(130):
        p.parse(_neo_status())
        sent += [f[2] for f in p.take_pending()]
    assert sent == [0x5C, 0x5D, 0x5C, 0x5D]


def test_neo_remembers_the_timers_it_was_given():
    p = NeoProtocol()
    p.parse(_neo_status(state=0))
    week = [dict(enabled=d == 2, on=390, off=450, repeat=True) for d in range(7)]
    p.cmd_timers(week)
    assert p.state.timers[2].enabled and p.state.timers[2].on == 390
    again = NeoProtocol()
    again.restore_timers(p.saved_timers)
    assert again.state.timers == p.state.timers
    for junk in (None, [], [dict(on="x")] * 7, "x"):
        fresh = NeoProtocol()
        fresh.restore_timers(junk)
        assert fresh.state.timers is None


def test_the_older_neo_layout_is_tried_too():
    from heater_app.protocols import detect
    from heater_app.protocols.base import uuid16
    a, b = uuid16(0xFFF1), uuid16(0xFFF2)
    found = detect.families_for_gatt({a: {"notify"}, b: {"write"}})
    assert found[-2] == ("NEO", b, a)                                      # last: every other family is asked first


def test_the_neo_password_is_hidden_in_exported_replies():
    from heater_app.api import _redact_rx_hex
    reply = _neo(0x5C, bytes(range(1, 16)) + H("05f5e100") + bytes(1)).hex(" ")
    shown = _redact_rx_hex(reply).split()
    assert shown[17:21] == ["**"] * 4 and shown[-2:] == ["**"] * 2 and shown[:17] == reply.split()[:17]


# -- FDIK --------------------------------------------------------------------
def test_fdik_level_is_the_first_number():
    from heater_app.protocols.fdik import FDIKProtocol
    body = H("aa55dd000403")
    p = FDIKProtocol()
    assert p.parse(body + bytes((sum(body) & 0xFF,))) and p.state.set_level == 4


# -- Hcalory -----------------------------------------------------------------
from datetime import datetime                                              # noqa: E402

from heater_app.protocols.hcalory import Hcalory12Protocol, HcaloryProtocol, build_frame    # noqa: E402

HC_ON = H("00010001000100230300001EFFFF01F40000000085014602007800102C00023000000000000100000000C9")     # captured


def test_later_fff0_hcalory_heaters_are_asked_with_the_time():
    # HH MM SS WD on BD39, else the seconds since 1970; only MVP1 is asked with 0E04 00
    p = Hcalory12Protocol(clock=lambda: datetime(2026, 1, 1))
    assert p.status_request() == build_frame(0x0A0A, struct.pack(">I", 1767225600) + b"\0")
    assert p.write_uuid.startswith("0000fff2") and p.notify_uuid.startswith("0000fff1")
    p.parse(HC_ON)
    assert p.capabilities().level_range == (1, 10)
    assert p.cmd_level(8)[-1] == build_frame(0x0607, b"\x08") == H("00020001000100060700000108 10".replace(" ", ""))
    assert p.handshake() == [build_frame(0x0A0C, b"\x01" + bytes(4))]


def test_they_are_tried_only_when_nothing_else_answered():
    from heater_app.protocols import detect
    from heater_app.protocols.base import uuid16
    chars = {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}
    order = [c[0] for c in detect.probe_order(detect.families_for_gatt(chars))]
    assert order == ["ABBA", "HCALORY", "FDIK", "NEO"] * 2 + ["HCALORY12"]


def test_automatic_start_stop_is_off_unless_the_heater_says_on():
    for raw, shown in ((0, 0), (1, 1), (2, 0)):
        f = bytearray(HC_ON)
        f[23] = raw
        f[-1] = sum(f[8:-1]) & 0xFF
        p = HcaloryProtocol()
        assert p.parse(bytes(f)) and p.state.settings["auto_start_stop"] == shown


def test_heatercc_is_also_looked_for_on_the_other_layout():
    # AirHeaterCC takes service FFE0 with FFE1 as well as FFF0
    from heater_app.protocols import detect
    from heater_app.protocols.base import uuid16
    ffe1 = uuid16(0xFFE1)
    assert detect.families_for_gatt({ffe1: {"write", "notify"}}) == [("AA", ffe1, ffe1), ("CBFF", ffe1, ffe1), ("ABBA", ffe1, ffe1)]
