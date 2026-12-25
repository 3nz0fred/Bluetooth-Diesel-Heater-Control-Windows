"""Demo heater: an AA66-encrypted heater with simple thermal physics, and the features only other
heater families have (protocols/demo.py).

`SimHeater` is the synchronous model (frames in, frames out, advance time);
`SimTransport` wraps it in the same async surface as `BleTransport`.
"""
from __future__ import annotations

import asyncio
import random
import struct
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from .protocols.aa import xor_password
from .protocols import demo
from .protocols.base import c_to_f, clamp, f_to_c, uuid16

OUTSIDE_C = 4.0
SELF_TEST_S, IGNITION_S, COOLDOWN_S = 4.0, 15.0, 35.0
PREHEAT_S = 7.0                       # of the ignition: the glow plug alone, before the pump starts
CLEANING_S, PRIMING_S = 60, 60
STEP_CODES = {"standby": 0, "self_test": 1, "ignition": 2, "running": 3, "cooldown": 4, "ventilation": 6,
              "cleaning": 3, "waiting": 0, "priming": 0}
ON_PHASES = ("self_test", "ignition", "running", "ventilation", "cleaning", "waiting")
FAN_RPM = {"self_test": 1500, "ignition": 2000, "cooldown": 3200, "cleaning": 4800}
PUMP_HZ = {"ignition": 1.2, "cleaning": 5.0, "priming": 5.0}


def _local_clock() -> Tuple[int, int]:
    now = time.localtime()
    return now.tm_wday, now.tm_hour * 60 + now.tm_min


