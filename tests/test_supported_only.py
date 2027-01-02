"""Only what the connected heater supports is offered, and PIN changes and resets are checked, not assumed."""
import asyncio
import struct
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.protocols.aa import SETTING_CMDS, AAProtocol, build, xor_password
from heater_app.protocols.base import uuid16
from heater_app.protocols.cbff import CBFFProtocol, build_feaa

H = bytes.fromhex
PLAIN66 = H("aa660101000364000218008900690017000000 8b".replace(" ", ""))      # captured: a 2 kW heater without encryption
ENC66 = H("da077272776c726471787673f56faa6415617077f56e386470617073766e8d6470a97373136f726470617373776f7264")
OFF66 = H("da077273776f726471787673f56faa6415617077f56e386470617073766e8d6470a97373136f726470617373776f7264")
IDLE = H("feaa00002f00800001000100000000000000130001e40c7f00000000006e010000000000ffff0a020201000094816d")


def keys(p):
    return [s.key for s in p.capabilities().settings]


def enc(**at):
    f = bytearray(xor_password(ENC66))
    for k, v in at.items():
        f[int(k[1:])] = v
    p = AAProtocol()
    assert p.parse(xor_password(bytes(f)))
    return p


def v21(**at):
    f = bytearray(IDLE)
    for k, v in at.items():
        f[int(k[1:])] = v
    f[-1] = sum(f[:-1]) & 0xFF
    p = CBFFProtocol()
    assert p.parse(bytes(f))
    p.take_pending()
    return p


# -- AirHeaterBLE ------------------------------------------------------------
def test_an_unencrypted_heater_offers_no_settings_timer_or_clock():
    # these heaters answer every command but report no settings, and their own app offers none
    p = AAProtocol()
    assert p.parse(PLAIN66)
    assert keys(p) == [] and p.capabilities().modes == ["level", "temperature"]
    assert (p.state.set_temp, p.state.cabin_temp, p.state.voltage, p.state.altitude) == (24, 23, 13.7, 100)
    assert p.capabilities().fan_opt_in is False


def test_gear_compensation_is_not_offered():
    assert "gear_comp" not in keys(enc(b15=241))                  # switched off in the maker's own app


def test_auto_start_stop_is_offered_with_the_thermostat_only():
    assert "auto_start_stop" not in keys(enc(b8=1, b31=0))
    assert "auto_start_stop" in keys(enc(b8=2, b31=0))
    assert "auto_start_stop" not in keys(enc(b8=2, b31=255))
    assert "auto_start_stop" not in keys(v21(b11=1, b42=0)) and "auto_start_stop" in keys(v21(b11=2, b42=0))


def test_fan_only_can_be_tried_only_where_it_makes_sense():
    assert enc(b44=0).capabilities().fan_opt_in is True
    assert enc(b44=3).capabilities().fan_opt_in is False          # it has fan only already


# -- Sunster V2.1 ------------------------------------------------------------
def test_v21_wifi_is_not_offered_over_bluetooth():
    assert "wifi" not in keys(v21())


def test_v21_offers_only_the_modes_the_heater_lists():
    p = v21()
    r = bytearray(29)
    r[:4], r[4] = H("feaa0000"), 30
    r[6], r[7], r[26] = 0x80, 0x03, 0x80 | 0b0110
    p.parse(bytes(r) + bytes((sum(r) & 0xFF,)))
    assert p.capabilities().modes == ["temperature", "ventilation"]


def test_v21_remote_control_uses_the_older_command():
    assert "rf433" not in keys(v21(b37=1))
    p = v21(b37=20)
    assert "rf433" in keys(p) and "pump_type" not in keys(p) and p.state.settings["rf433"] == 0
    assert p.cmd_setting("rf433", 1) == [build(17, 21, 1234)]


def test_v21_keeps_a_smart_timer():
    p = v21()
    slot = bytes((1, 127, 6, 0, 30, 0, 6, 21))
    p.parse(build_feaa(0x82, 0x00, bytes((2,)) + slot * 2))
    assert p.state.timers[0].mode == "smart" and p.capabilities().timers.modes.count("smart") == 1
    q = v21()
    q.parse(build_feaa(0x82, 0x00, bytes((2,)) + bytes((1, 127, 6, 0, 30, 0, 1, 5)) * 2))
    assert "smart" not in q.capabilities().timers.modes


