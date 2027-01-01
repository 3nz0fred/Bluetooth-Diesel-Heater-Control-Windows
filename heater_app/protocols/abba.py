"""HeaterCC / AirHeaterCC "ABBA" protocol.

FFF0 service, NOTIFY = FFF1, WRITE = FFF2. Most controls are toggles or steps,
so commands are computed from the last reported state.
"""
from __future__ import annotations

import struct
import time
from datetime import datetime
from typing import Callable, List, Optional, Tuple

from . import errors
from .base import (ALT_UNITS, TEMP_UNITS, Capabilities, Protocol, SettingSpec, Timer, TimerSpec,
                   c_to_f, clamp, f_to_c, uuid16)

POWER, UP, DOWN, VENT, HIGH_ALT, AUTO = 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6
UNIT_C, UNIT_F, ALT_M, ALT_FT, MODE_LEVEL, MODE_TEMP = 0xA7, 0xA8, 0xA9, 0xAA, 0xAC, 0xAD
PHASES = {0: "off", 1: "running", 2: "cooldown", 4: "ventilation", 6: "standby"}
MODE_KEYS = {"level": MODE_LEVEL, "temperature": MODE_TEMP, "ventilation": VENT}


THRESHOLDS, TIMERS = 0xDC, 0xEC          # queries; 0xDA and 0xED write them
REPLY_OPS = (0xCC, THRESHOLDS, TIMERS)


def _summed(body: bytes) -> bytes:
    return body + bytes((sum(body) & 0xFF,))


