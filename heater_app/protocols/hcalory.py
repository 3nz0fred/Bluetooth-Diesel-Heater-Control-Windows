"""Hcalory "MVP1" (legacy, W1 and similar; FFF0 service) and "MVP2" (BD39 service).
Frame: 00 02 00 01 00 01 | length from byte 8 (2) | type | 00 | payload length (2) | payload | CHK.
Lengths stay under 256, so a command is named here by its length and type together: 0E 04.
Replies start 00 01 or 00 03 on the heaters captured so far; status replies are type 03.
"""
from __future__ import annotations

import calendar
import dataclasses
import struct
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import (ALT_UNITS, REFRESH_EVERY, TEMP_UNITS, Capabilities, Protocol, SettingSpec, Timer, TimerSpec,
                   c_to_f, clamp, f_to_c, uuid16)

OP_QUERY = 0x00
OP_STOP = 0x01
OP_START = 0x02
OP_UP = 0x03
OP_DOWN = 0x04
OP_AUTO = 0x05          # toggles auto start / stop
OP_MODE_TEMP = 0x06
OP_MODE_LEVEL = 0x07
OP_FAN = 0x08
OP_HIGH_ALT = 0x09      # toggles high-altitude mode
OP_UNIT_C = 0x0A
OP_UNIT_F = 0x0B
OP_ALT_M = 0x0C
OP_ALT_FT = 0x0D
OP_CLEAN = 0x0E
EXTRA_MODES = {"ventilation": (OP_FAN, "Fan only"), "cleaning": (OP_CLEAN, "Clean-out")}
SCENES, SCENE_OPS = 0x0B, {"delete": 0, "save": 1, "run": 10}
TIMERS, FUEL_USED, VERSION = 0x05, 0x14, 0x39      # message types
HEATING = ("self_test", "ignition", "running")
FAN_ON, PLUG_ON, PUMP_ON = 0x80, 0x40, 0x20        # bits of the state byte; the low two say what it is doing
CO_LIMITS = range(50, 901)
HCALORY_PREFIX = bytes((0, 2, 0, 1, 0, 1, 0))
STATUS_MIN = 32  # the last field read is bytes 30-31


def build_hcalory(arg: int) -> bytes:
    """One 22-byte dpID 0E04 command."""
    return build_frame(0x0E04, bytes(8) + bytes((arg & 0xFF,)))


def build_frame(dp: int, payload: bytes) -> bytes:
    """The checksum covers bytes 8 through the end of the payload."""
    f = HCALORY_PREFIX + struct.pack(">HHB", dp, 0, len(payload)) + payload
    return f + bytes((sum(f[8:]) & 0xFF,))


VERSIONS = {"0102": "MVP1_2", "0103": "MVP1_3", "0202": "MVP2_2", "0203": "MVP2_3",
            "0301": "MVP3", "0302": "MVP3_2", "0303": "MVP3_3"}
PAIRED = "The heater takes a new PIN once this app has signed in with the old one."


def hcalory_version(advert: str) -> str:
    """The maker's name for the model, from the maker data it advertises; "" when that doesn't say."""
    h = advert.upper()
    if len(h) == 12 and h.startswith("ECB"):
        return "MVP1"
    if len(h) != 32 or h[16:20] != "BD02":
        return ""
    return "MVP2" if h[4:10] == "06BD01" else VERSIONS.get(h[4:8], "")


def _starts_like_hcalory(head: bytes) -> bool:
    n = min(len(head), len(HCALORY_PREFIX))
    return all(head[i] in (1, 2, 3) if i == 1 else head[i] == HCALORY_PREFIX[i] for i in range(n))


def has_hcalory_prefix(frame: bytes) -> bool:
    return len(frame) >= len(HCALORY_PREFIX) and _starts_like_hcalory(frame)


def _sound(f: bytes) -> bool:
    return (len(f) >= 13 and has_hcalory_prefix(f) and len(f) == 13 + f[11]
            and sum(f[8:-1]) & 0xFF == f[-1])