# -- the controller ----------------------------------------------------------
class Fake:
    """An AirHeaterBLE or V2.1 heater with a PIN that can only be changed in pairing mode."""
    then = None                      # answers left once it has taken a new PIN

    def __init__(self, v21=False, mode_mask=None, max_code=0):
        self.mode_mask, self.max_code = mode_mask, max_code
        self.status = IDLE
        self.withdraw_level = False
        self.v21, self.pin, self.pairing, self.writes, self.reset = v21, 1234, False, [], False
        self.sample, self.answers = OFF66, None      # answers: how many more it gives; None: no limit

    async def scan(self, timeout=5.0):
        return []

    async def connect(self, address, on_frame, on_disconnect):
        self.on_frame = on_frame
        return {uuid16(0xFFE1): {"write", "notify"}}

    async def start_notify(self, uuid):
        pass

    async def disconnect(self):
        pass

    def _say(self, frame):
        if self.answers is not None:
            self.answers -= 1
            if self.answers < 0:
                return
        asyncio.get_running_loop().call_later(0.01, self.on_frame, frame)

    async def write(self, uuid, data):
        d = bytes(data)
        self.writes.append(d)
        if self.v21:
            if d[:2] != b"\xfe\xaa":
                return
            if d[6:8] == b"\x06\x00":
                pin = d[8] + 100 * d[9]
                if self.pairing:
                    self.pin, self.pairing, self.answers = pin, False, self.then
                self._say(build_feaa(0x86, 0x00, bytes((int(pin == self.pin),))))
            elif d[6:8] == b"\x00\x00":
                self._say(self.status)
            elif d[6:8] == b"\x00\x03" and self.mode_mask is not None:
                details = bytearray(21)
                details[19] = self.max_code
                details[18] = 0x80 | self.mode_mask
                self._say(build_feaa(0x80, 0x03, bytes(details)))
            elif self.withdraw_level and d[6:8] == bytes((1, 0)):
                self.withdraw_level = False
                details = bytearray(21)
                details[18] = 0x82
                self._say(build_feaa(0x80, 3, bytes(details)))
            elif d[6:8] == b"\x03\x03":
                self.pin, self.reset = 1234, True
        elif d[:2] == b"\xaa\x55":
            pin = d[2] * 100 + d[3]
            if self.pairing:
                self.pin, self.pairing, self.answers = pin, False, self.then
            if pin == self.pin:
                self._say(self.sample)


def wait_for(cond, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def connected():
    made = []

    def make(cfg=None, **kw):
        t = Fake(**kw)
        c = HeaterController(dict({"pin": 1234, "poll_interval_s": 0.25}, **(cfg or {})), transport_factory=lambda a: t)
        made.append(c)
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: c.snapshot(0)["link"] == "connected")
        return c, t
    yield make
    for c in made:
        c.shutdown()


@pytest.mark.parametrize("action", ["turbo", "burn_off_now"])
def test_v21_no_manual_heat_refuses_programme_without_writes(connected, action):
    c, t = connected(v21=True, mode_mask=0b0110)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["temperature", "ventilation"])
    assert c.snapshot(0)["fresh"]
    before = len(t.writes)
    result = getattr(c, action)(5)
    # Only count run commands. Polling and clock sync may run concurrently.
    commands = [d[7] for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]
    assert (result["ok"], commands, c.programs.busy()) == (False, [], False)


@pytest.mark.parametrize("code,maximum", [(1, 4), (2, 5), (0, 10)])
def test_manual_programmes_use_supported_level_maximum(connected, code, maximum):
    c, t = connected(v21=True, mode_mask=1, max_code=code)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["level"])
    before = len(t.writes)
    assert c.turbo(5)["ok"]
    runs = [d for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]
    assert [(d[7], d[8], d[9]) for d in runs] == [(0, 1, maximum), (1, 1, maximum)]
    assert c.programs.busy()


