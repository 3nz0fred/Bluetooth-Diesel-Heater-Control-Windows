"""Run-time tracking and fuel estimation (the heater has no fuel sensor)."""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Optional, Tuple

from .protocols.base import HeaterState, heater_tank

MAX_GAP_S = 15.0
MAX_UNSEEN_S = 24 * 3600.0   # a longer unseen stretch is not taken for the same burn
SAVE_EVERY_S = 30.0
MIN_CALIBRATION_L = 1.0
SOOT_DUE_PCT = 75.0
PUMP_ML_DEFAULT = 22         # per 1000 strokes, the usual size
OLD_RATES = (0.16, 0.52)     # the defaults up to 3.4.0-beta.11, too high
CLEAR_PCT_H = 180.0          # soot cleared per hour at full power (an assumption, like all soot figures: no heater measures it)

# The pump delivers a fixed volume per stroke, so the fuel changes the heat and the weight, not the litres.
# Soot by fuel has never been measured in these heaters, so it is the same for all.
FUEL_PROFILES = {
    "diesel": {
        "label": "Standard Diesel",
        "density_kg_l": 0.835,
        "mj_l": 35.8,
    },
    "red_diesel": {
        "label": "Red Diesel",
        "density_kg_l": 0.840,
        "mj_l": 35.8,
    },
    "winter_diesel": {
        "label": "Winter Diesel",
        "density_kg_l": 0.815,
        "mj_l": 35.0,
    },
    "kerosene": {
        "label": "Kerosene / Paraffin",
        "density_kg_l": 0.800,
        "mj_l": 35.3,
    },
    "hvo": {
        "label": "HVO (Renewable)",
        "density_kg_l": 0.780,
        "mj_l": 34.4,
    },
}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _numbers(text: Optional[str]) -> list:
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text or "")]


def pump_rate(state: HeaterState) -> Optional[float]:
    """L/h from the pump's speed and size as the heater reports them; 0 while it stands still, None if it doesn't say.
    A Neo that hides the speed but sends its pump and fan ranges is judged by its fan: the two rise together."""
    info = state.info
    speed = _numbers(info.get("Fuel pump"))
    if speed:
        hz = speed[0]
    else:
        pump, fan, rpm = (_numbers(info.get(k)) for k in ("Pump range", "Fan range", "Fan speed"))
        if len(pump) != 2 or len(fan) != 2 or not rpm or fan[1] <= fan[0] or pump[1] <= 0:
            return None
        hz = pump[0] + (pump[1] - pump[0]) * _clamp((rpm[0] - fan[0]) / (fan[1] - fan[0]), 0.0, 1.0) if rpm[0] else 0.0
    size = re.match(r"(\d+) ml", info.get("Pump type") or info.get("Pump flow") or "")
    return hz * 3.6 * (int(size[1]) if size else PUMP_ML_DEFAULT) / 1000      # ml per 1000 strokes


