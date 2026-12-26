"""The demo heater's protocol: AirHeaterBLE (AA66), plus the features only other heater families have.

The extras travel beside the AA66 frames as `DM`, a two-byte length and JSON. Only the simulator speaks
this: a real heater is never given this protocol.
"""
from __future__ import annotations

import dataclasses
import json
import struct
from typing import List, Optional

from .aa import CMD_STATUS, CMD_VALUE, AAProtocol
from .base import Capabilities, SettingSpec, Timer, TimerSpec, c_to_f

HEAD = b"DM"
SETTINGS = [
    SettingSpec("startup_temp_diff", "Restart below target by", "int", min=2, max=10, unit="C"),
    SettingSpec("shutdown_temp_diff", "Stop above target by", "int", min=2, max=10, unit="C"),
    SettingSpec("max_heat", "Maximum heat", "bool", help="Lets the heater run at its highest output."),
    SettingSpec("high_altitude", "High-altitude mode", "bool", help="Adjusts fuel/air mix for thin air."),
    SettingSpec("altitude_correction", "Altitude correction", "int", min=-3000, max=3000, step=100, unit="m"),
    SettingSpec("co_shutoff", "Stop when CO is too high", "bool", help="Not a substitute for a separate CO alarm."),
    SettingSpec("co_limit", "CO limit (ppm)", "int", min=50, max=900, step=10),
    SettingSpec("rf433", "433 MHz remote", "bool"),
    SettingSpec("sound", "Voice prompts", "bool"),
]
KEYS = {s.key for s in SETTINGS}


def pack(data: dict) -> bytes:
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    return HEAD + struct.pack(">H", len(body)) + body


def unpack(frame: bytes) -> Optional[dict]:
    if len(frame) < 4 or frame[:2] != HEAD or struct.unpack_from(">H", frame, 2)[0] != len(frame) - 4:
        return None
    try:
        data = json.loads(frame[4:].decode())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class DemoProtocol(AAProtocol):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self._more: Optional[dict] = None

    def status_request(self) -> bytes:
        return self._b(CMD_STATUS, 1 if self._more else 2)       # 2: send the extras even if they are unchanged

    # -- commands ---------------------------------------------------------
    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode in ("start_stop", "cleaning"):
            if self.state.mode != mode:
                self._need_standby("Automatic start / stop" if mode == "start_stop" else "Clean-out")
            return [pack({"mode": mode})]
        if self.state.phase in ("cleaning", "waiting") or (self.state.mode == "start_stop" and self.state.power_on):
            raise ValueError("Press Stop first, then choose another mode.")
        return super().cmd_mode(mode)

    def cmd_temp(self, c: float) -> List[bytes]:
        if self.state.mode == "start_stop":
            return [self._b(CMD_VALUE, self.step_target("temperature", c))]
        return super().cmd_temp(c)

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key == "reset_fuel" or key in KEYS:
            return [pack({"set": {key: int(value)}})]
        return super().cmd_setting(key, value)

    def cmd_prime(self, start: bool) -> List[bytes]:
        if start:
            self._need_standby("Fuel pump priming")
        return [pack({"prime": bool(start)})]

    def cmd_timers(self, items: list) -> List[bytes]:
        wanted = self._check_timers(items)
        lo, hi = self._temp_range()
        if self.state.temp_unit == "F":
            lo, hi = c_to_f(lo), c_to_f(hi)
        for t in wanted:
            top = {"temperature": (lo, hi), "level": self._level_range()}.get(t.mode or "")
            if top and not top[0] <= t.value <= top[1]:
                raise ValueError(f"The timer's {'target' if t.mode == 'temperature' else 'level'} "
                                 f"must be between {top[0]} and {top[1]}.")
        return self.cmd_setting("sync_clock", 0) + [pack({"timers": [dataclasses.asdict(t) for t in wanted]})]

    def capabilities(self) -> Capabilities:
        c = super().capabilities()
        specs = [s for s in c.settings if not s.key.startswith("timer_") and s.key != "sync_clock"]
        own = {s.key for s in specs}
        specs += [s for s in SETTINGS if s.key in self.state.settings and s.key not in own]
        specs.append(SettingSpec("reset_fuel", "Heater's fuel level", "action", button="Set to full",
                                 help="Tells the heater its tank has just been filled."))
        specs += [s for s in c.settings if s.key == "sync_clock"]
        return dataclasses.replace(
            c, modes=["level", "temperature", "ventilation", "boost", "start_stop", "cleaning"], settings=specs,
            supports_priming=True, credential="", pin_change="", fan_opt_in=False,
            timers=TimerSpec(10, choose_days=True, modes=["level", "temperature"]) if self.state.timers is not None else None)

    # -- parsing ----------------------------------------------------------
    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 4 and head[:2] == HEAD:
            return 4 + struct.unpack_from(">H", head, 2)[0]
        return super().frame_length(head)

    def parse(self, frame: bytes) -> bool:
        more = unpack(frame)
        if more is not None:
            self._more = more
            return False                  # shown with the status that follows it
        if not super().parse(frame):
            return False
        if self._more:
            self._apply(self._more)
        return True

    def _apply(self, m: dict) -> None:
        s = self.state
        s.phase, s.mode = m.get("phase") or s.phase, m.get("mode") or s.mode
        s.priming_remaining_s, s.remaining_min = m.get("priming"), m.get("remaining")
        s.settings.update(m["settings"])
        s.info.update(m["info"])
        s.pump_on, s.glow_on = m["info"]["Fuel pump"] != "0.0 Hz", m["info"]["Glow plug"] != "0.0 W"
        s.timers = [Timer(**t) for t in m["timers"]]