def test_late_v21_details_enable_only_a_new_request(connected):
    c, t = connected(v21=True)
    assert wait_for(lambda: c.snapshot()["fresh"])
    before = len(t.writes)
    assert not c.snapshot()["programmes_supported"]
    assert not c.turbo(5)["ok"]
    details = bytearray(21)
    details[18:20] = bytes((0x81, 1))
    c._loop.call_soon_threadsafe(t.on_frame, build_feaa(0x80, 3, bytes(details)))
    assert wait_for(lambda: c.snapshot()["programmes_supported"])
    assert not any(d[:2] == b"\xfe\xaa" and d[6] == 1 for d in t.writes[before:])
    assert c.turbo(5)["ok"]
    runs = [d for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]
    assert [(d[7], d[9]) for d in runs] == [(0, 4), (1, 4)]


def test_programme_rechecks_support_before_power_on(connected):
    c, t = connected(v21=True, mode_mask=1)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["level"])
    t.withdraw_level = True
    before = len(t.writes)
    result = c.turbo(5)
    assert not result["ok"]
    assert [d[7] for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1] == [0]


def test_emergency_after_level_cancels_pending_power_on(connected):
    from concurrent.futures import ThreadPoolExecutor
    c, t = connected(v21=True, mode_mask=1)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["level"])
    before = len(t.writes)

    def powers():
        return [d[7] for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]

    with ThreadPoolExecutor(max_workers=1) as pool:
        start = pool.submit(c.turbo, 5)
        assert wait_for(lambda: bool(powers()))
        assert powers() == [0]
        assert c.emergency_stop()["ok"]
        assert not start.result(timeout=5)["ok"]
    time.sleep(0.6)
    assert len(powers()) >= 2 and all(power == 0 for power in powers())


def test_manual_refusal_preserves_existing_programme(connected):
    c, t = connected(v21=True, mode_mask=1)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["level"])
    assert c.turbo(5)["ok"]
    before = c.programs.save_state()
    details = bytearray(21)
    details[18] = 0x82
    c._loop.call_soon_threadsafe(t.on_frame, build_feaa(0x80, 3, bytes(details)))
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["temperature"])
    assert not c.burn_off_now(5)["ok"]
    assert c.programs.save_state() == before


@pytest.mark.parametrize("after_send", [False, True])
def test_auto_burn_rechecks_mask(connected, after_send):
    c, t = connected({"burn_off_on_start": True}, v21=True, mode_mask=1)
    assert wait_for(lambda: c.snapshot()["programmes_supported"])
    before = len(t.writes)
    running = bytearray(IDLE)
    running[10:13] = bytes((2, 1, 3))
    running[-1] = sum(running[:-1]) & 255
    details = bytearray(21)
    details[18] = 0x82
    t.status = bytes(running)

    def powers():
        return [d[7] for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]

    def reports():
        if not after_send:
            t.on_frame(t.status)
        t.on_frame(build_feaa(0x80, 3, bytes(details)))

    if after_send:
        c._loop.call_soon_threadsafe(t.on_frame, t.status)
        assert wait_for(lambda: powers() == [1])
    c._loop.call_soon_threadsafe(reports)
    assert wait_for(lambda: c.snapshot()["state"]["phase"] == "running" and not c.snapshot()["programmes_supported"])
    time.sleep(0.6)
    assert powers() == ([1] if after_send else [])
    assert c.programs.busy() == after_send
    assert c.stop_heater(True)["ok"]
    assert powers() == ([1, 0] if after_send else [0])


def test_v21_automatic_burns_never_replace_stop_on_restricted_heater(connected):
    c, t = connected({"burn_off_on_start": True, "burn_off_on_stop": True}, v21=True, mode_mask=6)
    assert wait_for(lambda: c.snapshot(0)["caps"]["modes"] == ["temperature", "ventilation"])
    running = bytearray(IDLE)
    running[10:13] = bytes((2, 2, 21))
    running[-1] = sum(running[:-1]) & 255
    before = len(t.writes)
    t.status = bytes(running)
    assert wait_for(lambda: c.snapshot(0)["state"]["phase"] == "running")
    assert not c.programs.busy()
    assert c.stop_heater()["ok"]
    runs = [d for d in t.writes[before:] if d[:2] == b"\xfe\xaa" and d[6] == 1]
    assert [d[7] for d in runs] == [0]


