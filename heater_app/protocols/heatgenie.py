"""HeatGenie / Boygu controller protocol (service 0x181A, register report AA .. F2).

Protocol constants, nibble-wise CRC16, register map, and E01-E16 fault mapping
adapted from Sebastian Majchrzak's MIT-licensed `diesel-heater-ble` /
`homeassistant-diesel-heater` (Copyright (c) 2025 Sebastian Majchrzak).
"""
from __future__ import annotations

import struct
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import (
    TEMP_UNITS, Capabilities, Protocol, SettingSpec,
    c_to_f, clamp, f_to_c, uuid16,
)

FRAME_PREFIX = 0xAA
STATUS_TYPE = 0xF2
CMD_BUTTON = 0x61
CMD_MANUAL_PUMP = 0x62
CMD_AUTO_UPDATE = 0x65
CMD_SHORT_PARAM = 0x66

BTN_ON = 1
BTN_OFF = 2
BTN_UNIT_C = 8
BTN_UNIT_F = 10
BTN_PUMP_ON = 11
BTN_PUMP_OFF = 12
PRIMING_SECONDS = 20

SHORT_RUN_MODE = 0
SHORT_TARGET_TEMP = 1
SHORT_TARGET_GEAR = 2
SHORT_TIMER_ADJUST = 3

UNSUPPORTED_TEMP = 32760


def heatgenie_crc16(data: bytes, end_exclusive: Optional[int] = None) -> int:
    """Nibble-wise CRC16-CCITT (poly 0x1021, init 0x0000) used by HeatGenie / Boygu."""
    end = len(data) if end_exclusive is None else end_exclusive
    crc = 0
    for i in range(end):
        val = data[i]
        for nibble in (val >> 4, val & 0x0F):
            crc ^= nibble << 12
            for _ in range(4):
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def build_heatgenie(cmd: int, first: int, second: int, third: int) -> bytes:
    """One 8-byte HeatGenie command frame with trailing big-endian nibble CRC16."""
    p = bytearray((FRAME_PREFIX, 0, cmd, first & 0xFF, second & 0xFF, third & 0xFF, 0, 0))
    crc = heatgenie_crc16(p, 6)
    p[6] = (crc >> 8) & 0xFF
    p[7] = crc & 0xFF
    return bytes(p)


def _default_nonce() -> Callable[[], int]:
    state = [0]

    def nxt() -> int:
        state[0] = (state[0] + 1) % 255
        return state[0]

    return nxt


