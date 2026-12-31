"""Weekly timers and the extra features and readings found in the makers' own apps."""
import struct
from datetime import datetime

import pytest

from heater_app.protocols import detect
from heater_app.protocols.abba import ABBAProtocol, build
from heater_app.protocols.base import Timer
from heater_app.protocols.cbff import CBFFProtocol, build_feaa
from heater_app.protocols.hcalory import Hcalory2Protocol, HcaloryProtocol, build_frame, build_hcalory
from heater_app.protocols.heatgenie import HeatGenieProtocol, build_heatgenie, heatgenie_crc16
from heater_app.protocols.neo import NeoProtocol, control, crc16_modbus

H = bytes.fromhex
NOON = datetime(2026, 10, 14, 12, 0, 0)     # a Wednesday


def keys(p):
    return {s.key: s for s in p.capabilities().settings}


def week(**change):
    """Seven day slots, Monday first, all off; change is {day: Timer fields}."""
    out = [{"enabled": False, "on": 0, "off": 0, "repeat": True} for _ in range(7)]
    for day, fields in change.items():
        out[int(day[1:])].update(fields)
    return out


# -- HeaterCC ----------------------------------------------------------------
ABBA_ON = H("abba11cc01000700010c002e02bc000104d2000000")


def _abba_sum(body: bytes) -> bytes:
    return body + bytes((sum(body) & 0xFF,))


def _abba_timers(sunday=(0, 0, 0, 0, 0), monday=(0, 0, 0, 0, 0)):
    return _abba_sum(H("abba24ec") + bytes(sunday) + bytes(monday) + bytes(25))


def test_abba_case_temperature_is_in_the_heaters_own_unit():
    p = ABBAProtocol()
    f = bytearray(ABBA_ON)
    f[10], f[12:14] = 1, struct.pack(">H", 212)
    assert p.parse(bytes(f))
    assert p.state.case_temp == 100


def test_abba_asks_for_thresholds_and_timers_until_answered():
    p = ABBAProtocol()
    p.parse(ABBA_ON)
    assert p.take_pending() == [build(0xDC), build(0xEC)]
    assert build(0xDC) == H("baab04dc00000045")
    p.parse(_abba_sum(H("abba04dc030500")))
    for _ in range(10):
        p.parse(ABBA_ON)
    assert p.take_pending() == [build(0xEC)]


def test_abba_auto_start_stop_thresholds():
    p = ABBAProtocol()
    p.parse(ABBA_ON)
    assert "startup_temp_diff" not in keys(p)
    p.parse(_abba_sum(H("abba04dc030500")))
    assert p.state.settings["startup_temp_diff"] == 3 and p.state.settings["shutdown_temp_diff"] == 5
    p.parse(ABBA_ON)                                    # a status must not lose them
    assert p.state.settings["startup_temp_diff"] == 3
    assert (keys(p)["startup_temp_diff"].min, keys(p)["startup_temp_diff"].max) == (3, 10)
    assert p.cmd_setting("shutdown_temp_diff", 7) == [_abba_sum(H("baab04da030700")), build(0xDC)]
    p.parse(_abba_sum(H("abba04dc050901")))
    assert (keys(p)["startup_temp_diff"].min, keys(p)["startup_temp_diff"].max) == (5, 18)
    assert p.cmd_setting("startup_temp_diff", 6)[0] == _abba_sum(H("baab04da060901"))


def test_abba_timers_read_sunday_first():
    p = ABBAProtocol(clock=lambda: NOON)
    p.parse(ABBA_ON)
    p.parse(_abba_timers(sunday=(6, 30, 7, 45, 0x11), monday=(8, 0, 9, 0, 0x00)))
    t = p.state.timers
    assert len(t) == 7
    assert t[6] == Timer(True, 1 << 6, 390, 465, repeat=True)
    assert t[0] == Timer(False, 1, 480, 540, repeat=False)
    spec = p.capabilities().timers
    assert spec.count == 7 and spec.per_day and spec.once and not spec.run_time


