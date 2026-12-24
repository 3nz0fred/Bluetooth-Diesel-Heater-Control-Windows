"""Sunster Neo / DZ06 (HTB1, TB10 Pink with S-DZ06 switch + A322 board).

FFF0 service, WRITE = FFF1, NOTIFY = FFF2. Frames: HEAD LEN ... CRC16/MODBUS (BE).
Only partly documented: unmapped status bytes are left for the diagnostics log.
"""
from __future__ import annotations

import calendar
import struct
import time
from typing import Callable, List, Optional

from . import errors
from .base import Capabilities, Protocol, clamp, uuid16

OP_POLL, OP_SET, OP_ON, OP_OFF = 0x00, 0x51, 0x5A, 0x5C
RUN_TYPES = {1: "level", 2: "temperature"}
RUN_CODES = {"level": 1, "temperature": 2}
PHASES = {0: "off", 1: "self_test", 2: "ignition", 3: "ignition", 4: "ignition", 5: "running",
          6: "cooldown", 7: "cooldown", 8: "cooldown", 160: "standby", 170: "cleaning", 171: "ventilation"}
ON_STATES = {1, 2, 3, 4, 5, 170, 171}
OFF_STATES = {0, 6, 7, 8, 160}
LEVEL_TARGETS = (8, 11, 14, 17, 20, 23, 26, 29, 32, 35)
NEO_TANKS = (5, 7, 9, 10, 15, 20)   # litres, by the number the heater reports
NEO_PUMPS = (16, 22, 28, 32)        # ml


def neo_level_target(level: int) -> int:
    return LEVEL_TARGETS[clamp(int(level), 1, 10) - 1]


