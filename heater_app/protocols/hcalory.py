"""Hcalory "MVP1" (legacy, W1 and similar). FFF0 service, WRITE = FFF2, NOTIFY = FFF1.
Frame: 00 02 00 01 00 01 00 | dpID (0E 04) | 00 00 | LEN | payload | CHK.
"""
from __future__ import annotations

import struct
from typing import List, Optional

from . import errors
from .base import Capabilities, Protocol, c_to_f, clamp, f_to_c, uuid16

OP_QUERY = 0x00
OP_STOP = 0x01
OP_START = 0x02
OP_UP = 0x03
OP_DOWN = 0x04
OP_MODE_TEMP = 0x06
OP_MODE_LEVEL = 0x07
HCALORY_PREFIX = bytes((0, 2, 0, 1, 0, 1, 0))
STATUS_MIN = 32  # the last field read is bytes 30-31


def build_hcalory(arg: int) -> bytes:
    """One 22-byte dpID 0E04 command; the checksum covers bytes 8 through the end of the payload."""
    f = bytearray(22)
    f[:len(HCALORY_PREFIX)] = HCALORY_PREFIX
    f[7] = 0x0E
    f[8] = 0x04
    f[11] = 0x09
    f[20] = arg & 0xFF
    f[21] = sum(f[8:21]) & 0xFF
    return bytes(f)


def has_hcalory_prefix(frame: bytes) -> bool:
    return len(frame) >= len(HCALORY_PREFIX) and frame[:len(HCALORY_PREFIX)] == HCALORY_PREFIX


class HcaloryProtocol(Protocol):
    family = "HCALORY"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF2)
    notify_uuid = uuid16(0xFFF1)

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
            settings=[],
        )

    min_head_length: int = 12

    def is_partial_head(self, head: bytes) -> bool:
        if not head or len(head) >= self.min_head_length:
            return False
        n = min(len(head), len(HCALORY_PREFIX))
        return head[:n] == HCALORY_PREFIX[:n]

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) < 12 or not has_hcalory_prefix(head):
            return None
        return 12 + head[11] + 1

    def parse(self, frame: bytes) -> bool:
        if len(frame) < STATUS_MIN or not has_hcalory_prefix(frame):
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
            if m == 1:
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
