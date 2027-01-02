"""Owns the BLE link: connect, detect the protocol, poll, send commands,
reconnect. Runs an asyncio loop on a background thread; every public method
is safe to call from any thread (the UI bridge calls them from its own)."""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import math
import re
import threading
import time
from collections import deque
from contextvars import ContextVar
from typing import Callable, Optional

from . import support
from .config import heater_names, set_details, with_details
from .program_store import ProgramStore, deserialize_engine
from .programs import ProgramEngine
from .protocols import detect
from .units import shown
from .protocols.base import HEATER_TANKS, Protocol, Timer, heater_tank
from .protocols.reassembler import Reassembler
from .usage import UsageTracker

FAMILY_LABELS = {
    "AA55": "AirHeaterBLE (AA55)", "AA55-enc": "AirHeaterBLE (AA55, encrypted)",
    "AA66": "AirHeaterBLE (AA66)", "AA66-enc": "AirHeaterBLE (AA66, encrypted)",
    "CBFF": "Sunster V2.1 (CBFF)", "NEO": "Sunster Neo (DZ06)", "ABBA": "HeaterCC (ABBA)",
    "HCALORY": "Hcalory (MVP1)", "HCALORY2": "Hcalory (MVP2)", "HCALORY12": "Hcalory (MVP1.2)", "FDIK": "FDIK A5.0", "CRONUS": "Webasto Cronus (readings only)",
    "HEATGENIE": "HeatGenie / Boygu",
}
CONNECT_HELP = ("Couldn't connect to {name}. Make sure the heater is powered and in range, and "
                "close the phone app first — the heater only accepts one Bluetooth connection at a time.")
BT_OFF = ("Bluetooth is turned off or unavailable on this PC. Turn it on in Windows Settings "
          "(Bluetooth & devices), then try again.")
NOT_FOUND = ("{name} wasn't found. Make sure the heater has power and is within a few metres, "
             "then search again.")
RECONNECT_HELP = ("Still trying to reconnect to {name}. If the phone app is open, close it — "
                  "the heater only accepts one Bluetooth connection at a time.")
RECONNECT_HINT_AFTER = 3


def connect_error_text(e: BaseException, name: str) -> str:
    """Name the most likely real cause of a failed connect."""
    kind, text = type(e).__name__.lower(), str(e).lower()
    if "notavailable" in kind or any(s in text for s in (
            "radio", "turned off", "not available", "bluetooth is off", "no bluetooth adapter")):
        return BT_OFF
    if "notfound" in kind or "not found" in text:
        return NOT_FOUND.format(name=name)
    return CONNECT_HELP.format(name=name)
NO_PROTOCOL = ("Connected, but the device didn't answer in any supported heater protocol. "
               "Check the PIN in Settings, or look at the raw data on the Diagnostics tab.")
DETECT_WAIT_S = 2.5
FRAME_GAP_S = 0.15
POWER_REVERSAL_S = 3.0
NOT_FRESH = "Waiting for the first reading from the heater. Try again in a moment."
STILL_RESPONDING = "The heater is still responding to the last start/stop. Try again in a moment."
AGAIN = "Try again in a moment."
PIN_BUSY = "Cannot switch heaters. The PIN change or factory reset on {name} has not finished. " + AGAIN
SWITCHING = "Switching heaters. Wait until it is done."
HEATER_CHANGED = "The heater changed. Check the current heater and try again."
EMERGENCY_BUSY = "An emergency stop is in progress. Wait until the heater confirms it."
SLEEP_FINISH_S = 1.8
NOTIFY_TIMEOUT_S = 10.0         # subscribing to the heater's readings; without a limit a lost answer hangs the app
CONNECT_TIMEOUT_S = 45.0        # finding the heater (20 s) plus connecting (20 s), see transport.py
STEP_CONFIRM_S = 3.0            # how long one level/target step may take to show in the readings
STEP_TIMEOUT_S = 60.0           # a whole change made in confirmed steps
LEAVE_SEND_S = 2.0               # how long leaving waits for a programme's command still going out
LEAVE_CONFIRM_S = 2.5           # how long leaving waits for the heater to confirm a stop/restore
STABLE_LINK_S = 30.0            # a link that lasted this long starts the back-off afresh
FACTORY_PIN = 1234
CLOCK_SYNC_EVERY_S = 3600.0      # as AirHeaterBLE does; the other makers' apps do it at other times
MAX_RECONNECT_DELAY_S = 15.0
STATUS_WATCHDOG_S = 30.0        # connected, but no reading for this long: the link is treated as lost
QUIET_EMERGENCY_S = 4.0         # no answer for this long during an emergency stop: reconnect
STOP_UNCONFIRMED = ("The stop for {name} was not confirmed, so the heater may still be running. Check the "
                    "heater itself. The stop is saved and is sent when this app next connects to it.")


def _check_setting_range(p: Protocol, key: str, value: int) -> None:
    """Reject values the setting's own spec doesn't allow (the UI also limits them)."""
    spec = next((s for s in p.capabilities().settings if s.key == key), None)
    if spec is None:
        raise ValueError(f"'{key}' is not supported by this heater, or not in its present state.")
    if spec.kind == "action":
        return
    if spec.kind == "choice":
        ok = value in [o[0] for o in (spec.options or [])]
    elif spec.kind == "bool":
        ok = value in (0, 1)
    else:
        ok = (spec.min is None or value >= spec.min) and (spec.max is None or value <= spec.max)
    if not ok:
        raise ValueError(f"{spec.label}: {value} is out of range.")


def _desc(e: BaseException) -> str:
    return str(e) or e.__class__.__name__


def default_factory(address: Optional[str]):
    if address == "DEMO":
        from .simulator import SimTransport
        return SimTransport()
    from .transport import BleTransport
    return BleTransport()


class _Sending:
    """A programme's command on its way to the heater."""

    def __init__(self, ending: bool, steps: bool) -> None:
        self.ending, self.steps = ending, steps     # it carries a restore; it changes the level press by press
        self.start = None                           # the programme it starts, when nothing was running or owed before
        self.leaving = False                        # the ending sent by leaving itself
        self.tried = False                          # a frame may have reached the heater
        self.task: Optional[asyncio.Task] = None


