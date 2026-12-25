"""Tests for Hcalory MVP1 (0E04) protocol, detection, and recognised-only guards."""
import pytest

from heater_app.protocols import detect
from heater_app.protocols.base import uuid16
from heater_app.protocols.hcalory import Hcalory2Protocol, HcaloryProtocol, build_hcalory


def _status(state=0x85, mode=2, setting=3, v10=126, case10=1234, cab10=215, auto=0, unit=0):
    f = bytearray(39)
    f[:7] = b"\x00\x03\x00\x01\x00\x01\x00"
    f[7], f[8], f[11] = 0x23, 0x03, 0x1A
    f[20], f[21], f[22] = state, mode, setting
    f[24], f[25] = v10 >> 8, v10 & 0xFF
    f[27], f[28] = (case10 >> 8) & 0xFF, case10 & 0xFF
    f[30], f[31] = (cab10 >> 8) & 0xFF, cab10 & 0xFF
    f[23], f[37] = auto, unit
    f[38] = sum(f[8:38]) & 0xFF
    return bytes(f)


def test_hcalory_commands_and_checksum():
    assert build_hcalory(0x01).hex() == "000200010001000e040000090000000000000000010e"
    assert build_hcalory(0x02).hex() == "000200010001000e040000090000000000000000020f"
    p = HcaloryProtocol()
    assert p.status_request() == build_hcalory(0x00)
    assert p.capabilities().level_range == (1, 6)
    assert p.capabilities().absolute_level is False


def test_hcalory_parse_and_steps():
    p = HcaloryProtocol()
    assert p.parse(_status())
    assert p.state.phase == "running"
    assert p.state.power_on is True
    assert p.state.mode == "level"
    assert p.state.set_level == 3
    assert p.state.voltage == 12.6
    assert p.state.case_temp == 123.4
    assert p.state.cabin_temp == 21.5
    assert p.cmd_level(5) == [build_hcalory(0x03)] * 2
    assert p.cmd_level(1) == [build_hcalory(0x04)] * 2
    assert p.cmd_power(False) == [build_hcalory(0x01)]

    assert p.parse(_status(state=0xF0, mode=2, setting=8))
    assert p.state.phase == "fault"
    assert p.state.error_code == 8


def test_hcalory_and_recognised_only_detection():
    assert detect.classify(_status(), None) == "HCALORY"
    cands = detect.families_for_gatt({uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}})
    assert ("ABBA", uuid16(0xFFF2), uuid16(0xFFF1)) in cands
    assert ("HCALORY", uuid16(0xFFF2), uuid16(0xFFF1)) in cands

    bd39 = {uuid16(0xBDF7): {"write"}, uuid16(0xBDF8): {"notify"}}
    assert detect.families_for_gatt(bd39) == [("HCALORY2", uuid16(0xBDF7), uuid16(0xBDF8))]
    assert detect.recognised_only(bd39, {uuid16(0xBD39)}) is None
    assert detect.recognised_only(
        {"4229d528-33d0-4aa7-9af1-00b03fc128f9": {"notify"}},
        set(),
    ) == "Webasto Cronus"
    assert detect.recognised_only({uuid16(0x2A6E): {"read", "notify"}}, {uuid16(0x181A)}) == "HeatGenie / Boygu"


def test_fahrenheit_heater():
    """Byte 37 = 1: the target and both readings are in degrees F, and steps are 1 degree F."""
    f = bytearray(40)
    f[:8] = bytes((0, 2, 0, 1, 0, 1, 0, 0x0E))
    f[8], f[11], f[20], f[21], f[22] = 3, 27, 0x85, 1, 68
    f[25] = 125
    f[27:29] = (2120).to_bytes(2, "big")
    f[30:32] = (590).to_bytes(2, "big")
    f[37] = 1
    f[39] = sum(f[8:39]) & 0xFF
    p = HcaloryProtocol()
    assert p.parse(bytes(f))
    s = p.state
    assert (s.temp_unit, s.set_temp, s.case_temp, s.cabin_temp) == ("F", 20.0, 100.0, 15.0)
    assert p.cmd_temp(22) == [build_hcalory(0x03)] * 4                      # 68 to 72


