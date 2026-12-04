import pytest

from heater_app.protocols import detect
from heater_app.protocols.base import uuid16
from heater_app.protocols.heatgenie import (
    HeatGenieProtocol,
    build_heatgenie,
    heatgenie_crc16,
)


def _status_frame(
    size: int = 52,
    raw_state: int = 2,
    flags: int = 0x20,
    voltage: int = 126,
    altitude: int = 450,
    cabin: int = -125,
    case: int = 1850,
    intake: int = 32760,
    outlet: int = 425,
    err_mask: int = 0,
    set_level: int = 5,
    set_temp: int = 22,
) -> bytes:
    f = bytearray(size)
    f[0] = 0xAA
    f[1] = 9
    f[7] = 0xF2
    reg = 8
    f[reg + 0] = raw_state
    f[reg + 1] = flags
    f[reg + 2:reg + 4] = int(voltage).to_bytes(2, "little")
    f[reg + 4:reg + 6] = int(altitude).to_bytes(2, "little")
    f[reg + 6:reg + 8] = int(cabin).to_bytes(2, "little", signed=True)
    f[reg + 8:reg + 10] = int(case).to_bytes(2, "little", signed=True)
    f[reg + 16:reg + 18] = int(intake).to_bytes(2, "little", signed=True)
    f[reg + 18:reg + 20] = int(outlet).to_bytes(2, "little", signed=True)
    f[reg + 20:reg + 22] = int(err_mask).to_bytes(2, "little")
    f[reg + 32] = set_level
    f[reg + 33] = set_temp
    crc = heatgenie_crc16(f, size - 2)
    f[size - 2] = (crc >> 8) & 0xFF
    f[size - 1] = crc & 0xFF
    return bytes(f)


def test_crc16_and_50_52_byte_frames():
    for length in (50, 52):
        f = _status_frame(size=length)
        assert heatgenie_crc16(f) == 0
        p = HeatGenieProtocol()
        assert p.parse(f) is True
        bad = bytearray(f)
        bad[10] ^= 0xFF
        assert p.parse(bytes(bad)) is False


def test_decode_subzero_fahrenheit_sentinel_and_e08_fault():
    p = HeatGenieProtocol()
    f = _status_frame(flags=0x10, set_temp=72, err_mask=0x0180, intake=32760, outlet=425)
    assert p.parse(f) is True
    s = p.state
    assert s.power_on is True
    assert s.phase == "running"
    assert s.mode == "temperature"
    assert s.temp_unit == "F"
    assert s.set_temp == pytest.approx(22.2)
    assert s.cabin_temp == pytest.approx(-12.5)
    assert s.case_temp == pytest.approx(185.0)
    assert s.voltage == pytest.approx(12.6)
    assert s.altitude == 450
    assert s.error_code == 128
    assert s.error_text == "E08 - Flame extinction fault"
    assert "Intake temp" not in s.info
    assert s.info["Outlet temp"] == "42.5 °C"


def test_native_commands_and_crc():
    p = HeatGenieProtocol(clock=lambda: (14, 35), next_nonce=lambda: 7)
    assert p.controls_locked is None
    pwr = p.cmd_power(True)[0]
    assert heatgenie_crc16(pwr) == 0
    assert pwr[:6].hex() == "aa0061010700"
    assert len(p.cmd_level(99)) == 2
    assert len(p.cmd_temp(50.0)) == 2
    sync = p.cmd_setting("sync_clock", 0)[0]
    assert sync[:6].hex() == "aa0066030e23"
    assert heatgenie_crc16(sync) == 0


def test_service_scoped_detection():
    svc = {uuid16(0x181A)}
    chars = {
        uuid16(0x2A05): {"indicate"},
        uuid16(0x2A00): {"write"},
        "aaaa": {"write-without-response"},
        "bbbb": {"notify"},
    }
    svc_chars = {
        uuid16(0x1801): {uuid16(0x2A05)},
        uuid16(0x1800): {uuid16(0x2A00)},
        uuid16(0x181A): {"aaaa", "bbbb"},
    }
    assert detect.families_for_gatt(chars, services=svc, service_chars=svc_chars) == [
        ("HEATGENIE", "aaaa", "bbbb")
    ]
    assert detect.classify(_status_frame(52), None) == "HEATGENIE"


def test_priming_commands_and_telemetry():
    p = HeatGenieProtocol(next_nonce=lambda: 9)
    assert p.capabilities().supports_priming is True
    start = p.cmd_prime(True)
    assert len(start) == 2
    assert start[0][:6].hex() == "aa0062140900"
    assert start[1][:6].hex() == "aa00610b0900"
    assert all(heatgenie_crc16(f) == 0 for f in start)

    stop = p.cmd_prime(False)
    assert len(stop) == 2
    assert stop[0][:6].hex() == "aa00610c0900"
    assert stop[1][:6].hex() == "aa0061020900"
    assert all(heatgenie_crc16(f) == 0 for f in stop)

    f = bytearray(_status_frame(50))
    f[8] = 7
    f[8 + 12] = 18
    f[8 + 13] = 0
    crc = heatgenie_crc16(bytes(f[:48]))
    f[48] = (crc >> 8) & 0xFF
    f[49] = crc & 0xFF
    assert p.parse(bytes(f))
    assert p.state.phase == "priming"
    assert p.state.power_on is False
    assert p.state.priming_remaining_s == 18

    assert p.parse(_status_frame(50))
    assert p.state.priming_remaining_s is None


def test_legacy_heatgenie_opt_in_config_ignored(tmp_path):
    from heater_app import config
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text('{"heatgenie_controls_opt_in": true, "pin": 4321}', encoding="utf-8")
    loaded = config.load(cfg_path)
    assert loaded["pin"] == 4321
    assert "heatgenie_controls_opt_in" not in loaded
