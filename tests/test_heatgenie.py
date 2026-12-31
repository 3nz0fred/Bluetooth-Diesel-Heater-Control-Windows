from datetime import datetime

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
    f[reg + 23] = 0x80            # an altitude sensor is fitted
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
    p = HeatGenieProtocol(clock=lambda: datetime(2026, 10, 14, 14, 35), next_nonce=lambda: 7)
    assert p.controls_locked is None
    pwr = p.cmd_power(True)[0]
    assert heatgenie_crc16(pwr) == 0
    assert pwr[:6].hex() == "aa0061010700"
    assert len(p.cmd_level(99)) == 2
    assert len(p.cmd_temp(50.0)) == 2
    sync = p.cmd_setting("sync_clock", 0)[0]
    assert sync[:6].hex() == "aa0066034e23"                       # Wednesday (2, from Monday 0) << 5 | 14 h, 35 min
    assert heatgenie_crc16(sync) == 0


def test_clock_sync_weekdays():
    hours = []
    for day in range(12, 19):                                     # Monday to Sunday
        p = HeatGenieProtocol(clock=lambda: datetime(2026, 10, day, 23, 59))
        hours.append(p.cmd_setting("sync_clock", 0)[0][4])
    assert [(b >> 5, b & 31) for b in hours] == [(d, 23) for d in range(7)]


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


def test_ack_0x42_and_component_flags_decoded():
    p = HeatGenieProtocol()
    ack42 = bytes.fromhex("aa 00 42 14 03 00 2e 2e")
    assert p.frame_length(ack42) == 8
    f = bytearray(_status_frame(52))
    f[8] = 0x57        # raw_state = 7 (priming)
    f[9] = 0x21        # level mode + pump bit 0 active
    f[8 + 12] = 19
    f[8 + 13] = 0
    crc = heatgenie_crc16(bytes(f[:50]))
    f[50] = (crc >> 8) & 0xFF
    f[51] = crc & 0xFF
    assert p.parse(bytes(f))
    assert p.pump_active is True
    assert p.fan_active is False
    assert p.glow_plug_active is False
    assert p.state.priming_remaining_s == 19


def test_two_stage_priming_waits_for_state7_before_pump_on():
    import time
    from heater_app.config import DEFAULTS
    from heater_app.controller import HeaterController

    class _FakeHGTransport:
        def __init__(self):
            self.writes = []
            self.on_frame = None
            self.services = {uuid16(0x181A)}
            self.service_chars = {uuid16(0x181A): {"aaaa", "bbbb"}}
            self._state = 5
            self._flags = 0x20
            self._rem = 0

        def _status(self):
            f = bytearray(_status_frame(50))
            f[8] = self._state
            f[9] = self._flags
            f[8 + 12] = self._rem & 0xFF
            f[8 + 13] = (self._rem >> 8) & 0xFF
            crc = heatgenie_crc16(bytes(f[:48]))
            f[48] = (crc >> 8) & 0xFF
            f[49] = crc & 0xFF
            return bytes(f)

        async def connect(self, addr, on_frame, on_disc):
            self.on_frame = on_frame
            return {"aaaa": {"write"}, "bbbb": {"notify"}}

        async def start_notify(self, uuid):
            pass

        async def write(self, uuid, data):
            self.writes.append(bytes(data))
            cmd = data[2]
            if cmd == 0x65:
                self.on_frame(self._status())
            elif cmd == 0x62:
                # Real hardware sends 0x42 ACK, then a stale standby frame, then state=7 rem=20
                self.on_frame(bytes.fromhex("aa 00 42 14 03 00 2e 2e"))
                self.on_frame(self._status())
                self._state, self._rem = 7, 20
                self.on_frame(self._status())
            elif cmd == 0x61 and data[3] == 11:
                self._flags = 0x21
                self.on_frame(self._status())
            elif cmd == 0x61 and data[3] == 12:
                self._flags = 0x20
                self.on_frame(self._status())
            elif cmd == 0x61 and data[3] == 2:
                self._state, self._rem = 5, 0
                self.on_frame(self._status())

        async def disconnect(self):
            pass

    t = _FakeHGTransport()
    c = HeaterController(dict(DEFAULTS, auto_sync_clock=False), transport_factory=lambda _a: t)
    try:
        c.connect("C1:00:A9:67:FE:67", "HeatGenie")
        deadline = time.time() + 5.0
        while time.time() < deadline:
            snap = c.snapshot(0)           # the first reading arrives while the heater is still being identified
            if snap["fresh"] and snap["link"] == "connected":
                break
            time.sleep(0.02)
        assert c.snapshot(0)["family"] == "HEATGENIE"

        res = c.prime_pump(True)
        assert res == {"ok": True}
        non_polls = [(w[2], w[3]) for w in t.writes if w[2] not in (0x64, 0x65)]
        assert non_polls == [(0x62, 20), (0x61, 11)]
        assert c.snapshot(0)["state"]["phase"] == "priming"
        assert c.snapshot(0)["state"]["priming_remaining_s"] == 20

        res_stop = c.prime_pump(False)
        assert res_stop == {"ok": True}
        non_polls_after = [(w[2], w[3]) for w in t.writes if w[2] not in (0x64, 0x65)]
        assert non_polls_after == [(0x62, 20), (0x61, 11), (0x61, 12), (0x61, 2)]
        assert c.snapshot(0)["state"]["phase"] == "standby"
    finally:
        c.shutdown()


def test_accepts_any_0x4x_ack_and_prefers_notify_in_181a():
    from heater_app.protocols.heatgenie import build_heatgenie
    from heater_app.protocols.detect import ENV_SENSING, families_for_gatt

    p = HeatGenieProtocol()
    ack45 = build_heatgenie(0x45, 2, 20, 30)
    assert p.frame_length(ack45) == 8

    chars = {
        "00002a6e-0000-1000-8000-00805f9b34fb": {"indicate"},
        "0000fff2-0000-1000-8000-00805f9b34fb": {"write-without-response"},
        "0000fff1-0000-1000-8000-00805f9b34fb": {"notify"},
    }
    svc_chars = {ENV_SENSING: {"00002a6e-0000-1000-8000-00805f9b34fb", "0000fff2-0000-1000-8000-00805f9b34fb", "0000fff1-0000-1000-8000-00805f9b34fb"}}
    hg = [c for c in families_for_gatt(chars, services={ENV_SENSING}, service_chars=svc_chars) if c[0] == "HEATGENIE"]
    assert len(hg) == 2
    assert hg[0][2] == "0000fff1-0000-1000-8000-00805f9b34fb"  # notify preferred over indicate