class HcaloryProtocol(Protocol):
    family = "HCALORY"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF2)
    notify_uuid = uuid16(0xFFF1)
    stepped = ("level", "temperature")
    max_timers = 10        # ours, not the maker's

    def __init__(self, clock: Optional[Callable[[], datetime]] = None) -> None:
        super().__init__()
        self._clock = clock or (lambda: datetime.now())
        self.version = ""
        self._panel_timers: set = set()       # timers that carry the heater's own mark, to be kept

    def status_request(self) -> bytes:
        return build_hcalory(OP_QUERY)

    def _time(self) -> bytes:
        return struct.pack(">I", calendar.timegm(self._clock().timetuple()))     # local time as if it were UTC

    def _day_mask(self, t: Timer) -> int:
        return 0xFE                           # these models have no choice of days

    @staticmethod
    def _timer_frame(op: int, clock: bytes, body: bytes = b"") -> bytes:
        n = len(clock) + 1 + len(body)
        f = bytes((0, 2, 0, 1, 0, int(op == 0))) + struct.pack(">HBBH", n + 5, TIMERS, 0, n) + clock + bytes((op,)) + body
        return f + bytes((sum(f[8:]) & 0xFF,))

    def _read_timers(self) -> bytes:
        return self._timer_frame(0, self._time())

    def cmd_timers(self, items: list) -> List[bytes]:
        body = b""
        for t in self._check_timers(items):
            if self.family == "HCALORY2" and t.enabled and t.on > t.off:
                raise ValueError("The stop time must be later on the same day.")
            mask = self._day_mask(t)
            body += bytes((t.on // 60, t.on % 60, t.off // 60, t.off % 60, t.enabled,
                           mask | ((t.on, t.off, mask) in self._panel_timers)))
        return [self._timer_frame(1 if items else 2, self._time(), body), self._read_timers()]

    def cmd_power(self, on: bool) -> List[bytes]:
        if not on:
            return [build_hcalory(OP_STOP)]  # a stop never waits for state
        if self.state.power_on is None:
            raise ValueError("The heater's power state is unknown.")
        return [] if self.state.power_on else [build_hcalory(OP_START)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        ops = {"level": OP_MODE_LEVEL, "temperature": OP_MODE_TEMP}
        if mode in EXTRA_MODES:
            op, name = EXTRA_MODES[mode]
            if self.state.mode == mode:
                return []
            self._need_standby(name)
            return [build_hcalory(op)]
        if mode not in ops:
            raise ValueError(f"Unsupported mode {mode}")
        self._need_stop()
        return [] if self.state.mode == mode else [build_hcalory(ops[mode])]

    def step_value(self, kind: str) -> Optional[int]:
        s = self.state
        if s.mode != kind:
            return None
        if kind == "level":
            return s.set_level
        return None if s.set_temp is None else c_to_f(s.set_temp) if s.temp_unit == "F" else int(round(s.set_temp))

    def cmd_step(self, kind: str, up: bool) -> bytes:
        return build_hcalory(OP_UP if up else OP_DOWN)

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key == "temp_unit":
            return [build_hcalory(OP_UNIT_F if value else OP_UNIT_C)]
        if key in ("auto_start_stop", "high_altitude"):
            current = self.state.settings.get(key)
            if current is None:
                name = "auto start / stop" if key == "auto_start_stop" else "high-altitude mode"
                raise ValueError(f"The heater hasn't reported whether {name} is on.")
            return [] if current == int(bool(value)) else [build_hcalory(OP_AUTO if key == "auto_start_stop" else OP_HIGH_ALT)]
        if key == "altitude_unit":
            return [build_hcalory(OP_ALT_FT if value else OP_ALT_M)]
        if key == "altitude_correction":
            v = int(value)
            return [build_frame(0x0909, struct.pack(">BHB", v < 0, abs(v), self.state.settings.get("altitude_unit", 0)))]
        if key in ("co_limit", "co_shutoff"):
            limit = self.state.settings.get("co_limit")
            if limit is None:
                raise ValueError("The heater hasn't reported its CO limit.")
            ppm = int(value) if key == "co_limit" else limit if value else 0
            return [build_frame(0x090D, b"\x01" + ppm.to_bytes(3, "big"))]
        return super().cmd_setting(key, value)

    @staticmethod
    def _steps(current: int, target: int) -> List[bytes]:
        op = OP_UP if target > current else OP_DOWN
        count = max(0, min(abs(target - current), 50))
        return [build_hcalory(op)] * count

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        if self.state.mode != "level" or self.state.set_level is None:
            raise ValueError("Switch to level mode and wait for the heater to report its level first.")
        return self._steps(self.state.set_level, clamp(int(n), lo, hi))

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._temp_range()
        if self.state.mode != "temperature" or self.state.set_temp is None:
            raise ValueError("Switch to temperature mode and wait for the heater to report its target first.")
        native = c_to_f if self.state.temp_unit == "F" else lambda v: int(round(v))
        return self._steps(native(self.state.set_temp), native(clamp(float(c), lo, hi)))

    def capabilities(self) -> Capabilities:
        return Capabilities(
            modes=self._modes(),
            level_range=(1, 6),
            temp_range=(0, 40),
            absolute_level=False,
            settings=self._settings(),
            timers=self._timer_spec(),
        )

    altitude_shown = False                    # the maker's app leaves these models' altitude alone

    def _known(self, *versions: str) -> bool:
        """This version, or one that doesn't say: nothing is hidden on a guess."""
        return not self.version or self.version in versions

    def _modes(self) -> List[str]:
        clean = self._known("MVP2_3", "MVP3_3") and self.family != "HCALORY" or self.state.phase == "cleaning"
        return ["level", "temperature", "ventilation"] + (["cleaning"] if clean else [])

    def _timer_spec(self, choose_days: bool = False) -> Optional[TimerSpec]:
        return None if self.state.timers is None else TimerSpec(self.max_timers, choose_days=choose_days)

    def _settings(self) -> List[SettingSpec]:
        step, top = (300, 9900) if self.state.settings.get("altitude_unit") else (100, 3000)
        specs = [SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                 SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                             help="Heater stops when the room is warm and restarts when it cools."),
                 SettingSpec("high_altitude", "High-altitude mode", "bool", help="Adjusts fuel/air mix for thin air."),
                 SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
                 SettingSpec("altitude_correction", "Altitude correction", "int",
                             min=-top, max=top, step=step, unit="ft" if step == 300 else "m"),
                 SettingSpec("co_shutoff", "Stop when CO is too high", "bool",
                             help="Not a substitute for a separate CO alarm."),
                 SettingSpec("co_limit", "CO limit (ppm)", "int", min=50, max=900, step=10)]
        hidden = set()
        if not self.altitude_shown:
            hidden |= {"altitude_unit", "altitude_correction"}
        if not self._known("MVP2_2", "MVP2_3"):
            hidden |= {"co_shutoff", "co_limit"}
        if not (self.state.settings.get("auto_start_stop") or self.state.phase in HEATING):
            hidden.add("auto_start_stop")
        return [sp for sp in specs if sp.key in self.state.settings and sp.key not in hidden]

    min_head_length: int = 12

    def is_partial_head(self, head: bytes) -> bool:
        if not head or len(head) >= self.min_head_length:
            return False
        return _starts_like_hcalory(head)

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) < 12 or not has_hcalory_prefix(head):
            return None
        return 12 + head[11] + 1

    def parse(self, frame: bytes) -> bool:
        if not _sound(frame):
            return False
        if frame[8] == TIMERS and len(frame) >= 18:
            self._parse_timers(frame)
        elif frame[8] == FUEL_USED and len(frame) >= 19:
            minutes, litres = int.from_bytes(frame[12:15], "big"), int.from_bytes(frame[15:17], "big")
            self.state.info["Fuel used this run"] = f"{litres + frame[17] / 100:.2f} L"
            self.state.info["Heating time this run (heater)"] = f"{minutes // 60} h {minutes % 60} min"
        elif frame[8] == VERSION and len(frame) >= 16:
            self.state.info["Firmware"] = ".".join(str(b) for b in frame[12:15])
        if len(frame) < STATUS_MIN or frame[8] != 0x03:
            return False
        self._decode(frame)
        self._ask()
        return True

    def _parse_timers(self, f: bytes) -> None:
        self.state.timers, self._panel_timers = [], set()
        for i in range(17, len(f) - 6, 6):
            on_h, on_m, off_h, off_m, enabled, mask = f[i:i + 6]
            on, off = (on_h * 60 + on_m) % 1440, (off_h * 60 + off_m) % 1440
            if not on and not off:
                continue
            days = (mask >> 7 & 1) << 6 | sum((mask >> 6 - d & 1) << d for d in range(6))    # Sunday is the top bit
            if mask & 1:
                self._panel_timers.add((on, off, mask & 0xFE))
            self.state.timers.append(Timer(enabled == 1, days, on, off, repeat=days != 0))
        self.max_timers = max(type(self).max_timers, len(self.state.timers))

    def _decode(self, f: bytes) -> None:
        s = self.state
        raw = f[20]
        hi = raw >> 4
        lo = raw & 0x0F
        s.phase_raw = raw
        unit_f = len(f) > 38 and f[37] == 1  # every temperature in the message is in this unit
        s.temp_unit = "F" if unit_f else "C"
        s.settings = {}
        s.settings["auto_start_stop"] = int(f[23] == 1)       # anything else is off in the maker's app
        if len(f) > 38:
            s.settings["temp_unit"] = int(unit_f)
        doing, m = raw & 3, f[21]          # 0 stopped, 1 heating, 2 cooling the body, 3 fan
        if len(f) > 38:
            self._decode_more(f)
        fault = raw in (0xFF, 0xF0)
        if fault:
            s.phase, s.power_on = "fault", False
        elif hi == 0:
            s.phase, s.power_on = "standby" if lo == 7 else "off", False
        elif m == 4 or f[19] == 1:
            s.phase, s.power_on = "cleaning", True
        elif doing == 2:
            s.phase, s.power_on = "shutting_down", False
        elif m == 3 or (hi == 0xC and doing in (0, 3)):
            s.phase, s.power_on = "ventilation", True
        elif doing == 1:
            s.power_on = True
            s.phase = "ignition" if raw & PLUG_ON else "running" if lo == 5 or raw & PUMP_ON else "self_test"
        else:
            s.phase, s.power_on = "ignition" if doing == 3 else "unknown", True
        s.pump_on = s.glow_on = None
        if doing == 1 and hi and not fault:
            s.pump_on = True if raw & PUMP_ON else None if s.phase == "running" else False     # heating: it must be pumping
            s.glow_on = bool(raw & PLUG_ON)

        if fault:
            s.error_code = f[21] if raw == 0xFF else f[22]
            s.error_text = errors.describe("HCALORY", s.error_code)
        else:
            s.error_code = 0
            s.error_text = ""
            if s.phase in EXTRA_MODES:
                s.mode = s.phase
                if s.phase == "ventilation" and 1 <= f[22] <= 10:
                    s.set_level = f[22]
            elif raw == 0 or doing == 2:
                pass              # off or stopping: the set value isn't reported
            elif m == 1:
                s.mode = "temperature"
                s.set_temp = f_to_c(f[22]) if unit_f else float(f[22])
            elif m == 2:
                s.mode = "level"
                s.set_level = f[22]
            elif s.mode in EXTRA_MODES:
                s.mode = None         # it has ended; the real mode comes with the next start

        s.voltage = round(((f[24] << 8) | f[25]) / 10.0, 1)
        s.case_temp = self._signed(f, 26)
        s.cabin_temp = self._signed(f, 29)
        if unit_f:
            s.case_temp, s.cabin_temp = f_to_c(s.case_temp), f_to_c(s.cabin_temp)

    def _decode_more(self, f: bytes) -> None:
        """The bytes only the longer status carries: altitude, and on newer models CO."""
        s = self.state
        if self.altitude_shown:
            s.altitude = int(round(int.from_bytes(f[32:35], "big") / 10))
        s.settings["high_altitude"] = int(f[36] == 1)
        if len(f) >= 43:
            s.settings["altitude_unit"] = int(f[38] == 1)
            s.altitude_unit = ("ft" if f[38] == 1 else "m") if self.altitude_shown else None
            correction = (f[40] << 8) | f[41]
            s.settings["altitude_correction"] = correction if f[39] == 0 else -correction

    @staticmethod
    def _signed(f: bytes, at: int) -> float:
        """A sign byte (1 = below zero), then the size in tenths of a degree."""
        v = struct.unpack_from(">h", f, at + 1)[0] / 10.0
        return round(-abs(v) if f[at] == 1 else v, 1)


