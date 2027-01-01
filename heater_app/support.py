"""The support report: a short text that says what the heater is, what the app offers for it and what happened.
It leaves out names, addresses, serial numbers, credentials and raw messages. Android writes the same text."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from . import APP_NAME

SHOWN_EVENTS = 150
KEPT_EVENTS = 500
POLLS = ("status request", "handshake")
# Every extra reading a protocol can send is in one of these; anything in neither is left out.
PRIVATE_INFO = {"Serial number", "Board info"}
SAFE_INFO = {
    "Hardware version", "Software version", "Run state (raw)", "Run step (raw)", "Altitude sensor", "Battery", "Glow plug", "Intake temp",
    "Level target", "Outlet temp", "Auto start/stop", "Fan range", "Fan speed", "Fault family", "Firmware", "Fuel level", "Fuel pump",
    "Fuel type", "Fuel used", "Fuel used this run", "Glow plug (raw)", "Glow plug power", "Heater run time", "Heater type",
    "Heating time this run (heater)", "Ignitions", "Interlock", "Mainboard version", "Part number", "Pump flow", "Pump range",
    "Pump type", "Rated power", "Rated voltage", "Run time set", "Tank", "Work mode", "Heater clock", "Heater clock (est.)", "Clock last set"}
STATE = (("power_on", "On"), ("mode", "Mode"), ("set_level", "Level set"), ("gear", "Level running"), ("set_temp", "Target °C"),
         ("cabin_temp", "Room °C"), ("case_temp", "Exchanger °C"), ("voltage", "Supply V"), ("altitude", "Altitude"), ("co_ppm", "CO ppm"),
         ("remaining_min", "Minutes left"), ("pump_on", "Pump on"), ("glow_on", "Glow plug on"))
LINKS = {"idle": "Not connected", "connecting": "Connecting", "detecting": "Identifying protocol", "connected": "Connected",
         "reconnecting": "Reconnecting"}
_MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
_ID = re.compile(r"(?<![0-9A-Fa-f])(?<![0-9A-Fa-f]{4}-)[0-9A-Fa-f]{12,}(?![0-9A-Fa-f])")      # an address or serial number, not a service id
_USER = re.compile(r"(?i)(\\users\\|/home/|/users/)[^\\/]+")
_PREFIX = re.compile(r"([A-Za-z]{2,12})[-_ ]?[0-9A-Fa-f]{4,}")


def blank_volts(v) -> bool:
    """True when this can't be a real supply voltage: heaters send 0 when they measure nothing."""
    return v is not None and not 5.0 <= v <= 36.0


def describe(s) -> str:
    """The heater's condition in a line; a new line in the events each time it changes."""
    out = [s.phase if s.phase_raw is None else f"{s.phase} ({s.phase_raw})"]
    if s.mode:
        out.append(f"{s.mode} mode")
    if s.error_code or s.error_text:
        out.append(f"fault {s.error_code or 0} {s.error_text or ''}".strip())
    if s.voltage is None or blank_volts(s.voltage):
        out.append("no voltage reading")
    return "Heater: " + ", ".join(out)


def _num(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return str(int(v)) if v == int(v) else str(round(v, 1))
    return "not reported" if v is None else str(v)


def hide_own_name(text: str) -> str:
    """Messages put the name you gave a heater, and nothing else, between curly quotes."""
    return re.sub("“[^”]*”", "[heater]", text)


def hide_name(text: str, name: Optional[str], label: Optional[str] = None) -> str:
    """A name that only repeats the heater's type says nothing about its owner."""
    text = hide_own_name(text)
    return text if not name or name.lower() in (label or "").lower() else text.replace(name, "[heater]")


def _scrub(text: str) -> str:
    return _USER.sub(r"\1[user]", _ID.sub("[id]", _MAC.sub("[address]", text)))


def _span(label: str, history: list, key: str) -> str:
    got = [h[key] for h in history if h[key] is not None]
    if not got:
        return f"{label}: none in {len(history)} readings"
    return f"{label}: {_num(min(got))} to {_num(max(got))}, missing in {len(history) - len(got)} of {len(history)} readings"


def report(snap: dict, history: list, events: list, version: str, revision: str, system: str, now: float,
           recording: bool = True, tz=None) -> str:
    dev, s, caps = snap.get("device") or {}, snap.get("state"), snap.get("caps")
    name = dev.get("name") or ""
    prefix = _PREFIX.fullmatch(name)
    label, family, age = snap.get("family_label"), snap.get("family"), snap.get("status_age")
    out = [f"{APP_NAME} {version} ({revision}) support report",
           f"Made: {datetime.fromtimestamp(now, tz):%Y-%m-%d %H:%M} on {system}",
           "Left out: heater names, Bluetooth addresses, serial numbers, PINs, passwords and raw messages.", "",
           "HEATER", "Type: " + (f"{label} [{family}]" if family else "not identified"),
           "Name starts with: " + (prefix[1] if prefix else "not shown"),
           "Connection: " + ("Demo heater, " if snap.get("demo") else "") + LINKS.get(snap["link"], snap["link"])
           + (f", last reading {age} s ago" if age is not None else "")]
    if snap.get("error"):
        out.append("Problem shown: " + _scrub(hide_name(snap["error"], name, label)))
    if caps:
        lo, hi = caps["level_range"]
        tlo, thi = caps["temp_range"]
        out += ["", "WHAT THE APP OFFERS",
                "Controls: " + (f"none. {snap['controls_locked']}" if snap.get("controls_locked") else
                                f"only Stop. {snap['stop_only']}" if snap.get("stop_only") else "all it supports"),
                "Modes: " + (", ".join(caps["modes"]) or "none"),
                f"Levels: {lo} to {hi}, step {caps['level_step']}", f"Target: {tlo} to {thi} °C",
                f"Programmes: {_num(bool(snap.get('programmes_supported')))}", f"Priming: {_num(bool(caps['supports_priming']))}",
                f"Timers: {_num(caps.get('timers') is not None)}",
                "Settings: " + (", ".join(x["key"] for x in caps["settings"]) or "none")]
    if s:
        out += ["", "READINGS NOW", f"Phase: {s['phase']} (raw {_num(s['phase_raw'])})",
                f"Fault: {_num(s['error_code'])} {s['error_text'] or ''}".rstrip()]
        for key, title in STATE:
            out.append(f"{title}: {_num(s.get(key))}" + (" (not a real reading)" if key == "voltage" and blank_volts(s.get(key)) else ""))
        out += [f"{k}: {_scrub(str(v))}" for k, v in s["info"].items() if k in SAFE_INFO]
        out += [f"Setting {k}: {v}" for k, v in s["settings"].items()]
        out += ["", "SINCE IT CONNECTED", _span("Supply V", history, "voltage"), _span("Exchanger °C", history, "case"),
                _span("Room °C", history, "cabin")]
    out += ["", "EVENTS"]
    if not recording:
        out.append('Not recorded, because "Keep a log" is off.')
    elif not events:
        out.append("Nothing yet.")
    if len(events) > SHOWN_EVENTS:
        out.append(f"({len(events) - SHOWN_EVENTS} earlier events left out)")
    out += [f"{datetime.fromtimestamp(t, tz):%H:%M:%S}  {_scrub(hide_name(text, name, label))}" for t, text in events[-SHOWN_EVENTS:]]
    return "\n".join(out) + "\n"
