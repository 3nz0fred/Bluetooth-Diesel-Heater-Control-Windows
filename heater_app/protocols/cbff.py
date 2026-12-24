"""Sunster "CBFF" / FEAA V2.1 protocol (Sunster / Booyood apps).

FFE0/FFE1 (single write+notify characteristic). Frames optionally XOR-encrypted
with "passwordA2409PW" and the heater's MAC as ASCII.
"""
from __future__ import annotations

import struct
import time
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import (ALT_UNITS, PUMPS, TANKS, TEMP_UNITS, V21_LANGUAGES, Capabilities,
                   Protocol, SettingSpec, c_to_f, clamp, f_to_c, uuid16)

KEY1 = b"passwordA2409PW"
PIN_PROBLEM = ("The heater refused the PIN. Check it in Settings (the factory PIN is 1234), "
               "then reconnect.")
HANDSHAKE_MIN_GAP_S = 2.0
MAX_LOCKED_BEACONS = 3
FAULT_FAMILIES = {128: "XMZ", 129: "TY", 130: "JW"}
DISPLAY_FAMILIES = ("XMZ", "TY", "DD1", "DD2")  # the top two bits of the display byte
MODES = {1: "level", 2: "temperature", 3: "ventilation", 4: "boost"}
MODE_CODES = {v: k for k, v in MODES.items()}
ON_STATES = {2, 5, 6}
FAN_BOARDS, BOOST_BOARDS = (1, 11, 21), (1, 10)       # as the Sunster app offers them
METADATA_AT = (1, 11, 21)                             # ask with these status replies until it answers

# setting key -> (index in the 13-byte 03/01 payload, status byte offset)
SETTING_SLOTS = {
    "altitude_unit": (0, 20), "temp_unit": (1, 17), "temp_offset": (4, 34),
    "language": (5, 35), "tank_volume": (6, 36), "pump_type": (7, 37),
    "backlight": (8, 38), "startup_temp_diff": (9, 39), "shutdown_temp_diff": (10, 40),
    "wifi": (11, 41), "auto_start_stop": (12, 42),
}


def _unit_slot(v: int, altitude: bool) -> int:
    """A unit byte as the 03/01 write wants it: the status marks some with a high nibble of F."""
    if v >> 4 != 0x0F:
        return v & 0x0F
    unit = v & 0x0F
    return 128 + (unit & 1) if unit < (4 if altitude else 2) else 255


def normalize_mac(mac: str) -> str:
    return "".join(ch for ch in mac.upper() if ch in "0123456789ABCDEF")


def crypt(data: bytes, mac: str) -> bytes:
    key2 = normalize_mac(mac).encode("ascii")
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= KEY1[i % len(KEY1)]
        if key2:
            out[i] ^= key2[i % len(key2)]
    return bytes(out)


def build_feaa(cmd1: int, cmd2: int, payload: bytes = b"") -> bytes:
    total = 8 + len(payload) + 1
    p = bytearray([0xFE, 0xAA, 0x00, 0x00, total & 0xFF, (total >> 8) & 0xFF, cmd1, cmd2])
    p += bytes(payload)
    p.append(sum(p) & 0xFF)
    return bytes(p)


def _valid_feaa(f: bytes) -> bool:
    return (len(f) >= 9 and f[0] == 0xFE and f[1] == 0xAA and f[2] != 0x0A  # 0x0A: an air conditioner
            and (f[4] | (f[5] << 8)) == len(f) and (sum(f[:-1]) & 0xFF) == f[-1])


def _is_status(f: bytes) -> bool:
    if len(f) >= 46 and f[0] == 0xCB and f[1] == 0xFF:
        return True
    return len(f) >= 47 and _valid_feaa(f) and f[6] == 0x80 and f[7] == 0x00


