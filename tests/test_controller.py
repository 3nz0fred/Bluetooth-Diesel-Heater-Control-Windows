import json
import asyncio
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.protocols.aa import build
from heater_app.protocols.base import uuid16
from heater_app.simulator import SimTransport

ENC66_SAMPLE = bytes.fromhex("da077272776c726471787673f56faa6415617077f56e386470617073766e8d6470a97373136f726470617373776f7264")
AA55_SAMPLE = bytes.fromhex("aa5500010303e8030108007e00c800190000")
CFG = {"poll_interval_s": 0.05, "reconnect_min_s": 0.05, "pin": 1234}


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return True
        except PermissionError:        # Windows refuses to read a file just while the app is replacing it
            pass
        time.sleep(0.02)
    return False


class FakeTransport:
    """Speaks plain AA55 on FFE1; can be told to fail, stall or go silent."""

    def __init__(self, fail_connect=None, fail_scan=None, connect_delay=0.0):
        self.fail_connect, self.fail_scan = fail_connect, fail_scan
        self.connect_delay = connect_delay
        self.on_frame = self.on_disconnect = None
        self.writes = []
        self.connects = 0
        self.connected = False
        self.silent = False
        self.block = None
        self.sample = AA55_SAMPLE
        self.write_delay = 0.0
        self.fail_writes = False
        self.fail_status = False
        self.mac = "AA:BB:CC:DD:EE:FF"

    async def scan(self, timeout=5.0):
        if self.fail_scan:
            raise self.fail_scan
        return [{"address": "AA:BB:CC:DD:EE:FF", "name": "BYD-1", "rssi": -60, "heater_hint": True}]

    async def connect(self, address, on_frame, on_disconnect):
        self.connects += 1
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        if self.fail_connect:
            raise self.fail_connect
        self.on_frame, self.on_disconnect = on_frame, on_disconnect
        self.connected = True
        return {uuid16(0xFFE1): {"write", "notify"}}

    async def start_notify(self, uuid):
        pass

    async def write(self, uuid, data):
        if self.block is not None:
            await self.block.wait()
        if self.write_delay:
            await asyncio.sleep(self.write_delay)
        if self.fail_writes or (self.fail_status and bytes(data) == build(1, 0)):
            raise OSError("write failed")
        self.writes.append(bytes(data))
        if bytes(data) == build(1, 0) and not self.silent:
            asyncio.get_running_loop().call_later(0.01, self.on_frame, self.sample)

    async def disconnect(self):
        self.connected = False


@pytest.fixture
def make_ctrl():
    made = []

    def _make(transport=None, cfg=None):
        t = transport or FakeTransport()
        c = HeaterController(dict(CFG, **(cfg or {})), transport_factory=lambda addr: t)
        made.append(c)
        return c, t

    yield _make
    for c in made:
        c.shutdown()


def test_connect_detects_aa_and_polls(make_ctrl):
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    snap = c.snapshot(0)
    assert snap["family"] == "AA55"
    assert snap["state"]["cabin_temp"] == 25
    assert any(e["dir"] == "rx" for e in snap["log"])
    assert snap["caps"]["modes"] == ["level", "temperature"]


def test_commands_are_sent(make_ctrl):
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    assert c.power(False)["ok"] is True
    assert build(3, 0) in t.writes
    res = c.set_setting("not_a_setting", 1)
    assert res["ok"] is False and "not supported" in res["error"]


def test_commands_rejected_when_disconnected(make_ctrl):
    c, _ = make_ctrl()
    res = c.power(True)
    assert res["ok"] is False and "Not connected" in res["error"]


def test_disconnect_triggers_reconnecting(make_ctrl):
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    t.fail_connect = OSError("gone")
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot(0)["link"] == "reconnecting")
    assert wait_for(lambda: t.connects >= 2)        # at least one failed retry
    assert c.snapshot(0)["link"] == "reconnecting"
    t.fail_connect = None
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    assert t.connects >= 3


def test_scan_error_surfaces_message(make_ctrl):
    c, _ = make_ctrl(FakeTransport(fail_scan=OSError("The radio is off")))
    c.scan()
    assert wait_for(lambda: c.snapshot(0)["error"])
    assert "Bluetooth" in c.snapshot(0)["error"]
    assert c.snapshot(0)["scanning"] is False


def test_scan_lists_devices(make_ctrl):
    c, _ = make_ctrl()
    c.scan()
    assert wait_for(lambda: c.snapshot(0)["devices"])
    assert c.snapshot(0)["devices"][0]["name"] == "BYD-1"


def test_connect_failure_message(make_ctrl):
    c, _ = make_ctrl(FakeTransport(fail_connect=asyncio.TimeoutError()))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["error"])
    snap = c.snapshot(0)
    assert "phone app" in snap["error"]
    assert snap["link"] == "idle"


def test_snapshot_since_returns_only_new_items(make_ctrl):
    c, _ = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    seq = c.snapshot(0)["seq"]
    assert all(e["seq"] > seq for e in c.snapshot(seq)["log"])


class LockedCBFFTransport(FakeTransport):
    """Answers everything with the CBFF 'locked' beacon, never a status."""

    async def write(self, uuid, data):
        self.writes.append(bytes(data))
        asyncio.get_running_loop().call_later(0.01, self.on_frame, bytes.fromhex("aa77") + bytes(8))


def test_no_commands_before_first_status(make_ctrl):
    c, t = make_ctrl(LockedCBFFTransport())
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected", 8)
    assert c.snapshot(0)["family"] == "CBFF"
    sent_before = len(t.writes)
    res = c.power(True)
    assert res["ok"] is False and "first reading" in res["error"]
    assert not any(w[6:8] == b"\x01\x01" for w in t.writes[sent_before:])  # no power-on frame
    assert wait_for(lambda: "PIN" in (c.snapshot(0)["error"] or ""))


def test_power_reversal_is_latched(make_ctrl):
    # a double-click on Stop must not turn the heater straight back on
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected" and c.snapshot(0)["status_age"] is not None)
    assert c.power(False)["ok"] is True
    res = c.power(True)
    assert res["ok"] is False and "moment" in res["error"]
    assert build(3, 1) not in t.writes


def test_commands_wait_for_fresh_status_after_reconnect(make_ctrl):
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)
    t.silent = True                                   # heater comes back but hasn't reported yet
    t.fail_connect = OSError("out of range")          # hold it in 'reconnecting' for one retry
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot(0)["link"] == "reconnecting")
    assert c.snapshot(0)["fresh"] is False
    assert wait_for(lambda: t.connects >= 2)
    t.fail_connect = None
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
    assert c.snapshot(0)["fresh"] is False
    res = c.set_level(3)
    assert res["ok"] is False and "first reading" in res["error"]