def test_abba_timers_written_after_the_clock():
    p = ABBAProtocol(clock=lambda: NOON)
    p.parse(ABBA_ON)
    with pytest.raises(ValueError):
        p.cmd_timers(week())                            # never write over timers we haven't seen
    p.parse(_abba_timers())
    frames = p.cmd_timers(week(d6=dict(enabled=True, on=390, off=465), d0=dict(on=480, off=540, repeat=False)))
    assert frames[0] == p.cmd_setting("sync_clock", 0)[0]
    assert frames[1] == _abba_sum(H("baab24ed") + bytes((6, 30, 7, 45, 0x11, 8, 0, 9, 0, 0)) + b"\0\0\0\0\1" * 5)
    assert frames[2] == build(0xEC)


def test_abba_reply_lengths():
    p = ABBAProtocol()
    assert p.frame_length(H("abba11cc0000")) == 21
    assert p.frame_length(H("abba04dc0000")) == 8
    assert p.frame_length(H("abba24ec0000")) == 40


def test_bad_timer_lists_are_refused():
    p = ABBAProtocol(clock=lambda: NOON)
    p.parse(ABBA_ON)
    p.parse(_abba_timers())
    for bad in (week()[:6], week(d0=dict(on=1440)), week(d0=dict(off=-1)),
                week(d0=dict(enabled=True, on=60, off=60))):
        with pytest.raises(ValueError):
            p.cmd_timers(bad)


