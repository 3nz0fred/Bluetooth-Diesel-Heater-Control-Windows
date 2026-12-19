"""Owns the BLE link: connect, detect the protocol, poll, send commands,
reconnect. Runs an asyncio loop on a background thread; every public method
is safe to call from any thread (the UI bridge calls them from its own)."""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import math
import threading
import time
from collections import deque
from typing import Callable, Optional

from .program_store import ProgramStore, deserialize_engine
from .programs import ProgramEngine
from .protocols import detect
from .protocols.base import Protocol
from .protocols.reassembler import Reassembler
from .usage import UsageTracker

FAMILY_LABELS = {
    "AA55": "AirHeaterBLE (AA55)", "AA55-enc": "AirHeaterBLE (AA55, encrypted)",
    "AA66": "AirHeaterBLE (AA66)", "AA66-enc": "AirHeaterBLE (AA66, encrypted)",
    "CBFF": "Sunster V2.1 (CBFF)", "NEO": "Sunster Neo (DZ06)", "ABBA": "HeaterCC (ABBA)",
    "HCALORY": "Hcalory (MVP1)", "HEATGENIE": "HeatGenie / Boygu",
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
EMERGENCY_BUSY = "An emergency stop is in progress. Wait until the heater confirms it."
SLEEP_FINISH_S = 1.8


def _check_setting_range(p: Protocol, key: str, value: int) -> None:
    """Reject values the setting's own spec doesn't allow (the UI also limits them)."""
    spec = next((s for s in p.capabilities().settings if s.key == key), None)
    if spec is None or spec.kind == "action":
        return  # unknown keys are rejected by the codec itself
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
        self._emergency_epoch = 0        # bumped by every emergency stop
        self._awake = False
        self._factory = transport_factory or default_factory
        self._save = save_config
        self._lock = threading.RLock()
        self._seq = 0
        self._log: deque = deque(maxlen=2000)
        self._history: deque = deque(maxlen=3600)
        self._link = "idle"
        self._error: Optional[str] = None
        self._devices: list = []
        self._scanning = False
        self._device: Optional[dict] = None
        self._demo = False
        self._proto: Optional[Protocol] = None
        self._transport = None
        self._status_at: Optional[float] = None
        self._status_seq = 0
        self._status_evt: Optional[asyncio.Event] = None
        self._last_hist = 0.0
        self._detect_q: Optional[asyncio.Queue] = None
        self._fresh = False            # a status arrived since the last (re)connect
        self._last_power: Optional[tuple] = None   # (on, monotonic time) of the last power command
        self._last_heater_tank_idx: Optional[int] = None
        self._voltage_ignored = False
        self._reassembler: Optional[Reassembler] = None
        self._gen = 0                  # connect generation; bumps supersede older attempts
        self._connect_task: Optional[asyncio.Task] = None
        self._user_disconnect = True
        self._poll_task: Optional[asyncio.Task] = None
        self._reconnect_task: Optional[asyncio.Task] = None
        self._bg: set = set()
        self._wlock: Optional[asyncio.Lock] = None
        self._cmd_lock: Optional[asyncio.Lock] = None
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="heater-ble")
        self._thread.start()

    # ------------------------------------------------------------------ public
    def snapshot(self, since: int = 0) -> dict:
        since = int(since or 0)
        with self._lock:
            if since and since == self._seq and not self.programs.busy():
                return {"seq": self._seq, "unchanged": True, "history": [], "log": []}
            p = self._proto
            fam = p.family if p else None
            label = FAMILY_LABELS.get(fam, fam) if fam else None
            return {
                "seq": self._seq, "link": self._link, "demo": self._demo, "device": self._device,
                "family": fam, "family_label": f"Demo heater, {label}" if (label and self._demo) else label,
                "controls_locked": p.controls_locked if p else None,
                "state": p.state.to_dict() if p else None,
                "caps": p.capabilities().to_dict() if p else None,
                "status_age": round(time.monotonic() - self._status_at, 1) if self._status_at else None,
                "fresh": self._fresh,
                "program": self.programs.status(p.state, time.monotonic()) if p else None,
                "usage": self.usage.snapshot() if self.usage else None,
                "history": [h for h in self._history if h["seq"] > since],
                "log": [e for e in self._log if e["seq"] > since],
                "devices": list(self._devices), "scanning": self._scanning, "error": self._error,
                "last_device": self.config.get("last_device", ""),
                "last_device_name": self.config.get("last_device_name", ""),
            }

    def scan(self, timeout: float = 6.0) -> dict:
        with self._lock:
            if self._scanning:
                return {"ok": True}
            self._scanning, self._error = True, None
        self._submit(self._scan(timeout))
        return {"ok": True}

    def connect(self, address: str, name: Optional[str] = None, resume: bool = False) -> dict:
        self._submit(self._begin_connect(address, name or address, demo=False, resume=resume))
        return {"ok": True}

    def start_demo(self) -> dict:
        self._submit(self._begin_connect("DEMO", "Demo heater 8 kW", demo=True))
        return {"ok": True}

    def disconnect(self) -> dict:
        try:
            self._submit(self._disconnect()).result(10)
        except Exception as e:  # pragma: no cover - best effort
            return {"ok": False, "error": _desc(e)}
        return {"ok": True}

    def resume_saved(self) -> bool:
        """Resume an active programme persisted before an unexpected exit, if still valid."""
        if self._program_store is None:
            return False
        saved = self._program_store.load()
        if saved is None:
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
            if not self.programs.busy():
                self._program_store.clear()
                return False
        kind = self.programs.active.kind if self.programs.active else "programme"
        self._info(f"Resumed {kind.replace('_', '-')} from previous session; reconnecting to {saved['name']}…")
        self.connect(saved["address"], saved["name"], resume=True)
        return True

    def _persist_program(self) -> None:
        if self._program_store is None:
            return
        with self._lock:
            if self._demo or not self._device or not self.programs.busy():
                if getattr(self, "_last_prog_sig", None) is not None:
                    self._last_prog_sig = None
                self._program_store.clear()
                return
            state = self.programs.save_state()
            sig = (self._device["address"], state)
            if sig == getattr(self, "_last_prog_sig", None):
                return
            self._last_prog_sig = sig
            self._program_store.save(
                self._device["address"],
                self._device.get("name") or self._device["address"],
                state,
            )

    def clear_error(self) -> None:
        with self._lock:
            self._error = None

    def clear_log(self) -> None:
        with self._lock:
            self._log.clear()

    def log_entries(self) -> list:
        with self._lock:
            return list(self._log)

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
        res = self._command(lambda p: p.cmd_power(on), "power on" if on else "power off", override=True)
        if res["ok"]:
            self._last_power = (on, time.monotonic())
        return res

    def prime_pump(self, start: bool) -> dict:
        start = bool(start)
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        with self._lock:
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
            if busy:
                return {"ok": False, "error": "Wait for the active programme to finish before priming."}
            if (p.state.error_code or 0) != 0 or p.state.phase == "fault":
                return {"ok": False, "error": "Clear the heater fault before priming the fuel pump."}
            if p.state.power_on or p.state.phase not in ("off", "standby"):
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
        return self._command(lambda proto: proto.cmd_prime(start), "prime pump" if start else "stop priming")

    # user changes win over any running programme (turbo, burn-off, shutdown)
    def set_mode(self, mode: str) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        return self._command(lambda p: p.cmd_mode(str(mode)), f"mode {mode}", override=True)

    def set_level(self, n) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        return self._command(lambda p: p.cmd_level(int(n)), f"level {n}", override=True)

    def set_temp(self, c) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}
        try:
            cf = float(c)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Invalid target temperature."}
        if not math.isfinite(cf):
            return {"ok": False, "error": "Invalid target temperature."}
        return self._command(lambda p: p.cmd_temp(cf), f"target {cf}°C", override=True)

    def _override(self) -> None:
        with self._lock:
            self.programs.user_override()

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
        return self._program_call(lambda s, now: self.programs.start_turbo(s, now, minutes), "turbo")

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
            lambda s, now: self.programs.start_burn_off(s, now, minutes),
            "burn-off")

    def stop_heater(self, skip_burn_off: bool = False) -> dict:
        """The Stop button: the shutdown sequence (burn-off first if enabled)."""
        return self._program_call(
            lambda s, now: self.programs.request_stop(s, now, bool(skip_burn_off)), "stop")

    def cancel_program(self) -> dict:
        return self._program_call(lambda s, now: self.programs.cancel(s, now), "cancel programme")

    def emergency_stop(self) -> dict:
        """Fuel off now: cancels every programme and queued command, bypasses the latch
        and freshness gate, and keeps re-sending stop until the heater confirms."""
        with self._lock:
            p, link = self._proto, self._link
        if p is None or link not in ("connected", "reconnecting"):
            return {"ok": False, "error": "Not connected to a heater."}
        if p.controls_locked:
            return {"ok": False, "error": p.controls_locked}
        if link == "reconnecting":
            # can't send now: arm it so the stop goes out with the first reading after reconnect
            with self._lock:
                self.programs.emergency_stop(time.monotonic())
                self._emergency_epoch += 1
            self._loop.call_soon_threadsafe(self._cancel_commands)
            self._last_power = (False, time.monotonic())
            self._info("EMERGENCY STOP queued: it will be sent as soon as the heater reconnects.")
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
            fn(u)
        return {"ok": True}

    def refill(self, litres_added=None) -> dict:
        res = self._usage_call(lambda u: u.refill(None if litres_added in (None, "") else float(litres_added)))
        if res["ok"]:
            with self._lock:
                res["factor"] = self.usage.factor   # so the UI can say how it calibrated
        return res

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
        return self._usage_call(lambda u: self._sync_tank(u, float(litres)))

    def set_fuel_left(self, litres) -> dict:
        return self._usage_call(lambda u: u.set_fuel_left(float(litres)))

    def set_rates(self, lph_min, lph_max) -> dict:
        def apply(u: UsageTracker) -> None:
            u.set_rates(float(lph_min), float(lph_max))
            if self._proto is not None:
                s = self._proto.state
                lvl = int(max(1, min(10, s.gear or s.set_level or 5)))
                u.rate_lph = u._rate_for(lvl)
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
                s = self._proto.state
                lvl = int(max(1, min(10, s.gear or s.set_level or 5)))
                u.rate_lph = u._rate_for(lvl)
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
                if p is not None:
                    s = p.state
                    lvl = int(max(1, min(10, s.gear or s.set_level or 5)))
                    self.usage.rate_lph = self.usage._rate_for(lvl)
            if not bool(self.config.get("diagnostics_log", True)):
                self._log.clear()

    def set_setting(self, key: str, value) -> dict:
        if self._emergency_busy():
            return {"ok": False, "error": EMERGENCY_BUSY}

        def build(p: Protocol):
            v = int(value)
            _check_setting_range(p, str(key), v)
            return p.cmd_setting(str(key), v)
        res = self._command(build, f"setting {key}={value}")
        if res.get("ok") and str(key) == "tank_volume":
            try:
                v = int(value)
            except (TypeError, ValueError):
                v = 0
            if 1 <= v <= 10:
                with self._lock:
                    self._last_heater_tank_idx = v
                    if self.usage is not None:
                        self._sync_tank(self.usage, 5.0 * v)
        return res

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
        self._submit(self._begin_connect(dev["address"], dev["name"], demo))
        return True

    def shutdown(self) -> None:
        try:
            self._submit(self._disconnect()).result(8)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(3)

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

    def _info(self, note: str) -> None:
        self._add_log("info", b"", note)

    def _set_error(self, msg: str) -> None:
        with self._lock:
            self._error = msg
        self._add_log("error", b"", msg)

    def _set_link(self, link: str) -> None:
        with self._lock:
            self._link = link

    def _mac(self) -> Optional[str]:
        override = (self.config.get("mac_override") or "").strip()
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
    async def _begin_connect(self, address: str, name: str, demo: bool, resume: bool = False) -> None:
        """Single-flight: a new connect supersedes (and cleans up) any in progress."""
        await self._cancel_connect()
        self._gen += 1
        self._connect_task = self._spawn(self._connect(self._gen, address, name, demo, resume=resume))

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
        except BaseException:
            pass

    async def _connect(self, gen: int, address: str, name: str, demo: bool, resume: bool = False) -> None:
        with self._lock:
            same = bool(self._device) and self._device["address"] == address
        if not same and not resume:
            await self._finish_programs()  # leaving a heater: don't park it at full power
        elif self.usage is not None:
            self.usage.save()
        await self._teardown()
        if gen != self._gen:
            return
        with self._lock:
            self._link, self._error = "connecting", None
            self._device, self._demo = {"address": address, "name": name}, demo
            self._proto, self._status_at, self._fresh = None, None, False
            self._history.clear()
            self._reassembler = self._make_reassembler(None)
        self._last_power = None
        self._last_heater_tank_idx = None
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
                    except Exception:
                        self._program_store.clear()
        if not same or self.usage is None:
            with self._lock:
                self.usage = UsageTracker(None if demo else self._usage_path, address,
                                          low_pct=float(self.config.get("low_fuel_pct", 15)))
                self.usage.set_fuel_type(self.config.get("fuel_type", "diesel"))
        self._user_disconnect = False
        t = self._factory(address)
        self._transport = t
        self._info(f"Connecting to {name} ({address})…")
        try:
            chars = await asyncio.wait_for(t.connect(address, self._on_frame, self._on_disconnect), 25)
        except asyncio.CancelledError:
            await self._close(t)
            raise
        except Exception as e:
            self._add_log("error", b"", f"Connect failed: {_desc(e)}")
            await self._close(t)
            if gen != self._gen:
                return
            self._transport, self._user_disconnect = None, True
            with self._lock:
                self._link, self._error = "idle", connect_error_text(e, name)
                if not same:  # same heater: keep it (and its programme) for the next connect
                    self._device, self._demo = None, False
            self._keep_awake(False)
            return
        if gen != self._gen or self._user_disconnect:
            await self._close(t)
            return

        rec = detect.recognised_only(chars, services=getattr(t, "services", None))
        if rec is not None:
            with self._lock:
                self._proto = None
                self._link = "connected"
                self._error = detect.unsupported_message(rec)
            self._info(f"Recognised {rec} (not supported yet — nothing sent)")
            return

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
            return
        with self._lock:
            self._proto = proto
            self._link = "connected"
            if proto is not None:
                self._reassembler = self._make_reassembler(proto)
            if proto is None:
                self._error = NO_PROTOCOL
        if proto is None:
            return
        self._info(f"Detected {FAMILY_LABELS.get(proto.family, proto.family)}")
        if not demo and self._save:
            self.config["last_device"], self.config["last_device_name"] = address, name
            try:
                self._save(self.config)
            except Exception:
                pass
        self._start_poll()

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
        notifying = set()
        for family, write_uuid, notify_uuid in candidates:
            self._info(f"Trying {detect.LABELS.get(family, family)}…")
            self._detect_q = asyncio.Queue()
            try:
                try:
                    if notify_uuid not in notifying:
                        await t.start_notify(notify_uuid)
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
                        for frame in detect.probe_frames(family, self.config, mac):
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
                        kind = detect.classify(frame, mac)
                        if kind == family or (family == "CBFF" and kind == "CBFF-locked"):
                            matched = frame
                            break
                    if matched is not None:
                        break
                if matched is None:
                    continue
                proto = detect.make(family, self.config, mac, (write_uuid, notify_uuid))
                # Hand the match and everything queued behind it to the codec
                # (e.g. Neo's settings reply carries the altitude), then route
                # later frames straight to it via _on_frame.
                backlog = [matched]
                while not self._detect_q.empty():
                    backlog.append(self._detect_q.get_nowait())
                self._detect_q = None
                with self._lock:
                    for f in backlog:
                        if proto.parse(f):
                            self._status_at, self._fresh = time.monotonic(), True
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
        p = self._proto
        if p is not None:
            with self._lock:
                ok = p.parse(data)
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
                        self.usage.update(p.state, mono, burn_off_active=burn_off_active)
                        idx = p.state.settings.get("tank_volume") if p.state.settings else None
                        if isinstance(idx, int) and 1 <= idx <= 10:
                            if self._last_heater_tank_idx is None:
                                self._last_heater_tank_idx = idx
                            elif self._last_heater_tank_idx != idx:
                                self._last_heater_tank_idx = idx
                                self._sync_tank(self.usage, 5.0 * idx)
                    actions = self.programs.tick(p.state, mono)
                    epoch = self._emergency_epoch
                    busy = self.programs.busy()
                    v = p.state.voltage
                    bad_v = v is not None and v < 5.0
                    first_bad = bad_v and not self._voltage_ignored
                    self._voltage_ignored = bad_v
                    if first_bad:
                        self._info(f"Ignoring an implausible supply voltage reading ({v} V)")
                    if now - self._last_hist >= 0.9:
                        self._last_hist = now
                        s = p.state
                        self._history.append({
                            "seq": self._next_seq(), "t": now, "cabin": s.cabin_temp,
                            "case": s.case_temp, "voltage": None if bad_v else s.voltage,
                            "target": s.set_temp if s.mode == "temperature" else None})
                pending = p.take_pending()
                problem = p.problem
            for f in pending:
                self._spawn(self._quiet_write(p.write_uuid, f, "handshake"))
            if ok:
                self._keep_awake(busy)
            if actions:
                self._spawn(self._run_program_actions(p, actions, "programme", epoch))
            if problem and problem != self._error:
                self._set_error(problem)
        self._persist_program()
        self._add_log("rx", data, note)
        if self._detect_q is not None:
            self._detect_q.put_nowait(data)

    # polling / reconnect --------------------------------------------------
    def _start_poll(self) -> None:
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
            if at is not None and time.monotonic() - at > 30.0:
                self._info("No reply from the heater for 30 s — reconnecting…")
                if self._transport is not None:
                    await self._close(self._transport)
                self._on_disconnect()
                return
            try:
                await self._write(p.write_uuid, p.status_request(), "status request")
                fails = 0
            except Exception as e:
                fails += 1
                self._add_log("error", b"", f"Poll failed: {_desc(e)}")
                if fails >= 3:
                    self._info("Three status polls failed — reconnecting…")
                    if self._transport is not None:
                        await self._close(self._transport)
                    self._on_disconnect()
                    return
            interval = float(self.config.get("poll_interval_s", 1.0))
            if self._emergency_busy():
                interval = min(interval, 1.0)
            await asyncio.sleep(interval)

    def _on_disconnect(self) -> None:
        if self._user_disconnect or self._transport is None:
            return
        with self._lock:
            if self._link not in ("connected", "detecting"):
                return
            self._link = "reconnecting"
            self._fresh = False  # whatever we knew may be stale once it comes back
        self._info("Connection lost — reconnecting…")
        if self._poll_task:
            self._poll_task.cancel()
        if not (self._reconnect_task and not self._reconnect_task.done()):
            self._reconnect_task = self._spawn(self._reconnect())

    async def _reconnect(self) -> None:
        delay = float(self.config.get("reconnect_min_s", 2.0))
        failures = 0
        while not self._user_disconnect:
            t, p, dev = self._transport, self._proto, self._device
            if t is None or dev is None:
                return
            try:
                await asyncio.wait_for(t.connect(dev["address"], self._on_frame, self._on_disconnect), 25)
                if p is not None:
                    await t.start_notify(p.notify_uuid)
                    for f in p.handshake():
                        await self._write(p.write_uuid, f, "handshake")
                        await asyncio.sleep(FRAME_GAP_S)
                with self._lock:
                    self._link, self._error = "connected", None
                    self._reassembler = self._make_reassembler(p)
                self._info("Reconnected")
                self._start_poll()
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                failures += 1
                self._info(f"Reconnect failed ({_desc(e)}); retrying in {delay:.0f}s")
                if failures == RECONNECT_HINT_AFTER:
                    hint = connect_error_text(e, dev["name"])
                    self._set_error(BT_OFF if hint == BT_OFF else RECONNECT_HELP.format(name=dev["name"]))
                await asyncio.sleep(delay)
                delay = min(delay * 2, 15.0)

    # commands -------------------------------------------------------------
    def _command(self, builder, label: str, epoch: Optional[int] = None, override: bool = False) -> dict:
        with self._lock:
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
        if override:
            self._override()
        fut = self._submit(self._run_command(p, builder, label, epoch))
        try:
            fut.result(float(self.config.get("command_timeout_s", 15.0)))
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

    async def _run_command(self, p: Protocol, builder, label: str, epoch: Optional[int] = None) -> None:
        if self._cmd_lock is None:
            self._cmd_lock = asyncio.Lock()
        task = asyncio.current_task()
        self._cmd_tasks.add(task)  # so an emergency stop can cancel it
        try:
            async with self._cmd_lock:  # one command's frames never interleave with another's
                if epoch is not None and epoch != self._emergency_epoch:
                    raise RuntimeError("Cancelled by the emergency stop.")
                with self._lock:
                    frames = builder(p)
                for i, frame in enumerate(frames):
                    if i:
                        await asyncio.sleep(0.25)
                    await self._write(p.write_uuid, frame, label)
            await asyncio.sleep(0.3)
            try:  # just to refresh the readings sooner: never makes the command 'fail'
                await self._write(p.write_uuid, p.status_request(), "status request")
            except Exception as e:
                self._add_log("error", b"", f"Status request after {label} failed: {_desc(e)}")
        finally:
            self._cmd_tasks.discard(task)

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
                    await self._write(p.write_uuid, p.status_request(), "prime status poll")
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
                            and (pr.state.error_code or 0) == 0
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
                    frames += p.cmd_level(int(value))
                    s.mode, s.set_level = "level", int(value)
                elif kind == "temp":
                    frames += p.cmd_temp(float(value))
                    s.mode, s.set_temp = "temperature", float(value)
                elif kind == "mode":
                    frames += p.cmd_mode(str(value))
                    s.mode = str(value)
            return frames
        finally:
            p.state = real

    def _program_call(self, fn, label: str) -> dict:
        with self._lock:
            p, link, fresh = self._proto, self._link, self._fresh
        if link != "connected" or p is None:
            return {"ok": False, "error": "Not connected to a heater."}
        if p.controls_locked:
            return {"ok": False, "error": p.controls_locked}
        if not fresh:
            return {"ok": False, "error": NOT_FRESH}
        with self._lock:
            if self.programs.emergency_active():
                return {"ok": False, "error": EMERGENCY_BUSY}
            saved = self.programs.save_state()
            try:
                actions = fn(p.state, time.monotonic())
                frames = self._frames_for(p, actions) if actions else []
            except ValueError as e:  # e.g. not during fan-only / cool-down / shutdown, or invalid step
                self.programs.load_state(saved)
                return {"ok": False, "error": str(e)}
            powers = [bool(v) for k, v in actions if k == "power"]
            last = self._last_power
            if True in powers and last and not last[0] and time.monotonic() - last[1] < POWER_REVERSAL_S:
                self.programs.load_state(saved)  # nothing sent yet, nothing else ran: safe to undo
                return {"ok": False, "error": STILL_RESPONDING}
            epoch = self._emergency_epoch       # read with the decision, not later
        if not actions:
            return {"ok": True}
        # From here on never roll the engine back: frames may have gone out, and the engine
        # re-sends stops/restores until the heater matches, and drops starts that never
        # happened. (Rolling back once erased an emergency stop pressed mid-call.)
        res = self._command(lambda _proto: frames, label, epoch)
        if res["ok"] and powers:
            self._last_power = (powers[-1], time.monotonic())
        self._persist_program()
        return res

    async def _run_program_actions(self, p: Protocol, actions, label: str,
                                   epoch: Optional[int] = None) -> None:
        try:
            await self._run_command(p, lambda proto: self._frames_for(proto, actions), label, epoch)
            powers = [bool(v) for k, v in actions if k == "power"]
            if powers:
                self._last_power = (powers[-1], time.monotonic())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._add_log("error", b"", f"{label} failed: {_desc(e)}")

    async def _emergency(self, p: Protocol) -> None:
        with self._lock:
            self._emergency_epoch += 1     # anything queued before this point is void
            self.programs.emergency_stop(time.monotonic())
        self._cancel_commands()            # nothing queued may follow the stop
        with self._lock:
            try:
                frames = p.cmd_power(False)
            except ValueError:             # e.g. HeaterCC: a stop toggle is already on its way
                frames = []
        self._last_power = (False, time.monotonic())
        self._info("EMERGENCY STOP: fuel off and every programme cancelled. "
                   "The fan keeps running to cool the heater.")
        for frame in frames:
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
            actions = self.programs.on_exit(p.state, time.monotonic()) if can_send else []
            epoch = self._emergency_epoch
        if u is not None:
            u.save()
        if actions:
            try:
                await asyncio.wait_for(
                    self._run_program_actions(p, actions, "finishing programme", epoch), 8)
            except Exception:
                pass
        self._keep_awake(False)

    def _has_timed_programme(self) -> bool:
        with self._lock:
            p = self.programs.active
            return (p is not None and p.kind in ("turbo", "burn_off")
                    and p.duration_s is not None and not self.programs.emergency_active())

    async def _disconnect(self) -> None:
        self._gen += 1                 # supersede any connect in progress
        await self._cancel_connect()
        if self._has_timed_programme() and not self._demo:
            self._persist_program()
            if self.usage is not None:
                self.usage.save()
            self._keep_awake(False)
        else:
            await self._finish_programs()
            if self._program_store is not None:
                self._program_store.clear()
        await self._teardown()
        with self._lock:
            self._link, self._proto, self._device = "idle", None, None
            self._demo, self._status_at, self._fresh = False, None, False
            self._last_heater_tank_idx = None
        self._info("Disconnected")