@pytest.mark.parametrize("family", [False, True])
def test_the_pin_changes_only_when_the_heater_takes_it(connected, family):
    c, t = connected(v21=family)
    assert c.snapshot(0)["caps"]["pin_change"]
    res = c.change_pin("4321")
    assert res["ok"] is False and "pairing" in res["error"] and c._proto.pin == 1234
    assert wait_for(lambda: c.snapshot(0)["fresh"]) and not c.snapshot(0)["error"]       # still talking with the old one
    t.pairing = True
    assert c.change_pin("4321") == {"ok": True, "pin": 4321}
    assert t.pin == 4321 and c._proto.pin == 4321
    n = c._status_seq
    assert wait_for(lambda: c._status_seq > n + 2)                                        # and polling goes on with it


@pytest.mark.parametrize("family", [False, True])
def test_a_new_pin_the_heater_answered_to_is_kept_when_the_next_answer_is_lost(connected, family):
    c, t = connected(v21=family)
    t.pairing, t.then = True, 1
    res = c.change_pin("4321")
    assert res["ok"] is False and res["pin"] == 4321 and "stopped answering" in res["error"]
    assert c._proto.pin == 4321                      # a stop would go out with the PIN the heater now has


def test_the_pin_is_not_changed_or_reset_while_the_heater_is_on(connected):
    c, t = connected()
    t.sample = ENC66
    assert wait_for(lambda: c.snapshot(0)["state"]["power_on"])
    t.pairing = True
    n = len(t.writes)
    for res in (c.change_pin("4321"), c.factory_reset()):
        assert res["ok"] is False
    assert "Stop the heater first" in c.change_pin("4321")["error"]
    assert all(w[2:4] == bytes((12, 34)) for w in t.writes[n:])


def test_the_pin_the_heater_has_is_saved_even_if_the_change_failed():
    from heater_app.api import Api

    class C:
        def change_pin(self, new):
            return {"ok": False, "pin": 4321, "error": "x"}
    api, saved = Api.__new__(Api), []
    api._c, api._cfg, api._save = C(), {"pin": 1234}, lambda cfg: saved.append(cfg["pin"])
    assert api.change_pin("4321")["ok"] is False and saved == [4321]


@pytest.mark.parametrize("bad", ["12", "abcd", "", None, "12345", "١٢٣٤"])
def test_a_bad_pin_is_never_sent(connected, bad):
    c, t = connected()
    n = len([w for w in t.writes if w[2:4] != bytes((12, 34))])
    assert c.change_pin(bad)["ok"] is False
    assert len([w for w in t.writes if w[2:4] != bytes((12, 34))]) == n


def test_factory_reset_goes_back_to_the_factory_pin(connected):
    c, t = connected(cfg={"pin": 4321}, v21=True)
    t.pin = 4321
    c._proto.pin = 4321
    assert c.snapshot(0)["caps"]["factory_reset"] is True
    assert c.factory_reset() == {"ok": True, "pin": 1234}
    assert t.reset and build_feaa(3, 3) in t.writes and c._proto.pin == 1234


def test_other_heaters_have_no_factory_reset(connected):
    c, t = connected()
    assert c.snapshot(0)["caps"]["factory_reset"] is False and c.factory_reset()["ok"] is False


# -- units: only what this app shows ------------------------------------------
def test_the_unit_choice_changes_what_is_shown_and_sends_nothing(connected):
    c, t = connected()
    assert c.snapshot(0)["shown"] == {"temp_unit": "C", "step_unit": "C", "altitude": 0, "altitude_unit": "m", "volume_unit": "L"}
    seq, state = c.snapshot(0)["seq"], c.snapshot(0)["state"]["temp_unit"]
    c.config["units"] = "us"
    s = c.snapshot(seq)
    assert not s.get("unchanged")                                        # the screen hears about it at once
    assert s["shown"] == {"temp_unit": "F", "step_unit": "C", "altitude": 0, "altitude_unit": "ft", "volume_unit": "gal_us"}
    time.sleep(0.6)                                                      # two more polls
    assert c.snapshot(0)["state"]["temp_unit"] == state
    assert not {w[4] for w in t.writes if w[:2] == b"\xaa\x55"} & {SETTING_CMDS["temp_unit"], SETTING_CMDS["altitude_unit"]}