def test_connect_is_single_flight(make_ctrl):
    made = []

    def factory(addr):
        made.append(FakeTransport(connect_delay=0.3))
        return made[-1]

    c = HeaterController(dict(CFG), transport_factory=factory)
    try:
        c.connect("AA:BB:CC:DD:EE:FF")
        c.connect("AA:BB:CC:DD:EE:FF")            # double-click on the device row
        assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
        time.sleep(0.5)
        assert sum(t.connected for t in made) == 1
        assert c.snapshot(0)["error"] is None
    finally:
        c.shutdown()


def test_cancel_while_connecting(make_ctrl):
    c, t = make_ctrl(FakeTransport(connect_delay=0.5))
    c.connect("AA:BB:CC:DD:EE:FF")
    time.sleep(0.1)
    c.disconnect()
    time.sleep(0.8)
    assert c.snapshot(0)["link"] == "idle"
    assert t.connected is False


def test_timed_out_command_is_never_sent_later(make_ctrl):
    c, t = make_ctrl(cfg={"command_timeout_s": 0.3})
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)

    async def make_event():
        return asyncio.Event()

    ev = asyncio.run_coroutine_threadsafe(make_event(), c._loop).result()
    t.block = ev                                       # link stalls: the next write hangs
    time.sleep(0.2)
    assert c.power(False)["ok"] is False
    t.block = None
    c._loop.call_soon_threadsafe(ev.set)
    time.sleep(0.6)
    assert build(3, 0) not in t.writes


class NeoTransport(FakeTransport):
    """Sunster Neo GATT layout: answers the startup handshake and polls. reply_5c: its settings, 20 bytes."""

    def __init__(self, reply_5c=bytes([0, 0, 8, 36]) + bytes(16), state=160, **kw):
        super().__init__(**kw)
        self.reply_5c, self.state = reply_5c, state

    async def connect(self, address, on_frame, on_disconnect):
        await super().connect(address, on_frame, on_disconnect)
        return {uuid16(0xFFF1): {"write"}, uuid16(0xFFF2): {"notify"}}

    @staticmethod
    def _framed(head, body):
        from heater_app.protocols.neo import crc16_modbus
        f = bytearray([head, len(body) + 2]) + body
        return bytes(f + crc16_modbus(bytes(f)).to_bytes(2, "big"))

    async def write(self, uuid, data):
        self.writes.append(bytes(data))
        loop = asyncio.get_running_loop()
        reply = None
        if data[0] == 0x29 and data[2] == 0x5C:
            reply = self._framed(0x5C, self.reply_5c)
        elif data[0] == 0x29 and data[2] == 0xFF:
            reply = self._framed(0xA5, bytes([1, 0, 2, 22, 0x05, 0xDC]))
        elif data[0] == 0xA5:
            st = bytearray(39)
            st[0], st[1], st[3], st[6], st[15] = 0x5A, 0x25, self.state, 126, 22
            st[32:34], st[34], st[35] = (1500).to_bytes(2, "big"), 2, 18
            reply = bytes(st)
        if reply:
            loop.call_later(0.01, self.on_frame, reply)


def test_neo_polls_with_altitude_from_settings_reply(make_ctrl):
    c, t = make_ctrl(NeoTransport())
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True, 8)
    assert c.snapshot(0)["family"] == "NEO"
    polls = [w for w in t.writes if w[0] == 0xA5]
    assert polls and all(p[6:8] == b"\x05\xdc" for p in polls)   # never altitude 0


def neo_settings_reply(kind=1, own=100000000):
    return bytes((kind, 1, 8, 36, 10, 55, 5, 220, 17, 148, 3, 1, 0, 1, 1)) + own.to_bytes(4, "big") + b"\0"


def neo_orders(t):
    """What went to the heater beyond asking it things."""
    return [w for w in t.writes if w[0] != 0x29 and not (w[0] == 0xA5 and w[3] == 0)]


@pytest.mark.parametrize("reply,why", [(neo_settings_reply(kind=2), "air heater"), (neo_settings_reply(own=12345678), "password")])
def test_only_stop_reaches_a_heater_that_can_only_be_stopped(make_ctrl, reply, why):
    c, t = make_ctrl(NeoTransport(reply, state=5))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] and c.snapshot(0)["stop_only"], 8)
    week = [dict(enabled=False, on=390, off=450)] * 7
    for press in (lambda: c.power(True), lambda: c.set_mode("level"), lambda: c.set_level(5), lambda: c.set_temp(21),
                  lambda: c.set_setting("max_heat", 1), lambda: c.set_setting("reset_fuel", 0), lambda: c.set_timers(week),
                  lambda: c.turbo(5), lambda: c.burn_off_now(5)):
        r = press()
        assert not r["ok"] and why in r["error"], r
    for keep in (c.refill(None), c.set_tank(20)):         # the app's own records still work, and claim nothing about the heater
        assert keep["ok"] and "notice" not in keep
    assert neo_orders(t) == []
    assert c.stop_heater()["ok"] and [w[3] for w in neo_orders(t)][:1] == [0x5C]


def test_the_right_neo_password_gives_the_controls_back(make_ctrl):
    c, t = make_ctrl(NeoTransport(neo_settings_reply(own=12345678), state=0))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] and "password" in (c.snapshot(0)["error"] or ""), 8)
    c.config["neo_password"] = 12345678
    c.disconnect()
    assert wait_for(lambda: c.snapshot(0)["link"] == "idle")
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] and c.snapshot(0)["open_modes"], 8)
    s = c.snapshot(0)
    assert s["stop_only"] is None and s["error"] is None and c.set_level(5)["ok"]


@pytest.mark.parametrize("exc,expected", [
    (asyncio.TimeoutError(), "phone app"),
    (type("BleakBluetoothNotAvailableError", (Exception,), {})("radio off"), "Bluetooth is turned off"),
    (OSError("The device is not ready for use: radio is off"), "Bluetooth is turned off"),
    (type("BleakDeviceNotFoundError", (Exception,), {})("x"), "wasn't found"),
])
def test_connect_errors_name_the_real_cause(make_ctrl, exc, expected):
    c, _ = make_ctrl(FakeTransport(fail_connect=exc))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["error"])
    assert expected in c.snapshot(0)["error"]


