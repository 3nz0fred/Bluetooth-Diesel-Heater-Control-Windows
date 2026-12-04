"""Tests for Hcalory MVP1 (0E04) protocol, detection, and recognised-only guards."""
import pytest

from heater_app.protocols import detect
from heater_app.protocols.base import uuid16
from heater_app.protocols.hcalory import HcaloryProtocol, build_hcalory


def _status(state=0x85, mode=2, setting=3, v10=126, case10=1234, cab10=215):
    f = bytearray(39)
    f[:7] = b"\x00\x02\x00\x01\x00\x01\x00"
    f[7], f[8], f[11] = 0x0E, 0x04, 0x1A
    f[20], f[21], f[22] = state, mode, setting
    f[24], f[25] = v10 >> 8, v10 & 0xFF
    f[27], f[28] = (case10 >> 8) & 0xFF, case10 & 0xFF
    f[30], f[31] = (cab10 >> 8) & 0xFF, cab10 & 0xFF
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

    assert detect.recognised_only(
        {"0000bdf7-0000-1000-8000-00805f9b34fb": {"write"},
         "0000bdf8-0000-1000-8000-00805f9b34fb": {"notify"}},
        {uuid16(0xBD39)},
    ) == "Hcalory MVP2 (BD39)"
    assert detect.recognised_only(
        {"4229d528-33d0-4aa7-9af1-00b03fc128f9": {"notify"}},
        set(),
    ) == "Webasto Cronus"
    assert detect.recognised_only({uuid16(0x2A6E): {"read", "notify"}}, {uuid16(0x181A)}) == "HeatGenie / Boygu"
