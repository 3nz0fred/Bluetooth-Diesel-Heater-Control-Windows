"""FDIK A5.0. FFF0 service, WRITE = FFF2, NOTIFY = FFF1; no PIN.

Written from the protocol notes and hardware captures published by Menno000
(github.com/Menno000/fdik_heater). Power is a toggle, level and target are steps.
"""
from __future__ import annotations

from typing import List, Optional

from . import errors
from .abba import ToggleProtocol
from .base import Capabilities, SettingSpec, clamp, uuid16

POWER, UP, DOWN, MODE_LEVEL, MODE_TEMP = 1, 2, 3, 5, 6
PUMP = 4
STATUS, SETTING, FAULT = 0xBD, 0xDD, 0xED
PHASES = {0: "standby", 1: "running", 2: "cooldown", 4: "ventilation"}
FAULT_CLEARS_AFTER = 5      # status replies in a row without the fault


def _build(op: int, arg: int) -> bytes:
    p = bytes((0xAA, 0x55, 2 if op == 0xCC else 3, op, arg))
    return p + bytes((sum(p) & 0xFF,))


def valid_fdik(f: bytes, kinds=(STATUS, SETTING, FAULT)) -> bool:
    return (len(f) == 7 and f[0] == 0xAA and f[1] == 0x55 and f[2] in kinds
            and sum(f[:-1]) & 0xFF == f[-1])


class FDIKProtocol(ToggleProtocol):
    family = "FDIK"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF2)
    notify_uuid = uuid16(0xFFF1)
    stepped = ("level", "temperature")
    power_frame = _build(0xBB, POWER)

    def __init__(self) -> None:
        super().__init__()
        self._since_fault = 0
        self._setting_seq = 0

    def step_sequence(self, status_seq: int) -> int:
        return self._setting_seq

    def status_request(self) -> bytes:
        return _build(0xCC, 0)

    def cmd_power(self, on: bool) -> List[bytes]:
        if on and self.state.phase == "cooldown":
            raise ValueError("The heater is still cooling down. Start it once it is in standby.")
        return super().cmd_power(on)

    def cmd_mode(self, mode: str) -> List[bytes]:
        keys = {"level": MODE_LEVEL, "temperature": MODE_TEMP}
        if mode not in keys:
            raise ValueError(f"Unsupported mode {mode}")
        return [] if self.state.mode == mode else [_build(0xBB, keys[mode])]

    def step_value(self, kind: str) -> Optional[int]:
        if self.state.mode != kind:
            return None
        v = self.state.set_level if kind == "level" else self.state.set_temp
        return None if v is None else int(v)

    def cmd_step(self, kind: str, up: bool) -> bytes:
        return _build(0xBB, UP if up else DOWN)

    def _steps(self, kind: str, target: int) -> List[bytes]:
        current = self.step_value(kind)
        if current is None:
            raise ValueError(f"Switch to {kind} mode and wait for the heater to report it first.")
        return [self.cmd_step(kind, target > current)] * abs(target - current)

    def cmd_level(self, n: int) -> List[bytes]:
        return self._steps("level", self.step_target("level", n))

    def cmd_temp(self, c: float) -> List[bytes]:
        return self._steps("temperature", self.step_target("temperature", c))

    def capabilities(self) -> Capabilities:
        pump = SettingSpec("fuel_pump", "Fuel pump", "action", button="Press",
                           help="Fills the fuel line, like the pump button in the heater's own app. The heater doesn't "
                                "report whether its pump is running, so stay beside it.",
                           confirm="The app can't see or stop the pump once it runs. Are you beside the heater, "
                                   "able to switch it off?")
        return Capabilities(modes=["level", "temperature"], level_range=(1, 6), absolute_level=False,
                            settings=[pump] if self._idle() else [])

    def _idle(self) -> bool:
        return self.state.power_on is False and self.state.phase == "standby"

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key != "fuel_pump":
            return super().cmd_setting(key, value)
        if not self._idle():
            raise ValueError("The fuel pump button only works while the heater is off and has cooled down.")
        return [_build(0xBB, PUMP)]

    def frame_length(self, head: bytes) -> Optional[int]:
        return 7 if valid_fdik(head[:7]) else None

    def parse(self, frame: bytes) -> bool:
        if not valid_fdik(frame):
            return False
        s = self.state
        kind, a, b, c = frame[2:6]
        if kind == STATUS:
            s.phase_raw, s.phase = a, PHASES.get(a, "unknown")
            s.power_on = a in (1, 4) if a in PHASES else None
            s.cabin_temp, s.voltage, s.temp_unit = b - 30, c, "C"
            self._toggle_seen()
            self._since_fault += 1
            if self._since_fault > FAULT_CLEARS_AFTER or not s.error_code:
                s.error_code, s.error_text = 0, ""
        elif kind == SETTING:
            if a not in (0, 1) or (a == 0 and not 1 <= b <= 6):
                return False
            self._setting_seq += 1
            if a:
                s.mode, s.set_temp, s.gear = "temperature", b, c
            else:
                s.mode, s.set_level, s.gear = "level", b, None      # c only picks a picture in the maker's app
        else:
            self._since_fault = 0
            s.error_code, s.error_text = a, errors.describe("FDIK", a)
        return True