def test_reconnect_loop_eventually_suggests_phone_app(make_ctrl):
    c, t = make_ctrl()
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"])
    t.fail_connect = asyncio.TimeoutError()
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: "phone app" in (c.snapshot(0)["error"] or ""), 8)
    assert c.snapshot(0)["link"] == "reconnecting"


class SplitGattTransport(FakeTransport):
    """FFE1 writes fail; the heater actually speaks ABBA on FFF1/FFF2."""

    async def connect(self, address, on_frame, on_disconnect):
        await super().connect(address, on_frame, on_disconnect)
        return {uuid16(0xFFE1): {"write", "notify"}, uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}

    async def write(self, uuid, data):
        if uuid == uuid16(0xFFE1):
            raise OSError("write not permitted")
        self.writes.append(bytes(data))
        if bytes(data) == bytes.fromhex("baab04cc00000035"):
            asyncio.get_running_loop().call_later(
                0.01, self.on_frame, bytes.fromhex("abba11cc01000700010c002e02bc000104d2000000"))


def test_failed_probe_moves_on_to_next_family(make_ctrl):
    c, _ = make_ctrl(SplitGattTransport())
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["family"] == "ABBA", 10)


def test_setting_values_are_range_checked():
    c2 = HeaterController(dict(CFG), transport_factory=lambda a: SimTransport(time_scale=30))
    try:
        c2.start_demo()
        assert wait_for(lambda: "max_heat" in c2.snapshot(0)["state"]["settings"] if c2.snapshot(0)["fresh"] else False)
        assert "range" in c2.set_setting("tank_volume", 99)["error"]
        assert "range" in c2.set_setting("temp_offset", -20)["error"]
        assert "range" in c2.set_setting("max_heat", 3)["error"]
        assert c2.set_setting("tank_volume", 6)["ok"] is True
    finally:
        c2.shutdown()


def _connected(make_ctrl, **cfg):
    c, t = make_ctrl(cfg=cfg)
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)
    return c, t       # fake heater: running, fixed level 8


def test_turbo_then_cancel_restores_previous_level(make_ctrl):
    c, t = _connected(make_ctrl)
    assert c.turbo(15)["ok"] is True
    assert build(4, 10) in t.writes
    assert c.snapshot(0)["program"]["program"] == "turbo"
    n = len(t.writes)
    assert c.cancel_program()["ok"] is True
    assert build(4, 8) in t.writes[n:]
    assert c.snapshot(0)["program"]["program"] is None