def test_shown_values():
    from heater_app.units import shown
    p = AAProtocol()
    p.parse(PLAIN66)
    assert shown(p, {}) == {"temp_unit": "C", "step_unit": "C", "altitude": 100, "altitude_unit": "m", "volume_unit": "L"}
    assert shown(p, {"units": "imperial"}) == {"temp_unit": "F", "step_unit": "C", "altitude": 328, "altitude_unit": "ft",
                                               "volume_unit": "gal_uk"}
    q = enc(b27=0xF1)                                                    # set to °F at the heater
    assert shown(q, {})["temp_unit"] == "F"                              # "same as the heater"
    assert shown(q, {"units": "metric"})["temp_unit"] == "C" and shown(q, {"units": "metric"})["step_unit"] == "F"
    # with no heater connected the history keeps the chosen unit
    assert shown(None, {"units": "us"}) == {"temp_unit": "F", "step_unit": "C", "altitude": None, "altitude_unit": "ft", "volume_unit": "gal_us"}


def test_settings_carry_their_unit_apart_from_the_label():
    from heater_app.protocols.demo import SETTINGS
    p = v21()
    specs = {s.key: s for s in p.capabilities().settings + SETTINGS}
    assert specs["temp_offset"].unit == "C" and specs["startup_temp_diff"].unit == "C" and specs["altitude_correction"].unit == "m"
    for s in specs.values():
        assert not any(x in s.label + s.help for x in ("°C", "°F", "(m)", "(ft)")), s


# -- HeatGenie: what its own app hides in each state -------------------------
from heater_app.protocols.heatgenie import HeatGenieProtocol, heatgenie_crc16      # noqa: E402

REAL_HG = H("aa09ff06000000f2332572002003d2001c08210000008b0bf87ff87f00000440b1145942000000000510000000000000af0c6409")


def hg(state=5, mode=1, fitted=True, on=False, fault=0):
    f = bytearray(REAL_HG)
    f[8], f[9] = state, mode << 5 | on << 7
    f[28:30] = fault.to_bytes(2, "little")
    f[38], f[39] = 165 if fitted else 0, 5
    f[48:50] = heatgenie_crc16(bytes(f[8:48])).to_bytes(2, "big")
    f[-2:] = heatgenie_crc16(bytes(f[:-2])).to_bytes(2, "big")
    p = HeatGenieProtocol(next_nonce=lambda: 7)
    assert p.parse(bytes(f))
    return p


def test_heatgenie_start_stop_mode_hides_fan_priming_and_shows_the_difference():
    p = hg(state=9, mode=2)
    c = p.capabilities()
    assert c.supports_priming is False and "ventilation" not in c.modes and "startup_temp_diff" in keys(p)
    c = hg(mode=1).capabilities()
    assert c.supports_priming is True and "ventilation" in c.modes and "startup_temp_diff" not in keys(hg(mode=1))
    assert hg(state=7, mode=2).capabilities().supports_priming is True       # so that it can be stopped


def test_heatgenie_modes_that_can_be_chosen_now():
    assert hg(state=5).open_modes() == ["level", "temperature", "start_stop", "ventilation"]
    assert hg(state=2).open_modes() == ["level", "temperature"]
    assert hg(state=7).open_modes() == []                                     # priming
    assert hg(state=8).open_modes() == ["ventilation"]
    assert hg(state=9, mode=2).open_modes() == ["start_stop"]          # it leaves this mode in state 5 only


def test_heatgenie_without_the_feature_never_shows_start_stop():
    p = hg(mode=2, fitted=False)
    assert p.state.mode is None and "start_stop" not in p.capabilities().modes


def test_a_heatgenie_fault_locks_everything_but_stop():
    assert hg(state=6, fault=4).stop_only and not hg(state=5, fault=128).stop_only and not hg().stop_only
    assert hg(state=6, fault=4).cmd_power(False)


# -- Sunster Neo -------------------------------------------------------------
from heater_app.protocols.neo import NeoProtocol, crc16_modbus                    # noqa: E402