FACTORY_PIN = 0
PIN_PROBLEM = ("The heater refused the PIN. Check it in Settings (Hcalory's factory PIN is 0000), "
               "then reconnect.")


class Hcalory2Protocol(HcaloryProtocol):
    """The BD39 models: the same status, but a PIN, a clock and direct level / target commands."""

    family = "HCALORY2"
    service_uuid = uuid16(0xBD39)
    write_uuid = uuid16(0xBDF7)
    notify_uuid = uuid16(0xBDF8)
    stepped = ()

    def __init__(self, pin: int = 1234, clock: Optional[Callable[[], datetime]] = None) -> None:
        super().__init__(clock)
        # 1234 is only this app's default: these heaters leave the factory with 0000
        self._pins = [FACTORY_PIN, pin] if pin == 1234 else [pin]
        self._asked = False
        self._ran = False                     # heating at the last status: its run figures still change
        self._co_limit = 200                  # the maker's own starting point, until the heater reports one

    def _time(self) -> bytes:
        now = self._clock()
        return bytes((now.hour, now.minute, now.second, now.isoweekday()))

    def _day_mask(self, t: Timer) -> int:
        return (t.days >> 6 & 1) << 7 | sum((t.days >> d & 1) << 6 - d for d in range(6))

    def _ask(self) -> None:
        super()._ask()
        heating = self.state.phase in HEATING
        if "Fuel used this run" in self.state.info and (self._statuses % REFRESH_EVERY == 0 if heating else self._ran):
            self._pending.append(build_frame(0x0614, b"\0"))
        self._ran = heating

    def _unanswered(self) -> List[bytes]:
        info = self.state.info
        extra = self._known("MVP3_3")
        return (super()._unanswered() + ([build_frame(0x0614, b"\0")] if extra and "Fuel used this run" not in info else [])
                + ([build_frame(0x0639, b"\0")] if extra and "Firmware" not in info else [])
                + ([self._scene_query()] if self.has_scenes and self.state.scenes is None else []))

    def _decode_more(self, f: bytes) -> None:
        super()._decode_more(f)
        s = self.state
        co, limit = struct.unpack_from(">HH", f, 12)
        s.co_ppm = None
        if co != 0xFFFF:                                   # FFFF: no sensor
            s.co_ppm = co
            s.settings["co_shutoff"] = int(f[16] == 0)
            if limit in CO_LIMITS:
                self._co_limit = limit
            s.settings["co_limit"] = self._co_limit

    altitude_shown = True
    has_scenes = True

    def _no_pin(self) -> bool:
        return self.version == "MVP2"

    def try_pin(self, pin: int) -> List[bytes]:
        self.pin_answer = None
        return [build_frame(0x0A0C, b"\x02" + bytes(int(d) for d in f"{pin:04d}"))]

    @property
    def pin(self) -> int:
        return self._pins[0]

    @pin.setter
    def pin(self, value: int) -> None:
        self._pins = [value]

    # -- scenes: a target with its own difference ---------------------------
    def _unit(self) -> int:
        return int(self.state.temp_unit == "F")

    def _scene_query(self) -> bytes:
        return self._scene_frame(bytes((2, self._unit())))

    @staticmethod
    def _scene_frame(payload: bytes) -> bytes:
        return build_frame((len(payload) + 5) << 8 | SCENES, payload)

    def _scene_spec(self) -> Optional[dict]:
        if not self.has_scenes or self.state.scenes is None:
            return None
        fine = self._known("MVP2_3", "MVP3_3")
        f = self._unit()
        return {"count": 2, "temp": (32, 104) if f else (0, 40), "diff": ((4 if fine else 6), 18) if f else ((2 if fine else 3), 10)}

    def cmd_scene(self, action: str, scene: int, temp: Optional[int] = None, diff: Optional[int] = None) -> List[bytes]:
        spec = self._scene_spec()
        if spec is None:
            return super().cmd_scene(action, scene)
        if scene not in (1, 2) or action not in SCENE_OPS:
            raise ValueError("There is no such scene.")
        head = bytes((SCENE_OPS[action], self._unit(), 0xA0 + scene))
        if action == "delete":
            return [self._scene_frame(head), self._scene_query()]
        if action == "run":
            if self.state.phase not in HEATING:
                raise ValueError("Start the heater before choosing a scene.")
            saved = next((s for s in self.state.scenes or [] if s["id"] == scene), None)
            if saved is None:
                raise ValueError("This scene is empty.")
            temp, diff = saved["temp"], saved["diff"]
        for v, (lo, hi), what in ((temp, spec["temp"], "target"), (diff, spec["diff"], "difference")):
            if not isinstance(v, int) or not lo <= v <= hi:
                raise ValueError(f"The scene's {what} must be between {lo} and {hi}.")
        return [self._scene_frame(head + bytes((temp, diff, diff))), *([self._scene_query()] if action == "save" else [])]

    def _parse_scenes(self, f: bytes) -> None:
        records = f[14:-1]
        self.state.scenes = [{"id": r[0] - 0xA0, "temp": r[1], "diff": r[2]}
                             for r in (records[i:i + 4] for i in range(0, len(records) - 3, 4)) if r[0] in (0xA1, 0xA2)]

    def handshake(self) -> List[bytes]:
        self._asked = True
        if self._no_pin():
            return []
        return [build_frame(0x0A0C, b"\x01" + self._digits())]

    def _digits(self) -> bytes:
        return bytes(int(d) for d in f"{self._pins[0]:04d}")

    def status_request(self) -> bytes:
        return build_frame(0x0A0A, self._time() + b"\0")          # every query also sets the heater's clock

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        return ([] if self.state.phase == "ventilation" else self.cmd_mode("level")) + [build_frame(0x0607, bytes((clamp(int(n), lo, hi),)))]

    def cmd_temp(self, c: float) -> List[bytes]:
        return self.cmd_mode("temperature") + [
            build_frame(0x0706, bytes((self.step_target("temperature", c), int(self.state.temp_unit == "F"))))]

    def capabilities(self) -> Capabilities:
        own = "" if self._no_pin() else "pin"
        return Capabilities(modes=self._modes(), temp_range=(0, 40), settings=self._settings(), scenes=self._scene_spec(),
                            timers=self._timer_spec(choose_days=True), credential=own, pin_change=PAIRED if own else "")

    def parse(self, frame: bytes) -> bool:
        if super().parse(frame):
            if not self._asked:      # the answer to the first sign-in was missed: sign in before anything else
                self._pending[:0] = self.handshake()
            return True
        if len(frame) >= 15 and _sound(frame) and frame[8] == SCENES:
            self._parse_scenes(frame)
        elif len(frame) == 19 and _sound(frame) and frame[7:9] == b"\x0B\x0C" and frame[12] == 2:
            self.pin_answer = frame[17] == 1
        elif len(frame) == 19 and _sound(frame) and frame[7:9] == b"\x0B\x0C":
            if frame[17] == 1:
                self._asked, self.problem = True, None
            elif frame[13:17] == self._digits():       # a refusal of an earlier PIN is old news
                if len(self._pins) > 1:
                    self._pins.pop(0)
                    self._pending.extend(self.handshake())
                else:
                    self.problem = PIN_PROBLEM
        return False


class Hcalory12Protocol(Hcalory2Protocol):
    """Later FFF0 models (the maker's MVP1_2 and MVP1_3): MVP2's commands with another form of the time.
    From the maker's app, not tried on a heater, so it is tried only when nothing else has answered."""

    family = "HCALORY12"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF2)
    notify_uuid = uuid16(0xFFF1)
    _time = HcaloryProtocol._time
    _day_mask = HcaloryProtocol._day_mask
    _unanswered = HcaloryProtocol._unanswered
    altitude_shown = has_scenes = False

    def capabilities(self) -> Capabilities:
        return dataclasses.replace(super().capabilities(), timers=self._timer_spec())