def test_user_change_overrides_programme(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(15)
    assert c.set_level(3)["ok"] is True
    assert c.snapshot(0)["program"]["program"] is None


def test_emergency_stop_cancels_programme_and_retries(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(15)
    assert c.power(True)["ok"] in (True, False)     # latch state shouldn't matter for an emergency
    assert c.emergency_stop()["ok"] is True
    assert c.snapshot(0)["program"]["program"] is None
    assert c.snapshot(0)["program"]["emergency"] == "sending"
    assert wait_for(lambda: t.writes.count(build(3, 0)) >= 2, 4)   # heater still says running: retry


def test_stop_sequence_burns_off_then_stops(make_ctrl):
    c, t = _connected(make_ctrl, burn_off_on_stop=True, burn_off_minutes=0.02)
    assert c.stop_heater()["ok"] is True
    assert c.snapshot(0)["program"]["program"] == "shutdown"
    assert build(3, 0) not in t.writes
    assert wait_for(lambda: build(3, 0) in t.writes, 5)


def test_stop_now_skips_burn_off(make_ctrl):
    c, t = _connected(make_ctrl, burn_off_on_stop=True, burn_off_minutes=10)
    assert c.stop_heater(skip_burn_off=True)["ok"] is True
    assert build(3, 0) in t.writes


def test_disconnect_keeps_timed_turbo_and_computes_delta(tmp_path):
    from heater_app.program_store import ProgramStore
    store = ProgramStore(tmp_path / "prog.json")
    t1 = FakeTransport()
    c1 = HeaterController(dict(CFG), transport_factory=lambda _a: t1, program_store=store)
    try:
        assert c1.connect("AA:BB:CC:DD:EE:FF", "Heater")["ok"] is True
        assert wait_for(lambda: c1.snapshot(0)["fresh"])
        assert c1.turbo(15)["ok"] is True
        n = len(t1.writes)
        c1.disconnect()
        assert build(4, 8) not in t1.writes[n:]       # timed turbo is NOT throttled down on disconnect
        saved = store.load()
        assert saved is not None
    finally:
        c1.shutdown()

    # Simulate 11 minutes passing on wall clock before reconnecting
    saved["saved_at_wall"] -= 11 * 60
    store._path.write_text(__import__("json").dumps(saved), encoding="utf-8")
    store._mem = None

    t2 = FakeTransport()
    c2 = HeaterController(dict(CFG), transport_factory=lambda _a: t2, program_store=store)
    try:
        assert c2.connect("AA:BB:CC:DD:EE:FF", "Heater")["ok"] is True
        assert wait_for(lambda: c2.snapshot(0)["fresh"])
        prog = c2.snapshot(0)["program"]
        assert prog["program"] == "turbo"
        assert 220 <= prog["remaining_s"] <= 250        # ~4 min left out of 15 min
    finally:
        c2.shutdown()


def test_disconnect_finishes_untimed_programmes_safely(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(0)                                         # "until changed": untimed -> still restores on disconnect
    n = len(t.writes)
    c.disconnect()
    assert build(4, 8) in t.writes[n:]                # back to the level it had before turbo


def test_run_time_and_fuel_in_snapshot(make_ctrl):
    c, t = _connected(make_ctrl)
    assert wait_for(lambda: (c.snapshot(0)["usage"] or {}).get("session_run_s", 0) > 0.5, 5)
    u = c.snapshot(0)["usage"]
    assert u["fuel_left_l"] < u["tank_l"]
    assert c.refill(None)["ok"] is True
    assert c.snapshot(0)["usage"]["fuel_pct"] >= 99.9


# ---- round-2 review fixes -------------------------------------------------------
from heater_app.protocols.aa import AAProtocol
from heater_app.protocols.abba import ABBAProtocol, build as abba_build
from heater_app.protocols.cbff import CBFFProtocol
from heater_app.protocols.neo import NeoProtocol, control as neo_control

AA55_OFF = bytes.fromhex("aa5500000000e8030108007e00c800190000")      # standby, level 8
ABBA_RUNNING_L7 = bytes.fromhex("abba11cc01000700010c002e02bc000104d2000000")


def _as_running(p, level=10):
    s = p.state
    s.power_on, s.phase, s.mode, s.set_level = True, "running", "level", level


def _as_off(p, level=5):
    s = p.state
    s.power_on, s.phase, s.mode, s.set_level = False, "standby", "level", level


def test_nothing_powers_on_after_a_stop_in_any_family():
    aa = AAProtocol(); _as_running(aa)
    assert HeaterController._frames_for(aa, [("level", 5), ("power", False)])[-1] == build(3, 0)
    assert aa.state.set_level == 10                         # building frames never changes real state

    cb = CBFFProtocol(); _as_running(cb)
    fr = HeaterController._frames_for(cb, [("level", 5), ("power", False)])
    assert fr[-1][6:10] == bytes([1, 0, 1, 5])              # stop frame carries the restored level
    assert not any(f[6:8] == b"\x01\x01" for f in fr[fr.index(fr[-1]):])

    neo = NeoProtocol(); _as_running(neo); neo.state.altitude = neo._set_alt = 100
    assert HeaterController._frames_for(neo, [("level", 5), ("power", False)])[-1] == neo_control(0x5C, 1, 20, 100)

    ab = ABBAProtocol(); ab.parse(ABBA_RUNNING_L7)
    fr = HeaterController._frames_for(ab, [("level", 5), ("power", False)])
    assert fr == [abba_build(0xBB, 0xA3)] * 2 + [abba_build(0xBB, 0xA1)]


def test_start_from_off_really_starts_at_full_power():
    cb = CBFFProtocol(); _as_off(cb)
    assert HeaterController._frames_for(cb, [("level", 10), ("power", True)])[-1][6:10] == bytes([1, 1, 1, 10])
    neo = NeoProtocol(); _as_off(neo); neo.state.altitude = neo._set_alt = 100
    assert HeaterController._frames_for(neo, [("level", 10), ("power", True)])[-1] == neo_control(0x5A, 1, 35, 100)


def test_failed_stop_now_is_retried_not_forgotten(make_ctrl):
    c, t = _connected(make_ctrl, burn_off_on_stop=True, burn_off_minutes=10)
    c.stop_heater()
    t.fail_writes = True
    assert c.cancel_program()["ok"] is False                 # 'Stop now' couldn't be sent...
    assert c.snapshot(0)["program"]["finishing"] == "stop"   # ...so the app keeps trying
    t.fail_writes = False
    assert wait_for(lambda: build(3, 0) in t.writes, 8)


def test_emergency_during_an_inflight_programme_call_stays_armed(make_ctrl):
    import threading
    c, t = _connected(make_ctrl)
    t.write_delay = 0.4
    results = []
    th = threading.Thread(target=lambda: results.append(c.turbo(15)))
    th.start()
    time.sleep(0.3)                                          # turbo frames still going out
    assert c.emergency_stop()["ok"] is True
    th.join(10)
    t.write_delay = 0.0
    assert c.snapshot(0)["program"]["emergency"] == "sending"
    assert c.turbo(15)["ok"] is False                         # still blocked
    n = t.writes.count(build(3, 0))
    assert wait_for(lambda: t.writes.count(build(3, 0)) > n, 4)   # heater still says running: re-sent


def test_setpoint_changes_refused_during_emergency(make_ctrl):
    c, t = _connected(make_ctrl)
    c.emergency_stop()
    assert "emergency" in c.set_level(3)["error"].lower()
    assert "emergency" in c.power(True)["error"].lower()


def test_sleep_with_the_link_down_keeps_the_programme(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(30)
    t.fail_connect = OSError("out of range")
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot(0)["link"] == "reconnecting")
    c.prepare_for_sleep()
    assert c.programs.active is not None and c.programs.active.kind == "turbo"


def test_failed_same_heater_reconnect_keeps_the_programme(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(30)
    t.fail_connect = OSError("busy")
    c.reconnect()
    assert wait_for(lambda: c.snapshot(0)["error"])
    assert c.programs.active is not None
    t.fail_connect = None
    assert c.reconnect() is True
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)
    assert c.snapshot(0)["program"]["program"] == "turbo"


def test_abba_emergency_while_a_stop_toggle_is_in_flight(make_ctrl):
    c, t = make_ctrl(SplitGattTransport())
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: (s := c.snapshot(0))["family"] == "ABBA" and s["fresh"] and s["link"] == "connected", 10)
    assert c.stop_heater()["ok"] is True
    assert c.emergency_stop()["ok"] is True                   # a stop is already on its way: no error


def test_failed_status_request_does_not_fail_the_command(make_ctrl):
    c, t = _connected(make_ctrl)
    t.fail_status = True
    assert c.set_level(3)["ok"] is True


def test_programme_start_is_latched_after_a_stop(make_ctrl):
    t = FakeTransport()
    t.sample = AA55_OFF
    c, _ = make_ctrl(t)
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)
    assert c.stop_heater()["ok"] is True
    res = c.turbo(15)                                         # the button right under Stop
    assert res["ok"] is False and "moment" in res["error"]
    assert build(3, 1) not in t.writes


def test_programmes_refused_while_emergency_is_sending(make_ctrl):
    c, t = _connected(make_ctrl)
    assert c.emergency_stop()["ok"] is True
    res = c.turbo(15)
    assert res["ok"] is False and "emergency" in res["error"].lower()


def test_emergency_while_link_is_down_is_queued_then_sent(make_ctrl):
    c, t = _connected(make_ctrl)
    t.fail_connect = OSError("out of range")
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot(0)["link"] == "reconnecting")
    res = c.emergency_stop()
    assert res["ok"] is True and res.get("queued") is True
    t.fail_connect = None
    assert wait_for(lambda: build(3, 0) in t.writes, 8)