def neo_frame(head, body):
    f = bytes((head, len(body) + 2)) + body
    return f + struct.pack(">H", crc16_modbus(f))


def neo_config(kind=1, lo=8, hi=36, fuel=1, own=100000000):
    return neo_frame(0x5C, bytes((kind, fuel, lo, hi, 10, 55)) + struct.pack(">HH", 1500, 4500) + bytes((3, 1, 0, 1, 1))
                     + struct.pack(">I", own) + b"\0")


def neo(state=0, **kw):
    p = NeoProtocol(now=lambda: 1)
    p.parse(neo_config(**kw))
    f = bytearray(37)
    f[3], f[6], f[15], f[34], f[35] = state, 126, 20, 1, 19
    assert p.parse(neo_frame(0x5A, bytes(f[2:])))
    return p


def test_neo_levels_stop_at_the_heaters_own_maximum():
    assert neo().capabilities().level_range == (1, 10)
    assert neo(hi=30).capabilities().level_range == (1, 8)                     # 29 degrees; level 9 would be 32
    assert neo(lo=11).capabilities().level_range == (2, 10)


def test_neo_state_160_is_on_and_is_never_sent_a_start():
    p = neo(state=160)
    assert p.state.power_on is True and p.state.phase == "waiting"
    assert "ventilation" not in p.open_modes() and "ventilation" in neo(state=0).open_modes()


def test_neo_with_another_password_or_kind_can_only_be_stopped():
    for p in (neo(own=12345678), neo(kind=2)):
        assert p.stop_only and p.open_modes() == [] and p.cmd_power(False) and p.controls_locked is None
    assert "password" in neo(own=12345678).stop_only and "air heater" in neo(kind=2).stop_only
    assert neo().stop_only is None


def test_neo_installer_settings():
    p = neo()
    spec = {s.key: s for s in p.capabilities().settings}
    for key, lo, hi in (("neo_pump_min", 8, 35), ("neo_pump_max", 20, 90), ("neo_fan_min", 1300, 3200), ("neo_fan_max", 3200, 5000)):
        assert (spec[key].min, spec[key].max, spec[key].group) == (lo, hi, "installer") and spec[key].confirm
    assert [o[0] for o in spec["neo_fuel"].options] == [1, 2] and [o[0] for o in spec["neo_glow"].options] == [1, 2, 3, 4, 5, 6]
    assert (p.state.settings["neo_pump_min"], p.state.settings["neo_fan_max"]) == (10, 4500)
    base = neo_config()[2:17]
    for key, value, at, raw in (("neo_fuel", 2, 1, b"\x02"), ("neo_glow", 6, 10, b"\x06"), ("neo_pump_max", 60, 5, b"\x3c"),
                                ("neo_fan_min", 1400, 6, struct.pack(">H", 1400))):
        want = bytearray(base)
        want[at:at + len(raw)] = raw
        body = b"\x26\x12" + bytes(want) + b"\x01"
        assert p.cmd_setting(key, value)[0] == body + struct.pack(">H", crc16_modbus(body)), key
    for key, value in (("neo_pump_min", 46), ("neo_pump_max", 19)):            # always 1 Hz apart at least
        with pytest.raises(ValueError):
            p.cmd_setting(key, value)


# -- FDIK --------------------------------------------------------------------
def test_fdik_pump_button_only_while_it_is_off():
    from heater_app.protocols.fdik import FDIKProtocol
    p = FDIKProtocol()
    p.parse(H("aa55bd00320cfa"))
    spec = p.capabilities().settings[0]
    assert (spec.key, spec.kind) == ("fuel_pump", "action") and spec.confirm
    assert p.cmd_setting("fuel_pump", 0) == [H("aa5503bb04c1")]
    p.parse(H("aa55bd01320cfb"))
    assert p.capabilities().settings == []
    with pytest.raises(ValueError):
        p.cmd_setting("fuel_pump", 0)


