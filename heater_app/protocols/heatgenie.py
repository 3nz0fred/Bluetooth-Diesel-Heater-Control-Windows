"""HeatGenie / Boygu controller protocol (service 0x181A, register report AA .. F2).

Protocol constants, nibble-wise CRC16, register map, and E01-E16 fault mapping
adapted from Sebastian Majchrzak's MIT-licensed `diesel-heater-ble` /
`homeassistant-diesel-heater` (Copyright (c) 2025 Sebastian Majchrzak).
"""
from __future__ import annotations

import random
import struct
from datetime import datetime
from typing import Callable, List, Optional

from . import errors
from .base import (
    TEMP_UNITS, Capabilities, Protocol, SettingSpec, Timer, TimerSpec,
    c_to_f, clamp, f_to_c, uuid16,
)

FRAME_PREFIX = 0xAA
VERSION_TYPE, STATUS_TYPE, PARAM_TYPE, TIMER_TYPE = 0xF1, 0xF2, 0xF3, 0xF5   # report kinds, also their addresses
CMD_BUTTON = 0x61
CMD_MANUAL_PUMP = 0x62
CMD_READ = 0x64
CMD_AUTO_UPDATE = 0x65
CMD_SHORT_PARAM = 0x66

BTN_ON = 1
BTN_OFF = 2
BTN_UNIT_C = 8
BTN_FAN_ON = 9
BTN_UNIT_F = 10
BTN_PUMP_ON = 11
BTN_PUMP_OFF = 12
PRIMING_SECONDS = 20
IDLE = 5                      # the only state the maker's app starts priming or the fan, or switches start / stop, in

SHORT_RUN_MODE = 0
SHORT_TARGET_TEMP = 1
SHORT_TARGET_GEAR = 2
SHORT_TIMER_ADJUST = 3
SHORT_TEMP_DIFF = 4

RUN_MODES = {0: "temperature", 1: "level", 2: "start_stop"}
START_STOP_FITTED = 165
ALTITUDE_FAULT = 8000         # from here up the reading is a fault, not metres
POWERS, PUMPS = ("2 kW", "5 kW", "8 kW"), ("16 ml", "22 ml", "28 ml")      # the maker's app never reads "3 kW"
BATTERIES = ("12 V", "24 V", "Automatic", "Automatic")
ALTITUDE_FITTED = 0x80        # in the configuration byte
PRIME_FAULTS = (128, 512)     # flame-out and failed ignition: what running dry leaves behind
_SHORT_OPEN = {1: "short circuit", 2: "open circuit"}
FAULT_DETAILS = {4: _SHORT_OPEN, 8: _SHORT_OPEN, 32: {**_SHORT_OPEN, 3: "speed not sensed"}, 256: _SHORT_OPEN}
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


def _read(kind: int, count: int) -> bytes:
    return build_heatgenie(CMD_READ, kind, 0, count)


