"""User settings, stored as JSON in %APPDATA%\\BluetoothDieselHeaterControl\\settings.json."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from pathlib import Path
from typing import Optional

APP_DIR_NAME = "BluetoothDieselHeaterControl"
LEGACY_APP_DIR_NAME = "SunsterHeater"  # settings folder used by versions 2.0.0 and earlier
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

THEMES = (
    "system", "light", "dark", "colourful", "neon", "glass",
    "colourful_light", "neon_light", "glass_light",
)
LOOK = {
    "look_mode": ("system", "light", "dark", "black"),
    "look_colour": ("ember", "amber", "sunset", "forest", "ocean", "colourful", "slate", "mono", "high-contrast", "custom"),
    "look_surface": ("glass", "flat"),
}
# What each theme of version 2.6 and earlier becomes: mode, colour, surface
OLD_THEMES = {
    "system": ("system", "slate", "flat"), "light": ("light", "slate", "flat"), "dark": ("dark", "slate", "flat"),
    "colourful": ("dark", "colourful", "flat"), "colourful_light": ("light", "colourful", "flat"),
    "neon": ("black", "custom", "glass"), "neon_light": ("light", "custom", "glass"),
    "glass": ("dark", "ember", "glass"), "glass_light": ("light", "ember", "glass"),
}
UNITS = ("", "metric", "imperial", "us")
FUEL_TYPES = ("diesel", "red_diesel", "winter_diesel", "kerosene", "hvo")

DEFAULTS = {
    "theme": "glass",             # legacy (2.6 and earlier): see OLD_THEMES
    "look_mode": "system",        # system | light | dark | black
    "look_colour": "slate",       # a colour theme, or "custom" for look_custom
    "look_surface": "glass",      # glass | flat
    "look_custom": "#ff8a3d",
    "track_fuel_soot": True,      # False: the tank shows full and the burner clean, nothing is estimated
    "pin": 1234,                  # these three: for a heater without its own in heater_details
    "neo_password": 100000000,
    "mac_override": "",
    "heater_details": {},         # {Bluetooth address: its own pin, neo_password, mac_override}, newest first
    "units": "",                  # what this app shows: metric | imperial | us; "": temperatures as the heater, fuel in litres
    "clock_12h": False,           # show times as 1:05 PM; the heater is always sent 24-hour time
    "label_fuel": True,           # the fuel estimate on the heater picture
    "label_soot": True,           # the soot estimate on the heater picture
    "auto_connect": True,
    "auto_sync_clock": True,     # set the heater's clock from this PC on connecting and hourly
    "last_device": "",
    "last_device_name": "",
    "heater_names": {},           # your own names: {Bluetooth address: name}
    "bluetooth_names": {},        # what each heater connected to calls itself, newest first
    "poll_interval_s": 1.0,
    "style": "simple",            # legacy: simple | colourful
    "fan_only_opt_in": False,     # experimental fan-only on boards not known to support it
    "burn_off_minutes": 10,
    "burn_off_on_start": False,
    "burn_off_on_stop": False,
    "turbo_minutes": 30,          # 0 = until changed
    "low_fuel_pct": 15,
    "fuel_type": "diesel",        # diesel | red_diesel | winter_diesel | kerosene | hvo
    "neon_glow": "#ff2bd6",
    "neon_accent": "#00f0ff",
    "calm_visuals": True,
    "diagnostics_log": True,
    "notify_alerts": True,
    "notify_link": True,
    "notify_faults": True,
    "notify_fuel": True,
    "notify_programme": True,
    "hints_dismissed": "",
    "update_check": False,
}

NAME_LENGTH, NAMES_KEPT = 30, 50
DETAILS = ("pin", "neo_password", "mac_override")
DEMO = "DEMO"                     # the address of the simulated heater
INT_RANGES = {"burn_off_minutes": (1, 60), "turbo_minutes": (0, 240), "low_fuel_pct": (5, 50)}
BOOLS = (
    "auto_connect", "auto_sync_clock", "fan_only_opt_in", "burn_off_on_start", "burn_off_on_stop",
    "calm_visuals", "track_fuel_soot", "label_fuel", "label_soot", "clock_12h", "diagnostics_log", "update_check",
    "notify_alerts", "notify_link", "notify_faults", "notify_fuel", "notify_programme",
)


def _finite(value) -> Optional[float]:
    """A real, finite number, or None (JSON can carry Infinity/NaN)."""
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def heater_names(value: dict) -> dict:
    """The names worth keeping. Curly quotes go: messages put them round a name, and the log hides what is between them."""
    out: dict = {}
    for address, name in value.items():
        if len(out) < NAMES_KEPT and isinstance(address, str) and address and isinstance(name, str):
            name = "".join(ch for ch in name if ch not in "“”" and ord(ch) >= 32 and ord(ch) != 127).strip()[:NAME_LENGTH].strip()
            if name:
                out[address] = name
    return out


def _heater_details(value: dict) -> dict:
    out: dict = {}
    for address, own in value.items():
        if len(out) < NAMES_KEPT and isinstance(address, str) and address and isinstance(own, dict):
            good = {k: coerce(k, own[k], None) for k in DETAILS if k in own}
            good = {k: v for k, v in good.items() if v is not None}
            if good:
                out[address] = good
    return out


def with_details(cfg: dict, address: str) -> dict:
    """The settings to use with one heater: its own PIN, password and typed address where it has them."""
    if address == DEMO:
        return {**cfg, **{k: DEFAULTS[k] for k in DETAILS}}
    last = cfg.get("last_device")
    out = {**cfg, **(cfg.get("heater_details") or {}).get(address, {})}
    if last and address != last and "mac_override" not in (cfg.get("heater_details") or {}).get(address, {}):
        out["mac_override"] = ""          # typed before each heater had its own: it was for the last one
    return out


def set_details(cfg: dict, address: str, details: dict) -> None:
    """Keep these for one heater. Values that aren't acceptable are left out."""
    if address == DEMO:
        return
    own = cfg.get("heater_details") or {}
    good = _heater_details({address: details}).get(address, {})
    if good:
        others = {a: d for a, d in own.items() if a != address}
        cfg["heater_details"] = _heater_details({address: {**own.get(address, {}), **good}, **others})


