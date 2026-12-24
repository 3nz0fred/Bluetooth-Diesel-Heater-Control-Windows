"""Hcalory "MVP1" (legacy, W1 and similar; FFF0 service) and "MVP2" (BD39 service).
Frame: 00 02 00 01 00 01 00 | dpID (0E 04) | 00 00 | LEN | payload | CHK.
Replies start 00 01 or 00 03 on the heaters captured so far; status replies have dpID 23 03.
"""
from __future__ import annotations

import struct
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import TEMP_UNITS, Capabilities, Protocol, SettingSpec, c_to_f, clamp, f_to_c, uuid16

OP_QUERY = 0x00
OP_STOP = 0x01
OP_START = 0x02
OP_UP = 0x03
OP_DOWN = 0x04
OP_AUTO = 0x05          # toggles auto start / stop
OP_MODE_TEMP = 0x06
OP_MODE_LEVEL = 0x07
OP_UNIT_C = 0x0A
OP_UNIT_F = 0x0B
HCALORY_PREFIX = bytes((0, 2, 0, 1, 0, 1, 0))
STATUS_MIN = 32  # the last field read is bytes 30-31


def build_hcalory(arg: int) -> bytes:
    """One 22-byte dpID 0E04 command."""
    return build_frame(0x0E04, bytes(8) + bytes((arg & 0xFF,)))


def build_frame(dp: int, payload: bytes) -> bytes:
    """The checksum covers bytes 8 through the end of the payload."""
    f = HCALORY_PREFIX + struct.pack(">HHB", dp, 0, len(payload)) + payload
    return f + bytes((sum(f[8:]) & 0xFF,))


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

    def status_request(self) -> bytes:
        return build_hcalory(OP_QUERY)

    def cmd_power(self, on: bool) -> List[bytes]:
        if not on:
            return [build_hcalory(OP_STOP)]  # a stop never waits for state
        if self.state.power_on is None:
            raise ValueError("The heater's power state is unknown.")
        return [] if self.state.power_on else [build_hcalory(OP_START)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        ops = {"level": OP_MODE_LEVEL, "temperature": OP_MODE_TEMP}
        if mode not in ops:
            raise ValueError(f"Unsupported mode {mode}")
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
        if key == "auto_start_stop":
            current = self.state.settings.get(key)
            if current is None:
                raise ValueError("The heater hasn't reported whether auto start / stop is on.")
            return [] if current == int(bool(value)) else [build_hcalory(OP_AUTO)]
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
            modes=["level", "temperature"],
            level_range=(1, 6),
            absolute_level=False,
            settings=self._settings(),
        )

    def _settings(self) -> List[SettingSpec]:
        specs = [SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                 SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                             help="Heater stops when the room is warm and restarts when it cools.")]
        return [sp for sp in specs if sp.key in self.state.settings]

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
        if len(frame) < STATUS_MIN or not _sound(frame) or frame[8] != 0x03:
            return False
        self._decode(frame)
        return True

    def _decode(self, f: bytes) -> None:
        s = self.state
        raw = f[20]
        hi = raw >> 4
        lo = raw & 0x0F
        s.phase_raw = raw
        unit_f = len(f) > 38 and f[37] == 1  # every temperature in the message is in this unit
        s.temp_unit = "F" if unit_f else "C"
        s.settings = {}
        if f[23] in (1, 2):
            s.settings["auto_start_stop"] = int(f[23] == 1)
        if len(f) > 38:
            s.settings["temp_unit"] = int(unit_f)
        if hi == 0x8:
            s.phase = {1: "self_test", 3: "ignition", 5: "running"}.get(lo, "unknown")
            s.power_on = True
        elif hi == 0xC:
            s.phase = "ventilation"
            s.power_on = True
        elif hi == 0x4:
            s.phase = "shutting_down"
            s.power_on = False
        elif hi == 0x0:
            s.phase = "standby" if lo == 7 else "off"
            s.power_on = False
        elif hi == 0xF:
            s.phase = "fault"
            s.power_on = False
        else:
            s.phase = "unknown"

        if hi == 0xF:
            s.error_code = f[22]
            s.error_text = errors.describe("HCALORY", f[22])
        else:
            s.error_code = 0
            s.error_text = ""
            m = f[21]
            if raw == 0 or hi == 0x4:
                pass              # off or stopping: the set value isn't reported
            elif m == 1:
                s.mode = "temperature"
                s.set_temp = f_to_c(f[22]) if unit_f else float(f[22])
            elif m == 2:
                s.mode = "level"
                s.set_level = f[22]
            elif m == 3:
                s.mode = "ventilation"

        s.voltage = round(((f[24] << 8) | f[25]) / 10.0, 1)
        s.case_temp = self._signed(f, 26)
        s.cabin_temp = self._signed(f, 29)
        if unit_f:
            s.case_temp, s.cabin_temp = f_to_c(s.case_temp), f_to_c(s.cabin_temp)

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
        super().__init__()
        self._clock = clock or (lambda: datetime.now())
        # 1234 is only this app's default: these heaters leave the factory with 0000
        self._pins = [FACTORY_PIN, pin] if pin == 1234 else [pin]
        self._asked = False

    def handshake(self) -> List[bytes]:
        self._asked = True
        return [build_frame(0x0A0C, b"\x01" + self._digits())]

    def _digits(self) -> bytes:
        return bytes(int(d) for d in f"{self._pins[0]:04d}")

    def status_request(self) -> bytes:
        now = self._clock()          # every query also sets the heater's clock
        return build_frame(0x0A0A, bytes((now.hour, now.minute, now.second, now.isoweekday(), 0)))

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        return self.cmd_mode("level") + [build_frame(0x0607, bytes((clamp(int(n), lo, hi),)))]

    def cmd_temp(self, c: float) -> List[bytes]:
        return self.cmd_mode("temperature") + [
            build_frame(0x0706, bytes((self.step_target("temperature", c), int(self.state.temp_unit == "F"))))]

    def capabilities(self) -> Capabilities:
        return Capabilities(modes=["level", "temperature"], temp_range=(0, 40), settings=self._settings())

    def parse(self, frame: bytes) -> bool:
        if super().parse(frame):
            if not self._asked:      # the answer to the first sign-in was missed
                self._pending.extend(self.handshake())
            return True
        if len(frame) == 19 and _sound(frame) and frame[7:9] == b"\x0B\x0C":
            if frame[17] == 1:
                self._asked, self.problem = True, None
            elif frame[13:17] == self._digits():       # a refusal of an earlier PIN is old news
                if len(self._pins) > 1:
                    self._pins.pop(0)
                    self._pending.extend(self.handshake())
                else:
                    self.problem = PIN_PROBLEM
        return False
