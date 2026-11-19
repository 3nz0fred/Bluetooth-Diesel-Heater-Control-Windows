"""Demo heater: an AA66-encrypted heater with simple thermal physics.

`SimHeater` is the synchronous model (frames in, frames out, advance time);
`SimTransport` wraps it in the same async surface as `BleTransport`.
"""
from __future__ import annotations

import asyncio
import random
import struct
import time
from typing import Callable, Dict, List, Optional, Set

from .protocols.aa import xor_password
from .protocols.base import c_to_f, clamp, f_to_c, uuid16

OUTSIDE_C = 4.0
SELF_TEST_S, IGNITION_S, COOLDOWN_S = 4.0, 15.0, 35.0
STEP_CODES = {"standby": 0, "self_test": 1, "ignition": 2, "running": 3, "cooldown": 4, "ventilation": 6}


class SimHeater:
    def __init__(self, cabin: float = 11.5, pin: int = 1234) -> None:
        self.pin = pin
        self.phase = "standby"
        self.phase_t = 0.0
        self.mode = 1                  # 1 level, 2 temperature
        self.set_level = 5
        self.set_temp = 22.0           # degC
        self.cabin = cabin
        self.case = cabin
        self.voltage = 12.8
        self.altitude = 120
        self.co = 0
        self.settings: Dict[str, int] = {
            "language": 0, "temp_unit": 0, "tank_volume": 4, "pump_type": 1,
            "altitude_unit": 0, "auto_start_stop": 0, "temp_offset": 0, "backlight": 80,
            "timer_start": 0, "timer_duration": 0, "timer_enabled": 0,
        }
        self.clock_offset_min = 0

    # -- commands -----------------------------------------------------------
    def handle(self, frame: bytes) -> List[bytes]:
        if len(frame) != 8 or frame[0] != 0xAA or frame[1] != 0x55:
            return []
        if sum(frame[2:7]) % 256 != frame[7]:
            return []
        if frame[2] * 100 + frame[3] != self.pin:
            return []
        cmd = frame[4]
        arg = frame[5] | (frame[6] << 8)
        signed = arg - 0x10000 if arg & 0x8000 else arg
        if cmd == 1:
            return [self.frame()]
        if cmd == 2 and arg == 3:
            if self.phase == "standby":       # fan only: no fuel, no glow plug
                self.mode = 3
                self._enter("ventilation")
        elif cmd == 2 and arg in (1, 2):
            self.mode = arg
            if self.phase == "ventilation":
                self._enter("standby")
        elif cmd == 3:
            self._power(bool(arg))
        elif cmd == 4:
            if self.mode == 1:
                self.set_level = int(clamp(arg, 1, 10))
            else:
                c = f_to_c(arg) if self.settings["temp_unit"] == 1 else arg
                self.set_temp = float(clamp(c, 8, 36))
        elif cmd == 10:
            now = time.localtime()
            self.clock_offset_min = arg - (now.tm_hour * 60 + now.tm_min)
        else:
            key = {11: "timer_start", 12: "timer_duration", 13: "timer_enabled", 14: "language",
                   15: "temp_unit", 16: "tank_volume", 17: "pump_type", 18: "auto_start_stop",
                   19: "altitude_unit", 20: "temp_offset", 21: "backlight"}.get(cmd)
            if key:
                self.settings[key] = signed if key == "temp_offset" else arg
        return []

    def _power(self, on: bool) -> None:
        if on and self.phase in ("standby", "cooldown"):
            self._enter("self_test")
        elif not on and self.phase in ("self_test", "ignition", "running"):
            self._enter("cooldown")
        elif not on and self.phase == "ventilation":
            self._enter("standby")

    def _enter(self, phase: str) -> None:
        self.phase, self.phase_t = phase, 0.0

    # -- physics ------------------------------------------------------------
    def gear(self) -> int:
        if self.mode == 1:
            return self.set_level
        return int(clamp(round(2 + (self.set_temp - self.cabin) * 1.5), 1, 10))

    def advance(self, seconds: float) -> None:
        while seconds > 0:
            dt = min(0.5, seconds)
            seconds -= dt
            self._step(dt)

    def _step(self, dt: float) -> None:
        self.phase_t += dt
        if self.phase == "self_test" and self.phase_t >= SELF_TEST_S:
            self._enter("ignition")
        elif self.phase == "ignition" and self.phase_t >= IGNITION_S:
            self._enter("running")
        elif self.phase == "cooldown" and self.phase_t >= COOLDOWN_S:
            self._enter("standby")

        gear = self.gear()
        heat = {"running": 0.012 * gear, "ignition": 0.003, "cooldown": 0.004}.get(self.phase, 0.0)
        self.cabin += (heat - 0.004 * (self.cabin - OUTSIDE_C)) * dt

        if self.phase == "running":
            target, tau = 110 + 10 * gear, 12.0
        elif self.phase == "ignition":
            target, tau = self.cabin + 70 * (self.phase_t / IGNITION_S), 6.0
        else:
            target, tau = self.cabin, 14.0
        self.case += (target - self.case) * min(1.0, dt / tau)

        sag = 0.9 if self.phase == "ignition" else (0.03 * gear if self.phase == "running" else 0.0)
        self.voltage = 12.8 - sag + random.uniform(-0.04, 0.04)
        self.co = random.randint(1, 3) if self.phase == "running" else 0

    # -- status frame -------------------------------------------------------
    def frame(self) -> bytes:
        f = bytearray(48)
        f[0], f[1] = 0xAA, 0x66
        f[3] = 1 if self.phase in ("self_test", "ignition", "running", "ventilation") else 0
        f[5] = STEP_CODES[self.phase]
        f[6:8] = struct.pack(">H", self.altitude * 10)
        f[8] = self.mode
        unit_f = self.settings["temp_unit"] == 1
        f[9] = c_to_f(self.set_temp) if unit_f else int(round(self.set_temp))
        f[10] = self.set_level if self.mode == 1 else self.gear()
        f[11:13] = struct.pack(">H", int(round(self.voltage * 10)))
        f[13:15] = struct.pack(">h", int(round(self.case)))
        now = time.localtime()
        f[19:21] = struct.pack(">H", (now.tm_hour * 60 + now.tm_min + self.clock_offset_min) % 1440)
        st = self.settings
        f[21:23] = struct.pack(">H", st["timer_start"])
        f[23:25] = struct.pack(">H", st["timer_duration"])
        f[25] = st["timer_enabled"]
        f[26], f[27], f[28], f[29] = st["language"], st["temp_unit"], st["tank_volume"], st["pump_type"]
        f[30], f[31] = st["altitude_unit"], st["auto_start_stop"]
        cabin = self.cabin + st["temp_offset"]
        f[32:34] = struct.pack(">h", int(round(cabin * 10)))
        f[34] = st["temp_offset"] & 0xFF
        f[36] = st["backlight"]
        f[37] = 1
        f[38:40] = struct.pack(">H", self.co)
        f[40:44] = struct.pack("<I", 0x0008A322)
        f[44] = 1
        return xor_password(bytes(f))