def test_credential_reconnect_keeps_the_programme(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(30)
    assert c.reconnect() is True
    time.sleep(0.3)
    assert wait_for(lambda: c.snapshot(0)["fresh"] is True)
    assert c.snapshot(0)["program"]["program"] == "turbo"


def test_sleep_finishes_programmes_like_closing(make_ctrl):
    c, t = _connected(make_ctrl)
    c.turbo(30)
    n = len(t.writes)
    c.prepare_for_sleep()
    assert build(4, 8) in t.writes[n:]
    assert c.snapshot(0)["program"]["program"] is None


@pytest.mark.parametrize("volts,case,kept", [
    (0.0, 0, (None, None)), (0.0, -17.8, (None, None)), (6553.5, 90, (None, 90)), (12.6, 0, (12.6, 0)), (None, 90, (None, 90))])
def test_history_leaves_a_gap_where_the_heater_measured_nothing(make_ctrl, volts, case, kept):
    c, t = _connected(make_ctrl)
    p = c._proto
    def parse(data):
        p.state.voltage, p.state.case_temp = volts, case
        return True
    p.parse, c._last_hist = parse, 0
    c._handle_frame(b"\0")
    last = c.snapshot(0)["history"][-1]
    assert (last["voltage"], last["case"]) == kept


def test_demo_end_to_end():
    c = HeaterController(dict(CFG), transport_factory=lambda addr: SimTransport(time_scale=60))
    try:
        c.start_demo()
        assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
        assert c.snapshot(0)["demo"] is True
        assert c.snapshot(0)["family"] == "AA66-enc"
        assert c.power(True)["ok"]
        assert wait_for(lambda: (c.snapshot(0)["state"] or {}).get("phase") == "running", 8)
        assert c.set_temp(25)["ok"]
        assert wait_for(lambda: c.snapshot(0)["state"]["set_temp"] == 25)
        assert c.snapshot(0)["history"]
    finally:
        c.shutdown()


class SixLevelTransport(FakeTransport):
    """MVP1 reports everything together. FDIK sends the level separately."""
    def __init__(self, family):
        super().__init__()
        self.fdik = family == "FDIK"
        self.level = self.shown = 3
        self.presses = []
        self.withhold_level = False
        self.withhold_power = False
        self.drop_on_down = False
        self.drop_on_up = False
        self.change_mode = False
        self.off = False
        self.stops = 0

    async def connect(self, address, on_frame, on_disconnect):
        await super().connect(address, on_frame, on_disconnect)
        return {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}

    async def write(self, uuid, data):
        from test_fdik import report
        from test_hcalory import _status, build_hcalory
        self.writes.append(bytes(data))
        poll, up, down = (map(bytes.fromhex, ("aa5502cc00cd", "aa5503bb02bf", "aa5503bb03c0"))
                          if self.fdik else map(build_hcalory, (0, 3, 4)))
        if self.fail_connect:
            raise OSError("out of range")
        if data == (bytes.fromhex("aa5503bb01be") if self.fdik else build_hcalory(1)):
            self.off = not self.off if self.fdik else True
            self.stops += 1
        elif data in (up, down):
            self.presses.append(self.level)
            self.level = max(1, min(6, self.level + (1 if data == up else -1)))
            if (self.drop_on_down and data == down) or (self.drop_on_up and data == up):
                self.drop_on_down = self.drop_on_up = False
                self.shown = self.level
                self.fail_connect = OSError("out of range")
                self.on_disconnect()
        elif data == poll:
            later = asyncio.get_running_loop().call_later
            if self.fdik:
                if not self.withhold_power:
                    later(0.01, self.on_frame, report(0xBD, 0 if self.off else 1, 50, 12))
                if not self.withhold_level:
                    setting = (1, 21) if self.change_mode and self.presses else (0, self.shown)
                    later(0.02, self.on_frame, report(0xDD, *setting, 3))
            else:
                later(0.01, self.on_frame, _status(state=0 if self.off else 0x85, setting=self.shown))
            self.shown = self.level


@pytest.mark.parametrize("interrupt", ["mode", "emergency", "cancel"])
def test_automatic_ramp_interruption(make_ctrl, interrupt):
    c, t = make_ctrl(SixLevelTransport("FDIK"), {"burn_off_on_start": True})
    t.off = True
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: (c.snapshot()["state"] or {}).get("set_level") == 3, 12)
    t.change_mode = interrupt == "mode"
    time.sleep(2)
    t.off = False
    assert wait_for(lambda: t.presses == [3])
    if interrupt == "emergency":
        assert c.emergency_stop()["ok"]
        assert wait_for(lambda: t.off)
    elif interrupt == "cancel":
        result = c.cancel_program()
        assert result["ok"], (result, t.presses)
        assert wait_for(lambda: t.level == 3 and not c.programs.busy(), 18)
    else:
        assert wait_for(lambda: c.snapshot()["state"]["mode"] == "temperature")
    time.sleep(1.5)
    assert t.presses == ([3, 4] if interrupt == "cancel" else [3])
    assert t.stops == int(interrupt == "emergency")


@pytest.mark.parametrize("family", ["FDIK", "HCALORY"])
def test_six_level_programme_round_trip(make_ctrl, family):
    c, t = make_ctrl(SixLevelTransport(family))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == family and c.snapshot()["state"]["set_level"] == 3, 12)
    assert c.turbo(5)["ok"]
    assert t.level == 6
    assert c.cancel_program()["ok"]
    assert t.level == 3 and t.presses == [3, 4, 5, 6, 5, 4]


@pytest.mark.parametrize("family", ["FDIK", "HCALORY"])
def test_restore_reconnect_after_first_decrement(make_ctrl, family):
    c, t = make_ctrl(SixLevelTransport(family))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == family and c.snapshot()["state"]["set_level"] == 3, 12)
    assert c.turbo(5)["ok"]
    t.drop_on_down = True
    assert not c.cancel_program()["ok"]
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    assert t.level == 5 and t.presses == [3, 4, 5, 6]
    assert not c.connect("AA:BB:CC:DD:EE:01", "Other heater")["ok"]
    t.fail_connect = None
    assert wait_for(lambda: c.snapshot()["fresh"] and t.level == 3 and not c.programs.busy(), 25)
    assert t.presses == [3, 4, 5, 6, 5, 4]


@pytest.mark.parametrize("family", ["FDIK", "HCALORY"])
def test_shutdown_interrupted_on_first_increase(make_ctrl, family):
    c, t = make_ctrl(SixLevelTransport(family), {"burn_off_on_stop": True})
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == family and c.snapshot()["state"]["set_level"] == 3, 12)
    t.drop_on_up = True
    c.stop_heater()
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    assert t.presses == [3] and t.stops == 0
    t.fail_connect = None
    assert wait_for(lambda: t.off and not c.programs.busy(), 16)
    assert t.stops == 1 and t.presses == [3]


@pytest.mark.parametrize("panel_off", [True, False])
def test_fdik_reconnect_needs_new_power_report_before_toggle(make_ctrl, panel_off):
    c, t = make_ctrl(SixLevelTransport("FDIK"))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == "FDIK" and c.snapshot()["state"]["set_level"] == 3, 12)
    old_frame = t.on_frame
    t.fail_connect = OSError("gone")
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    assert c.emergency_stop()["queued"]
    t.off = panel_off
    t.withhold_power = True
    t.fail_connect = None
    assert wait_for(lambda: c.snapshot()["link"] == "connected")
    c._loop.call_soon_threadsafe(old_frame, bytes.fromhex("aa55bd01320cfb"))
    time.sleep(1.6)
    assert t.stops == 0 and t.off == panel_off and c.programs.emergency_active()
    t.withhold_power = False
    assert wait_for(lambda: not c.programs.emergency_active(), 10)
    assert t.stops == int(not panel_off) and t.off