# -- Webasto Cronus: readings only -------------------------------------------
def test_cronus_reads_one_record_after_another_and_never_writes():
    from heater_app.protocols.cronus import CronusProtocol
    p = CronusProtocol()
    values = {17: b"\2", 26: b"\1", 36: b"\1", 40: b"\0", 50: b"\x47", 49: b"\3", 48: b"\0", 32: b"\x46", 24: b"\x31\x38", 53: b"\x3c"}
    asked, frame = [], p.status_request()
    for _ in range(12):
        assert len(frame) == 8 and frame[:7] == H("00000000550001")
        asked.append(frame[7])
        v = values.get(frame[7])
        reply = bytes(4) + bytes((0x56, 0, 3 + len(v or b""), frame[7], 0 if v else 1, len(v or b""))) + (v or b"")
        p.parse(reply)
        more = p.take_pending()
        if not more:
            break
        frame, = more
    s = p.state
    assert (s.cabin_temp, s.voltage, s.set_temp, s.set_level, s.mode) == (20, 12.6, 21, 3, "temperature")
    assert asked[0] == 17 and 25 not in asked and p.controls_locked and p.capabilities().modes == []
    for bad in (lambda: p.cmd_power(True), lambda: p.cmd_power(False), lambda: p.cmd_level(1), lambda: p.cmd_temp(20)):
        with pytest.raises(ValueError):
            bad()


def test_cronus_skips_records_the_heater_lacks_and_survives_silence():
    from heater_app.protocols.cronus import CronusProtocol
    now = [0.0]
    p = CronusProtocol(now=lambda: now[0])
    assert p.status_request()[7] == 17
    p.parse(H("00000000560003110100"))                                         # refused
    first = p.take_pending()[0][7]
    assert p.status_request()[7] == first                                      # asked again, not another at once
    now[0] += 5
    assert p.status_request()[7] != 17
    fault = CronusProtocol()
    fault.status_request()
    fault.parse(H("00000000560004240001") + b"\x06")
    assert fault.state.phase == "fault"


def test_cronus_is_recognised():
    from heater_app.protocols import detect
    w, n = "2ed964d9-1371-45ee-a84b-1d134d5ce7b7", "4229d528-33d0-4aa7-9af1-00b03fc128f9"
    assert detect.families_for_gatt({w: {"write"}, n: {"notify"}}) == [("CRONUS", w, n)]
    assert detect.classify(H("0000000056000411000102"), None) == "CRONUS"
    assert detect.recognised_only({w: {"write"}, n: {"notify"}}) is None
    assert detect.probe_frames("CRONUS", {}, None) == [H("0000000055000111")]


# -- Hcalory: ten versions of one app ----------------------------------------
from datetime import datetime                                                       # noqa: E402

from heater_app.protocols.hcalory import (Hcalory2Protocol, Hcalory12Protocol, HcaloryProtocol,    # noqa: E402
                                          build_frame, hcalory_version)

HC_ON = H("00010001000100230300001EFFFF01F40000000085014602007800102C00023000000000000100000000C9")


def advert(ver):
    return "0102" + ver.ljust(6, "0") + "00" + "05AA" + "BD02" + "AABBCCDDEEFF"


def hc(cls=Hcalory2Protocol, version="", **at):
    f = bytearray(HC_ON)
    f[37] = 0                                          # °C
    for k, v in at.items():
        f[int(k[1:])] = v
    f[-1] = sum(f[8:-1]) & 0xFF
    p = cls(clock=lambda: datetime(2026, 1, 1))
    p.version = version
    assert p.parse(bytes(f))
    return p


def test_the_version_comes_from_the_advertisement():
    for ver, name in (("06BD01", "MVP2"), ("0102", "MVP1_2"), ("0103", "MVP1_3"), ("0202", "MVP2_2"), ("0203", "MVP2_3"),
                      ("0301", "MVP3"), ("0302", "MVP3_2"), ("0303", "MVP3_3"), ("0999", "")):
        assert hcalory_version(advert(ver)) == name
    assert hcalory_version("ECB012345678") == "MVP1"
    assert hcalory_version("") == hcalory_version("4C0002") == hcalory_version("FF" * 16) == ""


def test_a_known_version_is_tried_in_its_own_way_first():
    from heater_app.protocols import detect
    c = detect.families_for_gatt({uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}})
    assert detect.probe_order(c, advert("0103"))[0][0] == "HCALORY12"
    assert detect.probe_order(c, "ECB012345678")[0][0] == "HCALORY"
    assert detect.probe_order(c, "")[0][0] == "ABBA" and detect.probe_order(c)[-1][0] == "HCALORY12"