class HeaterController:
    def __init__(self, config: dict, transport_factory: Optional[Callable] = None,
                 save_config: Optional[Callable[[dict], None]] = None,
                 usage_path=None, program_store: Optional[ProgramStore] = None) -> None:
        self.config = config
        self.programs = ProgramEngine(lambda: self.config)
        self.usage: Optional[UsageTracker] = None
        self._usage_path = usage_path      # None: run time / fuel kept in memory only
        self._program_store = program_store
        self._cmd_tasks: set = set()
        self._step_tasks: set = set()    # level/target changes being made step by step
        self._programme_pending = None  # protocol, control and reading before an unconfirmed press
        self._programme_sends: list = []   # programme commands queued or going out (see _sending)
        self._ending_unsent = False     # the last restore's command failed part way, so the heater can't have obeyed it
        self._finish_task: Optional[asyncio.Task] = None
        self._step_unsettled = False     # a step was sent whose effect hasn't been seen
        self._pressed = (0, 0.0)         # reading number and time of the last programme press
        self._emergency_epoch = 0        # bumped by every emergency stop
        self._awake = False
        self._factory = transport_factory or default_factory
        self._save = save_config
        self._lock = threading.RLock()
        self._seq = 0
        self._seen_sig: Optional[tuple] = None   # what the last snapshot showed
        self._log: deque = deque(maxlen=2000)
        self._events: deque = deque(maxlen=support.KEPT_EVENTS)     # the log without polls and bytes, for the support report
        self._described = ""
        self._history: deque = deque(maxlen=3600)
        self._link = "idle"
        self._error: Optional[str] = None
        self._devices: list = []
        self._scanning = False
        self._device: Optional[dict] = None
        self._action_owner = ContextVar("heater_action_owner", default=None)
        self._burn_device = config.get("last_device")
        self._tried = config.get("last_device") or ""     # the last real heater asked for, reached or not
        self._demo = False
        self._proto: Optional[Protocol] = None
        self._transport = None
        self._status_at: Optional[float] = None
        self._status_seq = 0
        self._status_evt: Optional[asyncio.Event] = None
        self._last_hist = 0.0
        self._detect_q: Optional[asyncio.Queue] = None
        self._leaving = False          # switching: the heater you are leaving takes nothing but a stop
        self._fresh = False            # a status arrived since the last (re)connect
        self._clock_due = 0.0          # when auto_sync_clock may next run; 0 on a new connection
        self._last_power: Optional[tuple] = None   # (on, monotonic time) of the last power command
        self._last_heater_tank: Optional[float] = None
        self._voltage_ignored = False
        self._reassembler: Optional[Reassembler] = None
        self._lost = False             # the current link dropped while it was being set up
        self._rx_at: Optional[float] = None        # last frame of any kind
        self._linked_at: Optional[float] = None    # when the link last came up
        self._retry_delay = 0.0        # reconnect back-off; kept across short-lived links
        self._retry_failures = 0
        self._gen = 0                  # connect generation; bumps supersede older attempts
        self._connect_task: Optional[asyncio.Task] = None
        self._user_disconnect = True
        self._poll_task: Optional[asyncio.Task] = None
        self._reconnect_task: Optional[asyncio.Task] = None
        self._bg: set = set()
        self._wlock: Optional[asyncio.Lock] = None
        self._cmd_lock: Optional[asyncio.Lock] = None
        self._link_lock: Optional[asyncio.Lock] = None     # a disconnect finishes before the next connect starts
        self._notice: Optional[str] = None     # about a programme saved by an earlier session
        self._quiet = False            # no questions while the heater's PIN is being changed
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="heater-ble")
        self._thread.start()

    def _run_loop(self) -> None:
        try:
            self._loop.run_forever()
        finally:
            # Release the Windows completion port before interpreter teardown.
            self._loop.close()

    # ------------------------------------------------------------------ public
    def snapshot(self, since: int = 0) -> dict:
        since = int(since or 0)
        with self._lock:
            self._note_visible_changes()
            if since and since == self._seq and not self.programs.busy():
                return {"seq": self._seq, "unchanged": True, "history": [], "log": []}
            p = self._proto
            fam = p.family if p else None
            label = FAMILY_LABELS.get(fam, fam) if fam else None
            return {
                "seq": self._seq, "link": self._link, "demo": self._demo, "device": self._device,
                "family": fam, "family_label": "Demo heater (every feature)" if (label and self._demo) else label,
                "controls_locked": p.controls_locked if p else None,
                "state": p.state.to_dict() if p else None,
                "caps": p.capabilities().to_dict() if p else None,
                "shown": shown(p, self.config),
                "programmes_supported": p.supports_programmes() if p else False,
                "open_modes": p.open_modes() if p else [], "stop_only": p.stop_only if p else None,
                "status_age": round(time.monotonic() - self._status_at, 1) if self._status_at else None,
                "fresh": self._fresh,
                "program": self.programs.status(p.state, time.monotonic()) if p else None,
                "usage": self.usage.snapshot() if self.usage else None,
                "history": [h for h in self._history if h["seq"] > since],
                "log": [e for e in self._log if e["seq"] > since],
                "devices": list(self._devices), "scanning": self._scanning, "error": self._error,
                "notice": self._notice,
                "details_for": self._tried,
                "last_device": self.config.get("last_device", ""),
                "last_device_name": self.config.get("last_device_name", ""),
                "burn_off_on_start": bool(self.config.get("burn_off_on_start")),
                "burn_off_on_stop": bool(self.config.get("burn_off_on_stop")),
            }

    def _note_visible_changes(self) -> None:
        """Move the sequence on whenever anything the screen shows has changed, so a polling
        screen can't be told 'unchanged' about a lost link, a cleared error or a finished scan
        (none of which has to add a log line)."""
        age = time.monotonic() - self._status_at if self._status_at else None
        sig = (self._link, self._fresh, self._error, self._scanning, self._demo, repr(self._devices),
               repr(self._device), self._proto and self._proto.family, self._status_seq,
               self._proto and self._proto.controls_locked,
               int(age) if age is not None and age >= 3 else None,
               self.config.get("units"),
               repr(self.usage.snapshot()) if self.usage else None)
        if sig != self._seen_sig:
            self._seen_sig = sig
            self._seq += 1

    def scan(self, timeout: float = 6.0) -> dict:
        with self._lock:
            if self._scanning:
                return {"ok": True}
            self._scanning, self._error = True, None
        self._submit(self._scan(timeout))
        return {"ok": True}

    def _called(self, address: str, name: Optional[str]) -> Optional[str]:
        """What a message calls a heater: the name you gave it, in curly quotes so that the log can leave it out."""
        own = (self.config.get("heater_names") or {}).get(address)
        return f"“{own}”" if own else name

    def _switch_warning(self, address: str, ended: bool = False) -> Optional[str]:
        """`ended`: its programme has had its chance to end, so anything still running or owed keeps the switch back."""
        # One programme slot. Replacing its owner would discard an unconfirmed ending.
        with self._lock:
            if self._device:
                if self._demo or self._device["address"] == address:
                    return None
                pending = self.programs
                name = self._called(self._device["address"], self._device["name"])
                if self._quiet and self._link == "connected":
                    return PIN_BUSY.format(name=name)
            else:
                saved = self._program_store.load() if self._program_store else None
                if not saved or saved["address"] == address:
                    return None
                pending = ProgramEngine(lambda: self.config)
                try:
                    pending.load_state(deserialize_engine(saved["engine"]))
                except (AttributeError, KeyError, TypeError, ValueError):
                    return "Could not read the saved programme. Check the previous heater before switching."
                name = self._called(saved["address"], saved.get("name")) or "the previous heater"
            # A connected heater can finish its active programme as part of switching.
            # A disconnected one cannot, even if the restore hasn't started yet.
            active = pending.active
            here = self._device and self._link == "connected" and self._fresh
            can_end = here and not ended
            if (pending.restore_owed() or
                    (active and active.then == "restore" and active.restore is not None and not can_end)):
                return (f"Cannot switch heaters. {name} has not confirmed its previous setting. "
                        + (AGAIN if here else "Reconnect to it to finish restoring the setting."))
            if not pending.stop_owed() or (can_end and active and active.then == "stop"):
                return None
        return (f"Cannot switch heaters. {name} may still be running. "
                + (AGAIN if here else "Check it at the controller and reconnect to it to confirm the stop."))

    def _note_leaving(self, address: str, resume: bool = False) -> None:
        with self._lock:
            self._leaving = not resume and bool(self._device) and self._device["address"] != address

    def connect(self, address: str, name: Optional[str] = None, resume: bool = False,
                retry: bool = False) -> dict:
        """`retry`: keep trying until it works or the user cancels (automatic connects).
        Without a name, the one the heater had last time."""
        name = name or (self.config.get("bluetooth_names") or {}).get(address)
        warning = self._switch_warning(address)
        if warning:
            self._set_error(warning)
            return {"ok": False, "error": warning}
        self._note_leaving(address, resume)
        self._submit(self._begin_connect(address, name or address, demo=False, resume=resume,
                                         retry=retry or resume))
        return {"ok": True}

    def start_demo(self) -> dict:
        warning = self._switch_warning("DEMO")
        if warning:
            self._set_error(warning)
            return {"ok": False, "error": warning}
        self._note_leaving("DEMO")
        self._submit(self._begin_connect("DEMO", "Demo heater 8 kW", demo=True))
        return {"ok": True}

    def disconnect(self) -> dict:
        try:
            self._submit(self._disconnect("you pressed Disconnect")).result(18)
        except Exception as e:  # pragma: no cover - best effort
            return {"ok": False, "error": _desc(e)}
        return {"ok": True}

    def resume_saved(self) -> bool:
        """Resume an active programme persisted before an unexpected exit, if still valid."""
        if self._program_store is None:
            return False
        saved = self._program_store.load()
        if saved is None:
            if self._program_store.refused:
                self._notice = self._program_store.refused
                self._info(self._notice)
            return False
        try:
            eng = deserialize_engine(saved["engine"])
        except Exception:
            self._program_store.clear()
            return False
        away = max(0.0, time.time() - saved["saved_at_wall"])
        delta = (time.monotonic() - saved["saved_at_mono"]) - away
        with self._lock:
            self.programs.load_state(eng)
            self.programs.shift_times(delta)
            p = self.programs.active
            if p is not None and p.ends_at is None and p.duration_s is not None and away >= 15.0:
                p.ends_at = p.started_at + p.duration_s
            self.programs.retry_owed(time.monotonic())
            if not self.programs.busy():
                self._program_store.clear()
                return False
        kind = self.programs.active.kind if self.programs.active else "programme"
        self._info(f"Resumed {kind.replace('_', '-')} from previous session; reconnecting to {saved['name']}…")
        self._notice = f"Picked up the {kind.replace('_', '-')} from last time. Reconnecting to the heater to finish it."
        self.connect(saved["address"], saved["name"], resume=True)
        return True

    def _persist_program(self) -> None:
        if self._program_store is None:
            return
        with self._lock:
            if not self._device:
                return                   # already left: what was saved then must stay until that heater is back
            if self._demo or not self.programs.worth_saving():
                if getattr(self, "_last_prog_sig", None) is not None:
                    self._last_prog_sig = None
                self._program_store.clear()
                return
            state = self.programs.save_state()
            sig = (self._device["address"], state)
            if sig == getattr(self, "_last_prog_sig", None):
                return
            if self._program_store.save(
                self._device["address"],
                self._device.get("name") or self._device["address"],
                state,
            ):
                self._last_prog_sig = sig         # not saved: the next reading tries again

    def clear_error(self) -> None:
        with self._lock:
            self._error = None

    def clear_log(self) -> None:
        with self._lock:
            self._log.clear()
            self._events.clear()

    def report_events(self) -> list:
        with self._lock:
            return [list(e) for e in self._events]

    def report_history(self) -> list:
        with self._lock:
            return list(self._history)

    def log_entries(self) -> list:
        with self._lock:
            return list(self._log)

    def idle(self) -> bool:
        with self._lock:
            return self._device is None

    def for_heater(self, address, action):
        """Keep each concurrent bridge call bound to its original connection."""
        with self._lock:
            if not address or not self._device or self._device["address"] != address:
                return {"ok": False, "error": HEATER_CHANGED}
            token = self._action_owner.set(self._device)
        try:
            return action()
        finally:
            self._action_owner.reset(token)

    def _target_changed(self):
        owner = self._action_owner.get()
        return owner is not None and owner is not self._device

    def power(self, on: bool) -> dict:
        on = bool(on)
        if on and self._emergency_busy():  # the real reason comes first
            return {"ok": False, "error": EMERGENCY_BUSY}
        if on:
            with self._lock:
                phase = self._proto.state.phase if self._proto is not None else None
                if phase == "priming":
                    return {"ok": False, "error": "Stop priming the fuel pump first."}
                if phase in ("cooldown", "shutting_down"):
                    return {"ok": False, "error": "The heater is cooling down. Start it again once it has finished."}
        last = self._last_power
        if last and last[0] != on and time.monotonic() - last[1] < POWER_REVERSAL_S:
            # e.g. a double-clicked Stop: never flip a combustion heater straight back
            return {"ok": False, "error": STILL_RESPONDING}
        res = self._command(lambda p: p.cmd_power(on), "power on" if on else "power off", override=True, stop=not on)
        if res["ok"]:
            self._last_power = (on, time.monotonic())
            if on:
                with self._lock:
                    self.programs.note_start(time.monotonic())
        return res

    def prime_pump(self, start: bool) -> dict:
        start = bool(start)
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        with self._lock:
            if self._target_changed():
                return {"ok": False, "error": "The heater connection changed."}
            if start and self._leaving:
                return {"ok": False, "error": SWITCHING}
            p, link, fresh = self._proto, self._link, self._fresh
            busy = self.programs.busy()
            epoch = self._emergency_epoch
        if link != "connected" or p is None:
            return {"ok": False, "error": "Not connected to a heater."}
        if not fresh:
            return {"ok": False, "error": NOT_FRESH}
        if not p.capabilities().supports_priming:
            return {"ok": False, "error": "Fuel pump priming is not supported by this heater."}
        if start:
            if p.stop_only:
                return {"ok": False, "error": p.stop_only}
            if busy:
                return {"ok": False, "error": "Wait for the active programme to finish before priming."}
            if (p.state.error_code or 0) not in (0, *p.capabilities().prime_faults) or p.state.phase == "fault":
                return {"ok": False, "error": "Clear the heater fault before priming the fuel pump."}
            if p.state.power_on or p.state.phase not in ("off", "standby") or (p.family == "HEATGENIE" and p.state.phase_raw != 5):
                return {"ok": False, "error": "Fuel pump priming is only allowed when the heater is in standby."}
            if getattr(p, "pump_active", False) or getattr(p, "fan_active", False) or getattr(p, "glow_plug_active", False):
                return {"ok": False, "error": "Wait until the heater fan, glow plug, and pump are off before priming."}
        if hasattr(p, "cmd_prime_setup"):
            fut = self._submit(self._run_heatgenie_prime(p, start, epoch))
            try:
                fut.result(float(self.config.get("command_timeout_s", 15.0)))
            except concurrent.futures.TimeoutError:
                fut.cancel()
                msg = "The heater didn't respond in time, so fuel priming was cancelled."
                self._add_log("error", b"", msg)
                return {"ok": False, "error": msg}
            except Exception as e:
                msg = _desc(e)
                self._add_log("error", b"", f"{'prime pump' if start else 'stop priming'} failed: {msg}")
                return {"ok": False, "error": msg}
            return {"ok": True}
        return self._command(lambda proto: proto.cmd_prime(start), "prime pump" if start else "stop priming", stop=not start)

    # user changes win over any running programme (turbo, burn-off, shutdown)
    def set_mode(self, mode: str) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        return self._command(lambda p: p.cmd_mode(str(mode)), f"mode {mode}", override=True)

    def set_level(self, n) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        return self._set_value("level", n, lambda p: p.cmd_level(int(n)), f"level {n}")

    def set_temp(self, c) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        try:
            cf = float(c)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Invalid target temperature."}
        if not math.isfinite(cf):
            return {"ok": False, "error": "Invalid target temperature."}
        return self._set_value("temperature", cf, lambda p: p.cmd_temp(cf), f"target {cf}°C")

    def _set_value(self, kind: str, value, builder, label: str) -> dict:
        with self._lock:
            p = self._proto
        if p is None or kind not in p.stepped:
            return self._command(builder, label, override=True)
        return self._command(None, label, override=True, timeout_s=STEP_TIMEOUT_S,
                             run=lambda p, epoch: self._run_steps(p, kind, float(value), label, epoch))

    def _override(self) -> None:
        with self._lock:
            self.programs.user_override()
            self._persist_program()        # now: a switch may come before the next reading

    def _emergency_busy(self) -> bool:
        with self._lock:
            return self.programs.emergency_active()

    # programmes -------------------------------------------------------------
    def turbo(self, minutes=None) -> dict:
        if minutes is None:
            minutes = float(self.config.get("turbo_minutes", 30)) or None
        else:
            try:
                m = float(minutes)
            except (TypeError, ValueError):
                return {"ok": False, "error": "Invalid turbo duration."}
            if not math.isfinite(m) or m < 0 or m > 240:
                return {"ok": False, "error": "Turbo duration must be between 0 and 240 minutes."}
            minutes = m or None
        return self._program_call(lambda p, now: self.programs.start_turbo(p.state, now, minutes),
                                  "turbo", requires_level=True)

    def burn_off_now(self, minutes=None) -> dict:
        if minutes is not None:
            try:
                m = float(minutes)
            except (TypeError, ValueError):
                return {"ok": False, "error": "Invalid burn-off duration."}
            if not math.isfinite(m) or m < 1 or m > 60:
                return {"ok": False, "error": "Burn-off duration must be between 1 and 60 minutes."}
            minutes = m
        return self._program_call(
            lambda p, now: self.programs.start_burn_off(p.state, now, minutes),
            "burn-off", requires_level=True)

    def stop_heater(self, skip_burn_off: bool = False) -> dict:
        """The Stop button: the shutdown sequence (burn-off first if enabled)."""
        return self._program_call(
            lambda p, now: self.programs.request_stop(p.state, now, skip_burn_off or not p.can_auto_burn()), "stop", stop=True)

    def cancel_program(self) -> dict:
        return self._program_call(lambda p, now: self.programs.cancel(p.state, now), "cancel programme")

    def emergency_stop(self) -> dict:
        """Fuel off now: cancels every programme and queued command, bypasses the latch
        and freshness gate, and keeps re-sending stop until the heater confirms."""
        with self._lock:
            p, link = self._proto, self._link
            known = self._device is not None
            if self._target_changed():
                return {"ok": False, "error": "The heater connection changed."}
            waiting = known and (link in ("connecting", "detecting", "reconnecting")
                                 or (link == "connected" and self._user_disconnect))
        if not waiting and (p is None or link != "connected"):
            return {"ok": False, "error": "Not connected to a heater."}
        if p is not None and p.controls_locked:
            return {"ok": False, "error": p.controls_locked}
        if waiting:
            # can't send now: arm it so the stop goes out with the first reading after reconnect
            with self._lock:
                if self._proto is not p or self._target_changed():
                    return {"ok": False, "error": "The heater connection changed."}
                self.programs.emergency_stop(time.monotonic())
                self._emergency_epoch += 1
            self._loop.call_soon_threadsafe(self._cancel_commands)
            self._last_power = (False, time.monotonic())
            self._persist_program()
            self._info("EMERGENCY STOP queued: it will be sent as soon as the heater connects.")
            return {"ok": True, "queued": True}
        try:
            self._submit(self._emergency(p)).result(10)
        except Exception as e:
            msg = _desc(e)
            self._add_log("error", b"", f"Emergency stop: {msg}")
            return {"ok": False, "error": msg}
        return {"ok": True}

    # run time & fuel ---------------------------------------------------------
    def _usage_call(self, fn) -> dict:
        with self._lock:
            u = self.usage
            if u is None:
                return {"ok": False, "error": "Connect to a heater first."}
            if self._target_changed():
                return {"ok": False, "error": HEATER_CHANGED}
            fn(u)
        return {"ok": True}

    def refill(self, litres_added=None) -> dict:
        res = self._usage_call(lambda u: u.refill(None if litres_added in (None, "") else float(litres_added)))
        if res["ok"]:
            with self._lock:
                res["factor"] = self.usage.factor   # so the UI can say how it calibrated
            if self._offers("reset_fuel"):              # the heater keeps a gauge of its own
                self._tell_heater(res, "reset_fuel", 0, "fuel level")
        return res

    def add_fuel(self, litres) -> dict:
        try:
            v = float(litres)
        except (TypeError, ValueError):
            v = 0.0
        if not (math.isfinite(v) and v > 0):
            return {"ok": False, "error": "Enter how much you added."}
        return self._usage_call(lambda u: u.add_fuel(v))

    def _offers(self, key: str) -> bool:
        with self._lock:
            p = self._proto
            return (self._link == "connected" and p is not None and self._fresh and not p.controls_locked and not p.stop_only
                    and any(s.key == key for s in p.capabilities().settings))

    def _tell_heater(self, res: dict, key: str, value: int, what: str) -> None:
        sent = self.set_setting(key, value)
        if not sent.get("ok"):
            res["notice"] = f"Saved in the app, but the heater didn't take the {what}: {sent.get('error')}"

    @staticmethod
    def _sync_tank(u: UsageTracker, litres: float) -> None:
        old_tank, old_fuel, used = u.tank_l, u.fuel_left_l, u.used_since_refill
        u.set_tank(litres)
        was_full = old_tank is not None and old_fuel is not None and abs(old_fuel - old_tank) < 0.05
        was_unmodified_burn = (
            old_tank is not None and old_fuel is not None and used > 0
            and abs((old_tank - old_fuel) - used) < 0.05
        )
        if was_full and u.tank_l is not None:
            u.set_fuel_left(u.tank_l)
        elif was_unmodified_burn and u.tank_l is not None:
            u.set_fuel_left(max(0.0, u.tank_l - used))

    def set_tank(self, litres) -> dict:
        """The tank size, in the app and, where the heater has that size too, in the heater."""
        res = self._usage_call(lambda u: self._sync_tank(u, float(litres)))
        with self._lock:
            own = heater_tank(self._proto.state.settings) if self._proto is not None else None
            tank = self.usage.tank_l if self.usage is not None else None
        if res["ok"] and own and tank and abs(own[1] - tank) > 0.01 and self._offers(own[0]):
            index = next((i for i, size in HEATER_TANKS[own[0]].items() if abs(size - tank) < 0.01), None)
            if index is not None:
                self._tell_heater(res, own[0], index, "tank size")
        return res

    def set_fuel_left(self, litres) -> dict:
        return self._usage_call(lambda u: u.set_fuel_left(float(litres)))

    def set_rates(self, lph_min, lph_max) -> dict:
        def apply(u: UsageTracker) -> None:
            u.set_rates(float(lph_min), float(lph_max))
            if self._proto is not None:
                u.refresh_rate(self._proto.state, *self._proto.capabilities().level_range)
        return self._usage_call(apply)

    def reset_run_total(self) -> dict:
        return self._usage_call(lambda u: u.reset_total())

    def set_fuel_type(self, fuel_type: str) -> dict:
        if fuel_type not in ("diesel", "red_diesel", "winter_diesel", "kerosene", "hvo"):
            return {"ok": False, "error": "Unknown fuel type."}
        self.config["fuel_type"] = fuel_type
        if self._save:
            try:
                self._save(self.config)
            except OSError:
                pass
        with self._lock:
            u = self.usage
            if u is None:
                return {"ok": True}
            u.set_fuel_type(fuel_type)
            if self._proto is not None:
                u.refresh_rate(self._proto.state, *self._proto.capabilities().level_range)
        return {"ok": True}

    def reset_soot(self) -> dict:
        return self._usage_call(lambda u: u.reset_soot())

    def apply_options(self) -> None:
        """Push changed app settings into the live protocol / trackers."""
        with self._lock:
            p = self._proto
            if p is not None and hasattr(p, "allow_ventilation"):
                p.allow_ventilation = bool(self.config.get("fan_only_opt_in"))
            if self.usage is not None:
                self.usage.low_pct = float(self.config.get("low_fuel_pct", 15))
                ft = self.config.get("fuel_type", "diesel")
                self.usage.set_fuel_type(ft)
                self.usage.tracking = bool(self.config.get("track_fuel_soot", True))
                if p is not None:
                    self.usage.refresh_rate(p.state, *p.capabilities().level_range)
            if not bool(self.config.get("diagnostics_log", True)):
                self._log.clear()
                self._events.clear()

    def set_setting(self, key: str, value) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}

        def build(p: Protocol):
            v = int(value)
            _check_setting_range(p, str(key), v)
            return p.cmd_setting(str(key), v)
        res = self._command(build, f"setting {key}={value}")
        if res.get("ok") and str(key) in HEATER_TANKS:
            own = heater_tank({str(key): int(value)})
            if own:
                with self._lock:
                    self._last_heater_tank = own[1]
                    if self.usage is not None:
                        self._sync_tank(self.usage, own[1])
        return res

    def change_pin(self, new) -> dict:
        """Give the heater a new PIN. {"ok", "pin"} once it has taken it; until then the old one stays in use."""
        if not (isinstance(new, str) and re.fullmatch(r"[0-9]{4}", new)):
            return {"ok": False, "error": "The PIN must be four digits."}
        return self._credential_command("pin_change", lambda p: self._change_pin(p, int(new)), "PIN change")

    def factory_reset(self) -> dict:
        """Everything back to the factory settings, the PIN included."""
        return self._credential_command("factory_reset", self._factory_reset, "factory reset")

    def _credential_command(self, cap: str, make, label: str) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        with self._lock:
            p, link, fresh = self._proto, self._link, self._fresh
            busy = self.programs.busy()
            changed, leaving = self._target_changed(), self._leaving
        if changed:
            return {"ok": False, "error": HEATER_CHANGED}
        if leaving:
            return {"ok": False, "error": SWITCHING}
        if link != "connected" or p is None:
            return {"ok": False, "error": "Not connected to a heater."}
        if not fresh:
            return {"ok": False, "error": NOT_FRESH}
        if p.stop_only:
            return {"ok": False, "error": p.stop_only}
        if not getattr(p.capabilities(), cap):
            return {"ok": False, "error": "This heater doesn't support that over Bluetooth."}
        if busy:
            return {"ok": False, "error": "Wait for the active programme to finish first."}
        if p.state.power_on:           # a running heater must never be left with a PIN the stop button doesn't know
            return {"ok": False, "error": "Stop the heater first."}
        before = p.pin
        fut = self._submit(self._quietly(p, make))
        try:
            return {"ok": True, "pin": fut.result(30.0)}
        except concurrent.futures.CancelledError:
            error = "Cancelled by the emergency stop."
        except concurrent.futures.TimeoutError:
            fut.cancel()
            error = "The heater didn't respond in time."
        except Exception as e:
            error = _desc(e)
        self._add_log("error", b"", f"{label} failed: {error}")
        # the PIN it answered to last is the one to keep, even if something went wrong after that
        return {"ok": False, "error": error, **({"pin": p.pin} if p.pin != before else {})}

    async def _quietly(self, p: Protocol, make) -> int:
        """Run with the regular questions held back: an answer to one of them must not be taken for this one's."""
        if self._cmd_lock is None:
            self._cmd_lock = asyncio.Lock()
        task = asyncio.current_task()
        self._cmd_tasks.add(task)
        try:
            async with self._cmd_lock:
                self._quiet = p.trying_pin = True
                await asyncio.sleep(1.0)
                return await make(p)
        finally:
            self._quiet = False
            p.end_pin_try()
            self._cmd_tasks.discard(task)

    def _still(self, p: Protocol) -> None:
        if self._proto is not p:
            raise RuntimeError("The heater connection changed.")

    async def _ask_pin(self, p: Protocol, pin: int) -> Optional[bool]:
        """True: the heater takes this PIN; False: it refused; None: no answer."""
        with self._lock:
            frames = p.try_pin(pin)
        for f in frames:
            self._still(p)
            await self._write(p.write_uuid, f, "PIN check")
        for _ in range(30):
            await asyncio.sleep(0.1)
            self._still(p)
            if p.pin_answer is not None:
                return p.pin_answer
        return None

    async def _change_pin(self, p: Protocol, pin: int) -> int:
        old = p.pin
        if await self._ask_pin(p, pin):
            p.pin = pin
        if await self._ask_pin(p, pin):                 # and once more, to be sure
            p.pin = pin
            return pin
        if p.pin == old or await self._ask_pin(p, old):
            p.pin = old
            raise RuntimeError("The heater didn't take the new PIN, so the old one still applies. "
                               "Is its controller in Bluetooth pairing mode?")
        raise RuntimeError("The heater took the new PIN, then stopped answering. The app keeps the new PIN; "
                           "if it doesn't connect with it, enter the old one in Settings.")

    async def _factory_reset(self, p: Protocol) -> int:
        for f in p.cmd_factory_reset():
            self._still(p)
            await self._write(p.write_uuid, f, "factory reset")
        await asyncio.sleep(self.RESET_WAIT_S)
        if await self._ask_pin(p, FACTORY_PIN):
            p.pin = FACTORY_PIN
        elif not await self._ask_pin(p, p.pin):
            raise RuntimeError("The heater stopped answering after the reset. Reconnect with the factory PIN, 1234.")
        return p.pin

    RESET_WAIT_S = 3.0

    def scene(self, action: str, scene, temp=None, diff=None) -> dict:
        """Save, run or delete one of the heater's saved targets."""
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        return self._command(lambda p: p.cmd_scene(str(action), scene, temp, diff), f"scene {action}", override=action == "run")

    def set_timers(self, items) -> dict:
        """Replace the heater's own timers with these (dicts of Timer fields)."""
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        try:
            if not isinstance(items, list):
                raise TypeError
            for item in items:
                t = Timer(**item)
                for v in (t.days, t.on, t.off):
                    int(v)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Invalid timer settings."}
        return self._command(lambda p: p.cmd_timers(items), "timers")

    def prepare_for_sleep(self) -> None:
        """Windows is about to suspend: finish programmes now, as closing the app does."""
        try:
            self._submit(self._finish_programs()).result(SLEEP_FINISH_S)
        except Exception:
            pass

    def reconnect(self) -> bool:
        """Reconnect to the current device (e.g. after its PIN changed). False if none."""
        with self._lock:
            dev, demo = self._device, self._demo
        if not dev:
            return False
        self._submit(self._begin_connect(dev["address"], dev["name"], demo, retry=not demo, only=dev))
        return True

    def shutdown(self) -> None:
        if not self._thread.is_alive():
            return
        try:
            self._submit(self._disconnect("the app closed")).result(18)
            self._submit(self._drain()).result(3)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(3)

    async def _drain(self) -> None:
        """End every background task before the loop stops, so none is dropped half way."""
        tasks = [t for t in (self._bg | self._cmd_tasks) if t is not asyncio.current_task()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # --------------------------------------------------------------- internals
    def _submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _spawn(self, coro) -> asyncio.Task:
        task = self._loop.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        return task

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _add_log(self, direction: str, data: bytes = b"", note: str = "") -> None:
        if not bool(self.config.get("diagnostics_log", True)):
            return
        with self._lock:
            self._log.append({"seq": self._next_seq(), "t": time.time(), "dir": direction,
                              "hex": bytes(data).hex(" "), "note": note})
            if direction != "rx" and note and not (direction == "tx" and (note in support.POLLS or note.startswith("probe "))):
                self._event({"tx": "Sent: ", "error": "Error: "}.get(direction, "") + note)

    def _event(self, text: str) -> None:
        if bool(self.config.get("diagnostics_log", True)):
            p = self._proto
            label = FAMILY_LABELS.get(p.family, p.family) if p else None
            for name in ((self._device or {}).get("name"), self.config.get("last_device_name")):
                text = support.hide_name(text, name, label)
            self._events.append((time.time(), text))

    def _info(self, note: str) -> None:
        self._add_log("info", b"", note)

    def _set_error(self, msg: str) -> None:
        with self._lock:
            self._error = msg
        self._add_log("error", b"", support.hide_own_name(msg))

    def _set_link(self, link: str) -> None:
        with self._lock:
            self._link = link

    def own_config(self) -> dict:
        """The settings with the PIN, password and typed address of the heater this is about."""
        return with_details(self.config, (self._device or {}).get("address") or self._tried)

    def _mac(self) -> Optional[str]:
        override = (self.own_config().get("mac_override") or "").strip()
        return override or getattr(self._transport, "mac", None)

    async def _write(self, uuid: str, data: bytes, note: str) -> None:
        if self._wlock is None:
            self._wlock = asyncio.Lock()
        t = self._transport
        if t is None:
            raise ConnectionError("Not connected")
        async with self._wlock:
            await asyncio.wait_for(t.write(uuid, data), float(self.config.get("write_timeout_s", 5.0)))
        self._add_log("tx", data, note)

    async def _quiet_write(self, uuid: str, data: bytes, note: str) -> None:
        """Background write: failures are logged, never left unretrieved."""
        try:
            await self._write(uuid, data, note)
        except Exception as e:
            self._add_log("error", b"", f"{note} failed: {_desc(e)}")

    # scanning -------------------------------------------------------------
    async def _scan(self, timeout: float) -> None:
        try:
            devices = await self._factory(None).scan(timeout)
            with self._lock:
                self._devices = devices
            self._info(f"Scan found {len(devices)} device(s)")
        except Exception as e:
            self._set_error(f"Bluetooth scan failed ({_desc(e)}). "
                            "Check that Bluetooth is turned on in Windows Settings.")
        finally:
            with self._lock:
                self._scanning = False

    # connecting -----------------------------------------------------------
    async def _begin_connect(self, address: str, name: str, demo: bool, resume: bool = False,
                             retry: bool = False, only: Optional[dict] = None) -> None:
        """Single-flight: a new connect supersedes (and cleans up) any in progress.
        `only`: a reconnect of this connection, so nothing to do once a disconnect or another heater has replaced it."""
        if self._link_lock is None:
            self._link_lock = asyncio.Lock()
        async with self._link_lock:
            if only is not None and only is not self._device:
                return
            warning = self._switch_warning(address)
            if warning:
                self._leaving = False
                self._set_error(warning)
                return
            await self._cancel_connect()
            self._gen += 1
            self._connect_task = self._spawn(self._connect(self._gen, address, name, demo, resume=resume, retry=retry))

    async def _cancel_connect(self) -> None:
        task = self._connect_task
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()
            try:
                await task
            except BaseException:
                pass

    @staticmethod
    async def _close(t) -> None:
        try:
            await asyncio.wait_for(t.disconnect(), 5)
        except Exception:      # not CancelledError: a cancelled caller must really stop
            pass

    async def _connect(self, gen: int, address: str, name: str, demo: bool, resume: bool = False,
                       retry: bool = False) -> None:
        with self._lock:
            same = bool(self._device) and self._device["address"] == address
            self._note_leaving(address, resume)
        if not same and not resume:
            await self._finish_programs()  # leaving a heater: don't park it at full power
            if self.programs.restore_owed() or self.programs.stop_owed():
                await self._await_confirmation()
            warning = self._switch_warning(address, ended=True)
            if warning:
                self._leaving = False
                if self._device is None:       # nothing of ours to save: what the store holds is the other heater's
                    self._set_error(warning)
                    return
                self._persist_program()
                self._set_error(warning)
                if not self._user_disconnect:
                    return
                # An earlier switch had already closed the link: go back to the heater that is owed an ending.
                address, name = self._device["address"], self._device["name"]
                same, demo, retry = True, False, True
                self._info("Switch cancelled. Reconnecting to the original heater to confirm the programme ending.")
        elif self.usage is not None:
            self.usage.save()
        await self._teardown()
        if gen != self._gen:
            return
        with self._lock:
            self._leaving = False
            # A stop can arrive while the old BLE transport is closing. Reattach to its owner.
            if not same and self._device and not self._demo and (self.programs.stop_owed() or self.programs.restore_owed()):
                address, name = self._device["address"], self._device["name"]
                same, demo, retry = True, False, True
                self._info("Switch cancelled. Reconnecting to the original heater to confirm the programme ending.")
            self._link, self._error = "connecting", None
            self._device, self._demo = {"address": address, "name": name}, demo
            if not demo:
                self._tried = address
            self._proto, self._status_at, self._fresh = None, None, False
            self._history.clear()
            self._described = ""
            self._reassembler = self._make_reassembler(None)
        self._last_power = None
        self._last_heater_tank = None
        self._ending_unsent = False      # nothing queued for the old link can go out on this one
        if not same and not resume:  # same heater (e.g. new PIN) or resumed session: programmes carry on
            self.programs = ProgramEngine(lambda: self.config)
            if not demo and self._program_store is not None:
                saved = self._program_store.load()
                if saved is not None and saved.get("address") == address:
                    try:
                        eng = deserialize_engine(saved["engine"])
                        away = max(0.0, time.time() - saved["saved_at_wall"])
                        delta = (time.monotonic() - saved["saved_at_mono"]) - away
                        self.programs.load_state(eng)
                        self.programs.shift_times(delta)
                        p = self.programs.active
                        if p is not None and p.ends_at is None and p.duration_s is not None and away >= 15.0:
                            p.ends_at = p.started_at + p.duration_s
                        self.programs.retry_owed(time.monotonic())
                    except Exception:
                        self._program_store.clear()
        if not same or self.usage is None:
            with self._lock:
                self.usage = UsageTracker(None if demo else self._usage_path, address,
                                          low_pct=float(self.config.get("low_fuel_pct", 15)))
                self.usage.set_fuel_type(self.config.get("fuel_type", "diesel"))
                self.usage.tracking = bool(self.config.get("track_fuel_soot", True))
        self._user_disconnect = False
        t = self._factory(address)
        self._transport = t
        self._retry_delay, self._retry_failures = 0.0, 0
        self._info(f"Connecting to {name} ({address})…")
        while not await self._attach(gen, t, address, name, demo, same, retry):
            delay = self._next_retry_delay()
            self._info(f"Trying {name} again in {delay:.0f}s")
            self._set_link("connecting")
            await asyncio.sleep(delay)
            if gen != self._gen or self._user_disconnect:
                return

    def _next_retry_delay(self) -> float:
        low = float(self.config.get("reconnect_min_s", 2.0))
        self._retry_delay = min(max(low, self._retry_delay * 2), MAX_RECONNECT_DELAY_S)
        return self._retry_delay

    async def _attach(self, gen: int, t, address: str, name: str, demo: bool, same: bool, retry: bool) -> bool:
        """One attempt to connect and identify the heater. False: try again."""
        self._lost = False
        try:
            chars = await asyncio.wait_for(t.connect(address, *self._link_callbacks(t)),
                                           CONNECT_TIMEOUT_S)
        except asyncio.CancelledError:
            await self._close(t)
            raise
        except Exception as e:
            self._add_log("error", b"", f"Connect failed: {_desc(e)}")
            await self._close(t)
            if gen != self._gen:
                return True
            if retry:
                self._set_error(connect_error_text(e, self._called(address, name)))
                return False
            self._transport, self._user_disconnect = None, True
            with self._lock:
                self._link, self._error = "idle", connect_error_text(e, self._called(address, name))
                if not same:  # same heater: keep it (and its programme) for the next connect
                    self._device, self._demo = None, False
            self._keep_awake(False)
            return True
        if gen != self._gen or self._user_disconnect:
            await self._close(t)
            return True
        self._linked_at = time.monotonic()

        rec = detect.recognised_only(chars, services=getattr(t, "services", None))
        if rec is not None:
            with self._lock:
                self._proto = None
                self._link = "connected"
                self._error = detect.unsupported_message(rec)
            self._info(f"Recognised {rec} (not supported yet — nothing sent)")
            return True

        self._info(f"Connected; found {len(chars)} characteristics. Identifying protocol…")
        self._set_link("detecting")
        try:
            proto = await self._detect(chars)
        except asyncio.CancelledError:
            await self._close(t)
            raise
        except Exception as e:
            self._add_log("error", b"", f"Protocol detection error: {_desc(e)}")
            proto = None
        if gen != self._gen or self._user_disconnect:
            return True
        if self._lost:                 # dropped while being identified: nothing learnt counts
            await self._close(t)
            with self._lock:
                self._proto, self._status_at, self._fresh = None, None, False
                self._reassembler = self._make_reassembler(None)
            return False
        with self._lock:
            self._proto = proto
            self._link = "connected"
            if proto is not None:
                self._error = None
            if proto is not None:
                self._reassembler = self._make_reassembler(proto)
            if proto is None:
                self._error = NO_PROTOCOL
        if proto is None:
            return True
        self._info(f"Detected {FAMILY_LABELS.get(proto.family, proto.family)}")
        if not demo and self._save:
            if self.config.get("mac_override"):        # typed before each heater had its own: see with_details
                owner = self.config.get("last_device") or address
                if "mac_override" not in (self.config.get("heater_details") or {}).get(owner, {}):
                    set_details(self.config, owner, {"mac_override": self.config["mac_override"]})
                self.config["mac_override"] = ""
            self.config["last_device"], self.config["last_device_name"] = address, name
            if name != address:
                others = {a: n for a, n in (self.config.get("bluetooth_names") or {}).items() if a != address}
                self.config["bluetooth_names"] = heater_names({address: name, **others})
            try:
                self._save(self.config)
            except Exception:
                pass
        self._start_poll()
        return True

    async def _detect(self, chars) -> Optional[Protocol]:
        t = self._transport
        candidates = detect.families_for_gatt(
            chars,
            services=getattr(t, "services", None),
            service_chars=getattr(t, "service_chars", None),
        )
        if not candidates:
            return None
        mac = self._mac()
        advert = getattr(t, "advert", "") or ""
        notifying = set()
        for family, write_uuid, notify_uuid in detect.probe_order(candidates, advert):
            if self._lost:
                return None
            self._info(f"Trying {detect.LABELS.get(family, family)}…")
            self._detect_q = asyncio.Queue()
            try:
                try:
                    if notify_uuid not in notifying:
                        await asyncio.wait_for(t.start_notify(notify_uuid), NOTIFY_TIMEOUT_S)
                        notifying.add(notify_uuid)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # this layout didn't work: try the next family
                    self._add_log("error", b"", f"Probe for {family} failed: {_desc(e)}")
                    continue
                attempts = 2 if family == "HEATGENIE" else 1
                matched = None
                for _attempt in range(attempts):
                    try:
                        for frame in detect.probe_frames(family, self.own_config(), mac, advert):
                            await self._write(write_uuid, frame, f"probe {family}")
                            await asyncio.sleep(FRAME_GAP_S)
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        self._add_log("error", b"", f"Probe for {family} failed: {_desc(e)}")
                        break
                    deadline = self._loop.time() + DETECT_WAIT_S
                    while True:
                        remaining = deadline - self._loop.time()
                        if remaining <= 0:
                            break
                        try:
                            frame = await asyncio.wait_for(self._detect_q.get(), remaining)
                        except asyncio.TimeoutError:
                            break
                        if frame is None:          # the link dropped
                            return None
                        kind = detect.classify(frame, mac)
                        kind = "CBFF" if kind == "CBFF-locked" else kind
                        if kind == "HCALORY" and family in ("HCALORY2", "HCALORY12"):
                            kind = family      # all generations send the same status
                        # a late reply to an earlier probe is just as good
                        hit = next((c for c in candidates if c[0] == kind and c[2] == notify_uuid), None)
                        if kind == family or hit is not None:
                            matched = frame
                            if kind != family:
                                family, write_uuid, notify_uuid = hit
                            break
                    if matched is not None:
                        break
                if matched is None:
                    continue
                proto = detect.make("DEMO" if self._demo and family == "AA" else family, self.own_config(), mac, (write_uuid, notify_uuid), advert)
                if self.usage is not None:
                    proto.clock_set = self.usage.clock_set
                    if hasattr(proto, "restore_timers"):
                        proto.restore_timers(self.usage.timers)
                # Hand the match and everything queued behind it to the codec
                # (e.g. Neo's settings reply carries the altitude), then route
                # later frames straight to it via _on_frame.
                backlog = [matched]
                while not self._detect_q.empty():
                    late = self._detect_q.get_nowait()
                    if late is not None:
                        backlog.append(late)
                self._detect_q = None
                with self._lock:
                    for f in backlog:
                        if proto.parse(f):
                            self._status_at, self._fresh = time.monotonic(), True
                    # Bind automatic burns before the first live status can start a programme.
                    if self._device and not self._demo:
                        address = self._device["address"]
                        if self._burn_device and self._burn_device != address:
                            self.config["burn_off_on_start"] = False
                            self.config["burn_off_on_stop"] = False
                        self._burn_device = address
                    self._proto = proto
                for f in proto.take_pending():
                    await self._write(write_uuid, f, "handshake")
                return proto
            finally:
                self._detect_q = None
        return None

    def _make_reassembler(self, proto: Optional[Protocol]) -> Reassembler:
        mac = self._mac()
        if proto is not None:
            return Reassembler(
                length_of=proto.frame_length,
                min_head=proto.min_head_length,
                is_partial_head=proto.is_partial_head,
                is_complete_on_stale=proto.is_complete_on_stale,
                starts_frame=proto.starts_frame,
                stale_after_s=0.8 if proto.family == "HEATGENIE" else 0.3,
            )
        return Reassembler(
            length_of=lambda head: detect.frame_length(head, mac),
            is_partial_head=lambda head: detect.is_partial_head(head, mac),
            is_complete_on_stale=lambda head: detect.is_complete_on_stale(head, mac),
        )

    def _on_frame(self, raw) -> None:
        chunk = bytes(raw)
        r = self._reassembler
        frames = r.push(chunk) if r is not None else [chunk]
        for data in frames:
            self._handle_frame(data)

    def _handle_frame(self, data: bytes) -> None:
        note = ""
        self._rx_at = time.monotonic()
        p = self._proto
        if p is not None:
            with self._lock:
                ok = p.parse(data)
                # FDIK can report a setting before power. Unknown power confirms neither on nor off.
                if p.toggle_power and p.state.power_on is None:
                    ok = False
                actions = []
                if ok:
                    note = "status"
                    now = time.time()
                    mono = time.monotonic()
                    self._status_at, self._fresh = mono, True
                    self._status_seq += 1
                    evt = self._status_evt
                    if evt is not None:
                        self._loop.call_soon_threadsafe(evt.set)
                    if self.usage is not None:
                        burn_off_active = (self.programs.active is not None
                                           and self.programs.active.kind in ("burn_off", "shutdown"))
                        low, top = p.capabilities().level_range
                        self.usage.update(p.state, mono, burn_off_active=burn_off_active, top=top, low=low, wall=now)
                        self.usage.set_clock(p.clock_set)
                        self.usage.set_timers(getattr(p, "saved_timers", None))
                        own = heater_tank(p.state.settings)
                        if own:
                            if self._last_heater_tank not in (None, own[1]):       # changed at the heater
                                self._sync_tank(self.usage, own[1])
                            self._last_heater_tank = own[1]
                    # The pre-press reading can match a cancellation target while a step is in flight.
                    pending = self._programme_pending
                    waiting = (pending is not None and pending[0] is p
                               and p.step_value(pending[1]) == pending[2] and self._press_open(p))
                    waiting = waiting or self._ending_unsent        # nor does one from before the restore went out
                    actions = self.programs.tick(p.state, mono, allow_burn=p.can_auto_burn(),
                                                 confirm_restore=not waiting, toggle_waiting=p.toggle_waiting,
                                                 going_out=bool(self._programme_sends))
                    send = self._sending(p, actions) if actions else None
                    auto = self.programs.active if actions else None
                    limits = p.capabilities().level_range if auto else None
                    epoch = self._emergency_epoch
                    busy = self.programs.busy()
                    v = p.state.voltage
                    bad_v = support.blank_volts(v)       # a gap, not 0 V
                    described = support.describe(p.state)
                    if described != self._described:
                        self._described = described
                        self._event(described)
                    first_bad = bad_v and not self._voltage_ignored
                    self._voltage_ignored = bad_v
                    if first_bad:
                        self._info(f"Ignoring an implausible supply voltage reading ({v} V)")
                    if now - self._last_hist >= 0.9:
                        self._last_hist = now
                        s = p.state
                        self._history.append({
                            "seq": self._next_seq(), "t": now, "cabin": s.cabin_temp,
                            "case": None if bad_v and s.case_temp in (0, -17.8) else s.case_temp, "voltage": None if bad_v else s.voltage,
                            "target": s.set_temp if s.mode == "temperature" else None})
                pending = p.take_pending()
                problem = p.problem
            for f in pending:
                self._spawn(self._quiet_write(p.write_uuid, f, "handshake"))
            if ok:
                self._keep_awake(busy)
            if actions:
                self._spawn(self._run_program_actions(p, actions, "programme", epoch, auto, limits, send))
            elif ok:
                self._auto_sync_clock(p, epoch)
            if problem and problem != self._error:
                self._set_error(problem)
        self._persist_program()
        self._add_log("rx", data, note)
        if self._detect_q is not None:
            self._detect_q.put_nowait(data)

    def _auto_sync_clock(self, p: Protocol, epoch: int) -> None:
        """Set the heater's clock on connecting and every hour, if the user asked for it. Anything that
        controls the heater goes first: this waits for a reading with nothing else to do."""
        with self._lock:
            if (time.monotonic() < self._clock_due or self._link != "connected" or not self.config.get("auto_sync_clock")
                    or p.controls_locked or p.stop_only or self.programs.emergency_active() or p.state.phase == "priming"):
                return
            self._clock_due = time.monotonic() + CLOCK_SYNC_EVERY_S
            if not any(s.key == "sync_clock" for s in p.capabilities().settings):
                return
        self._spawn(self._send_clock(p, epoch))

    async def _send_clock(self, p: Protocol, epoch: int) -> None:
        try:
            await self._run_command(p, lambda q: q.cmd_setting("sync_clock", 0), "automatic clock sync", epoch)
        except Exception as e:
            self._add_log("error", b"", f"Automatic clock sync failed: {_desc(e)}")

    # polling / reconnect --------------------------------------------------
    def _start_poll(self) -> None:
        self._clock_due = 0.0
        with self._lock:
            self._status_at = time.monotonic()
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
        self._poll_task = self._spawn(self._poll_loop())

    async def _poll_loop(self) -> None:
        fails = 0
        while True:
            with self._lock:
                link, p, at = self._link, self._proto, self._status_at
            if link != "connected" or p is None:
                return
            if p.problem and self._rx_at is not None:
                at = max(at or 0.0, self._rx_at)   # refusing the PIN is an answer, not a dead link
            now = time.monotonic()
            quiet = now - at if at is not None else 0.0
            if self._quiet:
                await asyncio.sleep(0.2)
                continue
            e = self.programs._emergency
            if e and e["state"] == "sending":
                quiet = min(quiet, now - e["at"])      # count from the press, not from the reading before it
            if self._emergency_busy() and quiet > 1.5:
                # tick() re-sends the stop on each reading; with no readings it has to come from here
                if quiet > QUIET_EMERGENCY_S:
                    self._info("No reply during the emergency stop — reconnecting to send it again…")
                    self._on_disconnect()
                    return
                await self._resend_emergency(p)
            if quiet > STATUS_WATCHDOG_S:
                self._info(f"No reply from the heater for {STATUS_WATCHDOG_S:.0f} s — reconnecting…")
                self._on_disconnect()      # the reconnect closes the old link first
                return
            try:
                await self._write(p.write_uuid, p.status_request(), "status request")
                fails = 0
            except Exception as e:
                fails += 1
                self._add_log("error", b"", f"Poll failed: {_desc(e)}")
                if fails >= 3:
                    self._info("Three status polls failed — reconnecting…")
                    self._on_disconnect()
                    return
            interval = float(self.config.get("poll_interval_s", 1.0))
            if self._emergency_busy():
                interval = min(interval, 1.0)
            await asyncio.sleep(interval)

    async def _resend_emergency(self, p: Protocol) -> None:
        """Repeat the stop without waiting for a reading. Never on a toggle protocol, where a
        second blind toggle could start the heater again."""
        if p.toggle_power:
            return
        try:
            for frame in p.cmd_power(False):
                await self._write(p.write_uuid, frame, "EMERGENCY STOP (again)")
        except Exception as e:
            self._add_log("error", b"", f"Emergency stop: {_desc(e)}")

    def _link_callbacks(self, transport):
        # Reconnect reuses the transport. Only the current subscription can confirm power.
        token = self._link_token = object()

        def current():
            return self._link_token is token and self._transport is transport and not self._user_disconnect

        def frame(raw):
            if current():
                self._on_frame(raw)

        def disconnected():
            if current():
                self._on_disconnect()

        return frame, disconnected

    def _on_disconnect(self) -> None:
        if self._user_disconnect or self._transport is None:
            return
        self._link_token = None
        self._lost = True              # whoever is setting this link up must not call it connected
        with self._lock:
            if self._link == "detecting":
                if self._detect_q is not None:
                    self._detect_q.put_nowait(None)
                return                 # _connect tries again itself
            if self._link != "connected":
                return
            self._link = "reconnecting"
            self._fresh = False  # whatever we knew may be stale once it comes back
        self._info("Connection lost — reconnecting…")
        if self._poll_task and self._poll_task is not self._current_task():
            self._poll_task.cancel()
        if not (self._reconnect_task and not self._reconnect_task.done()):
            self._reconnect_task = self._spawn(self._reconnect())

    @staticmethod
    def _current_task() -> Optional[asyncio.Task]:
        try:
            return asyncio.current_task()
        except RuntimeError:           # called from a plain loop callback
            return None

    async def _reconnect(self) -> None:
        if self._linked_at is not None and time.monotonic() - self._linked_at >= STABLE_LINK_S:
            self._retry_delay, self._retry_failures = 0.0, 0
        elif self._retry_delay:        # it keeps dropping straight after connecting: slow down
            await asyncio.sleep(self._retry_delay)
        while not self._user_disconnect:
            t, p, dev = self._transport, self._proto, self._device
            if t is None or dev is None:
                return
            await self._close(t)       # never leave the old session holding the heater's only slot
            self._lost = False
            try:
                await asyncio.wait_for(t.connect(dev["address"], *self._link_callbacks(t)),
                                       CONNECT_TIMEOUT_S)
                if p is not None:
                    if p.toggle_power:
                        with self._lock:
                            p.state.power_on = None
                            self._fresh = False
                    await asyncio.wait_for(t.start_notify(p.notify_uuid), NOTIFY_TIMEOUT_S)
                    for f in p.handshake():
                        await self._write(p.write_uuid, f, "handshake")
                        await asyncio.sleep(FRAME_GAP_S)
                if self._lost:
                    raise ConnectionError("Connection lost while reconnecting")
                self._linked_at = time.monotonic()
                self._next_retry_delay()   # applies only if this link doesn't last
                with self._lock:
                    self._link, self._error = "connected", None
                    self._reassembler = self._make_reassembler(p)
                self._info("Reconnected")
                self._start_poll()
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._retry_failures += 1
                delay = self._next_retry_delay()
                self._info(f"Reconnect failed ({_desc(e)}); retrying in {delay:.0f}s")
                if self._retry_failures == RECONNECT_HINT_AFTER:
                    name = self._called(dev["address"], dev["name"])
                    self._set_error(BT_OFF if connect_error_text(e, name) == BT_OFF else RECONNECT_HELP.format(name=name))
                await asyncio.sleep(delay)

    # commands -------------------------------------------------------------
    def _command(self, builder, label: str, epoch: Optional[int] = None, override: bool = False,
                 run=None, timeout_s: float = 0.0, stop: bool = False) -> dict:
        """stop: it ends something, so a heater that can only be stopped takes it too."""
        replaces = override or epoch is not None     # a user or programme change, not a heater setting
        with self._lock:
            if self._target_changed():
                return {"ok": False, "error": "The heater connection changed."}
            p, link = self._proto, self._link
            if epoch is None:
                epoch = self._emergency_epoch
        if link != "connected":
            return {"ok": False, "error": "Not connected to a heater."}
        if p is None:
            return {"ok": False, "error": "No supported heater protocol was detected on this device."}
        if p.controls_locked:
            return {"ok": False, "error": p.controls_locked}
        with self._lock:
            fresh = self._fresh
        if not fresh:  # never build a command from unknown or stale heater state
            return {"ok": False, "error": NOT_FRESH}
        if p.stop_only and not stop:
            return {"ok": False, "error": p.stop_only}
        with self._lock:
            if self._leaving and not stop:
                return {"ok": False, "error": SWITCHING}
            if override:
                if self._proto is not p or self._target_changed():
                    return {"ok": False, "error": "The heater connection changed."}
                self._override()
        if replaces:
            self._loop.call_soon_threadsafe(self._cancel_steps)
        fut = self._submit(run(p, epoch) if run else self._run_command(p, builder, label, epoch))
        try:
            fut.result(max(timeout_s, float(self.config.get("command_timeout_s", 15.0))))
        except concurrent.futures.CancelledError:
            if epoch == self._emergency_epoch:
                return {"ok": True, "replaced": True}      # a newer change took over
            return {"ok": False, "error": "Cancelled by the emergency stop."}
        except concurrent.futures.TimeoutError:
            fut.cancel()  # a command reported as failed must never go out later
            msg = "The heater didn't respond in time, so the command was cancelled."
            self._add_log("error", b"", f"{label}: {msg}")
            return {"ok": False, "error": msg}
        except Exception as e:
            msg = _desc(e)
            self._add_log("error", b"", f"{label} failed: {msg}")
            return {"ok": False, "error": msg}
        return {"ok": True}

    async def _run_command(self, p: Protocol, builder, label: str, epoch: Optional[int] = None,
                           programme_range=None, programme_actions=(), auto=None, send: Optional[_Sending] = None) -> None:
        if self._cmd_lock is None:
            self._cmd_lock = asyncio.Lock()
        task = asyncio.current_task()
        self._cmd_tasks.add(task)  # so an emergency stop can cancel it
        if send is not None:
            send.task = task
        try:
            async with self._cmd_lock:  # one command's frames never interleave with another's
                if epoch is not None and epoch != self._emergency_epoch:
                    raise RuntimeError("Cancelled by the emergency stop.")
                if self._proto is not p:
                    raise RuntimeError("The heater connection changed.")
                if auto is not None:
                    with self._lock:
                        if self.programs.active is not auto:
                            raise RuntimeError("The automatic burn was cancelled or replaced.")
                        if (not self._fresh or self._link != "connected" or p.state.phase != "running"
                                or not p.can_auto_burn() or p.capabilities().level_range != programme_range):
                            # Only discard the unsent automatic start that still owns this request.
                            self.programs.user_override()
                            self._persist_program()
                            raise RuntimeError("Heating controls changed before automatic burn.")
                if programme_actions and programme_actions[0][0] == "level" and not p.can_auto_burn():
                    if ("power", False) not in programme_actions:
                        raise RuntimeError("Level control is unavailable for the programme.")
                    # A V2.1 restore can itself carry power-on. Only the stop is still eligible.
                    with self._lock:
                        frames = p.cmd_power(False)
                elif self._relative_action(p, programme_actions):
                    if send is not None:
                        send.tried = True
                    frames = await self._relative_programme(p, programme_actions, label, epoch)
                else:
                    with self._lock:
                        frames = builder(p)
                try:
                    for i, frame in enumerate(frames):
                        if i:
                            await asyncio.sleep(0.25)
                        if self._proto is not p:
                            raise RuntimeError("The heater connection changed.")
                        if programme_range is not None and (
                            not self._fresh or p.controls_locked or p.stop_only or not p.supports_programmes()
                            or p.capabilities().level_range != programme_range
                        ):
                            raise RuntimeError("Heating controls changed during the programme request.")
                        with self._lock:
                            if send is not None and send not in self._programme_sends:
                                raise RuntimeError("The command was given up.")
                            if send is not None:
                                send.tried = True
                        p.note_sending(frame)
                        await self._write(p.write_uuid, frame, label)
                except BaseException:
                    p.commands_cancelled()
                    raise
                self._sent(send, True)
            await asyncio.sleep(0.3)
            if self._proto is not p:
                return
            try:  # just to refresh the readings sooner: never makes the command 'fail'
                await self._write(p.write_uuid, p.status_request(), "status request")
            except Exception as e:
                self._add_log("error", b"", f"Status request after {label} failed: {_desc(e)}")
        finally:
            self._cmd_tasks.discard(task)
            self._sent(send, False)

    async def _wait_status(self, p: Protocol, predicate, start_seq: int, timeout_s: float = 5.0,
                           poll_interval_s: Optional[float] = None) -> bool:
        if self._status_evt is None:
            self._status_evt = asyncio.Event()
        deadline = self._loop.time() + timeout_s
        next_poll = self._loop.time() + poll_interval_s if poll_interval_s else deadline + 1.0
        while True:
            with self._lock:
                if self._proto is not p or self._link != "connected":
                    return False
                if self._status_seq > start_seq and predicate(p):
                    return True
                self._status_evt.clear()
            now = self._loop.time()
            remaining = deadline - now
            if remaining <= 0:
                return False
            if poll_interval_s and now >= next_poll:
                try:
                    await self._write(p.write_uuid, p.status_request(), "status poll")
                except Exception:
                    pass
                next_poll = self._loop.time() + poll_interval_s
                continue
            wait_s = min(remaining, max(0.01, next_poll - now)) if poll_interval_s else remaining
            try:
                await asyncio.wait_for(self._status_evt.wait(), wait_s)
            except asyncio.TimeoutError:
                if not poll_interval_s or self._loop.time() >= deadline:
                    return False

    async def _run_heatgenie_prime(self, p: Protocol, start: bool, epoch: int) -> None:
        if self._cmd_lock is None:
            self._cmd_lock = asyncio.Lock()
        task = asyncio.current_task()
        self._cmd_tasks.add(task)
        try:
            async with self._cmd_lock:
                if epoch != self._emergency_epoch:
                    raise RuntimeError("Cancelled by the emergency stop.")
                if start:
                    with self._lock:
                        seq = self._status_seq
                        setup_frame = p.cmd_prime_setup()
                    await self._write(p.write_uuid, setup_frame, "prime pump setup")
                    ready = await self._wait_status(
                        p,
                        lambda pr: (
                            pr.state.phase_raw == 7
                            and (pr.state.error_code or 0) in (0, *pr.capabilities().prime_faults)
                            and not getattr(pr, "fan_active", False)
                            and not getattr(pr, "glow_plug_active", False)
                            and not getattr(pr, "pump_active", False)
                            and (pr.state.priming_remaining_s or 0) > 0
                        ),
                        seq,
                        timeout_s=5.0,
                        poll_interval_s=0.5,
                    )
                    if not ready:
                        if p.state.phase_raw == 7:
                            try:
                                await self._write(p.write_uuid, p.cmd_prime_exit(), "prime pump exit")
                            except Exception:
                                pass
                        raise RuntimeError("The heater didn't enter fuel priming mode.")
                    with self._lock:
                        seq = self._status_seq
                        start_frame = p.cmd_prime_start()
                    await self._write(p.write_uuid, start_frame, "prime pump start")
                    started = await self._wait_status(
                        p,
                        lambda pr: pr.state.phase_raw == 7 and getattr(pr, "pump_active", False),
                        seq,
                        timeout_s=5.0,
                        poll_interval_s=0.5,
                    )
                    if not started:
                        if p.state.phase_raw == 7:
                            try:
                                await self._write(p.write_uuid, p.cmd_prime_exit(), "prime pump exit")
                            except Exception:
                                pass
                        raise RuntimeError("The heater entered priming mode but didn't start the fuel pump.")
                else:
                    if p.state.phase_raw == 7 and getattr(p, "pump_active", False):
                        with self._lock:
                            seq = self._status_seq
                            stop_frame = p.cmd_prime_stop()
                        await self._write(p.write_uuid, stop_frame, "stop priming")
                        await self._wait_status(
                            p,
                            lambda pr: pr.state.phase_raw != 7 or not getattr(pr, "pump_active", False),
                            seq,
                            timeout_s=5.0,
                        )
                    if p.state.phase_raw == 7:
                        with self._lock:
                            seq = self._status_seq
                            exit_frame = p.cmd_prime_exit()
                        await self._write(p.write_uuid, exit_frame, "exit priming")
                        await self._wait_status(
                            p,
                            lambda pr: pr.state.phase_raw != 7,
                            seq,
                            timeout_s=5.0,
                        )
        finally:
            self._cmd_tasks.discard(task)

    async def _run_steps(self, p: Protocol, kind: str, value: float, label: str, epoch: int) -> None:
        """Move a level or target with up/down presses, one at a time: the next press goes out
        only once the heater reports the one before it."""
        if self._cmd_lock is None:
            self._cmd_lock = asyncio.Lock()
        task = asyncio.current_task()
        self._cmd_tasks.add(task)
        self._step_tasks.add(task)
        noun = "level" if kind == "level" else "target"

        async def reading(predicate) -> bool:
            with self._lock:
                seq = self._status_seq
            await self._write(p.write_uuid, p.status_request(), "status request")
            return await self._wait_status(p, predicate, seq, STEP_CONFIRM_S, 0.6)

        try:
            async with self._cmd_lock:
                if epoch != self._emergency_epoch:
                    raise RuntimeError("Cancelled by the emergency stop.")
                if self._step_unsettled:       # an earlier press may still be on its way into the readings
                    for _ in range(2):
                        await reading(lambda _p: True)
                    self._step_unsettled = False
                with self._lock:
                    frames = p.cmd_mode(kind)
                for frame in frames:
                    await self._write(p.write_uuid, frame, label)
                    await asyncio.sleep(0.25)
                if not await reading(lambda pr: pr.step_value(kind) is not None):
                    if p.state.power_on is False:
                        raise RuntimeError(f"Start the heater before changing its {noun}.")
                    raise RuntimeError(f"The heater didn't report its {noun}, so it was not changed.")
                for _ in range(200):
                    with self._lock:
                        now, target = p.step_value(kind), p.step_target(kind, value)
                        seq = self._status_seq
                    if now is None:
                        raise RuntimeError(f"The heater left {kind} mode, so its {noun} was not changed further.")
                    if now == target:
                        return
                    up = target > now
                    self._step_unsettled = True
                    await self._write(p.write_uuid, p.cmd_step(kind, up), label)
                    await asyncio.sleep(0.1)
                    if await reading(lambda pr: pr.step_value(kind) != now):
                        self._step_unsettled = False
                        continue
                    with self._lock:
                        answers = self._status_seq - seq
                    if self._link != "connected" or answers < 3:
                        raise RuntimeError(f"The heater didn't confirm the change; its {noun} was last {now}.")
                    if up:
                        with self._lock:
                            p.note_step_limit(kind, now)
                        raise RuntimeError(f"The heater stopped at {noun} {now}, which may be its highest.")
                    raise RuntimeError(f"The heater stopped at {noun} {now}.")
        finally:
            self._cmd_tasks.discard(task)
            self._step_tasks.discard(task)

    @staticmethod
    def _relative_action(p, actions):
        if not actions:
            return None
        kind, value = actions[0]
        kind = "temperature" if kind == "temp" else kind
        return (kind, value) if kind in p.stepped else None

    async def _relative_programme(self, p, actions, label, epoch):
        """Inside the command lock. Only a confirmed step may precede another or a start."""
        kind, value = self._relative_action(p, actions)
        stopping = ("power", False) in actions
        task = asyncio.current_task()
        if not stopping:
            self._step_tasks.add(task)
        try:
            # Never let an optional restore hold up Stop on a silent controller.
            if stopping:
                try:
                    if not self._press_open(p):
                        await asyncio.wait_for(self._programme_steps(p, kind, value, label, epoch), 1.0)
                except Exception as exc:
                    self._info(f"Restore unconfirmed before Stop: {_desc(exc)}")
            else:
                owner = self.programs.active
                try:
                    await self._programme_steps(p, kind, value, label, epoch, owner)
                except Exception as exc:
                    with self._lock:
                        if (owner is None or self.programs.active is not owner
                                or self._proto is not p or epoch != self._emergency_epoch):
                            raise
                        # Preserve the owed ending after a possible partial change.
                        self.programs.cancel(p.state, time.monotonic())
                        if owner.kind != "shutdown":
                            raise
                        self._info(f"Skipping shutdown burn and sending Stop: {_desc(exc)}")
                        self._last_power = (False, time.monotonic())
                        return self._frames_for(p, [("power", False)])
            with self._lock:
                if self._proto is not p or epoch != self._emergency_epoch:
                    raise RuntimeError("The heater connection or command changed.")
                return self._frames_for(p, actions[1:])
        finally:
            self._step_tasks.discard(task)

    def _press_open(self, p) -> bool:
        """Whether the last press may still be on its way into the readings. Several readings after
        the time a step may take settle it: it was lost, or had no effect."""
        seq, at = self._pressed
        if (self._step_unsettled and p.step_sequence(self._status_seq) - seq >= 3
                and time.monotonic() - at >= STEP_CONFIRM_S - 0.05):
            self._step_unsettled = False
        return self._step_unsettled

    async def _programme_steps(self, p, kind, value, label, epoch, owner=None):
        with self._lock:
            target = p.step_target(kind, value)
            initial_power = p.state.power_on
        if self._programme_pending == (p, kind, target) and self._press_open(p):
            await self._wait_status(p, lambda pr: pr.step_value(kind) != target or not self._press_open(pr),
                                    self._status_seq, STEP_CONFIRM_S, 0.3)
        moved = retried = False
        for _ in range(200):
            with self._lock:
                now = p.step_value(kind)
                if owner is not None and self.programs.active is not owner:
                    raise RuntimeError("The programme was cancelled or replaced.")
                if (self._proto is not p or epoch != self._emergency_epoch or not self._fresh
                        or self._link != "connected" or p.controls_locked or p.stop_only
                        or p.state.power_on != initial_power or now is None
                        or p.state.phase in ("cooldown", "shutting_down", "fault", "ventilation", "priming", "cleaning")
                        or (kind == "level" and not p.supports_programmes())
                        or target != p.step_target(kind, value)):
                    raise RuntimeError("Heating controls changed during the programme request.")
                # A finishing retry can run seconds later on the same stale reading.
                if self._programme_pending == (p, kind, now) and self._press_open(p):
                    raise RuntimeError("Waiting for the previous programme step to be confirmed.")
                if now == target:
                    return
                seq = self._status_seq
                delta = 1 if target > now else -1
                frame = p.cmd_step(kind, delta > 0)
                self._programme_pending = (p, kind, now)
                self._pressed = (p.step_sequence(seq), time.monotonic())
                self._step_unsettled = True
            await self._write(p.write_uuid, frame, label)
            confirmed = await self._wait_status(
                p, lambda pr: pr.step_value(kind) != now or pr.state.power_on != initial_power,
                seq, STEP_CONFIRM_S, 0.3)
            # The first changed reading can acknowledge the original press alone.
            # Observe the retry too before declaring success or stepping again.
            if retried and confirmed:
                after = self._status_seq
                observed = p.step_sequence(after)
                settled = await self._wait_status(
                    p, lambda pr: pr.step_sequence(self._status_seq) - observed >= 3,
                    after, STEP_CONFIRM_S, 0.3)
                if not settled:
                    raise RuntimeError("Could not verify the level after retrying. Check the heater.")
            with self._lock:
                value_now = p.step_value(kind)
                if (confirmed and p.state.power_on == initial_power
                        and (value_now == now + delta or (retried and value_now == now + 2 * delta))):
                    self._step_unsettled = False
                    self._programme_pending = None
                    moved, retried = True, False
                    continue
                if confirmed or self._press_open(p):
                    # Readings from before the silence prove nothing: count from here.
                    self._pressed = (p.step_sequence(self._status_seq), self._pressed[1])
                    raise RuntimeError(f"The heater did not confirm the expected {kind} step. Check its current setting.")
                if not retried:                # it answers, but didn't move: the press may have been lost
                    retried = True
                    continue
                if delta > 0:
                    p.note_step_limit(kind, now)
                    if moved:                  # as high as this heater goes
                        return
                    raise RuntimeError(f"The heater stayed at {kind} {now}, which may be its highest.")
                raise RuntimeError(f"The heater stayed at {kind} {now}.")
        raise RuntimeError("Too many programme steps.")

    def _cancel_steps(self) -> None:
        for task in list(self._step_tasks):
            task.cancel()

    def _cancel_commands(self) -> None:
        current = asyncio.current_task()
        for task in list(self._cmd_tasks):
            if task is not current:
                task.cancel()

    # programmes -------------------------------------------------------------
    @staticmethod
    def _frames_for(p: Protocol, actions) -> list:
        """Build a batch so each frame sees the state the earlier frames leave behind.
        On some heaters a level/target frame also carries the power state (Sunster V2.1)
        or a start carries the level (Neo), so building every frame from the last
        *reported* state could restart a heater just stopped, or start one at the old
        level. The real state is never changed here."""
        real = p.state
        p.state = copy.deepcopy(real)
        try:
            frames: list = []
            for kind, value in actions:
                s = p.state
                if kind == "power":
                    frames += p.cmd_power(bool(value))
                    s.power_on, s.phase = bool(value), ("self_test" if value else "cooldown")
                elif kind == "level":
                    # A subsequent power frame repeats this level on some controllers.
                    low, high = p.capabilities().level_range
                    level = max(low, min(high, int(value)))
                    frames += p.cmd_level(level)
                    s.mode, s.set_level = "level", level
                elif kind == "temp":
                    frames += p.cmd_temp(float(value))
                    s.mode, s.set_temp = "temperature", float(value)
                elif kind == "mode":
                    frames += p.cmd_mode(str(value))
                    s.mode = str(value)
            return frames
        finally:
            p.state = real

    def _sending(self, p: Protocol, actions, before: Optional[dict] = None) -> "_Sending":
        """Note a programme's command, under the same lock as the decision behind it. Until it has gone out, no
        reading proves that a restore worked. `before`: the engine before a start the user asked for."""
        send = _Sending(self.programs.restore_owed(), bool(self._relative_action(p, actions)))
        if before is not None and before["active"] is None and before["_finishing"] is None:
            send.start = self.programs.active
        self._programme_sends.append(send)
        return send

    def _sent(self, send: Optional[_Sending], ok: bool) -> None:
        """The command has gone out, or failed. The first call counts."""
        with self._lock:
            if send is None or send not in self._programme_sends:
                return
            self._programme_sends.remove(send)
            if send.ending and not send.steps:      # a change made in steps is checked press by press
                self._ending_unsent = not ok
            start = send.start
            if not ok and not send.tried and start is not None and self.programs.active is start \
                    and start.kind in ("turbo", "burn_off"):
                self.programs.user_override()             # none of it reached the heater: nothing to end
                self._persist_program()

    def _program_call(self, fn, label: str, *, requires_level: bool = False, stop: bool = False) -> dict:
        with self._lock:
            if self._target_changed():
                return {"ok": False, "error": "The heater connection changed."}
            p, link, fresh = self._proto, self._link, self._fresh
        if link != "connected" or p is None:
            return {"ok": False, "error": "Not connected to a heater."}
        if p.controls_locked:
            return {"ok": False, "error": p.controls_locked}
        if not fresh:
            return {"ok": False, "error": NOT_FRESH}
        with self._lock:
            if self._leaving and not stop:
                return {"ok": False, "error": SWITCHING}
            if self.programs.emergency_active():
                return {"ok": False, "error": EMERGENCY_BUSY}
            if p is not self._proto:
                return {"ok": False, "error": "The heater connection changed."}
            # Check before starting a programme. Stop and cancellation must remain available.
            if requires_level and (p.stop_only or not p.supports_programmes()):
                return {"ok": False, "error": p.stop_only or "This programme requires manual heating levels."}
            saved = self.programs.save_state()
            try:
                actions = fn(p, time.monotonic())
                relative = self._relative_action(p, actions)
                if relative and ("power", False) not in actions and p.step_value(relative[0]) is None:
                    raise ValueError(f"Switch to {relative[0]} mode and wait for the heater to report it first.")
                frames = self._frames_for(p, actions) if actions and not relative else []
            except ValueError as e:  # e.g. not during fan-only / cool-down / shutdown, or invalid step
                self.programs.load_state(saved)
                return {"ok": False, "error": str(e)}
            programme_range = p.capabilities().level_range if requires_level else None
            powers = [bool(v) for k, v in actions if k == "power"]
            last = self._last_power
            if True in powers and last and not last[0] and time.monotonic() - last[1] < POWER_REVERSAL_S:
                self.programs.load_state(saved)  # nothing sent yet, nothing else ran: safe to undo
                return {"ok": False, "error": STILL_RESPONDING}
            epoch = self._emergency_epoch       # read with the decision, not later
            send = self._sending(p, actions, saved if requires_level else None) if actions else None
        if not actions:
            return {"ok": True}
        # From here on never roll the engine back: frames may have gone out, and the engine
        # re-sends stops/restores until the heater matches, and drops starts that never
        # happened. (Rolling back once erased an emergency stop pressed mid-call.)
        async def dispatch(current, command_epoch):
            if current is not p:
                raise RuntimeError("The heater connection changed.")
            if self._leaving and not stop:             # its ending may already be on the way: nothing may follow it
                raise RuntimeError(SWITCHING)
            await self._run_command(p, lambda _: frames, label, command_epoch, programme_range, actions, send=send)

        try:
            res = self._command(None, label, epoch, run=dispatch, timeout_s=STEP_TIMEOUT_S if relative else 0, stop=True)
        finally:
            self._sent(send, False)             # refused before it was queued
        if res["ok"] and powers:
            self._last_power = (powers[-1], time.monotonic())
        self._persist_program()
        return res

    async def _run_program_actions(self, p: Protocol, actions, label: str,
                                   epoch: Optional[int] = None, auto=None, limits=None,
                                   send: Optional[_Sending] = None) -> None:
        try:
            await self._run_command(p, lambda proto: self._frames_for(proto, actions), label, epoch,
                                    limits, actions, auto, send)
            powers = [bool(v) for k, v in actions if k == "power"]
            if powers:
                self._last_power = (powers[-1], time.monotonic())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._add_log("error", b"", f"{label} failed: {_desc(e)}")

    async def _emergency(self, p: Protocol) -> None:
        with self._lock:
            if p is not self._proto:
                raise RuntimeError("The heater connection changed.")
            self._emergency_epoch += 1     # anything queued before this point is void
            self.programs.emergency_stop(time.monotonic())
        self._cancel_commands()            # nothing queued may follow the stop
        with self._lock:
            p.commands_cancelled()
            try:
                frames = p.cmd_power(False)
            except ValueError:             # e.g. HeaterCC: a stop toggle is already on its way
                frames = []
        self._last_power = (False, time.monotonic())
        self._info("EMERGENCY STOP: sending fuel off, every programme cancelled. "
                   "The fan keeps running to cool the heater.")
        for frame in frames:
            p.note_sending(frame)
            await self._write(p.write_uuid, frame, "EMERGENCY STOP")

    def _keep_awake(self, on: bool) -> None:
        """Stop Windows sleeping while a programme still has to send commands."""
        if on == self._awake:
            return
        self._awake = on
        try:
            import ctypes
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        except Exception:
            pass

    # teardown -------------------------------------------------------------
    async def _teardown(self) -> None:
        self._user_disconnect = True
        current = asyncio.current_task()
        for task in (self._poll_task, self._reconnect_task):
            if task and task is not current and not task.done():
                task.cancel()
        self._poll_task = self._reconnect_task = None
        t, self._transport = self._transport, None
        if t is not None:
            try:
                await asyncio.wait_for(t.disconnect(), 5)
            except Exception:
                pass

    async def _finish_programs(self) -> None:
        """Leaving: never park the heater at full power (turbo/burn-off restore,
        a shutdown sequence stops now)."""
        with self._lock:
            p, link = self._proto, self._link
            u = self.usage
            # link down: leave the programme in place so it finishes after reconnect/wake
            can_send = p is not None and link == "connected"
            # An ending already on its way isn't sent twice.
            on_its_way = (can_send and self._programme_sends and self.programs.active is None
                          and not self.programs.emergency_active())
            actions = self.programs.on_exit(p.state, time.monotonic()) if can_send and not on_its_way else []
            epoch = self._emergency_epoch
            send = self._sending(p, actions) if actions else None
            if send is not None:
                send.leaving = True
        if u is not None:
            u.save()
        if actions:
            # A task of its own: a switch or disconnect that replaces the caller can't cut the ending short.
            self._finish_task = self._spawn(self._run_program_actions(p, actions, "finishing programme", epoch, send=send))
            self._loop.call_later(8, self._finish_task.cancel)
        task = self._finish_task
        if task is not None and not task.done():
            await asyncio.wait({task})
        if on_its_way:
            await self._sends_out()
        self._keep_awake(False)

    async def _sends_out(self) -> None:
        deadline = time.monotonic() + LEAVE_SEND_S
        while any(not s.leaving for s in self._programme_sends) and self._link == "connected" and time.monotonic() < deadline:
            await asyncio.sleep(0.02)

    async def _let_commands_out(self) -> None:
        """Leaving: a programme's command half way out would leave the heater on a level nobody asked for. One
        that is stuck is given up, so what is saved matches what the heater was sent."""
        await self._sends_out()
        with self._lock:
            stuck = [s.task for s in self._programme_sends if s.start is not None and s.task is not None]
        for task in stuck:
            task.cancel()
        if stuck:
            await asyncio.wait(stuck, timeout=1)

    async def _await_confirmation(self) -> None:
        """Connected: give the heater a moment to report that the ending just sent took effect."""
        deadline = time.monotonic() + LEAVE_CONFIRM_S
        while (self._link == "connected" and self._proto is not None and self.programs.busy()
               and time.monotonic() < deadline):
            await asyncio.sleep(0.05)

    def _has_timed_programme(self) -> bool:
        with self._lock:
            p = self.programs.active
            return (p is not None and p.kind in ("turbo", "burn_off")
                    and p.duration_s is not None and not self.programs.emergency_active())

    async def _disconnect(self, why: str) -> None:
        if self._link_lock is None:
            self._link_lock = asyncio.Lock()
        async with self._link_lock:
            await self._leave(why)

    async def _leave(self, why: str) -> None:
        self._gen += 1                 # supersede any connect in progress
        await self._cancel_connect()
        self._leaving = False
        if self._device is None and self._link == "idle":
            return  # A second disconnect during shutdown must not clear a saved ending.
        unconfirmed = None
        if self._has_timed_programme():
            self._persist_program()        # first, in case the PC goes down while this waits
        await self._let_commands_out()
        if self._has_timed_programme() and not self._demo:
            self._persist_program()
            self._keep_awake(False)
        else:
            await self._finish_programs()
            await self._await_confirmation()
            if self.programs.worth_saving() and self._device and not self._demo:
                self._persist_program()        # still owed: sent on the next connect
                if self.programs.stop_owed():
                    unconfirmed = STOP_UNCONFIRMED.format(name=self._called(self._device["address"], self._device["name"]))
            elif self._program_store is not None:
                self._program_store.clear()
        await self._teardown()
        with self._lock:
            if self._device and not self._demo and self.programs.stop_owed():
                self._persist_program()
                unconfirmed = STOP_UNCONFIRMED.format(name=self._called(self._device["address"], self._device["name"]))
            if self.usage is not None:
                self.usage.save()
            self._link, self._proto, self._device = "idle", None, None
            self._demo, self._status_at, self._fresh = False, None, False
            self._last_heater_tank = None
        self._info(f"Disconnected: {why}")
        if unconfirmed:
            self._set_error(unconfirmed)