def test_fdik_phase_alone_cannot_confirm_a_press(make_ctrl):
    c, t = make_ctrl(SixLevelTransport("FDIK"))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == "FDIK" and c.snapshot()["state"]["set_level"] == 3, 12)
    t.withhold_level = True
    assert not c.turbo(5)["ok"]
    assert t.presses == [3]


class SteppingAbba(FakeTransport):
    """A HeaterCC heater that takes one step at a time, shows it one reading late and stops at level 6."""

    def __init__(self, mode=0, value=4, top=6, on=1):
        super().__init__()
        self.mode, self.value, self.top, self.on = mode, value, top, on
        self.shown = (mode, value)
        self.freeze = False
        self.lose = 0                    # how many presses never reach the heater
        self.reported_before_press = []

    async def connect(self, address, on_frame, on_disconnect):
        await super().connect(address, on_frame, on_disconnect)
        return {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}

    async def write(self, uuid, data):
        self.writes.append(bytes(data))
        if data in (abba_build(0xBB, 0xA2), abba_build(0xBB, 0xA3)):
            self.reported_before_press.append(self.shown[1])
            if self.lose:
                self.lose -= 1
                return
        if data == abba_build(0xBB, 0xA2):
            self.value = min(self.top, self.value + 1)
        elif data == abba_build(0xBB, 0xA3):
            self.value = max(1, self.value - 1)
        elif data == abba_build(0xBB, 0xAC):
            self.mode, self.value = 0, 3                       # the heater picks its own level
        elif data == abba_build(0xCC, 0) and not self.silent:
            f = bytearray(ABBA_RUNNING_L7)
            f[4], f[5], f[6] = self.on, *self.shown
            if not self.freeze:
                self.shown = (self.mode, self.value)
            asyncio.get_running_loop().call_later(0.01, self.on_frame, bytes(f))

    def steps(self):
        return [d[4] for d in self.writes if d[3] == 0xBB]


@pytest.mark.parametrize("same_address", [True, False])
def test_saved_restore_matches_address_not_display_name(tmp_path, same_address):
    from heater_app.program_store import ProgramStore
    from heater_app.programs import ProgramEngine
    from heater_app.protocols.base import HeaterState

    path = tmp_path / "programme.json"
    address = "AA:BB:CC:DD:EE:FF"
    engine = ProgramEngine(lambda: CFG)
    state = HeaterState(power_on=True, phase="running", mode="level", set_level=8)
    engine.start_turbo(state, time.monotonic(), 5)
    state.set_level = 10
    engine.cancel(state, time.monotonic())
    ProgramStore(path).save(address, "Test heater", engine.save_state())
    t = SteppingAbba(value=10, top=10)
    c = HeaterController(dict(CFG), transport_factory=lambda _: t, program_store=ProgramStore(path))
    try:
        if not same_address:
            assert not c.connect("AA:BB:CC:DD:EE:01", "Test heater")["ok"]
            assert ProgramStore(path).load()["address"] == address and not t.writes
        assert c.connect(address, "Test heater")["ok"]
        assert wait_for(lambda: c.snapshot()["fresh"], 10)
        assert wait_for(lambda: t.value == 8 and not c.programs.busy(), 12)
        assert t.steps() == [0xA3, 0xA3]
    finally:
        c.shutdown()


def _abba(make_ctrl, **kw):
    c, t = make_ctrl(SteppingAbba(**kw))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: (s := c.snapshot(0))["family"] == "ABBA" and s["fresh"] and s["link"] == "connected", 10)
    return c, t


@pytest.mark.parametrize("method", ["turbo", "burn_off_now"])
def test_programme_gives_up_when_the_reading_never_moves(make_ctrl, method, monkeypatch):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.5)
    c, t = _abba(make_ctrl, value=7, top=10)
    t.freeze = True
    result = getattr(c, method)(5)
    assert t.steps() == [0xA2, 0xA2]                 # one more try, in case the first was lost
    assert not result["ok"]
    assert c.programs.active is None


def test_programme_waits_for_missing_reply_without_repeating(make_ctrl, monkeypatch):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 0.8)
    c, t = _abba(make_ctrl, value=7, top=10)
    t.silent = True
    assert not c.turbo(5)["ok"]
    assert t.steps() == [0xA2]
    assert c.programs.active is None


def test_programme_waits_then_stops_if_shutdown_burn_stalls(make_ctrl, monkeypatch):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.5)
    c, t = _abba(make_ctrl, value=7, top=10)
    c.config["burn_off_on_stop"] = True
    t.freeze = True
    assert c.stop_heater()["ok"]
    assert t.steps() == [0xA2, 0xA2, 0xA1]
    assert c.programs.active is None


def test_delayed_restore_reports_first_step_only_at_retry(make_ctrl):
    c, t = _abba(make_ctrl, value=9, top=10)
    assert c.turbo(5)["ok"]
    t.freeze = True
    write = t.write

    async def delayed(uuid, data):
        if data == abba_build(0xBB, 0xA3) and t.steps().count(0xA3) == 1:
            t.shown = (t.mode, t.value)
            t.freeze = False
        await write(uuid, data)

    t.write = delayed
    result = c.cancel_program()
    assert result["ok"]
    assert t.value == 9, (t.steps(), t.value)


def test_two_lost_presses_can_recover_after_higher_reading(make_ctrl):
    c, t = _abba(make_ctrl, value=5, top=10)
    t.lose = 2
    assert not c.turbo(5)["ok"]
    assert c.snapshot()["caps"]["level_range"][1] == 5
    t.value = 6
    assert wait_for(lambda: c.snapshot()["caps"]["level_range"][1] == 10, 5)


def test_programme_restore_waits_for_readings_then_finishes(make_ctrl, monkeypatch):
    import heater_app.controller as controller
    import heater_app.programs as programs
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.0)
    monkeypatch.setattr(programs, "FINISH_RETRY_S", 1.0)
    c, t = _abba(make_ctrl, value=8, top=10)
    assert c.turbo(5)["ok"]
    t.silent = True
    assert not c.cancel_program()["ok"]
    time.sleep(1.5)
    assert t.steps() == [0xA2, 0xA2, 0xA3]           # no reading, no second press
    t.silent = False
    assert wait_for(lambda: c.programs._finishing is None, 8)
    assert t.value == 8