def test_hcalory_offers_what_its_version_has():
    assert "cleaning" in hc(version="MVP2_3").capabilities().modes and "cleaning" in hc().capabilities().modes
    assert "cleaning" not in hc(version="MVP2").capabilities().modes
    assert "cleaning" not in hc(HcaloryProtocol, "MVP1").capabilities().modes
    assert "co_limit" in keys(hc(version="MVP2_2", b12=0, b13=5)) and "co_limit" not in keys(hc(version="MVP2", b12=0, b13=5))
    old, new = hc(HcaloryProtocol), hc()
    assert not {"altitude_unit", "altitude_correction"} & set(keys(old)) and old.state.altitude is None
    assert {"altitude_unit", "altitude_correction"} <= set(keys(new)) and new.state.altitude is not None
    assert old.capabilities().temp_range == (0, 40)
    assert "High-altitude step" not in hc(b18=2).state.info


def test_hcalory_asks_only_what_its_version_answers():
    def asked(v):
        return {f[8] for f in hc(version=v).take_pending()}
    assert {0x14, 0x39} <= asked("MVP3_3") and not {0x14, 0x39} & asked("MVP2_2") and {0x14, 0x39} <= asked("")
    assert 0x0B in asked("MVP2_2") and 0x0B not in {f[8] for f in hc(Hcalory12Protocol).take_pending()}


def test_plain_mvp2_has_no_pin():
    p = Hcalory2Protocol()
    p.version = "MVP2"
    assert p.handshake() == [] and p.capabilities().credential == "" and p.capabilities().pin_change == ""


def test_hcalory_auto_start_stop_only_while_heating_or_on():
    assert "auto_start_stop" in keys(hc(b23=2))
    assert "auto_start_stop" not in keys(hc(b20=0, b23=2)) and "auto_start_stop" in keys(hc(b20=0, b23=1))


def test_hcalory_fan_speed():
    p = hc(b20=0x83, b21=3, b22=4)
    assert p.state.phase == "ventilation" and p.state.set_level == 4
    assert p.cmd_level(6) == [build_frame(0x0607, b"\x06")]


def test_hcalory_pin_change():
    p = hc(version="MVP2_2")
    assert p.capabilities().pin_change
    assert p.try_pin(5678) == [H("000200010001000A0C000005020506070 82D".replace(" ", ""))]
    answer = lambda ok: build_frame(0x0B0C, bytes((2, 5, 6, 7, 8, ok)))             # noqa: E731
    p.parse(answer(0))
    assert p.pin_answer is False and p.problem is None
    p.try_pin(5678)
    p.parse(answer(1))
    assert p.pin_answer is True


def test_hcalory_scenes():
    p = hc(version="MVP2_3")
    query = H("00020001000100070B00000202000F")
    assert query in p.take_pending() and p.state.scenes is None
    p.parse(build_frame(0x0F0B, H("0200A1140303A2160202")))
    assert p.state.scenes == [{"id": 1, "temp": 20, "diff": 3}, {"id": 2, "temp": 22, "diff": 2}]
    c = p.capabilities().scenes
    assert (c["count"], c["temp"], c["diff"]) == (2, (0, 40), (2, 10))
    assert p.cmd_scene("save", 1, 20, 3) == [H("000200010001000B0B0000060100A1140303CD"), query]
    assert p.cmd_scene("run", 1)[0] == H("000200010001000B0B0000060A00A1140303D6")
    assert p.cmd_scene("delete", 1) == [H("00020001000100080B0000030000A1AF"), query]
    for bad in (("save", 3, 20, 3), ("save", 1, 41, 3), ("save", 1, 20, 1), ("fly", 1)):
        with pytest.raises(ValueError):
            p.cmd_scene(*bad)
    off = hc(version="MVP2_3", b20=0)
    off.state.scenes = p.state.scenes
    with pytest.raises(ValueError):
        off.cmd_scene("run", 1)                                                     # its own app runs them while heating only
    assert hc(HcaloryProtocol).capabilities().scenes is None