def change(cfg: dict, patch: dict, address: Optional[str] = None) -> None:
    """Apply a patch of known settings; with an address, the PIN, password and typed address are for that heater alone."""
    for key, value in (patch or {}).items():
        if key in DETAILS and address:
            set_details(cfg, address, {key: value})
        elif key in DEFAULTS:
            cfg[key] = coerce(key, value, cfg.get(key, DEFAULTS[key]))


def coerce(key: str, value, current):
    """Validate one setting; returns `current` when `value` isn't acceptable."""
    if key == "theme":
        return value if value in THEMES else current
    if key in LOOK:
        return value if value in LOOK[key] else current
    if key == "units":
        return value if value in UNITS else current
    if key == "fuel_type":
        return value if value in FUEL_TYPES else current
    if key in ("neon_glow", "neon_accent", "look_custom"):
        return value.lower() if isinstance(value, str) and HEX_RE.match(value) else current
    if key in ("pin", "neo_password"):
        try:
            v = int(str(value).strip())
        except ValueError:
            return current
        return v if 0 <= v <= (9999 if key == "pin" else 0xFFFFFFFF) else current
    if key == "style":
        return value if value in ("simple", "colourful") else current
    if key in BOOLS:
        return value if isinstance(value, bool) else current
    if key in INT_RANGES:
        lo, hi = INT_RANGES[key]
        v = _finite(value)
        return current if v is None else int(min(hi, max(lo, round(v))))
    if key == "poll_interval_s":
        v = _finite(value)
        return current if v is None else min(10.0, max(0.25, v))
    if key in ("heater_names", "bluetooth_names"):
        return heater_names(value) if isinstance(value, dict) else current
    if key == "heater_details":
        return _heater_details(value) if isinstance(value, dict) else current
    if key in ("mac_override", "last_device", "last_device_name", "hints_dismissed"):
        return value.strip() if isinstance(value, str) else current
    return current


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or str(Path.home()))


def config_path() -> Path:
    return _appdata() / APP_DIR_NAME / "settings.json"


def migrate_legacy_settings(appdata: Optional[Path] = None) -> bool:
    """Copy settings from the old SunsterHeater folder if the new one has none yet.

    The old file is left in place. Returns True when a copy was made.
    """
    base = Path(appdata) if appdata else _appdata()
    new = base / APP_DIR_NAME / "settings.json"
    old = base / LEGACY_APP_DIR_NAME / "settings.json"
    if new.exists() or not old.is_file():
        return False
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old, new)
    except OSError:
        return False
    return True


def load(path: Optional[Path] = None) -> dict:
    if path is None:
        migrate_legacy_settings()
    path = Path(path) if path else config_path()
    cfg = dict(DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k, v in data.items():
                if k in DEFAULTS:
                    cfg[k] = coerce(k, v, DEFAULTS[k])
            if "theme" in data and "look_mode" not in data:
                cfg["look_mode"], cfg["look_colour"], cfg["look_surface"] = OLD_THEMES[cfg["theme"]]
                if cfg["look_colour"] == "custom":
                    cfg["look_custom"] = cfg["neon_accent"]
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict, path: Optional[Path] = None) -> None:
    path = Path(path) if path else config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
