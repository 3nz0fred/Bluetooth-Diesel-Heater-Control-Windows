"""HeaterCC / AirHeaterCC "ABBA" protocol.

FFF0 service, NOTIFY = FFF1, WRITE = FFF2. Most controls are toggles or steps,
so commands are computed from the last reported state.
"""
from __future__ import annotations

import struct
import time
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import (ALT_UNITS, TEMP_UNITS, Capabilities, Protocol, SettingSpec,
                   c_to_f, clamp, f_to_c, uuid16)

POWER, UP, DOWN, VENT, HIGH_ALT, AUTO = 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6
UNIT_C, UNIT_F, ALT_M, ALT_FT, MODE_LEVEL, MODE_TEMP = 0xA7, 0xA8, 0xA9, 0xAA, 0xAC, 0xAD
PHASES = {0: "off", 1: "running", 2: "cooldown", 4: "ventilation", 6: "standby"}
MODE_KEYS = {"level": MODE_LEVEL, "temperature": MODE_TEMP, "ventilation": VENT}


def build(op: int, arg: int = 0, unit: int = 0) -> bytes:
    p = bytearray([0xBA, 0xAB, 0x04, op & 0xFF, arg & 0xFF, 0x00, unit])
    p.append(sum(p) & 0xFF)
    return bytes(p)


class ToggleProtocol(Protocol):
    """A heater whose start and stop are the same button."""

    TOGGLE_CONFIRM_S = 6.0
    toggle_power = True
    power_frame = b""

    def __init__(self) -> None:
        super().__init__()
        self._toggle_expect: Optional[bool] = None
        self._toggle_at = 0.0
        self._toggle_sent = False

    def cmd_power(self, on: bool) -> List[bytes]:
        # Power is a toggle on this protocol: only send it when we know the
        # current state, and never stack a second toggle on an unconfirmed one.
        if self.state.power_on is None:
            raise ValueError("The heater's power state is unknown, so a toggle could do the opposite.")
        if bool(self.state.power_on) == on:
            return []
        if (self._toggle_expect is not None
                and time.monotonic() - self._toggle_at < self.TOGGLE_CONFIRM_S):
            raise ValueError("Still waiting for the heater to confirm the last start/stop.")
        self._toggle_expect, self._toggle_at = on, time.monotonic()
        self._toggle_sent = False
        return [self.power_frame]

    def note_sending(self, frame: bytes) -> None:
        if bytes(frame) == self.power_frame:
            self._toggle_sent, self._toggle_at = True, time.monotonic()

    def commands_cancelled(self) -> None:
        if not self._toggle_sent:      # it never left: nothing to wait for
            self._toggle_expect = None

    def _toggle_seen(self) -> None:
        if self._toggle_expect is not None and self.state.power_on == self._toggle_expect:
            self._toggle_expect = None


class ABBAProtocol(ToggleProtocol):
    family = "ABBA"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF2)
    notify_uuid = uuid16(0xFFF1)
    stepped = ("level",)
    power_frame = build(0xBB, POWER)

    def __init__(self, clock: Optional[Callable[[], datetime]] = None) -> None:
        super().__init__()
        self._clock = clock or (lambda: datetime.now())
        self._max_level = 10      # some models stop lower: learnt when a step up has no effect

    def status_request(self) -> bytes:
        return build(0xCC, 0)

    def step_value(self, kind: str) -> Optional[int]:
        return (self.state.set_level or None) if kind == self.state.mode == "level" else None  # 0: switched off

    def cmd_step(self, kind: str, up: bool) -> bytes:
        return build(0xBB, UP if up else DOWN)

    def note_step_limit(self, kind: str, value: int) -> None:
        self._max_level = clamp(value, 1, 10)

    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode not in MODE_KEYS:
            raise ValueError(f"Unsupported mode {mode}")
        if self.state.mode == mode:
            return []
        return [build(0xBB, MODE_KEYS[mode])]

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        target = clamp(int(n), lo, hi)
        frames = self.cmd_mode("level")
        current = clamp(self.state.set_level or lo, lo, hi)
        step = UP if target > current else DOWN
        return frames + [build(0xBB, step)] * abs(target - current)

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._temp_range()
        c = clamp(c, lo, hi)
        unit_f = self.state.temp_unit == "F"
        return self.cmd_mode("temperature") + [build(0xDB, c_to_f(c) if unit_f else int(round(c)), int(unit_f))]

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        st = self.state.settings
        if key == "sync_clock":
            now = self._clock()
            p = bytes((0xBA, 0xAB, 0x05, 0xEA, now.hour, now.minute, now.second, now.isoweekday() % 7))  # Sunday is 0
            return [p + bytes((sum(p) & 0xFF,))]
        if key == "temp_unit":
            return [build(0xBB, UNIT_F if value else UNIT_C)]
        if key == "altitude_unit":
            return [build(0xBB, ALT_FT if value else ALT_M)]
        toggles = {"auto_start_stop": AUTO, "high_altitude": HIGH_ALT}
        if key in toggles:
            if st.get(key) is not None and bool(st[key]) == bool(value):
                return []
            return [build(0xBB, toggles[key])]
        return super().cmd_setting(key, value)

    def capabilities(self) -> Capabilities:
        return Capabilities(
            modes=["level", "temperature", "ventilation"], level_range=(1, self._max_level),
            absolute_level=False,
            settings=[
                SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
                SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                            help="Heater stops when the room is warm and restarts when it cools."),
                SettingSpec("high_altitude", "High-altitude mode", "bool",
                            help="Adjusts fuel/air mix for thin air."),
                SettingSpec("sync_clock", "Sync heater clock to PC", "action"),
            ])

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 4 and head[:4] == b"\xAB\xBA\x11\xCC":
            return 21
        return None

    def parse(self, frame: bytes) -> bool:
        if len(frame) < 21 or frame[:4] != b"\xAB\xBA\x11\xCC":
            return False
        try:
            self._decode(frame)
        except (IndexError, struct.error):
            return False
        return True

    def _decode(self, f: bytes) -> None:
        s = self.state
        status = f[4]
        s.phase_raw = status
        s.phase = PHASES.get(status, "unknown")
        s.power_on = status in (1, 4)
        self._toggle_seen()
        unit_f = f[10] == 1
        s.temp_unit = "F" if unit_f else "C"
        if f[5] == 0xFF:
            s.error_code = f[6]
            s.error_text = errors.describe("ABBA", f[6])
        else:
            s.error_code, s.error_text = 0, ""
            if f[5] == 0:
                s.mode, s.set_level = "level", f[6]
                if f[6] > self._max_level:
                    self._max_level = 10
            elif f[5] == 1:
                s.mode = "temperature"
                s.set_temp = f_to_c(f[6]) if unit_f else f[6]
        if status == 4:  # fan-only is a phase on this protocol; the mode byte doesn't show it
            s.mode = "ventilation"
        elif s.mode == "ventilation":
            s.mode = None  # fan-only has ended; the real mode comes with the next valid mode byte
        s.voltage = f[9]
        s.cabin_temp = f_to_c(f[11] - 22) if unit_f else f[11] - 30
        s.case_temp = struct.unpack_from(">H", f, 12)[0]
        s.altitude_unit = "ft" if f[14] == 1 else "m"
        s.altitude = struct.unpack_from(">H", f, 16)[0]
        s.settings = {"auto_start_stop": f[8], "temp_unit": f[10],
                      "altitude_unit": f[14], "high_altitude": f[15]}