class SimTransport:
    """Async stand-in for BleTransport, backed by SimHeater."""

    mac: Optional[str] = None

    def __init__(self, time_scale: float = 1.0, heater: Optional[SimHeater] = None) -> None:
        self.time_scale = time_scale
        self.heater = heater or SimHeater()
        self._on_frame: Optional[Callable[[bytes], None]] = None
        self._ticker: Optional[asyncio.Task] = None

    async def scan(self, timeout: float = 0.0) -> List[dict]:
        return [{"address": "DEMO", "name": "Sunster 8 kW (demo)", "rssi": -42, "heater_hint": True}]

    async def connect(self, address, on_frame, on_disconnect) -> Dict[str, Set[str]]:
        self._on_frame = on_frame
        await asyncio.sleep(0.3)
        self._ticker = asyncio.get_running_loop().create_task(self._tick())
        return {uuid16(0xFFE1): {"read", "write", "notify"}}

    async def start_notify(self, uuid: str) -> None:
        pass

    async def write(self, uuid: str, data: bytes) -> None:
        loop = asyncio.get_running_loop()
        for reply in self.heater.handle(bytes(data)):
            loop.call_later(0.04, self._emit, reply)

    def _emit(self, frame: bytes) -> None:
        if self._on_frame:
            self._on_frame(frame)

    async def disconnect(self) -> None:
        if self._ticker:
            self._ticker.cancel()
            self._ticker = None
        self._on_frame = None

    async def _tick(self) -> None:
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            await asyncio.sleep(0.1)
            now = loop.time()
            self.heater.advance((now - last) * self.time_scale)
            last = now