def _default_nonce() -> Callable[[], int]:
    state = [random.randrange(255)]      # as the maker's app: the heater ignores a number it has just seen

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
        self._start_stop = False                # automatic start / stop is fitted
        self._timer_report: Optional[bytes] = None
        self._prime_s = PRIMING_SECONDS

    def status_request(self) -> bytes:
        return build_heatgenie(CMD_AUTO_UPDATE, 2, 20, 30)

    def cmd_power(self, on: bool) -> List[bytes]:
        return [build_heatgenie(CMD_BUTTON, BTN_ON if on else BTN_OFF, self._next_nonce() % 255, 0)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        codes = {name: code for code, name in RUN_MODES.items()}
        if mode == "ventilation":
            if self.state.phase != "ventilation":
                self._need_idle("Fan only")
            return [self._button(BTN_FAN_ON)]
        if mode not in codes or (mode == "start_stop" and not self._start_stop):
            raise ValueError(f"Unsupported mode {mode}")
        if self.state.phase == "priming":
            raise ValueError("Stop priming first.")
        if (mode == "start_stop") != (self.state.mode == "start_stop"):
            self._need_idle("Automatic start / stop", "switched")
        elif mode != "start_stop":
            self._need_stop()
        return [build_heatgenie(CMD_SHORT_PARAM, SHORT_RUN_MODE, 0, codes[mode])]

    def _need_idle(self, what: str, verb: str = "started") -> None:
        if self.state.phase_raw != IDLE:
            raise ValueError(f"{what} can only be {verb} while the heater is off and has cooled down.")

    @property
    def stop_only(self) -> Optional[str]:
        code = self.state.error_code or 0
        return None if code in (0, *PRIME_FAULTS) else "Clear the heater's fault first."

    def _button(self, button: int) -> bytes:
        return build_heatgenie(CMD_BUTTON, button, self._next_nonce() % 255, 0)

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self.capabilities().level_range
        if self.state.phase == "ventilation":          # the fan has five steps, numbered in twos
            return [build_heatgenie(CMD_SHORT_PARAM, SHORT_TARGET_GEAR, 0, clamp((int(n) + 1) // 2 * 2, lo, hi))]
        return self.cmd_mode("level") + [
            build_heatgenie(CMD_SHORT_PARAM, SHORT_TARGET_GEAR, 0, clamp(int(n), lo, hi))
        ]

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self.capabilities().temp_range
        cc = clamp(float(c), lo, hi)
        unit_f = self.state.temp_unit == "F"
        value = c_to_f(cc) if unit_f else int(round(cc))
        return ([] if self.state.mode == "start_stop" else self.cmd_mode("temperature")) + [
            build_heatgenie(CMD_SHORT_PARAM, SHORT_TARGET_TEMP, 1 if unit_f else 0, value)
        ]

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key == "temp_unit":
            btn = BTN_UNIT_F if value else BTN_UNIT_C
            return [build_heatgenie(CMD_BUTTON, btn, self._next_nonce() % 255, 0)]
        if key == "prime_seconds":               # sent with the next priming
            self._prime_s = self.state.settings[key] = int(clamp(value, PRIMING_SECONDS, 120))
            return []
        if key == "startup_temp_diff":
            unit_f = self.state.temp_unit == "F"
            return [build_heatgenie(CMD_SHORT_PARAM, SHORT_TEMP_DIFF, int(unit_f), int(value))]
        if key == "sync_clock":
            now = self._clock()  # the hour's top three bits are the weekday, Monday 0
            return [build_heatgenie(CMD_SHORT_PARAM, SHORT_TIMER_ADJUST, now.weekday() << 5 | now.hour, now.minute)]
        raise ValueError(f"Setting '{key}' is not supported by {self.family}")

    def cmd_timers(self, items: list) -> List[bytes]:
        wanted = self._check_timers(items)
        data = bytearray((self._timer_report or b"")[8:-4])
        for i, t in enumerate(wanted):
            data[5 * i:5 * i + 5] = bytes(((4 if t.repeat else 3) if t.enabled else 0,
                                           t.on // 60, t.on % 60, t.off // 60, t.off % 60))
        head = bytes((FRAME_PREFIX, len(data) // 4 - 1, 0xFF, self._next_nonce() % 255))
        f = head + (self._timer_report or b"")[4:8] + bytes(data)
        f += struct.pack(">H", heatgenie_crc16(bytes(data)))
        return self.cmd_setting("sync_clock", 0) + [f + struct.pack(">H", heatgenie_crc16(f)), self._read_timers()]

    def cmd_prime_setup(self) -> bytes:
        return build_heatgenie(CMD_MANUAL_PUMP, self._prime_s, self._next_nonce() % 255, 0)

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
        s = self.state
        difference = []
        if "startup_temp_diff" in s.settings and s.mode == "start_stop":
            f = s.temp_unit == "F"
            lo, top = (5, 27) if f else (3, 15)
            difference = [SettingSpec("startup_temp_diff", "Restart below target by", "int",
                                      min=lo, max=top, unit="F" if f else "C",
                                      help="Used by automatic start / stop.")]
        return Capabilities(
            modes=["level", "temperature"] + (["start_stop"] if self._start_stop else [])
            + (["ventilation"] if s.mode != "start_stop" else []),
            level_range=(2 if s.phase == "ventilation" else 1, 10),
            level_step=2 if s.phase == "ventilation" else 1,
            temp_range=(15 if s.mode == "start_stop" else 10, 40),
            supports_priming=s.mode != "start_stop" or s.phase == "priming",
            prime_faults=PRIME_FAULTS,
            timers=TimerSpec(7, per_day=True, once=True) if s.timers is not None else None,
            settings=[
                SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
                *difference,
                SettingSpec("prime_seconds", "Priming time (seconds)", "int", min=PRIMING_SECONDS, max=120, step=10,
                            help="How long Prime pump runs. Goes back to 20 when you reconnect."),
                SettingSpec("sync_clock", "Sync heater clock to PC", "action"),
            ],
        )

    min_head_length: int = 8

    def is_partial_head(self, head: bytes) -> bool:
        return (
            1 <= len(head) < self.min_head_length
            and head[0] == FRAME_PREFIX
            and (len(head) < 2 or head[1] <= 15)
        )

    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) < 8 or head[0] != FRAME_PREFIX:
            return None
        if head[1] == 0 and 0x40 <= head[2] <= 0x4F and heatgenie_crc16(head, 8) == 0:
            return 8
        if head[1] <= 15 and head[7] in (VERSION_TYPE, PARAM_TYPE, TIMER_TYPE):
            return 16 + 4 * head[1]
        if head[1] != 9 or head[7] != STATUS_TYPE:
            return None
        if len(head) >= 50 and heatgenie_crc16(head, 50) == 0:
            return 50
        return 52

    def _decode_extra(self, f: bytes) -> None:
        if len(f) != 16 + 4 * f[1] or heatgenie_crc16(f) != 0:
            return
        regs, info = f[8:-4], self.state.info
        if f[7] == VERSION_TYPE:
            text = "".join(chr(b) for b in regs.split(b"\0")[0] if 32 <= b < 127).strip()
            if text:
                info["Firmware"] = text
        elif f[7] == PARAM_TYPE and len(regs) > 4:
            v = regs[4]
            for name, table, at in (("Rated power", POWERS, 2), ("Pump type", PUMPS, 4), ("Battery", BATTERIES, 6)):
                if v >> at & 3 < len(table):
                    info[name] = table[v >> at & 3]
        elif f[7] == TIMER_TYPE and len(regs) >= 35:
            self._timer_report = f
            slots = [regs[i:i + 5] for i in range(0, 35, 5)]
            self.state.timers = [Timer(t[0] != 0, 1 << i, (t[1] * 60 + t[2]) % 1440, (t[3] * 60 + t[4]) % 1440,
                                       repeat=t[0] not in (1, 2, 3)) for i, t in enumerate(slots)]

    def parse(self, frame: bytes) -> bool:
        if (len(frame) >= 16 and frame[0] == FRAME_PREFIX and frame[1] <= 15
                and frame[7] in (VERSION_TYPE, PARAM_TYPE, TIMER_TYPE)):
            self._decode_extra(frame)
            return False
        if len(frame) not in (50, 52) or frame[0] != FRAME_PREFIX or frame[1] != 9:
            return False
        base_len = 8 + 4 * (frame[1] + 1) + 2
        if base_len != 50 or frame[7] != STATUS_TYPE or not self._intact(frame):
            return False
        self._decode(frame)
        self._ask()
        return True

    def _read_timers(self) -> bytes:
        return _read(TIMER_TYPE, 10)

    def _unanswered(self) -> List[bytes]:
        info = self.state.info
        return (([_read(VERSION_TYPE, 15)] if "Firmware" not in info else [])
                + ([_read(PARAM_TYPE, 5)] if "Rated power" not in info else []) + super()._unanswered())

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
            0: "standby", 5: "standby",
            1: "ignition",
            2: "running", 3: "running",
            4: "cooldown",
            6: "fault",
            7: "priming",
            8: "ventilation",
        }.get(raw_state, "unknown")
        s.power_on = raw_state in (1, 2, 3, 8)
        s.priming_remaining_s = struct.unpack_from("<H", f, reg + 12)[0] if raw_state == 7 else None

        flags = f[reg + 1]
        self.pump_active = bool(flags & 0x03)
        self.fan_active = bool(flags & 0x04)
        self.glow_plug_active = bool(flags & 0x08)
        s.pump_on, s.glow_on = self.pump_active, self.glow_plug_active
        unit_f = bool(flags & 0x10)
        s.temp_unit = "F" if unit_f else "C"
        s.mode = "ventilation" if raw_state == 8 else RUN_MODES.get((flags >> 5) & 0x03, "manual")
        if raw_state in (9, 10):      # start / stop mode: chosen, or on and waiting for the room to cool
            s.power_on = bool(flags & 0x80)
            s.phase = "waiting" if s.power_on else "standby"

        s.voltage = round(struct.unpack_from("<H", f, reg + 2)[0] / 10.0, 1)
        altitude = struct.unpack_from("<H", f, reg + 4)[0]
        fitted = bool(f[reg + 23] & ALTITUDE_FITTED)      # without the sensor these bytes hold a fixed 800
        s.altitude = altitude if fitted and altitude < ALTITUDE_FAULT else None
        s.info.pop("Altitude sensor", None)
        if fitted and s.altitude is None:
            s.info["Altitude sensor"] = "Fault"
        s.altitude_unit = "m"
        pump, plug, rpm = struct.unpack_from("<HHH", f, reg + 10)
        s.info["Fuel pump"] = f"{pump / 10} Hz"
        s.info["Fan speed"] = f"{rpm} rpm"
        s.info.pop("Glow plug", None)
        if raw_state != 7:                      # while priming these bytes hold the countdown
            s.info["Glow plug"] = f"{plug / 10} W"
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
        detail = FAULT_DETAILS.get(err_bit, {}).get(f[reg + 28] & 3)
        if detail:
            s.error_text += ": " + detail

        s.set_level = f[reg + 32]
        raw_target = f[reg + 33]
        s.set_temp = f_to_c(raw_target) if unit_f else float(raw_target)
        s.settings = {"temp_unit": 1 if unit_f else 0, "prime_seconds": self._prime_s}
        self._start_stop = f[reg + 30] == START_STOP_FITTED
        if s.mode == "start_stop" and not self._start_stop:
            s.mode = None                       # the maker's app calls this a false report
        if self._start_stop:
            s.settings["startup_temp_diff"] = f[reg + 31]