# captured from a real MVP2 heater (homeassistant-vevor-heater issue 42)
HEATING = bytes.fromhex("00010001000100230300001EFFFF01F40000000085014602007800102C00023000000000000100000000C9")
OFF = bytes.fromhex("00030001000100230300001EFFFF01F40000000000000002008200049C000262000000000001000000009D")
ACCEPTED = bytes.fromhex("000300010001000B0C0000060101020304011E")


@pytest.mark.parametrize("cls", [HcaloryProtocol, Hcalory2Protocol])
def test_real_captures(cls):
    p = cls()
    assert p.parse(HEATING)
    s = p.state
    assert (s.phase, s.power_on, s.mode, s.temp_unit) == ("running", True, "temperature", "F")
    assert (s.set_temp, s.voltage, s.case_temp, s.cabin_temp) == (21.1, 12.0, 212.2, 13.3)
    assert s.settings == {"auto_start_stop": 0, "temp_unit": 1, "high_altitude": 0, "altitude_unit": 0,
                          "altitude_correction": 0}
    assert p.parse(OFF)
    assert (s.phase, s.power_on, s.voltage, s.set_temp) == ("off", False, 13.0, 21.1)     # off: no target reported
    assert not p.parse(HEATING[:-1] + b"\x00")                                            # wrong checksum
    assert not p.parse(ACCEPTED)
    assert detect.classify(HEATING, None) == "HCALORY"
    assert detect.frame_length(HEATING[:12], None) == 43


def test_auto_start_stop_and_unit():
    p = HcaloryProtocol()
    p.parse(_status(auto=2))
    assert p.state.settings == {"auto_start_stop": 0, "temp_unit": 0, "high_altitude": 0}
    assert {x.key for x in p.capabilities().settings} == {"auto_start_stop", "temp_unit", "high_altitude"}
    assert p.cmd_setting("auto_start_stop", 1) == [build_hcalory(0x05)]
    assert p.cmd_setting("auto_start_stop", 0) == []                    # it is a toggle: already off
    assert p.cmd_setting("temp_unit", 1) == [build_hcalory(0x0B)]
    assert p.cmd_setting("temp_unit", 0) == [build_hcalory(0x0A)]
    p.parse(_status(auto=1))
    assert p.cmd_setting("auto_start_stop", 0) == [build_hcalory(0x05)]
    p.parse(_status(auto=9))
    assert p.state.settings["auto_start_stop"] == 0                     # only 1 is on in the maker's app


def test_mvp2_commands():
    from datetime import datetime
    p = Hcalory2Protocol(pin=5678, clock=lambda: datetime(2026, 12, 24, 15, 42, 4))
    assert p.status_request().hex() == "000200010001000a0a0000050f2a04040050"
    assert p.handshake()[0].hex() == "000200010001000a0c00000501050607082c"
    p.parse(HEATING)
    assert [f.hex() for f in p.cmd_temp(20)] == ["00020001000100070600000244014d"]          # 68 F
    level = p.cmd_level(9)
    assert level == [build_hcalory(0x07), bytes.fromhex("000200010001000607000001") + b"\x09\x11"]
    assert p.cmd_power(False) == [build_hcalory(0x01)]
    assert p.capabilities().level_range == (1, 10) and p.capabilities().absolute_level


def test_mvp2_pin():
    p = Hcalory2Protocol(pin=1234)                      # our default: try Hcalory's factory 0000 first
    assert p.handshake()[0][13:17] == bytes(4)
    wrong_pin = bytes.fromhex("000300010001000B0C0000060101020301021C")               # captured
    assert not p.parse(wrong_pin) and p.take_pending() == []                           # not the PIN we sent
    assert not p.parse(wrong_pin[:13] + bytes((0, 0, 0, 0, 2, 0x15)))
    assert p.take_pending()[0][13:17] == bytes((1, 2, 3, 4))
    assert p.problem is None
    p.parse(ACCEPTED[:17] + bytes((2, 0x1F)))
    assert p.take_pending() == [] and "PIN" in p.problem
    p.parse(ACCEPTED)
    assert p.problem is None
    q = Hcalory2Protocol(pin=1234)                      # the answer to the probe was missed: sign in again, once
    q.parse(HEATING)
    assert [f[8] == 0x0C for f in q.take_pending()] == [True, False, False, False, False]     # before any question
    q.parse(HEATING)
    assert q.take_pending() == []