class CBFFProtocol(Protocol):
    family = "CBFF"
    service_uuid = uuid16(0xFFE0)
    write_uuid = uuid16(0xFFE1)
    notify_uuid = uuid16(0xFFE1)

    def __init__(self, pin: int = 1234, mac: Optional[str] = None,
                 allow_ventilation: bool = False,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        super().__init__()
        self.pin = pin
        norm_mac = normalize_mac(mac) if mac else None
        self.mac = norm_mac if (norm_mac and len(norm_mac) == 12) else None
        self.allow_ventilation = allow_ventilation
        self.encrypt = bool(self.mac)
        self.authenticated: Optional[bool] = None
        self._clock = clock or (lambda: datetime.now())
        self._raw: Optional[bytes] = None  # last decrypted status frame
        self._locked = 0
        self._last_handshake = float("-inf")
        self._assume_off_until = 0.0
        self._assume_on_until = 0.0
        self._board: Optional[int] = None
        self._languages = 0                # bit n: language n + 1 is installed; 0 while unknown
        self._max_level = 10
        self._metadata = False
        self._statuses = 0

    # -- framing ------------------------------------------------------------
    def _out(self, frame: bytes) -> bytes:
        return crypt(frame, self.mac) if (self.encrypt and self.mac) else frame

    def status_request(self) -> bytes:
        return self._out(build_feaa(0x00, 0x00))

    def handshake(self) -> List[bytes]:
        return [self._out(build_feaa(0x06, 0x00, bytes([self.pin % 100, (self.pin // 100) % 256])))]

    # -- control ------------------------------------------------------------
    def _run(self, power: bool, mode: str, param: int) -> List[bytes]:
        payload = bytes([MODE_CODES.get(mode, 1), int(param) & 0xFF, 0xFF, 0xFF])
        return [self._out(build_feaa(0x01, 0x01 if power else 0x00, payload))]

    def _param_for(self, mode: str) -> int:
        s = self.state
        if mode == "temperature":
            t = s.set_temp if s.set_temp is not None else 20
            return c_to_f(t) if s.temp_unit == "F" else int(round(t))
        return s.set_level or 5

    def _current_mode(self) -> str:
        return self.state.mode if self.state.mode in MODE_CODES else "level"

    STOP_GRACE_S = 10.0
    START_GRACE_S = 10.0

    def _on(self) -> bool:
        """Power state to put in a setpoint frame. Every frame carries it, so right after a
        stop (before the heater has reported it) it must say 'off', or it restarts the heater;
        right after a start it must say 'on', or it cancels the start."""
        now = time.monotonic()
        if now < self._assume_on_until:
            return True
        return bool(self.state.power_on) and now >= self._assume_off_until

    def cmd_power(self, on: bool) -> List[bytes]:
        self._assume_off_until = 0.0 if on else time.monotonic() + self.STOP_GRACE_S
        self._assume_on_until = time.monotonic() + self.START_GRACE_S if on else 0.0
        mode = self._current_mode()
        return self._run(on, mode, self._param_for(mode))

    def _vent_supported(self) -> bool:
        return self.allow_ventilation or self._board in FAN_BOARDS or self.state.mode == "ventilation"

    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode not in MODE_CODES:
            raise ValueError(f"Unsupported mode {mode}")
        if mode == "boost":
            if self._board not in BOOST_BOARDS:
                raise ValueError("This heater doesn't offer Boost.")
            if not self._on():
                raise ValueError("Start the heater before switching to Boost.")
            return self._run(True, mode, self._raw[12] if self._raw else 0)
        on = True if mode == "ventilation" else self._on()
        return self._run(on, mode, self._param_for(mode))

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        mode = "ventilation" if self.state.mode == "ventilation" else "level"
        return self._run(self._on(), mode, clamp(int(n), lo, hi))

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._temp_range()
        c = clamp(c, lo, hi)
        value = c_to_f(c) if self.state.temp_unit == "F" else int(round(c))
        return self._run(self._on(), "temperature", value)

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if self._raw is None:  # settings are written read-modify-write
            raise ValueError("Waiting for the heater to report its settings first.")
        if key == "sync_clock":
            return [self._out(build_feaa(0x03, 0x01, self._clock_payload()))]
        if key not in SETTING_SLOTS:
            return super().cmd_setting(key, value)
        if key not in self.state.settings:
            raise ValueError(f"The heater reports '{key}' as unsupported")
        idx, _ = SETTING_SLOTS[key]
        payload = bytearray(self._settings_payload())
        marked = key in ("temp_unit", "altitude_unit") and payload[idx] in (128, 129)
        payload[idx] = 128 + (int(value) & 1) if marked else int(value) & 0xFF
        return [self._out(build_feaa(0x03, 0x01, bytes(payload)))]

    def _settings_payload(self) -> bytes:
        """The heater's settings as last reported. Bytes 2-3 stay 0: a time there makes it a clock write."""
        raw = self._raw or bytes(47)
        p = bytearray(13)
        for idx, off in SETTING_SLOTS.values():
            p[idx] = _unit_slot(raw[off], off == 20) if off in (17, 20) else raw[off]
        return bytes(p)

    def _clock_payload(self) -> bytes:
        """The clock form: the date takes the place of offset, language, tank and pump."""
        now = self._clock()
        p = bytearray(self._settings_payload())
        struct.pack_into("<H", p, 2, 0x8000 + 60 * now.hour + now.minute)
        p[4:8] = bytes((now.year & 0xFF, now.month, now.day, now.isoweekday() % 7))  # Sunday is 0
        return bytes(p)

    def capabilities(self) -> Capabilities:
        st = self.state.settings
        languages = [o for o in V21_LANGUAGES if not self._languages or o[0] in (0, st.get("language"))
                     or self._languages >> (o[0] - 1) & 1]
        specs = [
            SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
            SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
            SettingSpec("language", "Voice / display language", "choice", languages),
            SettingSpec("tank_volume", "Fuel tank volume", "choice", TANKS),
            SettingSpec("pump_type", "Fuel pump type", "choice", PUMPS),
            SettingSpec("temp_offset", "Temperature sensor offset", "int", min=-9, max=9,
                        help="Calibrates the room-temperature reading (°C)."),
            SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                        help="Heater stops when the room is warm and restarts when it cools."),
            SettingSpec("startup_temp_diff", "Restart below target by (°C)", "int", min=1, max=10),
            SettingSpec("shutdown_temp_diff", "Stop above target by (°C)", "int", min=1, max=10),
            SettingSpec("backlight", "Display backlight", "int", min=0, max=10),
            SettingSpec("wifi", "Wi-Fi module", "bool"),
        ]
        visible = [sp for sp in specs if sp.key in st]
        visible.append(SettingSpec("sync_clock", "Sync heater clock to PC", "action"))
        modes = ["level", "temperature", "ventilation"] if self._vent_supported() else ["level", "temperature"]
        if self._board in BOOST_BOARDS or self.state.mode == "boost":
            modes.append("boost")
        return Capabilities(modes=modes, level_range=(1, self._max_level), settings=visible)

    # -- parsing ------------------------------------------------------------
    def is_partial_head(self, head: bytes) -> bool:
        if not (2 <= len(head) <= 5):
            return False
        candidates = [head] + ([crypt(head, self.mac)] if self.mac else [])
        return any(h[0] == 0xFE and h[1] == 0xAA for h in candidates)

    def is_complete_on_stale(self, buf: bytes) -> bool:
        if len(buf) != 46:
            return False
        candidates = [buf] + ([crypt(buf, self.mac)] if self.mac else [])
        return any(h[0] == 0xCB and h[1] == 0xFF for h in candidates)

    def frame_length(self, head: bytes) -> Optional[int]:
        candidates = [head] + ([crypt(head, self.mac)] if self.mac else [])
        for h in candidates:
            if len(h) >= 2 and h[0] == 0xCB and h[1] == 0xFF:
                return 47
            if len(h) >= 2 and h[0] == 0xAA and h[1] == 0x77:
                return 10
            if len(h) >= 2 and h[0] == 0xFE and h[1] == 0xAA:
                if len(h) < 6:
                    return None
                n = h[4] | (h[5] << 8)
                return n if n >= 9 else None
        return None

    def parse(self, frame: bytes) -> bool:
        if not frame:
            return False
        try:
            return self._parse(frame)
        except (IndexError, struct.error):
            return False

    def _parse(self, frame: bytes) -> bool:
        candidates = [(frame, False)]
        if self.mac:
            candidates.append((crypt(frame, self.mac), True))
        for f, was_enc in candidates:
            if len(f) == 10 and f[0] == 0xAA and f[1] == 0x77:
                self._on_locked()
                return False
            if _is_status(f):
                self.encrypt = was_enc
                self._locked, self.problem = 0, None
                self._decode_status(f)
                self._statuses += 1
                if not self._metadata and self._statuses in METADATA_AT:
                    self._pending.append(self._out(build_feaa(0x00, 0x03)))
                return True
            if _valid_feaa(f):
                self.encrypt = was_enc
                if f[6] == 0x86 and len(f) > 9:
                    self.authenticated = f[8] == 0x01
                    if not self.authenticated:
                        self.problem = PIN_PROBLEM
                elif f[6] == 0x80 and f[7] == 0x03 and len(f) >= 29:
                    self._metadata = True
                    self._languages = f[16] | (f[17] << 8)
                    self._max_level = {1: 4, 2: 5}.get(f[27], 10)
                return False
        return False

    def _on_locked(self) -> None:
        """The heater says it is locked: re-send the PIN, but never in a tight
        loop, and give up with an explanation if it keeps refusing."""
        self._locked += 1
        now = time.monotonic()
        if self._locked >= MAX_LOCKED_BEACONS:
            self.problem = PIN_PROBLEM
        elif now - self._last_handshake >= HANDSHAKE_MIN_GAP_S:
            self._last_handshake = now
            self._pending.extend(self.handshake())

    def _decode_status(self, f: bytes) -> None:
        self._raw = bytes(f)
        s = self.state
        version = f[2] if f[0] == 0xCB else 0
        self._board = f[8] if f[0] == 0xFE else None
        run_state, run_mode, run_param = f[10], f[11], f[12]
        step = f[14]
        s.power_on = run_state in ON_STATES and step not in (4, 5)
        s.phase_raw = step
        s.mode = MODES.get(run_mode, s.mode)
        if step == 4:
            s.phase = "cooldown"           # run_step 4 'Cooling down' (Booyood app)
        elif step == 5:
            s.phase = "shutting_down"
        elif s.power_on:
            s.phase = "ventilation" if (s.mode == "ventilation" or step in (6, 7)) else "running"
        else:
            s.phase = "standby"
        s.temp_unit = "F" if (f[17] & 0x0F) == 1 else "C"
        if s.mode == "temperature":
            s.set_temp = f_to_c(run_param) if s.temp_unit == "F" else run_param
        elif s.mode in ("level", "ventilation") and run_param:
            s.set_level = run_param
        s.gear = f[13] or None
        s.cabin_temp = struct.unpack_from("<h", f, 18)[0]
        s.altitude_unit = "ft" if _unit_slot(f[20], True) & 0x0F == 1 else "m"
        alt = struct.unpack_from("<H", f, 21)[0]
        s.altitude = alt if version == 1 else int(round(alt / 10))
        s.voltage = round(struct.unpack_from("<H", f, 23)[0] / 10, 1)
        s.case_temp = round(struct.unpack_from("<h", f, 25)[0] / 10, 1)
        co = struct.unpack_from("<H", f, 27)[0]
        s.co_ppm = None if co >= 6553 else round(co / 10, 1)
        remain = struct.unpack_from("<H", f, 44)[0] if len(f) >= 46 else 65535
        s.remaining_min = remain if remain <= 1440 else None

        st = {}
        for key, (_, off) in SETTING_SLOTS.items():
            if key == "temp_offset":
                st[key] = struct.unpack_from("<b", f, off)[0]
                continue
            v = f[off]
            if key in ("temp_unit", "altitude_unit"):
                v = _unit_slot(v, key == "altitude_unit")
            if v == 255 or (key == "pump_type" and v in (20, 21)):  # 20/21: remote control off/on, not a pump
                continue
            if key in ("temp_unit", "altitude_unit"):
                v &= 0x0F
            st[key] = v
        s.settings = st

        s.info.update({
            "Hardware version": str(struct.unpack_from("<H", f, 30)[0]),
            "Software version": str(struct.unpack_from("<H", f, 32)[0]),
            "Run state (raw)": str(run_state),
            "Run step (raw)": str(f[14]),
        })
        self._decode_fault(f[15], f[16])

    def _decode_fault(self, b15: int, b16: int) -> None:
        s = self.state
        if b16 >= 128:
            table, code = FAULT_FAMILIES.get(b16, "TY"), b15 & 0x3F
            if table == "JW" and code == 33:
                s.error_code, s.error_text = 0, errors.TABLES["JW"][0]
                s.info["Fault family"] = table
                return
        elif b15 & 0x3F:
            table, code = DISPLAY_FAMILIES[b15 >> 6], b15 & 0x3F
        else:
            table, code = "TY", b16
        s.error_code = code
        s.error_text = errors.describe(table, code)
        s.info["Fault family"] = table