def neo_level(target: int) -> Optional[int]:
    """The manual level a reported target stands for; None below the first."""
    return min(10, 1 + (target - 8) // 3) if target >= 8 else None


def _choice(raw: int, options: tuple, unit: str) -> str:
    return f"{options[raw]} {unit}" if raw < len(options) else f"Unknown ({raw})"


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _with_crc(body: bytes) -> bytes:
    return body + struct.pack(">H", crc16_modbus(body))


def control(opcode: int, run_type: int, target: int, altitude: int) -> bytes:
    body = bytes([0xA5, 0x09, 0x01, opcode, run_type & 0xFF, int(target) & 0xFF]) \
        + struct.pack(">H", int(altitude) & 0xFFFF) + b"\x01"
    return _with_crc(body)


def _local_epoch() -> int:
    return calendar.timegm(time.localtime())


class NeoProtocol(Protocol):
    family = "NEO"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF1)
    notify_uuid = uuid16(0xFFF2)

    def __init__(self, password: int = 100000000,
                 now: Optional[Callable[[], int]] = None) -> None:
        super().__init__()
        self.password = int(password)
        self._now = now or _local_epoch
        self._range = (8, 36)
        self._manual: Optional[int] = None  # the target last reported in level mode
        self._air = False

    # -- framing ------------------------------------------------------------
    def _startup(self, op: int, with_password: bool) -> bytes:
        pw = struct.pack(">I", self.password & 0xFFFFFFFF) if with_password else bytes(4)
        body = bytes([0x29, 0x0D, op, 0x00]) + struct.pack(">I", self._now() & 0xFFFFFFFF) \
            + pw + b"\x01"
        return _with_crc(body)

    def handshake(self) -> List[bytes]:
        return [self._startup(0x5C, True), self._startup(0xFF, False), self._startup(0x5D, True)]

    def _run_type(self) -> int:
        return RUN_CODES.get(self.state.mode or "", 1)

    def _target(self, run_type: int) -> int:
        s = self.state
        if run_type == 2:
            return int(round(s.set_temp)) if s.set_temp is not None else self._range[0]
        if self._manual is not None and neo_level(self._manual) == s.set_level:
            return self._manual
        return clamp(neo_level_target(s.set_level or 1), *self._range)

    def _note_level(self, target: int) -> None:
        self._manual = target
        self.state.set_level = neo_level(target) or self.state.set_level

    def _alt(self) -> int:
        return self.state.altitude or 0

    def _ctl(self, opcode: int, run_type: Optional[int] = None,
             target: Optional[int] = None) -> bytes:
        if opcode not in (OP_POLL, OP_OFF) and self.state.altitude is None:
            # every control frame restates altitude; never guess it — except to stop,
            # which must always be possible (emergency stop)
            raise ValueError("Waiting for the heater to report its altitude setting first.")
        rt = run_type if run_type is not None else self._run_type()
        tg = target if target is not None else self._target(rt)
        return control(opcode, rt, tg, self._alt())

    def status_request(self) -> bytes:
        return self._ctl(OP_POLL)

    # -- control ------------------------------------------------------------
    def cmd_power(self, on: bool) -> List[bytes]:
        return [self._ctl(OP_ON if on else OP_OFF)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode not in RUN_CODES:
            raise ValueError(f"Unsupported mode {mode}")
        rt = RUN_CODES[mode]
        return [self._ctl(OP_SET, rt, self._target(rt))]

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        return [self._ctl(OP_SET, 1, clamp(neo_level_target(clamp(int(n), lo, hi)), *self._range))]

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._range
        return [self._ctl(OP_SET, 2, int(round(clamp(c, lo, hi))))]

    def capabilities(self) -> Capabilities:
        return Capabilities(modes=["level", "temperature"], temp_range=self._range, settings=[])

    # -- parsing ------------------------------------------------------------
    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 2 and head[0] in (0x5A, 0x5C, 0xA5, 0x5D):
            n = head[1] + 2
            return n if n >= 4 else None
        return None

    def parse(self, frame: bytes) -> bool:
        if len(frame) < 4 or frame[1] != len(frame) - 2:
            return False
        try:
            head = frame[0]
            if head == 0x5A and len(frame) == 39:
                self._parse_status(frame)
                return True
            if head == 0x5C and len(frame) >= 6:
                self._air = frame[2] == 1
                lo, hi = frame[4], frame[5]
                if 0 < lo < hi <= 99:
                    self._range = (lo, hi)
                if len(frame) >= 17:
                    self._parse_config(frame)
            elif head == 0xA5 and len(frame) >= 8:
                if frame[4] in RUN_TYPES:
                    self.state.mode = RUN_TYPES[frame[4]]
                    if frame[4] == 2:
                        self.state.set_temp = frame[5]
                    else:
                        self._note_level(frame[5])
                self.state.altitude = struct.unpack_from(">H", frame, 6)[0]
            elif head == 0x5D:
                self.state.info["Board info"] = frame[2:-2].hex(" ")
        except (IndexError, struct.error):
            return False
        return False

    def _parse_config(self, f: bytes) -> None:
        if all(f[i] == 0 for i in range(13, 17)):
            return
        info = self.state.info
        info["Work mode"] = {1: "Normal", 2: "Max heat"}.get(f[13], f"Unknown ({f[13]})")
        info["Auto start/stop"] = {0: "Off", 1: "On"}.get(f[14], f"Unknown ({f[14]})")
        info["Tank"] = _choice(f[15], NEO_TANKS, "L")
        info["Pump flow"] = _choice(f[16], NEO_PUMPS, "ml")

    def _parse_status(self, f: bytes) -> None:
        s = self.state
        raw = f[3]
        s.phase_raw = raw
        s.phase = PHASES.get(raw, "unknown")
        if raw in ON_STATES:
            s.power_on = True
        elif raw in OFF_STATES:
            s.power_on = False
        volts = (f[5] << 8) | f[6]        # 24 V systems need both bytes; on older units byte 5 is something else
        s.voltage = round((volts if volts <= 320 else f[6]) / 10, 1)
        run_type = f[34]
        if run_type in RUN_TYPES:
            s.mode = RUN_TYPES[run_type]
        if s.mode == "temperature":
            s.set_temp = f[15]
        else:
            self._note_level(f[15])
        if s.mode == "level" and s.set_level is not None and 1 <= s.set_level <= 10:
            s.info["Level target"] = f"{neo_level_target(s.set_level)} °C"
        else:
            s.info.pop("Level target", None)
        s.altitude = struct.unpack_from(">H", f, 32)[0]
        s.cabin_temp = struct.unpack_from("b", f, 35)[0]
        s.error_code = f[4] - 1 if f[4] > 1 else f[4]
        if self._air:
            s.error_text = errors.describe("NEO", s.error_code)
        else:  # other controllers use the same numbers, but we have no list for them
            s.error_text = f"Fault E{s.error_code:02d}" if s.error_code else ""
        s.info["Run state (raw)"] = str(raw)