# -- HeatGenie ---------------------------------------------------------------
def _hg_report(kind: int, regs: bytes) -> bytes:
    f = bytes((0xAA, len(regs) // 4 - 1, 0xFF, 1, 0, 0, 0, kind)) + regs
    f += struct.pack(">H", heatgenie_crc16(regs))
    return f + struct.pack(">H", heatgenie_crc16(f))


def _hg(state=5, flags=0x20, err=0, **regs):
    r = bytearray(40)
    r[0], r[1], r[23], r[32], r[33] = state, flags, 0x80, 5, 22
    struct.pack_into("<HHhh", r, 2, 126, 450, 125, 300)
    struct.pack_into("<hhH", r, 16, 32760, 32760, err)
    for k, (fmt, v) in regs.items():
        struct.pack_into(fmt, r, int(k[1:]), v)
    return _hg_report(0xF2, bytes(r))


def test_heatgenie_readings():
    p = HeatGenieProtocol()
    assert p.parse(_hg(state=3, r10=("<H", 23), r12=("<H", 915), r14=("<H", 3200)))
    assert p.state.info["Fuel pump"] == "2.3 Hz"
    assert p.state.info["Glow plug"] == "91.5 W"
    assert p.state.info["Fan speed"] == "3200 rpm"
    p.parse(_hg(state=7, r12=("<H", 15)))               # a countdown while priming, not watts
    assert "Glow plug" not in p.state.info and p.state.priming_remaining_s == 15


def test_heatgenie_altitude_sensor_fault():
    p = HeatGenieProtocol()
    p.parse(_hg(r4=("<H", 8000)))
    assert p.state.altitude is None and p.state.info["Altitude sensor"] == "Fault"
    p.parse(_hg(r4=("<H", 450)))
    assert p.state.altitude == 450 and "Altitude sensor" not in p.state.info


def test_heatgenie_target_range():
    p = HeatGenieProtocol()
    p.parse(_hg())
    assert p.capabilities().temp_range == (10, 40)
    assert p.cmd_temp(45)[-1] == build_heatgenie(0x66, 1, 0, 40)


def test_heatgenie_fan_only_starts_from_standby_only():
    p = HeatGenieProtocol(next_nonce=lambda: 7)
    p.parse(_hg(state=5))
    assert "ventilation" in p.capabilities().modes
    assert p.cmd_mode("ventilation") == [build_heatgenie(0x61, 9, 7, 0)]
    p.parse(_hg(state=3))
    with pytest.raises(ValueError):
        p.cmd_mode("ventilation")
    p.parse(_hg(state=8))
    assert p.state.mode == "ventilation" and p.state.power_on is True
    assert p.capabilities().level_range == (2, 10)
    assert p.cmd_level(5) == [build_heatgenie(0x66, 2, 0, 6)]       # even fan steps, and no mode change
    with pytest.raises(ValueError):
        p.cmd_mode("level")


def test_heatgenie_fault_state():
    p = HeatGenieProtocol()
    p.parse(_hg(state=6, err=32))
    assert p.state.phase == "fault" and p.state.power_on is False


def test_heatgenie_start_stop_mode():
    p = HeatGenieProtocol()
    p.parse(_hg(state=5))
    assert "start_stop" not in p.capabilities().modes
    p.parse(_hg(state=5, r30=("<B", 165), r31=("<B", 5)))
    assert "start_stop" in p.capabilities().modes
    assert p.cmd_mode("start_stop") == [build_heatgenie(0x66, 0, 0, 2)]
    armed = _hg(state=10, flags=0xC0, r30=("<B", 165), r31=("<B", 5))
    p.parse(armed)
    s = p.state
    assert (s.phase, s.power_on, s.mode) == ("waiting", True, "start_stop")
    assert p.capabilities().temp_range == (15, 40)
    assert p.cmd_temp(12) == [build_heatgenie(0x66, 1, 0, 15)]
    assert s.settings["startup_temp_diff"] == 5
    assert keys(p)["startup_temp_diff"].min == 3 and keys(p)["startup_temp_diff"].max == 15
    assert p.cmd_setting("startup_temp_diff", 4) == [build_heatgenie(0x66, 4, 0, 4)]
    with pytest.raises(ValueError):
        p.cmd_mode("level")
    p.parse(_hg(state=9, flags=0x40, r30=("<B", 165)))              # chosen, not switched on
    assert (p.state.phase, p.state.power_on) == ("standby", False)


def test_heatgenie_asks_for_the_rest_and_reads_it():
    p = HeatGenieProtocol()
    p.parse(_hg())
    assert p.take_pending() == [build_heatgenie(0x64, 0xF1, 0, 15), build_heatgenie(0x64, 0xF3, 0, 5),
                                build_heatgenie(0x64, 0xF5, 0, 10)]
    assert p.parse(_hg_report(0xF1, b"V1.2.3".ljust(60, b"\0"))) is False
    assert p.state.info["Firmware"] == "V1.2.3"
    regs = bytearray(20)
    regs[4] = 1 << 2 | 1 << 4 | 1 << 6
    p.parse(_hg_report(0xF3, bytes(regs)))
    assert p.state.info["Rated power"] == "5 kW" and p.state.info["Pump type"] == "22 ml"
    assert p.state.info["Battery"] == "24 V"
    for n, size in ((4, 32), (9, 52), (14, 72)):
        assert p.frame_length(bytes((0xAA, n, 0xFF, 1, 0, 0, 0, 0xF1))) == size


def _hg_timers(tail=b"\x07\x08\x09\x0a\x0b"):
    return _hg_report(0xF5, bytes((4, 6, 30, 7, 45)) + bytes((1, 8, 0, 9, 0)) + bytes(25) + tail)


def test_heatgenie_timers():
    p = HeatGenieProtocol(clock=lambda: NOON, next_nonce=lambda: 7)
    p.parse(_hg())
    p.parse(_hg_timers())
    assert p.state.timers[0] == Timer(True, 1, 390, 465, repeat=True)
    assert p.state.timers[1] == Timer(True, 2, 480, 540, repeat=False)
    assert p.state.timers[2].enabled is False
    clock, write, read = p.cmd_timers(week(d0=dict(enabled=True, on=390, off=465),
                                           d1=dict(enabled=True, on=480, off=540, repeat=False)))
    assert clock == p.cmd_setting("sync_clock", 0)[0] and read == build_heatgenie(0x64, 0xF5, 0, 10)
    data = bytes((4, 6, 30, 7, 45, 3, 8, 0, 9, 0)) + bytes(25) + b"\x07\x08\x09\x0a\x0b"
    assert write[:8] == H("aa09ff07000000f5") and write[8:48] == data and len(write) == 52
    assert heatgenie_crc16(write[8:50]) == 0 and heatgenie_crc16(write) == 0


# -- Sunster Neo -------------------------------------------------------------
def _neo(head: int, body: bytes) -> bytes:
    f = bytes((head, len(body) + 2)) + body
    return f + struct.pack(">H", crc16_modbus(f))


def _neo_status(state=5, **at):
    f = bytearray(37)
    f[3], f[6], f[15], f[34], f[35] = state, 126, 22, 2, 19
    for k, v in at.items():
        i = int(k[1:])
        f[i:i + len(v)] = v
    return _neo(0x5A, bytes(f[2:]))


NEO_CFG = _neo(0x5C, bytes((1, 1, 8, 36, 10, 55)) + struct.pack(">HH", 1500, 4500) + bytes((3, 1, 0, 1, 1, 0)))
NEO_BOARD = _neo(0x5D, b"\0" + H("0102030405060708") + struct.pack(">IH", 1530, 42) + bytes((1, 1, 2, 1, 0)))


def _neo_write(head: int, body: bytes) -> bytes:
    f = bytes((head,)) + body
    return f + struct.pack(">H", crc16_modbus(f))


def test_neo_readings():
    p = NeoProtocol()
    p.parse(NEO_CFG)
    assert p.parse(_neo_status(b7=struct.pack(">H", 3100), b11=struct.pack(">HH", 118, 72),
                               b16=bytes((23, 64)), b18=struct.pack(">H", 187)))
    i = p.state.info
    assert p.state.case_temp == 187
    assert i["Fan speed"] == "3100 rpm" and i["Fuel pump"] == "2.3 Hz" and i["Fuel level"] == "64 %"
    assert i["Glow plug (raw)"] == "118 / 72"


def test_neo_board_info():
    p = NeoProtocol()
    p.parse(NEO_BOARD)
    i, st = p.state.info, p.state.settings
    assert i["Serial number"] == "0102030405060708" and i["Heater run time"] == "25 h 30 min"
    assert i["Ignitions"] == "42"
    assert (st["temp_unit"], st["altitude_unit"], st["sound"]) == (0, 0, 1)
    assert p.state.temp_unit == "C" and p.state.altitude_unit == "m"


def test_neo_units_and_sound():
    p = NeoProtocol()
    assert "temp_unit" not in keys(p)
    p.parse(NEO_BOARD)
    assert p.cmd_setting("temp_unit", 1)[0] == _neo_write(0x28, H("0c010201ff010000000001"))
    assert p.cmd_setting("altitude_unit", 1)[0] == _neo_write(0x28, H("0c010102ff010000000001"))
    assert p.cmd_setting("sound", 0)[0] == _neo_write(0x28, H("0c010101ff000000000001"))


def test_neo_config_is_changed_one_value_at_a_time():
    p = NeoProtocol()
    with pytest.raises(ValueError):
        p.cmd_setting("max_heat", 1)
    p.parse(NEO_CFG)
    st = p.state.settings
    assert (st["max_heat"], st["auto_start_stop"], st["neo_tank"], st["pump_flow"]) == (0, 0, 1, 1)
    same = bytes((0x12, 1, 1, 8, 36, 10, 55)) + struct.pack(">HH", 1500, 4500)
    for key, value, tail in (("max_heat", 1, (3, 2, 0, 1, 1)), ("auto_start_stop", 1, (3, 1, 1, 1, 1)),
                             ("neo_tank", 5, (3, 1, 0, 5, 1)), ("pump_flow", 3, (3, 1, 0, 1, 3))):
        assert p.cmd_setting(key, value)[0] == _neo_write(0x26, same + bytes(tail) + b"\1")
    i = p.state.info
    assert i["Fuel type"] == "Diesel" and i["Pump range"] == "1.0 to 5.5 Hz"
    assert i["Fan range"] == "1500 to 4500 rpm" and i["Glow plug power"] == "80 W"


def test_neo_fan_only_and_cleaning_from_off_only():
    p = NeoProtocol()
    p.parse(_neo_status(state=0))
    assert {"ventilation", "cleaning"} <= set(p.capabilities().modes)
    assert p.cmd_mode("ventilation") == [control(171, 2, 22, 0)]
    assert p.cmd_mode("cleaning") == [control(161, 2, 22, 0)]
    p.parse(_neo_status(state=5))
    for m in ("ventilation", "cleaning"):
        with pytest.raises(ValueError):
            p.cmd_mode(m)
    p.parse(_neo_status(state=171))
    assert p.state.mode == "ventilation"
    assert p.cmd_power(False) == [control(0x5C, 2, 22, 0)]
    with pytest.raises(ValueError):
        p.cmd_mode("level")
    p.parse(_neo_status(state=170))
    assert (p.state.mode, p.state.phase) == ("cleaning", "cleaning")


def test_neo_fuel_level_reset():
    p = NeoProtocol()
    p.parse(_neo_status(state=0))
    spec = keys(p)["reset_fuel"]
    assert spec.kind == "action" and spec.button
    assert p.cmd_setting("reset_fuel", 0) == [control(0x50, 2, 22, 0)]


def test_neo_timers_are_write_only():
    p = NeoProtocol()
    p.parse(_neo_status(state=0))
    spec = p.capabilities().timers
    assert spec.per_day and not spec.reported
    frames = p.cmd_timers(week(d0=dict(enabled=True, on=390, off=465), d6=dict(enabled=True, on=60, off=120, repeat=False),
                               d1=dict(on=480, off=540)))
    words = [0xC000 | 390, 0xC000 | 465, 0x4000 | 480, 0x4000 | 540] + [0x4000] * 8 + [0x8000 | 60, 0x8000 | 120]
    assert frames == [_neo_write(0x25, b"\x1f" + struct.pack(">14H", *words) + b"\1")]
    assert p.state.timers[0].on == 390 and p.state.timers[6].repeat is False      # remembered, not read back


# -- Hcalory -----------------------------------------------------------------
def _hc(state=0x85, mode=2, value=3, **at):
    f = bytearray(H("0003000100010023030000 1e".replace(" ", "")) + bytes(31))
    f[7], f[8], f[11] = 35, 3, 30
    f[12:16] = b"\xff\xff\0\0"
    f[20], f[21], f[22], f[23], f[25] = state, mode, value, 2, 126
    for k, v in at.items():
        f[int(k[1:])] = v
    f[42] = sum(f[8:42]) & 0xFF
    return bytes(f)


@pytest.mark.parametrize("raw,mode,phase,on", [
    (0x81, 2, "self_test", True), (0xC1, 2, "ignition", True), (0xE5, 1, "ignition", True),
    (0xF5, 2, "ignition", True), (0xA5, 2, "running", True), (0x85, 1, "running", True),
    (0x42, 2, "shutting_down", False), (0x82, 2, "shutting_down", False),
    (0x83, 3, "ventilation", True), (0x07, 0, "standby", False), (0x00, 0, "off", False),
    (0x85, 4, "cleaning", True),
])
def test_hcalory_state_bits(raw, mode, phase, on):
    p = HcaloryProtocol()
    assert p.parse(_hc(raw, mode))
    assert (p.state.phase, p.state.power_on) == (phase, on)
    assert p.state.error_code == 0


def test_hcalory_fault_codes():
    p = HcaloryProtocol()
    p.parse(_hc(0xFF, 0x32, 0))
    assert p.state.phase == "fault" and p.state.error_code == 0x32
    assert p.state.error_text == "Glow plug short circuit"
    p.parse(_hc(0xFF, 10, 0))
    assert p.state.error_text == "Startup failed"
    p.parse(_hc(0xFF, 0x11, 0))
    assert "CO" in p.state.error_text


def test_hcalory_extra_readings():
    p = Hcalory2Protocol(clock=lambda: NOON)
    p.parse(_hc(b12=0, b13=12, b14=1, b15=0xF4, b18=2, b33=0x27, b34=0x10, b36=1))
    s = p.state
    assert s.co_ppm == 12 and s.settings["co_limit"] == 500 and s.settings["co_shutoff"] == 1
    assert s.altitude == 1000 and s.altitude_unit == "m" and s.settings["high_altitude"] == 1
    p.parse(_hc())                                       # FF FF: no CO sensor
    assert s.co_ppm is None and "co_limit" not in s.settings and "co_shutoff" not in keys(p)


def test_hcalory_co_shutoff():
    p = Hcalory2Protocol(clock=lambda: NOON)
    p.parse(_hc(b12=0, b13=12, b14=1, b15=0xF4))
    assert p.cmd_setting("co_limit", 200) == [build_frame(0x090D, H("010000c8"))]
    assert p.cmd_setting("co_shutoff", 0) == [build_frame(0x090D, H("01000000"))]
    assert p.cmd_setting("co_shutoff", 1) == [build_frame(0x090D, H("010001f4"))]
    assert (keys(p)["co_limit"].min, keys(p)["co_limit"].max) == (50, 900)


def test_hcalory_altitude_unit_and_correction():
    p = Hcalory2Protocol(clock=lambda: NOON)
    p.parse(_hc(b38=0, b39=1, b41=200))
    assert p.state.settings["altitude_unit"] == 0 and p.state.settings["altitude_correction"] == -200
    assert p.cmd_setting("altitude_unit", 1) == [build_hcalory(0x0D)]
    assert p.cmd_setting("altitude_unit", 0) == [build_hcalory(0x0C)]
    assert p.cmd_setting("altitude_correction", -300) == [build_frame(0x0909, H("01012c00"))]
    assert keys(p)["altitude_correction"].step == 100 and keys(p)["altitude_correction"].max == 3000
    p.parse(_hc(b38=1, b41=0))
    assert p.cmd_setting("altitude_correction", 600) == [build_frame(0x0909, H("00025801"))]
    assert keys(p)["altitude_correction"].step == 300


def test_hcalory_fan_only_clean_out_and_high_altitude():
    p = HcaloryProtocol()
    p.parse(_hc(0x07, 0, 0))
    assert p.cmd_mode("ventilation") == [build_hcalory(8)]
    assert p.cmd_mode("cleaning") == [build_hcalory(0x0E)]
    assert p.cmd_setting("high_altitude", 1) == [build_hcalory(9)] and p.cmd_setting("high_altitude", 0) == []
    p.parse(_hc(0x85, 2))
    for m in ("ventilation", "cleaning"):
        with pytest.raises(ValueError):
            p.cmd_mode(m)
    p.parse(_hc(0x83, 3))
    assert p.state.mode == "ventilation"
    with pytest.raises(ValueError):
        p.cmd_mode("level")
    assert p.cmd_power(False) == [build_hcalory(1)]


def _hc_reply(kind: int, payload: bytes) -> bytes:
    f = H("000300010001") + struct.pack(">HBBH", len(payload) + 5, kind, 0, len(payload)) + payload
    return f + bytes((sum(f[8:]) & 0xFF,))


def test_hcalory_fuel_used_and_version():
    p = Hcalory2Protocol(clock=lambda: NOON)
    p.parse(_hc())
    asked = p.take_pending()
    assert build_frame(0x0614, b"\0") in asked and build_frame(0x0639, b"\0") in asked
    assert p.parse(_hc_reply(0x14, H("00005f000119"))) is False
    assert p.state.info["Fuel used this run"] == "1.25 L" and p.state.info["Heating time this run (heater)"] == "1 h 35 min"
    p.parse(_hc_reply(0x39, H("010203")))
    assert p.state.info["Firmware"] == "1.2.3"


def test_bd39_timer_requires_same_day_but_fff0_keeps_its_own_rules():
    from heater_app.protocols.hcalory import Hcalory12Protocol
    overnight = dict(enabled=True, days=127, on=1320, off=360)
    for cls in (HcaloryProtocol, Hcalory12Protocol, Hcalory2Protocol):
        p = cls(clock=lambda: NOON)
        p.state.timers = []
        assert p.cmd_timers([dict(overnight, on=480, off=600)])
        assert p.cmd_timers([dict(overnight, enabled=False)])
        with pytest.raises(ValueError, match="differ"):
            p.cmd_timers([dict(overnight, off=1320)])
        if cls is Hcalory2Protocol:
            with pytest.raises(ValueError, match="same day"):
                p.cmd_timers([overnight])
        else:
            assert p.cmd_timers([overnight])


def test_hcalory_timers():
    p = Hcalory2Protocol(clock=lambda: NOON)
    p.parse(_hc())
    ask = H("00020001000100 0a050000050c00000300".replace(" ", ""))
    assert ask + bytes((sum(ask[8:]) & 0xFF,)) in p.take_pending()
    monday_sunday = 0b11000000
    p.parse(_hc_reply(0x05, H("0c00000300") + bytes((6, 30, 7, 45, 1, monday_sunday, 22, 0, 23, 0, 0, 1)) + bytes(6)))
    assert p.state.timers == [Timer(True, 1 | 1 << 6, 390, 465), Timer(False, 0, 1320, 1380, repeat=False)]
    spec = p.capabilities().timers
    assert spec.choose_days and not spec.per_day
    write = p.cmd_timers([dict(enabled=True, days=1 | 1 << 6, on=390, off=465),
                          dict(enabled=False, days=0, on=1320, off=1380)])[0]
    body = H("0c00000301") + bytes((6, 30, 7, 45, 1, monday_sunday, 22, 0, 23, 0, 0, 1))    # the panel's mark is kept
    want = H("000200010000") + struct.pack(">HBBH", len(body) + 5, 5, 0, len(body)) + body
    assert write == want + bytes((sum(want[8:]) & 0xFF,))


def test_older_hcalory_timers_run_every_day_with_a_unix_clock():
    p = HcaloryProtocol(clock=lambda: NOON)
    p.parse(_hc())
    p.parse(_hc_reply(0x05, bytes(5)))
    assert p.state.timers == [] and not p.capabilities().timers.choose_days
    f = p.cmd_timers([dict(enabled=True, on=390, off=465)])[0]
    assert struct.unpack(">I", f[12:16])[0] == 1791979200        # local time as if it were UTC
    assert f[16:23] == H("01061e072d01fe")
    clear = p.cmd_timers([])[0]
    assert clear[16] == 2 and len(clear) == 18


# -- Sunster V2.1 ------------------------------------------------------------
def _v21_status():
    f = bytearray(47)
    f[0:2], f[4], f[6] = b"\xfe\xaa", 47, 0x80
    f[10], f[11], f[12] = 1, 1, 5
    f[46] = sum(f[:46]) & 0xFF
    return bytes(f)


def _v21_timers(head: int, *entries: bytes) -> bytes:
    return build_feaa(0x82, 0x00, bytes((head,)) + b"".join(entries))


def test_v21_asks_for_timers():
    p = CBFFProtocol()
    p.parse(_v21_status())
    assert build_feaa(0x02, 0x00) in p.take_pending()
    assert p.capabilities().timers is None


def test_v21_single_daily_timer():
    p = CBFFProtocol(clock=lambda: NOON)
    p.parse(_v21_status())
    p.parse(_v21_timers(1, bytes((1, 255, 6, 30, 90, 0, 1, 5))))
    assert p.state.timers == [Timer(True, 127, 390, minutes=90, mode="level", value=5)]
    spec = p.capabilities().timers
    assert spec.count == 1 and spec.run_time and not spec.choose_days and spec.modes == ["level", "temperature"]
    clock, write, read = p.cmd_timers([dict(enabled=False, on=400, minutes=120, mode="temperature", value=22)])
    assert clock == p.cmd_setting("sync_clock", 0)[0]
    assert write == build_feaa(0x02, 0x02, bytes((1, 0, 255, 6, 40, 120, 0, 2, 22)))
    assert read == build_feaa(0x02, 0x00)


def test_v21_weekly_run_time_timers():
    p = CBFFProtocol(clock=lambda: NOON)
    p.parse(_v21_status())
    p.parse(_v21_timers(0x12, bytes((1, 0b1000001, 6, 30, 0, 0)), bytes((0, 254, 7, 0, 60, 0))))
    assert p.state.timers == [Timer(True, 0b1000001, 390, minutes=0), Timer(False, 0, 420, minutes=60, repeat=False)]
    assert p.capabilities().timers.modes == [] and p.capabilities().timers.choose_days
    frames = p.cmd_timers([dict(enabled=True, days=0b1000001, on=390, minutes=0),
                           dict(enabled=True, days=127, on=420, minutes=60)])
    assert frames[1:-1] == [build_feaa(0x02, 0x02, bytes((0x12, 1, 1, 127, 7, 0, 60, 0)))]   # only what changed


def test_v21_start_and_end_timers():
    p = CBFFProtocol(clock=lambda: NOON)
    p.parse(_v21_status())
    p.parse(_v21_timers(2, bytes((129, 1, 6, 30, 7, 45, 1, 5)), bytes((128, 2, 0, 0, 0, 0, 255, 255))))
    assert p.state.timers[0] == Timer(True, 1, 390, 465, mode="level", value=5)
    assert p.state.timers[1] == Timer(False, 2, 0, 0)
    assert not p.capabilities().timers.run_time
    frames = p.cmd_timers([dict(enabled=False, days=1, on=390, off=465, mode="level", value=5),
                           dict(enabled=False, days=2, on=0, off=0)])
    assert frames[1:-1] == [build_feaa(0x02, 0x02, bytes((2, 0, 0, 1, 6, 30, 7, 45, 1, 5)))]
    with pytest.raises(ValueError):          # a timer that starts the heater has to say how
        p.cmd_timers([dict(enabled=False, days=1, on=390, off=465, mode="level", value=5),
                      dict(enabled=True, days=2, on=60, off=90)])


def _v21_two(*modes, **kw):
    p = CBFFProtocol(clock=lambda: NOON, **kw)
    p.parse(_v21_status())
    p.parse(_v21_timers(2, *(bytes((1, 1, 6, 30, 30, 0, *m)) for m in modes)))
    return p, [dict(enabled=t.enabled, days=t.days, on=t.on, minutes=t.minutes, mode=t.mode, value=t.value) for t in p.state.timers]


def test_v21_trying_fan_only_by_hand_gives_no_right_to_a_fan_timer():
    p, _ = _v21_two((1, 5), (2, 20), allow_ventilation=True)
    assert "ventilation" in p.capabilities().modes and p.capabilities().timers.modes == ["level", "temperature"]
    f = bytearray(_v21_status())
    f[11], f[46] = 3, 0
    f[46] = sum(f) & 0xFF
    p.parse(bytes(f))                                              # and it is blowing right now
    assert p.state.mode == "ventilation"
    assert p.capabilities().timers.modes == ["level", "temperature"]


def test_v21_a_mode_only_seen_in_one_slot_stays_in_that_slot():
    p, items = _v21_two((6, 21), (1, 5))
    spec = p.capabilities().timers
    assert "smart" in spec.modes and spec.kept == ["smart"]
    items[0]["on"] = 400
    assert p.cmd_timers(items)[1:-1] == [build_feaa(0x02, 0x02, bytes((2, 0, 1, 1, 6, 40, 30, 0, 6, 21)))]
    items[1].update(mode="smart", value=21)
    with pytest.raises(ValueError, match="only be kept"):
        p.cmd_timers(items)


def test_v21_an_unknown_mode_is_kept_as_it_is():
    p, items = _v21_two((9, 77), (1, 5))
    assert (p.state.timers[0].mode, p.state.timers[0].value) == ("other", 77)
    assert p.cmd_timers(items)[1:-1] == []                         # opening and saving changes nothing
    items[1]["value"] = 6
    assert p.cmd_timers(items)[1:-1] == [build_feaa(0x02, 0x02, bytes((2, 1, 1, 1, 6, 30, 30, 0, 1, 6)))]
    items[1]["value"], items[0]["enabled"] = 5, False
    assert p.cmd_timers(items)[1:-1] == [build_feaa(0x02, 0x02, bytes((2, 0, 0, 1, 6, 30, 30, 0, 9, 77)))]


def test_hcalory_run_figures_are_asked_again_while_it_heats_and_once_after():
    p, ask = Hcalory2Protocol(clock=lambda: NOON), build_frame(0x0614, b"\0")
    on, off = _hc(0x85, 2), _hc(0, 0)
    p.parse(on)
    p.take_pending()
    p.parse(_hc_reply(0x14, H("00005f000119")))
    asked = []
    for _ in range(180):
        p.parse(on)
        asked += [f for f in p.take_pending() if f == ask]
    assert len(asked) == 3                                         # about once a minute
    asked = []
    for _ in range(180):
        p.parse(off)
        asked += [f for f in p.take_pending() if f == ask]
    assert len(asked) == 1                                         # the final figures


def test_every_new_reply_is_split_whole_while_detecting():
    for f in (_abba_timers(), _hg_timers(), _hc_reply(0x05, bytes(17))):
        assert detect.frame_length(f, None) == len(f)