class HeatGenieProtocol(Protocol):
    def __init__(
        self,
        clock: Optional[Callable[[], datetime]] = None,
        next_nonce: Optional[Callable[[], int]] = None,
    ) -> None:
        super().__init__()
        self.family = "HEATGENIE"
        self.service_uuid = uuid16(0x181A)
        self.write_uuid = ""
        self.notify_uuid = ""
        self._clock = clock or (lambda: datetime.now())
        self._next_nonce = next_nonce or _default_nonce()
        self.pump_active: bool = False
        self.fan_active: bool = False
        self.glow_plug_active: bool = False

    def status_request(self) -> bytes:
        return build_heatgenie(CMD_AUTO_UPDATE, 2, 20, 30)

    def cmd_power(self, on: bool) -> List[bytes]:
        return [build_heatgenie(CMD_BUTTON, BTN_ON if on else BTN_OFF, self._next_nonce() % 255, 0)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        codes = {"temperature": 0, "level": 1}
        if mode not in codes:
            raise ValueError(f"Unsupported mode {mode}")
        return [build_heatgenie(CMD_SHORT_PARAM, SHORT_RUN_MODE, 0, codes[mode])]

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self.capabilities().level_range
        return self.cmd_mode("level") + [
            build_heatgenie(CMD_SHORT_PARAM, SHORT_TARGET_GEAR, 0, clamp(int(n), lo, hi))
        ]

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self.capabilities().temp_range
        cc = clamp(float(c), lo, hi)
        unit_f = self.state.temp_unit == "F"
        value = c_to_f(cc) if unit_f else int(round(cc))
        return self.cmd_mode("temperature") + [
            build_heatgenie(CMD_SHORT_PARAM, SHORT_TARGET_TEMP, 1 if unit_f else 0, value)
        ]

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key == "temp_unit":
            btn = BTN_UNIT_F if value else BTN_UNIT_C
            return [build_heatgenie(CMD_BUTTON, btn, self._next_nonce() % 255, 0)]
        if key == "sync_clock":
            now = self._clock()  # the hour's top three bits are the weekday, Monday 0
            return [build_heatgenie(CMD_SHORT_PARAM, SHORT_TIMER_ADJUST, now.weekday() << 5 | now.hour, now.minute)]
        raise ValueError(f"Setting '{key}' is not supported by {self.family}")

    def cmd_prime_setup(self) -> bytes:
        return build_heatgenie(CMD_MANUAL_PUMP, PRIMING_SECONDS, self._next_nonce() % 255, 0)

    def cmd_prime_start(self) -> bytes:
        return build_heatgenie(CMD_BUTTON, BTN_PUMP_ON, self._next_nonce() % 255, 0)

    def cmd_prime_stop(self) -> bytes:
        return build_heatgenie(CMD_BUTTON, BTN_PUMP_OFF, self._next_nonce() % 255, 0)

    def cmd_prime_exit(self) -> bytes:
        return build_heatgenie(CMD_BUTTON, BTN_OFF, self._next_nonce() % 255, 0)

    def cmd_prime(self, start: bool) -> List[bytes]:
        if start:
            return [self.cmd_prime_setup(), self.cmd_prime_start()]
        return [self.cmd_prime_stop(), self.cmd_prime_exit()]

    def capabilities(self) -> Capabilities:
        return Capabilities(
            modes=["level", "temperature"],
            level_range=(1, 10),
            temp_range=(8, 36),
            supports_priming=True,
            settings=[
                SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                SettingSpec("sync_clock", "Sync heater clock to PC", "action"),
            ],
        )

    min_head_length: int = 8

    def is_partial_head(self, head: bytes) -> bool:
        return (
            1 <= len(head) < self.min_head_length
            and head[0] == FRAME_PREFIX
            and (len(head) < 2 or head[1] in (0, 9))
        )

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) < 8 or head[0] != FRAME_PREFIX:
            return None
        if head[1] == 0 and 0x40 <= head[2] <= 0x4F and heatgenie_crc16(head, 8) == 0:
            return 8
        if head[1] != 9 or head[7] != STATUS_TYPE:
            return None
        if len(head) >= 50 and heatgenie_crc16(head, 50) == 0:
            return 50
        return 52

    def parse(self, frame: bytes) -> bool:
        if len(frame) not in (50, 52) or frame[0] != FRAME_PREFIX or frame[1] != 9:
            return False
        base_len = 8 + 4 * (frame[1] + 1) + 2
        if base_len != 50 or frame[7] != STATUS_TYPE or not self._intact(frame):
            return False
        self._decode(frame)
        return True

    @staticmethod
    def _intact(frame: bytes) -> bool:
        """The reply to a button press carries a blank byte in its header, which fails the outer
        check; the registers have a check of their own, and they are all that is read."""
        return heatgenie_crc16(frame) == 0 or heatgenie_crc16(frame[8:50]) == 0

    def _decode(self, f: bytes) -> None:
        reg = 8
        s = self.state
        raw_state = f[reg + 0] & 0x0F
        s.phase_raw = raw_state
        s.phase = {
            0: "standby", 5: "standby", 9: "standby",
            1: "ignition",
            2: "running", 3: "running",
            4: "cooldown",
            7: "priming",
            8: "ventilation",
        }.get(raw_state, "unknown")
        s.power_on = raw_state in (1, 2, 3, 8)
        s.priming_remaining_s = struct.unpack_from("<H", f, reg + 12)[0] if raw_state == 7 else None

        flags = f[reg + 1]
        self.pump_active = bool(flags & 0x03)
        self.fan_active = bool(flags & 0x04)
        self.glow_plug_active = bool(flags & 0x08)
        unit_f = bool(flags & 0x10)
        s.temp_unit = "F" if unit_f else "C"
        s.mode = {0: "temperature", 1: "level"}.get((flags >> 5) & 0x03, "manual")

        s.voltage = round(struct.unpack_from("<H", f, reg + 2)[0] / 10.0, 1)
        s.altitude = struct.unpack_from("<H", f, reg + 4)[0]
        s.altitude_unit = "m"
        s.cabin_temp = round(struct.unpack_from("<h", f, reg + 6)[0] / 10.0, 1)
        s.case_temp = round(struct.unpack_from("<h", f, reg + 8)[0] / 10.0, 1)

        intake = struct.unpack_from("<h", f, reg + 16)[0]
        if intake != UNSUPPORTED_TEMP:
            s.info["Intake temp"] = f"{round(intake / 10.0, 1)} \u00B0C"
        else:
            s.info.pop("Intake temp", None)

        outlet = struct.unpack_from("<h", f, reg + 18)[0]
        if outlet != UNSUPPORTED_TEMP:
            s.info["Outlet temp"] = f"{round(outlet / 10.0, 1)} \u00B0C"
        else:
            s.info.pop("Outlet temp", None)

        raw_err = struct.unpack_from("<H", f, reg + 20)[0]
        err_bit = (raw_err & -raw_err) if raw_err else 0
        s.error_code = err_bit
        s.error_text = errors.describe("HEATGENIE", err_bit) if err_bit else ""

        s.set_level = f[reg + 32]
        raw_target = f[reg + 33]
        s.set_temp = f_to_c(raw_target) if unit_f else float(raw_target)
        s.settings = {"temp_unit": 1 if unit_f else 0}