class UsageTracker:
    # Measured on ordinary "5 kW" and "8 kW" heaters: 0.12 at level 1, 0.35 to 0.44 at the highest
    LPH_MIN_DEFAULT = 0.13   # L/h at level 1
    LPH_MAX_DEFAULT = 0.40   # L/h at level 10

    def __init__(self, path: Optional[Path], device_key: str, low_pct: float = 15.0) -> None:
        self.path = Path(path) if path is not None else None
        self.device_key = device_key
        self.low_pct = low_pct
        self.tracking = True    # False: no fuel or soot estimate; the saved one waits unchanged
        self.total_run_s = 0.0
        self.session_run_s = 0.0               # this burn, or the last one while the heater is off
        self.session_est = False               # part of it was not seen (app closed, out of range)
        self._burn_on = False                  # heating when last seen,
        self._burn_at: Optional[float] = None  # and when that was (wall clock: it outlives the process)
        self.tank_l: Optional[float] = None
        self.fuel_left_l: Optional[float] = None
        self.lph_min = self.LPH_MIN_DEFAULT
        self.lph_max = self.LPH_MAX_DEFAULT
        self.factor = 1.0                      # learnt from refills, for the rates by level
        self.pump_factor = 1.0                 # the same, for the rate by pump speed
        self.by_pump = False                   # the heater's own pump speed gives the rate
        self.used_since_refill = 0.0
        self.pumped_since_refill = 0.0         # the part of it counted by pump speed
        self.added_since_refill = 0.0          # fuel added without filling the tank
        self.fuel_type = "diesel"
        self.soot_pct = 0.0
        self.timers: Optional[list] = None      # the timers last sent to a heater that can't report them
        self.clock_set: Optional[Tuple[int, float]] = None  # the time last sent to the heater's clock, and when
        self.rate_lph: Optional[float] = None
        self._last_now: Optional[float] = None
        self._last_save: Optional[float] = None
        self._load()

    # persistence ---------------------------------------------------------
    def _read_all(self) -> dict:
        if self.path is None:
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _load(self) -> None:
        rec = self._read_all().get(self.device_key)
        if not isinstance(rec, dict):
            return

        def num(key, default):
            v = rec.get(key, default)
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            return float(v) if ok else default

        self.total_run_s = max(0.0, num("total_run_s", 0.0))
        tank = num("tank_l", None)
        fuel = num("fuel_left_l", None)
        if tank is not None:
            self.tank_l = _clamp(tank, 0.5, 200.0)
            self.fuel_left_l = _clamp(fuel if fuel is not None else self.tank_l, 0.0, self.tank_l)
        self.lph_min = _clamp(num("lph_min", self.LPH_MIN_DEFAULT), 0.05, 2.0)
        self.lph_max = _clamp(num("lph_max", self.LPH_MAX_DEFAULT), 0.05, 2.0)
        self.factor = _clamp(num("factor", 1.0), 0.5, 2.0)
        self.used_since_refill = max(0.0, num("used_since_refill", 0.0))
        self.added_since_refill = max(0.0, num("added_since_refill", 0.0))
        self.pump_factor = _clamp(num("pump_factor", 1.0), 0.5, 2.0)
        self.pumped_since_refill = max(0.0, num("pumped_since_refill", 0.0))
        if "pump_factor" not in rec and (self.lph_min, self.lph_max) == OLD_RATES and self.factor == 1.0:
            self.used_since_refill *= self.LPH_MAX_DEFAULT / self.lph_max      # so the next refill is judged by the new rates
            self.lph_min, self.lph_max = self.LPH_MIN_DEFAULT, self.LPH_MAX_DEFAULT
        ft = rec.get("fuel_type")
        self.fuel_type = ft if ft in FUEL_PROFILES else "diesel"
        self.soot_pct = _clamp(num("soot_pct", 0.0), 0.0, 100.0)
        c = rec.get("clock_set")
        if (isinstance(c, list) and len(c) == 2 and type(c[0]) is int and 0 <= c[0] < 1440
                and type(c[1]) in (int, float) and math.isfinite(c[1])):
            self.clock_set = (c[0], float(c[1]))
        b = rec.get("burn")
        if (isinstance(b, dict) and type(b.get("on")) is bool and type(b.get("est")) is bool
                and all(type(b.get(k)) in (int, float) and math.isfinite(b[k]) for k in ("run_s", "at")) and b["run_s"] >= 0):
            self.session_run_s, self.session_est = float(b["run_s"]), b["est"]
            self._burn_at, self._burn_on = float(b["at"]), b["on"]
        if isinstance(rec.get("timers"), list):
            self.timers = rec["timers"]          # checked by the protocol before use

    def save(self) -> None:
        if self.path is None:
            return
        try:
            data = self._read_all()
            data[self.device_key] = {
                "total_run_s": self.total_run_s,
                "tank_l": self.tank_l,
                "fuel_left_l": self.fuel_left_l,
                "lph_min": self.lph_min,
                "lph_max": self.lph_max,
                "factor": self.factor,
                "used_since_refill": self.used_since_refill,
                "added_since_refill": self.added_since_refill,
                "pump_factor": self.pump_factor,
                "pumped_since_refill": self.pumped_since_refill,
                "fuel_type": self.fuel_type,
                "soot_pct": self.soot_pct,
                **({"burn": {"run_s": self.session_run_s, "at": self._burn_at, "on": self._burn_on, "est": self.session_est}}
                   if self._burn_at is not None else {}),
                **({"clock_set": list(self.clock_set)} if self.clock_set else {}),
                **({"timers": self.timers} if self.timers else {}),
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    # updates -------------------------------------------------------------
    def _profile(self) -> dict:
        return FUEL_PROFILES.get(self.fuel_type, FUEL_PROFILES["diesel"])

    def _rate_for(self, level: float) -> float:
        base = self.lph_min + (self.lph_max - self.lph_min) * (level - 1) / 9
        return base * self.factor

    @staticmethod
    def _level(state: HeaterState, low: int, top: int) -> float:
        """The level burning, on a scale of 1 to 10. Most heaters don't say it in temperature mode: the distance to
        the set temperature tells more than the last level chosen by hand."""
        raw = state.gear
        if not raw and state.mode == "boost":
            raw = top
        if not raw and state.mode in ("temperature", "start_stop"):
            if state.set_temp is not None and state.cabin_temp is not None:
                return _clamp(2 + (state.set_temp - state.cabin_temp) * 1.5, 1.0, 10.0)
            raw = (low + top) // 2
        raw = int(_clamp(raw or state.set_level or 5, low, top))
        return 1 + (raw - low) * 9 / max(1, top - low)

    def refresh_rate(self, state: HeaterState, low: int, top: int) -> float:
        """Set the fuel rate, and return the level on the shared 1–10 scale."""
        level = self._level(state, low, top)
        pumped = pump_rate(state)
        self.by_pump = pumped is not None
        lit = state.phase in ("running", "ignition")
        self.rate_lph = pumped * self.pump_factor if pumped and lit else self._rate_for(level)
        return level

    def update(self, state: HeaterState, now: Optional[float] = None,
               burn_off_active: bool = False, top: int = 10, low: int = 1, wall: Optional[float] = None) -> None:
        """top: the heater's highest level. Some have fewer than ten, and theirs is full power too.
        wall: the time of day, when now is a monotonic clock that starts again with the app."""
        if now is None:
            now = time.time()
        dt = 0.0 if self._last_now is None else now - self._last_now
        if dt < 0 or dt > MAX_GAP_S:
            dt = 0.0
        self._last_now = now

        if self.tank_l is None:
            own = heater_tank(state.settings)
            self.tank_l = own[1] if own else 5.0
            self.fuel_left_l = self.tank_l

        level = self.refresh_rate(state, low, top)

        heating = state.phase == "running" and state.mode != "ventilation"
        turned = state.phase != "unknown" and self._follow_burn(heating, dt, now if wall is None else wall)
        if heating and dt > 0:
            self.total_run_s += dt
            if self.tracking:
                self._use(dt, bool(pump_rate(state)))
                self._soot(level, dt, burn_off_active)
        elif state.phase == "ignition" and dt > 0 and self.tracking and pump_rate(state):
            self._use(dt, True)
        elif state.phase == "cleaning" and dt > 0 and self.tracking:
            self.soot_pct = _clamp(self.soot_pct - CLEAR_PCT_H * dt / 3600.0, 0.0, 100.0)

        if turned or self._last_save is None or now - self._last_save >= SAVE_EVERY_S:
            self._last_save = now
            self.save()

    def _follow_burn(self, heating: bool, dt: float, at: float) -> bool:
        """Time this burn from ignition to stop, across closed apps and lost links. True when it began or ended."""
        was, seen = self._burn_on, self._burn_at
        self._burn_on, self._burn_at = heating, at
        away = at - seen if dt == 0 and seen is not None else 0.0
        if heating and not was:                # a new burn; found already lit, its start is not known
            self.session_run_s, self.session_est = dt, dt == 0
        elif heating:
            if away > MAX_UNSEEN_S:
                self.session_run_s = 0.0
            else:
                self.session_run_s += dt + max(0.0, away)
        if was and not 0 <= away <= MAX_GAP_S:
            self.session_est = True            # nobody saw whether it burned all that time
        return heating != was

    def _use(self, dt: float, pumped: bool) -> None:
        burned = self.rate_lph * dt / 3600.0
        self.fuel_left_l = max(0.0, self.fuel_left_l - burned)
        self.used_since_refill += burned
        if pumped:
            self.pumped_since_refill += burned

    def _soot(self, level: float, dt: float, burn_off_active: bool) -> None:
        if burn_off_active or level >= 10:              # the same flame, whoever asked for it
            delta_soot = -CLEAR_PCT_H * dt / 3600.0
        elif level <= 4:
            delta_soot = 4.0 * dt / 3600.0
        elif level <= 7:
            delta_soot = 1.4 * dt / 3600.0
        else:
            delta_soot = -2.5 * dt / 3600.0
        self.soot_pct = _clamp(self.soot_pct + delta_soot, 0.0, 100.0)

    # user actions --------------------------------------------------------
    def _ensure_tank(self) -> None:
        if self.tank_l is None:
            self.tank_l = 5.0
            self.fuel_left_l = 5.0

    def refill(self, litres_added: Optional[float] = None) -> None:
        self._ensure_tank()
        # Calibrate only from a real amount after a meaningful burn, and only move halfway
        # towards the measured value: refill amounts are rough, and a typo ("0") must not
        # double the estimate and make the tank run dry unannounced.
        if (litres_added is not None and litres_added > 0
                and self.used_since_refill >= MIN_CALIBRATION_L):
            added = min(float(litres_added), self.tank_l) + self.added_since_refill   # can't add more than the tank holds
            blended = 1 + 0.5 * (added / self.used_since_refill - 1)
            # one refill (maybe mistyped) can move the estimate by at most 25 %
            blended = _clamp(blended, 0.8, 1.25)
            if self.pumped_since_refill >= self.used_since_refill / 2:
                self.pump_factor = _clamp(self.pump_factor * blended, 0.5, 2.0)
            else:
                self.factor = _clamp(self.factor * blended, 0.5, 2.0)
        self.fuel_left_l = self.tank_l
        self.used_since_refill = self.added_since_refill = self.pumped_since_refill = 0.0
        self.save()

    def add_fuel(self, litres: float) -> None:
        """Some fuel, without filling the tank."""
        self._ensure_tank()
        added = _clamp(float(litres), 0.0, self.tank_l)
        self.fuel_left_l = min(self.tank_l, self.fuel_left_l + added)
        self.added_since_refill += added
        self.save()

    def set_tank(self, litres: float) -> None:
        self._ensure_tank()
        self.tank_l = _clamp(float(litres), 0.5, 200.0)
        self.fuel_left_l = min(self.fuel_left_l, self.tank_l)
        self.save()

    def set_fuel_left(self, litres: float) -> None:
        self._ensure_tank()
        self.fuel_left_l = _clamp(float(litres), 0.0, self.tank_l)
        self.save()

    def set_rates(self, lph_min: float, lph_max: float) -> None:
        lo = _clamp(float(lph_min), 0.05, 2.0)
        hi = _clamp(float(lph_max), 0.05, 2.0)
        if lo > hi:
            lo, hi = hi, lo
        self.lph_min, self.lph_max = lo, hi
        self.save()

    def reset_total(self) -> None:
        self.total_run_s = 0.0
        self.save()

    def set_fuel_type(self, fuel_type: str) -> None:
        if fuel_type in FUEL_PROFILES and self.fuel_type != fuel_type:
            self.fuel_type = fuel_type
            self.save()

    def set_clock(self, clock_set: Optional[Tuple[int, float]]) -> None:
        if clock_set != self.clock_set:
            self.clock_set = clock_set
            self.save()

    def set_timers(self, timers: Optional[list]) -> None:
        if timers and timers != self.timers:
            self.timers = timers
            self.save()

    def reset_soot(self) -> None:
        self.soot_pct = 0.0
        self.save()

    def snapshot(self) -> dict:
        tank = self.tank_l if self.tank_l is not None else 5.0
        fuel = self.fuel_left_l if self.fuel_left_l is not None else tank
        pct = round(_clamp(fuel / tank * 100.0, 0.0, 100.0), 1) if tank > 0 else 0.0
        rate = round(self.rate_lph, 3) if self.rate_lph is not None else None
        hours = round(fuel / self.rate_lph, 2) if self.rate_lph else None
        if not self.tracking:
            fuel, pct, rate, hours = tank, 100.0, None, None
        prof = self._profile()
        soot = round(self.soot_pct, 1) if self.tracking else 0.0
        return {
            "session_run_s": float(self.session_run_s),
            "session_est": self.session_est,
            "total_run_s": float(self.total_run_s),
            "tank_l": float(tank),
            "fuel_left_l": float(fuel),
            "fuel_pct": pct,
            "rate_lph": rate,
            "hours_left": hours,
            "lph_min": float(self.lph_min),
            "lph_max": float(self.lph_max),
            "factor": float(self.factor),
            "pump_factor": float(self.pump_factor),
            "by_pump": self.by_pump,
            "low": self.tracking and pct <= self.low_pct,
            "fuel_type": self.fuel_type,
            "fuel_weight_kg": round(fuel * prof["density_kg_l"], 2),
            "tank_weight_kg": round(tank * prof["density_kg_l"], 2),
            "soot_pct": soot,
            "soot_due": soot >= SOOT_DUE_PCT,
            "tracking": self.tracking,
        }