class SimHeater:
    def __init__(self, cabin: float = 11.5, pin: int = 1234,
                 clock: Callable[[], Tuple[int, int]] = _local_clock) -> None:
        self.pin = pin
        self.phase = "standby"
        self.phase_t = 0.0
        self.mode = 1                  # 1 level, 2 temperature, 3 fan only, 4 boost
        self.extra_mode: Optional[str] = None      # start_stop or cleaning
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
            "timer_start": 0, "timer_duration": 0, "timer_enabled": 0, "gear_comp": 241,
        }
        self.extras: Dict[str, int] = {
            "startup_temp_diff": 3, "shutdown_temp_diff": 3, "max_heat": 0, "high_altitude": 0,
            "altitude_correction": 0, "co_shutoff": 1, "co_limit": 200, "rf433": 0, "sound": 1, "wifi": 0,
        }
        self.timers: List[dict] = [
            {"enabled": False, "days": 0b0011111, "on": 390, "off": 450, "minutes": None, "repeat": True,
             "mode": "temperature", "value": 20},
            {"enabled": False, "days": 0b1100000, "on": 480, "off": 600, "minutes": None, "repeat": True,
             "mode": "level", "value": 6},
        ]
        self.fuel_used, self.fuel_level, self.run_s, self.ignitions = 12.4, 82.0, 212 * 3600.0, 318
        self._clock = clock
        self._minute: Optional[Tuple[int, int]] = None     # the last minute the timers were checked
        self._timer_off: Optional[int] = None  # when the timer that started this run ends it
        self._resting = False                  # stopped by itself; lights again when the room cools
        self._sent: Optional[bytes] = None     # the extras last sent
        self.clock_offset_min = 0

    # -- commands -----------------------------------------------------------
    def handle(self, frame: bytes) -> List[bytes]:
        more = demo.unpack(frame)
        if more is not None:
            self._extra(more)
            return []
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
            extras = demo.pack(self._extras()) if arg else None
            if extras is None or (extras == self._sent and arg == 1):
                return [self.frame()]
            self._sent = extras
            return [extras, self.frame()]
        if cmd == 2 and arg == 3:
            if self.phase == "standby":       # fan only: no fuel, no glow plug
                self.mode, self.extra_mode = 3, None
                self._enter("ventilation")
        elif cmd == 2 and arg == 4:
            if self.phase in ("self_test", "ignition", "running"):
                self.mode, self.extra_mode = 4, None
        elif cmd == 2 and arg in (1, 2):
            self.mode, self.extra_mode = arg, None
            if self.phase == "ventilation":
                self._enter("standby")
        elif cmd == 3:
            self._power(bool(arg))
        elif cmd == 4:
            if self.mode != 2:
                self.set_level = int(clamp(arg, 1, 10))
            else:
                c = f_to_c(arg) if self.settings["temp_unit"] == 1 else arg
                self.set_temp = float(clamp(c, 8, 36))
        elif cmd == 10:
            self.clock_offset_min = arg - self._clock()[1]
        else:
            key = {11: "timer_start", 12: "timer_duration", 13: "timer_enabled", 14: "language",
                   15: "temp_unit", 16: "tank_volume", 17: "pump_type", 18: "auto_start_stop",
                   19: "altitude_unit", 20: "temp_offset", 21: "backlight",
                   22: "gear_comp"}.get(cmd)
            if key == "temp_unit" and arg != self.settings[key]:
                for t in self.timers:
                    if t["mode"] == "temperature":
                        t["value"] = c_to_f(t["value"]) if arg else int(round(f_to_c(t["value"])))
            if key:
                self.settings[key] = signed if key == "temp_offset" else arg
        return []

    def _extra(self, m: dict) -> None:
        """A command only the demo heater knows."""
        if "mode" in m and self.phase == "standby":
            if self.mode != 2:
                self.mode = 1
            self.extra_mode = m["mode"]
            if self.extra_mode == "start_stop":
                self.mode = 2
            else:
                self._enter("cleaning")
        if "prime" in m:
            if m["prime"] and self.phase == "standby":
                self._enter("priming")
            elif not m["prime"] and self.phase == "priming":
                self._enter("standby")
        for key, value in m.get("set", {}).items():
            if key == "reset_fuel":
                self.fuel_level = 100.0
            elif key in self.extras:
                self.extras[key] = value
        if "timers" in m:
            self.timers = m["timers"]

    def _power(self, on: bool) -> None:
        self._timer_off, self._resting = None, False
        if on and self.phase in ("standby", "cooldown"):
            self._enter("self_test")
        elif not on and self.phase in ("self_test", "ignition", "running", "cleaning"):
            self._enter("cooldown")
        elif not on and self.phase in ("ventilation", "waiting", "priming"):
            self._enter("standby")

    def _enter(self, phase: str) -> None:
        if phase == "cooldown":
            if self.mode == 4:
                self.mode = 1
            if self.extra_mode == "cleaning":
                self.extra_mode = None
        if phase == "ignition":
            self.ignitions += 1
        self.phase, self.phase_t = phase, 0.0

    def _automatic(self) -> bool:
        return self.extra_mode == "start_stop" or (self.mode == 2 and self.settings["auto_start_stop"] == 1)

    def _heater_clock(self) -> Tuple[int, int]:
        day, minutes = self._clock()
        days, minutes = divmod(minutes + self.clock_offset_min, 1440)
        return (day + days) % 7, minutes

    def _check_timers(self) -> None:
        """Start and stop by the heater's own clock, as each minute begins."""
        day, minute = now = self._heater_clock()
        last, self._minute = self._minute, now
        if last is None or last == now:
            return
        if minute == self._timer_off:
            self._power(False)
        for t in self.timers:
            if not t["enabled"] or t["on"] != minute or (t["days"] and not t["days"] >> day & 1):
                continue
            if not t["days"]:                  # just once
                t["enabled"] = False
            if self.phase != "standby":
                continue
            self.extra_mode = None
            if t["mode"] == "temperature":
                self.mode = 2
                self.set_temp = float(f_to_c(t["value"]) if self.settings["temp_unit"] == 1 else t["value"])
            else:
                self.mode, self.set_level = 1, t["value"]
            self._power(True)
            self._timer_off = t["off"]

    # -- physics ------------------------------------------------------------
    def gear(self) -> int:
        if self.mode == 4 or self.phase == "cleaning":
            return 10
        if self.mode != 2:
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
        elif self.phase == "running" and self._automatic() \
                and self.cabin >= self.set_temp + self.extras["shutdown_temp_diff"]:
            self._enter("cooldown")
            self._resting = True
        elif self.phase == "cooldown" and self.phase_t >= COOLDOWN_S:
            self._enter("waiting" if self._resting and self._automatic() else "standby")
        elif self.phase == "waiting" and self.cabin <= self.set_temp - self.extras["startup_temp_diff"]:
            self._enter("self_test")
        elif self.phase == "cleaning" and self.phase_t >= CLEANING_S:
            self._enter("cooldown")
        elif self.phase == "priming" and self.phase_t >= PRIMING_S:
            self._enter("standby")
        self._check_timers()

        gear = self.gear()
        burning = self.phase in ("running", "cleaning")
        heat = 0.012 * gear if burning else {"ignition": 0.003, "cooldown": 0.004}.get(self.phase, 0.0)
        if self.extras["max_heat"]:
            heat *= 1.2
        if burning:
            litres = 0.08 * gear * dt / 3600
            self.fuel_used += litres
            self.fuel_level = max(0.0, self.fuel_level - litres * 5)      # a 20 L tank
            self.run_s += dt
        self.cabin += (heat - 0.004 * (self.cabin - OUTSIDE_C)) * dt

        if burning:
            target, tau = 110 + 10 * gear, 12.0
        elif self.phase == "ignition":
            target, tau = self.cabin + 70 * (self.phase_t / IGNITION_S), 6.0
        else:
            target, tau = self.cabin, 14.0
        self.case += (target - self.case) * min(1.0, dt / tau)

        sag = 0.9 if self.phase == "ignition" else (0.03 * gear if burning else 0.0)
        self.voltage = 12.8 - sag + random.uniform(-0.04, 0.04)
        self.co = random.randint(1, 3) if burning else 0

    # -- what only the demo heater reports ----------------------------------
    def _extras(self) -> dict:
        gear, phase = self.gear(), self.phase
        rpm = 1800 + 280 * gear if phase in ("running", "ventilation") else FAN_RPM.get(phase, 0)
        pump = 0.8 + 0.42 * gear if phase == "running" else PUMP_HZ.get(phase, 0.0)
        if phase == "ignition" and self.phase_t < PREHEAT_S:
            pump = 0.0
        minutes = int(self.run_s // 60)
        return {
            "phase": phase if phase in ("cleaning", "waiting", "priming") else None,
            "mode": self.extra_mode,
            "priming": max(0, int(round(PRIMING_S - self.phase_t))) if phase == "priming" else None,
            "remaining": None if self._timer_off is None else (self._timer_off - self._heater_clock()[1]) % 1440,
            "settings": dict(self.extras),
            "timers": self.timers,
            "info": {
                "Fan speed": f"{rpm} rpm", "Fuel pump": f"{pump:.1f} Hz",
                "Glow plug": "95.0 W" if phase == "ignition" else "0.0 W",
                "Intake temp": f"{self.cabin:.1f} °C",
                "Outlet temp": f"{self.cabin + 0.45 * (self.case - self.cabin):.1f} °C",
                "Fuel level": f"{self.fuel_level:.0f} %", "Fuel used": f"{self.fuel_used:.2f} L",
                "Heater run time": f"{minutes // 60} h {minutes % 60} min", "Ignitions": str(self.ignitions),
                "Firmware": "2.1.0", "Serial number": "DEMO-0001", "Rated power": "8 kW", "Fuel type": "Diesel",
            },
        }

    # -- status frame -------------------------------------------------------
    def frame(self) -> bytes:
        f = bytearray(48)
        f[0], f[1] = 0xAA, 0x66
        f[3] = 1 if self.phase in ON_PHASES else 0
        f[5] = STEP_CODES[self.phase]
        f[6:8] = struct.pack(">H", int(clamp(self.altitude + self.extras["altitude_correction"], 0, 6000)) * 10)
        f[8] = self.mode
        unit_f = self.settings["temp_unit"] == 1
        f[9] = c_to_f(self.set_temp) if unit_f else int(round(self.set_temp))
        f[10] = self.set_level if self.mode != 2 else self.gear()
        f[11:13] = struct.pack(">H", int(round(self.voltage * 10)))
        f[13:15] = struct.pack(">h", int(round(self.case)))
        f[15] = self.settings["gear_comp"]
        f[19:21] = struct.pack(">H", self._heater_clock()[1])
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
        f[44] = 5              # a board with Max Heat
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
        return [{"address": "DEMO", "name": "Demo heater 8 kW", "rssi": -42, "heater_hint": True}]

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