def build(op: int, arg: int = 0, unit: int = 0) -> bytes:
    return _summed(bytes((0xBA, 0xAB, 0x04, op & 0xFF, arg & 0xFF, 0x00, unit)))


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
        self._toggle_read = 0.0      # when the heater last said it had not changed yet

    @property
    def toggle_waiting(self) -> bool:
        """The last press is unanswered. That stays so until a reading taken well after it says nothing changed: with no
        readings the press may have worked, and another one would undo it."""
        return self._toggle_expect is not None and (
            time.monotonic() - self._toggle_at < self.TOGGLE_CONFIRM_S
            or self._toggle_read < self._toggle_at + self.TOGGLE_CONFIRM_S / 2)

    def cmd_power(self, on: bool) -> List[bytes]:
        # Power is a toggle on this protocol: only send it when we know the
        # current state, and never stack a second toggle on an unconfirmed one.
        if self.state.power_on is None:
            raise ValueError("The heater's power state is unknown, so a toggle could do the opposite.")
        if bool(self.state.power_on) == on:
            return []
        if self.toggle_waiting:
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
        if self._toggle_expect is None:
            return
        if self.state.power_on == self._toggle_expect:
            self._toggle_expect = None
        else:
            self._toggle_read = time.monotonic()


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
        self._thresholds: Optional[Tuple[int, int, int]] = None  # start below, stop above, unit
        self._unit: Optional[int] = None
        self._max_level = 10      # some models stop lower: learnt when a step up has no effect

    def status_request(self) -> bytes:
        return build(0xCC, 0)

    def cmd_power(self, on: bool) -> List[bytes]:
        frames = super().cmd_power(on)
        # A1 is the heat button. Fan only is ended with its own button, as in the maker's app.
        return [build(0xBB, VENT)] if frames and self.state.phase == "ventilation" else frames

    def note_sending(self, frame: bytes) -> None:
        stopping_fan = self._toggle_expect is False and self.state.phase == "ventilation"
        super().note_sending(self.power_frame if stopping_fan and bytes(frame) == build(0xBB, VENT) else frame)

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
            return [_summed(bytes((0xBA, 0xAB, 0x05, 0xEA, now.hour, now.minute, now.second,
                                   now.isoweekday() % 7)))]  # Sunday is 0
        if key == "temp_unit":
            return [build(0xBB, UNIT_F if value else UNIT_C)]
        if key == "altitude_unit":
            return [build(0xBB, ALT_FT if value else ALT_M)]
        if key in ("startup_temp_diff", "shutdown_temp_diff"):
            if self._thresholds is None:
                raise ValueError("The heater hasn't reported its start and stop differences yet.")
            start, stop, unit = self._thresholds
            pair = (int(value), stop) if key == "startup_temp_diff" else (start, int(value))
            return [_summed(bytes((0xBA, 0xAB, 0x04, 0xDA, *pair, unit))), build(THRESHOLDS)]
        toggles = {"auto_start_stop": AUTO, "high_altitude": HIGH_ALT}
        if key in toggles:
            if st.get(key) is not None and bool(st[key]) == bool(value):
                return []
            return [build(0xBB, toggles[key])]
        return super().cmd_setting(key, value)

    def cmd_timers(self, items: list) -> List[bytes]:
        slots = [bytes((t.on // 60, t.on % 60, t.off // 60, t.off % 60, t.enabled << 4 | t.repeat))
                 for t in self._check_timers(items)]
        return self.cmd_setting("sync_clock", 0) + [
            _summed(bytes((0xBA, 0xAB, 0x24, 0xED)) + b"".join(slots[6:] + slots[:6])), build(TIMERS)]

    def _differences(self) -> List[SettingSpec]:
        if self._thresholds is None:
            return []
        unit, lo, hi = ("F", 5, 18) if self._thresholds[2] == 1 else ("C", 3, 10)
        return [SettingSpec("startup_temp_diff", "Restart below target by", "int", min=lo, max=hi, unit=unit),
                SettingSpec("shutdown_temp_diff", "Stop above target by", "int", min=lo, max=hi, unit=unit)]

    def capabilities(self) -> Capabilities:
        return Capabilities(
            modes=["level", "temperature", "ventilation"], level_range=(1, self._max_level),
            absolute_level=False,
            temp_range=(5, 40),       # a real controller answers a target of 4 with 5
            timers=TimerSpec(7, per_day=True, once=True) if self.state.timers is not None else None,
            settings=[
                SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
                SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                            help="Heater stops when the room is warm and restarts when it cools."),
                *self._differences(),
                SettingSpec("high_altitude", "High-altitude mode", "bool",
                            help="Adjusts fuel/air mix for thin air."),
                SettingSpec("sync_clock", "Sync heater clock to PC", "action"),
            ])

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 4 and head[:2] == b"\xAB\xBA" and head[3] in REPLY_OPS:
            return head[2] + 4
        return None

    def parse(self, frame: bytes) -> bool:
        if len(frame) >= 8 and frame[:2] == b"\xAB\xBA" and frame[3] in (THRESHOLDS, TIMERS):
            self._decode_extra(frame)
            return False
        if len(frame) < 21 or frame[:4] != b"\xAB\xBA\x11\xCC":
            return False
        try:
            self._decode(frame)
        except (IndexError, struct.error):
            return False
        self._ask()
        return True

    def _read_timers(self) -> bytes:
        return build(TIMERS)

    def _unanswered(self) -> List[bytes]:
        return ([build(THRESHOLDS)] if self._thresholds is None else []) + super()._unanswered()

    def _decode_extra(self, f: bytes) -> None:
        if len(f) != f[2] + 4 or sum(f[:-1]) & 0xFF != f[-1]:
            return
        if f[3] == THRESHOLDS and len(f) == 8:
            self._thresholds = (f[4], f[5], f[6])
            self._note_thresholds()
        elif f[3] == TIMERS and len(f) == 40:
            slots = [f[i:i + 5] for i in range(4, 39, 5)]
            self.state.timers = [
                Timer(bool(s[4] >> 4), 1 << i, (s[0] * 60 + s[1]) % 1440, (s[2] * 60 + s[3]) % 1440,
                      repeat=s[4] & 0x0F == 1)
                for i, s in enumerate(slots[1:] + slots[:1])]       # the heater's week starts on Sunday

    def _note_thresholds(self) -> None:
        if self._thresholds is not None:
            self.state.settings.update(startup_temp_diff=self._thresholds[0],
                                       shutdown_temp_diff=self._thresholds[1])

    def _decode(self, f: bytes) -> None:
        s = self.state
        status = f[4]
        s.phase_raw = status
        s.phase = PHASES.get(status, "unknown")
        paused = status == 6 and f[8] == 1      # "pause" in the maker's app: resting, and it lights by itself
        if paused:
            s.phase = "waiting"
        s.power_on = status in (1, 4) or paused
        self._toggle_seen()
        unit_f = f[10] == 1
        s.temp_unit = "F" if unit_f else "C"
        if self._unit not in (None, f[10]) and self._thresholds is not None:
            self._thresholds = None               # they were in the other unit
            self._pending.append(build(THRESHOLDS))
        self._unit = f[10]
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
        case = struct.unpack_from(">H", f, 12)[0]
        s.case_temp = f_to_c(case) if unit_f else case
        s.altitude_unit = "ft" if f[14] == 1 else "m"
        s.altitude = struct.unpack_from(">H", f, 16)[0]
        s.settings = {"auto_start_stop": f[8], "temp_unit": f[10],
                      "altitude_unit": f[14], "high_altitude": f[15]}
        self._note_thresholds()