def test_programme_on_a_heater_with_fewer_levels_runs_and_restores(make_ctrl, monkeypatch):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.5)
    c, t = _abba(make_ctrl, value=5, top=8)
    assert c.turbo(5)["ok"]
    assert t.value == 8 and c.programs.active.kind == "turbo"
    assert tuple(c.snapshot(0)["caps"]["level_range"]) == (1, 8)
    assert c.cancel_program()["ok"]
    assert t.value == 5
    before = len(t.steps())
    assert c.turbo(5)["ok"]                          # the limit is known now
    assert t.steps()[before:] == [0xA2] * 3


def test_programme_from_the_highest_level_works_once_the_limit_is_known(make_ctrl, monkeypatch):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.5)
    c, t = _abba(make_ctrl, value=8, top=8)
    assert "may be its highest" in c.turbo(5)["error"]
    assert c.turbo(5)["ok"]


@pytest.mark.parametrize("lost_on", ["way up", "way back"])
def test_programme_survives_a_lost_press(make_ctrl, monkeypatch, lost_on):
    import heater_app.controller as controller
    monkeypatch.setattr(controller, "STEP_CONFIRM_S", 1.5)
    c, t = _abba(make_ctrl, value=8, top=10)
    t.lose = int(lost_on == "way up")
    assert c.turbo(5)["ok"]
    assert t.value == 10
    t.lose = int(lost_on == "way back")
    assert c.cancel_program()["ok"]
    assert t.value == 8


def test_programme_confirms_each_step_and_restores(make_ctrl):
    c, t = _abba(make_ctrl, value=7, top=10)
    assert c.turbo(5)["ok"]
    assert c.snapshot(0)["state"]["set_level"] == 10
    assert c.cancel_program()["ok"]
    assert c.snapshot(0)["state"]["set_level"] == 7
    assert t.reported_before_press == [7, 8, 9, 10, 9, 8]


def test_stop_interrupts_unconfirmed_programme_step(make_ctrl):
    import threading
    c, t = _abba(make_ctrl, value=7, top=10)
    t.freeze = True
    worker = threading.Thread(target=c.turbo, args=(5,))
    worker.start()
    assert wait_for(lambda: t.steps() == [0xA2])
    assert c.stop_heater(skip_burn_off=True)["ok"]
    worker.join(3)
    assert not worker.is_alive()
    assert t.steps() == [0xA2, 0xA1]


def test_levels_are_stepped_one_at_a_time_and_confirmed(make_ctrl):
    c, t = _abba(make_ctrl)
    assert c.set_level(6)["ok"]
    assert t.steps() == [0xA2, 0xA2] and t.value == 6


def test_a_level_after_a_mode_change_starts_from_the_heaters_own_level(make_ctrl):
    c, t = _abba(make_ctrl, mode=1, value=22)
    assert c.set_level(2)["ok"]
    assert t.steps() == [0xAC, 0xA3] and t.value == 2


def test_stepping_stops_at_the_heaters_highest_level(make_ctrl):
    c, t = _abba(make_ctrl, value=5)
    r = c.set_level(9)
    assert not r["ok"] and "level 6" in r["error"]
    assert t.steps() == [0xA2, 0xA2]
    assert list(c.snapshot(0)["caps"]["level_range"]) == [1, 6]


def test_no_step_while_the_heater_is_off(make_ctrl):
    c, t = _abba(make_ctrl, value=0, on=0)
    r = c.set_level(3)
    assert not r["ok"] and "Start" in r["error"]
    assert t.steps() == []


def test_a_new_command_replaces_a_level_still_being_stepped(make_ctrl):
    import threading
    c, t = _abba(make_ctrl, value=1, top=10)
    th = threading.Thread(target=c.set_level, args=(10,))
    th.start()
    assert wait_for(lambda: t.value >= 3)
    assert c.set_level(2)["ok"]
    th.join(10)
    assert t.value == 2 and max(t.steps()) == 0xA3


def _clock_writes(t):
    return [w for w in t.writes if len(w) == 8 and w[4] == 10]


def test_auto_sync_sets_the_clock_once_per_connection(make_ctrl):
    c, t = make_ctrl(cfg={"auto_sync_clock": True})
    t.sample = ENC66_SAMPLE              # older heaters have no clock to set
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: len(_clock_writes(t)) == 1)
    lt = time.localtime()
    sent = _clock_writes(t)[0]
    assert (lt.tm_hour * 60 + lt.tm_min - (sent[5] | sent[6] << 8)) % 1440 <= 1      # this PC's time
    seq = c._status_seq
    assert wait_for(lambda: c._status_seq > seq + 5)
    assert len(_clock_writes(t)) == 1
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: len(_clock_writes(t)) == 2)                              # and after a reconnect
    assert build(3, 1) not in t.writes and build(3, 0) not in t.writes


def test_auto_sync_can_be_off_and_starts_when_switched_on(make_ctrl):
    c, t = make_ctrl(cfg={"auto_sync_clock": False})
    t.sample = ENC66_SAMPLE              # older heaters have no clock to set
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c._status_seq > 5)
    assert _clock_writes(t) == []
    c.config["auto_sync_clock"] = True
    assert wait_for(lambda: len(_clock_writes(t)) == 1)


def test_auto_sync_waits_for_an_emergency_stop(make_ctrl):
    c, t = make_ctrl()
    t.sample = ENC66_SAMPLE              # older heaters have no clock to set
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"])
    assert c.emergency_stop()["ok"]                       # the sample keeps saying "running": still stopping
    c.config["auto_sync_clock"] = True
    seq = c._status_seq
    assert wait_for(lambda: c._status_seq > seq + 3)
    assert c.programs.emergency_active() and _clock_writes(t) == []


def test_a_failed_auto_sync_is_only_logged(make_ctrl):
    c, t = make_ctrl()
    t.sample = ENC66_SAMPLE              # older heaters have no clock to set
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"])
    real = t.write

    async def write(uuid, data):
        if bytes(data)[4] == 10:
            raise OSError("write failed")
        await real(uuid, data)
    t.write = write
    c.config["auto_sync_clock"] = True
    assert wait_for(lambda: any("clock" in e["note"].lower() and e["dir"] == "error" for e in c.snapshot(0)["log"]))
    snap = c.snapshot(0)
    assert snap["link"] == "connected" and not snap["error"]


def test_auto_sync_repeats_every_hour(make_ctrl, monkeypatch):
    monkeypatch.setattr("heater_app.controller.CLOCK_SYNC_EVERY_S", 0.3)
    c, t = make_ctrl(cfg={"auto_sync_clock": True})
    t.sample = ENC66_SAMPLE              # older heaters have no clock to set
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: len(_clock_writes(t)) >= 3)


def test_a_clock_sync_is_remembered_for_the_next_connection(tmp_path):
    import json
    from test_aa import _clock_frame
    path = tmp_path / "usage.json"

    def ctrl(sample):
        t = FakeTransport()
        t.sample = sample
        return HeaterController(dict(CFG), transport_factory=lambda addr: t, usage_path=path), t

    c, t = ctrl(_clock_frame(600))
    try:
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: c.snapshot(0)["fresh"])
        assert c.set_setting("sync_clock", 0)["ok"]
        p = c._proto                                     # the time that was sent: the minute may have turned since
        t.sample = _clock_frame((p.clock_set or p._clock_sent)[0])
        assert wait_for(lambda: "clock_set" in json.loads(path.read_text())["AA:BB:CC:DD:EE:FF"])
    finally:
        c.shutdown()
    data = json.loads(path.read_text())
    minutes = data["AA:BB:CC:DD:EE:FF"]["clock_set"][0]
    data["AA:BB:CC:DD:EE:FF"]["clock_set"] = [minutes, time.time() - 7210]      # two hours pass
    path.write_text(json.dumps(data))
    c, t = ctrl(_clock_frame(minutes))
    try:
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: c.snapshot(0)["fresh"])
        later = (minutes + 120) % 1440
        assert c.snapshot(0)["state"]["info"]["Heater clock (est.)"] == f"{later // 60:02d}:{later % 60:02d}"
    finally:
        c.shutdown()


def test_timers_are_sent_through_the_controller(make_ctrl):
    from heater_app.protocols.base import Timer
    c, t = _connected(make_ctrl)
    items = [{"enabled": True, "on": 390, "off": 465}]
    res = c.set_timers(items)
    assert not res["ok"] and "not supported" in res["error"].lower()
    sent = []
    c._proto.cmd_timers = lambda wanted: sent.append(wanted) or []
    assert c.set_timers(items) == {"ok": True} and sent == [items]
    for bad in (None, "x", [1], [{"on": 1, "surprise": 2}], [{"on": "x"}], [{"on": None}]):
        res = c.set_timers(bad)
        assert not res["ok"] and "timer" in res["error"].lower()
    assert len(sent) == 1
    c._proto.state.timers = [Timer(True, 3, 390, 465)]
    assert c.snapshot(0)["state"]["timers"][0]["days"] == 3


def test_an_older_heater_is_never_sent_a_clock(make_ctrl):
    c, t = make_ctrl(cfg={"auto_sync_clock": True})
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c._status_seq > 3)
    assert not [w for w in t.writes if w[4] == 10]
    assert "not supported" in c.set_setting("sync_clock", 0)["error"]


def test_heating_time_survives_disconnecting_and_connecting_again(tmp_path):
    path = tmp_path / "usage.json"
    c = HeaterController(dict(CFG), transport_factory=lambda addr: FakeTransport(), usage_path=path)

    def seen():
        return (c.snapshot(0)["usage"] or {}).get("session_run_s", 0)
    try:
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: seen() > 1.0, 8)
        c.disconnect()
        saved = json.loads(path.read_text())["AA:BB:CC:DD:EE:FF"]["burn"]["run_s"]
        assert saved > 1.0                             # saved on leaving, not only every 30 s
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: c.snapshot(0)["fresh"])
        assert seen() >= saved
    finally:
        c.shutdown()


def test_the_log_says_who_closed_the_connection(make_ctrl):
    c, t = _connected(make_ctrl)
    c.disconnect()
    assert any(e["note"] == "Disconnected: you pressed Disconnect" for e in c.snapshot(0)["log"])
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot(0)["fresh"])
    c.shutdown()
    assert any(e["note"] == "Disconnected: the app closed" for e in c.snapshot(0)["log"])


class Refusing(SixLevelTransport):
    """An FDIK heater whose link refuses the first presses of its one start/stop button."""
    def __init__(self, refuse):
        super().__init__("FDIK")
        self.refuse, self.tried = refuse, 0

    async def write(self, uuid, data):
        if bytes(data) == bytes.fromhex("aa5503bb01be"):
            self.tried += 1
            if self.tried <= self.refuse:
                raise OSError("could not be started")
        await super().write(uuid, data)


@pytest.mark.parametrize("refuse", [3, 99])
def test_a_one_button_heater_gets_five_real_presses_of_an_emergency_stop(make_ctrl, monkeypatch, refuse):
    """A press must wait for the last one; that waiting used to use up the tries, and the heater stayed on."""
    monkeypatch.setattr("heater_app.protocols.abba.ToggleProtocol.TOGGLE_CONFIRM_S", 0.6)
    monkeypatch.setattr("heater_app.programs.EMERGENCY_RETRY_S", 0.1)
    monkeypatch.setattr("heater_app.programs.EMERGENCY_WATCH_S", 0.3)
    c, t = make_ctrl(Refusing(refuse))
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["family"] == "FDIK" and c.snapshot()["state"]["set_level"] == 3, 12)
    c.emergency_stop()
    assert wait_for(lambda: c.snapshot()["program"]["emergency"] in ("confirmed", "failed"), 8)
    assert (c.snapshot()["program"]["emergency"], t.off, t.tried) == (("confirmed", True, 4) if refuse == 3 else ("failed", False, 5))


def test_a_subscription_that_never_answers_does_not_hang_the_app(make_ctrl, monkeypatch):
    monkeypatch.setattr("heater_app.controller.NOTIFY_TIMEOUT_S", 0.3, raising=False)

    class Stuck(FakeTransport):
        stuck = 0

        async def start_notify(self, uuid):
            if self.stuck:
                self.stuck -= 1
                await asyncio.Event().wait()

    c, t = make_ctrl(Stuck())
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["fresh"])
    t.stuck = 1
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    assert wait_for(lambda: c.snapshot()["link"] == "connected" and c.snapshot()["fresh"], 4)
    c.disconnect()
    assert wait_for(lambda: c.snapshot()["link"] == "idle")
    t.stuck = 1
    c.connect("AA:BB:CC:DD:EE:FF")
    assert wait_for(lambda: c.snapshot()["link"] == "connected" and c.snapshot()["fresh"], 20)   # the other types are tried first
