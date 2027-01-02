"""Timed heater programmes: turbo, burn-off, shutdown sequence, emergency stop.

Pure logic: the controller feeds it each parsed status (`tick`) and user requests,
and executes the returned actions through its normal command path. Time is passed in
(monotonic seconds), so every timer path is unit-testable. Actions are tuples:
    ("power", bool) | ("level", int) | ("temp", float) | ("mode", str)

Safety rules:
- A programme that ends in a stop sends the user's setting back FIRST and the stop LAST:
  on some heaters (Sunster V2.1) any level/target write also means "power on", so nothing
  may follow a stop.
- Endings are re-sent until the heater matches (or visibly fail); the emergency stop is
  re-sent until the heater is seen off for a whole watch window.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from .protocols.base import HeaterState

Action = Tuple[str, object]
MAX_LEVEL = 10
OFF_PHASES = ("cooldown", "standby", "off", "priming", "shutting_down")
EMERGENCY_RETRY_S = 1.0
EMERGENCY_MAX_ATTEMPTS = 10
TOGGLE_MAX_ATTEMPTS = 5       # one start/stop button: each press must wait 6 s for its answer
EMERGENCY_WATCH_S = 8.0       # keep watching for a start that was already on its way
EMERGENCY_SHOW_S = {"confirmed": 30.0, "failed": 300.0}
FINISH_RETRY_S = 5.0
FINISH_MAX_ATTEMPTS = 5
START_SETTLE_S = 8.0          # after a start, "off" may only mean "not lit yet"
START_TIMEOUT_S = 180.0       # a programme whose start never took effect is dropped


def is_heating(s: HeaterState) -> bool:
    """Burning (or starting to) as far as the user is concerned; cool-down counts as off."""
    return bool(s.power_on) and s.phase not in OFF_PHASES


def _restore_of(s: HeaterState) -> Optional[Action]:
    if s.mode == "temperature" and s.set_temp is not None:
        return ("temp", s.set_temp)
    if s.mode == "level" and s.set_level:
        return ("level", s.set_level)
    return None


def _matches(s: HeaterState, action: Action) -> bool:
    kind, value = action
    if kind == "temp":
        return s.mode == "temperature" and s.set_temp is not None and abs(s.set_temp - float(value)) < 0.6
    if kind == "level":
        return s.mode == "level" and s.set_level == value
    return True


@dataclass
class Program:
    kind: str                       # turbo | burn_off | shutdown
    reason: str                     # manual | start | stop
    duration_s: Optional[float]     # None: until changed
    then: str                       # restore | stop
    restore: Optional[Action]
    started_at: float = 0.0
    ends_at: Optional[float] = None  # set once the heater is actually running
    seen_heating: bool = False


class ProgramEngine:
    def __init__(self, settings: Callable[[], dict]) -> None:
        self._settings = settings
        self.active: Optional[Program] = None
        self._emergency: Optional[dict] = None
        self._finishing: Optional[dict] = None
        self._seen = False
        self._was_running = False
        self._burned_this_cycle = False
        self._cool_from: Optional[float] = None
        self._start_at: Optional[float] = None   # a start was sent and not seen to take effect

    # -- requests -------------------------------------------------------------
    def _minutes(self) -> float:
        return float(self._settings().get("burn_off_minutes", 10))

    def _start(self, kind: str, s: HeaterState, now: float, minutes: Optional[float],
               then: str, reason: str, restore: Optional[Action] = None) -> List[Action]:
        if s.phase == "priming":
            raise ValueError("Stop priming the fuel pump first.")
        if s.phase == "ventilation":
            raise ValueError("Switch fan-only off first.")
        if s.phase == "cleaning":
            raise ValueError("Wait for the clean-out to finish, or stop it first.")
        if s.mode == "start_stop" and is_heating(s):
            raise ValueError("Stop automatic start / stop first.")
        if s.phase in ("cooldown", "shutting_down"):
            raise ValueError("The heater is cooling down. Start it again once it has finished.")
        if self.active is not None and self.active.kind == "shutdown":
            raise ValueError("The heater is shutting down. Press Stop now, or wait for it to finish.")
        heating = is_heating(s)
        if restore is None:  # the user's own setting, never another programme's full power
            restore = ((self.active.restore if self.active else None)
                       or self._pending_restore() or _restore_of(s))
        if kind == "burn_off" and then == "restore" and not heating:
            then = "stop"  # it was off before: put it back off afterwards
        if self.active is not None and self.active.then == "stop":
            then = "stop"  # replacing a programme that was to end in a stop keeps that ending
        p = Program(kind, reason, None if minutes is None else minutes * 60, then, restore,
                    started_at=now, seen_heating=heating)
        if s.phase == "running" and p.duration_s is not None:
            p.ends_at = now + p.duration_s
        self.active, self._finishing = p, None
        if not heating:
            self.note_start(now)
        return [("level", MAX_LEVEL)] + ([] if heating else [("power", True)])

    def start_turbo(self, s: HeaterState, now: float, minutes: Optional[float]) -> List[Action]:
        return self._start("turbo", s, now, minutes, "restore", "manual")

    def start_burn_off(self, s: HeaterState, now: float, minutes: Optional[float] = None,
                       reason: str = "manual") -> List[Action]:
        return self._start("burn_off", s, now, self._minutes() if minutes is None else minutes,
                           "restore", reason)

    def note_start(self, now: float) -> None:
        """A start is on its way: until it shows, an "off" reading doesn't prove a later stop worked."""
        self._start_at = now

    def request_stop(self, s: HeaterState, now: float, skip_burn_off: bool = False) -> List[Action]:
        prev = self.active
        if prev is not None and prev.kind == "shutdown":  # Stop pressed again: stop now
            self.active = None
            return self._finish(prev, now)
        restore = (prev.restore if (prev and prev.restore) else None) or self._pending_restore()
        if self._settings().get("burn_off_on_stop") and not skip_burn_off and s.phase == "running" \
                and s.mode != "start_stop":
            self.active = None
            return self._start("shutdown", s, now, self._minutes(), "stop", "stop",
                               restore=restore or _restore_of(s))
        self.active = None
        self._finishing = self._new_finish("stop", None, now)
        return ([restore] if restore else []) + [("power", False)]

    def cancel(self, s: HeaterState, now: float) -> List[Action]:
        p, self.active = self.active, None
        return self._finish(p, now) if p is not None else []

    def user_override(self) -> None:
        """The user changed mode/level/target themselves: their choice wins."""
        self.active, self._finishing = None, None

    def emergency_stop(self, now: float) -> List[Action]:
        self.active, self._finishing = None, None
        self._burned_this_cycle = True   # no automatic burn-off after an emergency
        self._emergency = {"state": "sending", "attempts": 1, "last": now, "at": now}
        return [("power", False)]

    def on_exit(self, s: HeaterState, now: float) -> List[Action]:
        """App closing / PC sleeping: never leave the heater parked at full power."""
        p, self.active = self.active, None
        if p is None:
            return self._repeat_owed(now)
        if not is_heating(s):
            p.then = "stop"  # a start still on its way (e.g. turbo from off): cancel it
        return self._finish(p, now)  # restores are re-sent after wake if they don't land

    def _repeat_owed(self, now: float) -> List[Action]:
        """An ending already sent but not yet confirmed: send it once more before leaving."""
        if self.emergency_active():
            if now - self._emergency["last"] < EMERGENCY_RETRY_S:
                return []              # it has only just gone out
            self._emergency["last"] = now
            return [("power", False)]
        f = self._finishing
        if not f or f["state"] != "running" or now - f["last"] < EMERGENCY_RETRY_S:
            return []
        f["last"] = now
        return [("power", False)] if f["kind"] == "stop" else [f["action"]]

    def stop_owed(self) -> bool:
        """A stop was asked for (or is due) and the heater hasn't confirmed it."""
        f = self._finishing
        return (self.emergency_active()
                or bool(f and f["kind"] == "stop" and f["state"] == "running")
                or bool(self.active and self.active.then == "stop"))

    def restore_owed(self) -> bool:
        return self._pending_restore() is not None

    def retry_owed(self, now: float) -> None:
        """Resumed in a new session: an unconfirmed or failed ending gets its full number of tries again."""
        if self.emergency_active():
            self._emergency.update(attempts=1, last=now - EMERGENCY_RETRY_S, at=now)
        f = self._finishing
        if f:
            f.update(state="running", attempts=1, last=now - FINISH_RETRY_S)

    def _pending_restore(self) -> Optional[Action]:
        f = self._finishing
        return f["action"] if (f and f["kind"] == "restore" and f["state"] == "running") else None

    # -- endings --------------------------------------------------------------
    @staticmethod
    def _new_finish(kind: str, action: Optional[Action], now: float) -> dict:
        return {"kind": kind, "action": action, "attempts": 1, "last": now, "state": "running"}

    def _finish(self, p: Program, now: float) -> List[Action]:
        """Setting back first, stop last; the engine then makes sure it took."""
        restore = [p.restore] if p.restore else []
        if p.then == "stop":
            self._finishing = self._new_finish("stop", None, now)
            return restore + [("power", False)]
        self._finishing = self._new_finish("restore", p.restore, now) if p.restore else None
        return restore

    def _start_pending(self, s: HeaterState, now: float) -> bool:
        if self._start_at is not None and (is_heating(s) or now - self._start_at >= START_SETTLE_S):
            self._start_at = None
        return self._start_at is not None

    def _finish_tick(self, s: HeaterState, now: float, confirm_restore: bool = True,
                     toggle_waiting: Optional[bool] = None, going_out: bool = False) -> List[Action]:
        f = self._finishing
        if not f or f["state"] == "failed" or going_out:
            return []
        if f["kind"] == "stop":
            done = not is_heating(s) and not self._start_pending(s, now)
        elif not is_heating(s):
            # stopped elsewhere: a restore now could restart some heaters. Not one that is still to light.
            done = not self._start_pending(s, now)
        else:
            done = confirm_restore and _matches(s, f["action"])
        if done:
            self._finishing = None
            return []
        if now - f["last"] < FINISH_RETRY_S or (f["kind"] == "stop" and toggle_waiting):
            return []
        if f["attempts"] >= FINISH_MAX_ATTEMPTS:
            f["state"] = "failed"
            return []
        f["attempts"] += 1
        f["last"] = now
        return [("power", False)] if f["kind"] == "stop" else [f["action"]]

    # -- clock ----------------------------------------------------------------
    def _note_running(self, s: HeaterState) -> bool:
        """Track transitions into 'running'; True only on an observed start."""
        running = s.phase == "running"
        started = self._seen and running and not self._was_running
        self._seen, self._was_running = True, running
        if not is_heating(s):
            self._burned_this_cycle = False
        return started

    def tick(self, s: HeaterState, now: float, *, allow_burn: bool = True,
             confirm_restore: bool = True, toggle_waiting: Optional[bool] = None,
             going_out: bool = False) -> List[Action]:
        """going_out: a programme's command is still queued or being sent, so no reading says how its ending went.
        toggle_waiting: None, or for a heater whose start and stop are one button, whether its last press is
        still unanswered. No stop can go out then, so it doesn't use up a try."""
        e = self._emergency
        if e and e["state"] == "sending":
            self._seen, self._was_running = True, s.phase == "running"
            if not is_heating(s):
                if now - e["at"] >= EMERGENCY_WATCH_S:
                    e.update(state="confirmed", at=now)
                return []
            if toggle_waiting:
                return []
            if e["attempts"] >= (EMERGENCY_MAX_ATTEMPTS if toggle_waiting is None else TOGGLE_MAX_ATTEMPTS):
                e.update(state="failed", at=now)
                return []
            if now - e["last"] >= EMERGENCY_RETRY_S:
                e["attempts"] += 1
                e["last"] = now
                return [("power", False)]
            return []

        self._start_pending(s, now)
        actions = self._finish_tick(s, now, confirm_restore, toggle_waiting, going_out)
        self._cool_from = (self._cool_from if self._cool_from is not None else s.case_temp) \
            if s.phase == "cooldown" else None

        p = self.active
        if p is not None:
            heating = is_heating(s)
            if heating:
                p.seen_heating = True
            if p.seen_heating and not heating:
                self.active = p = None  # stopped (panel, fault or shutdown done): nothing to restore
            elif not p.seen_heating and now - p.started_at >= START_TIMEOUT_S:
                self.active = None      # its start never took effect, but its level may have been set
                if p.restore:
                    p.then = "stop"
                    actions += self._finish(p, now)
                p = None
            if p is not None:
                if p.ends_at is None and p.duration_s is not None and s.phase == "running":
                    p.ends_at = now + p.duration_s
                if p.ends_at is not None and now >= p.ends_at:
                    self.active = None
                    actions += self._finish(p, now)

        started = self._note_running(s)
        if (started and allow_burn and not self._burned_this_cycle and self._settings().get("burn_off_on_start")
                and s.mode != "start_stop" and self.active is None and not actions and not self._finishing):
            self._burned_this_cycle = True
            actions += self.start_burn_off(s, now, reason="start")
        elif started:
            self._burned_this_cycle = True
        return actions

    # -- rollback / guards ----------------------------------------------------
    def save_state(self) -> dict:
        """Everything but the settings source, so a failed send can be undone."""
        return copy.deepcopy({k: v for k, v in self.__dict__.items() if k != "_settings"})

    def load_state(self, saved: dict) -> None:
        self.__dict__.update(copy.deepcopy(saved))

    def shift_times(self, delta: float) -> None:
        """Shift monotonic timestamps when resuming a saved programme in a new process."""
        if self.active is not None:
            self.active.started_at += delta
            if self.active.ends_at is not None:
                self.active.ends_at += delta
        if self._emergency is not None:
            self._emergency["last"] += delta
            self._emergency["at"] += delta
        if self._start_at is not None:
            self._start_at += delta
        if self._finishing is not None:
            self._finishing["last"] += delta

    def emergency_active(self) -> bool:
        return bool(self._emergency and self._emergency["state"] == "sending")

    # -- read-outs ------------------------------------------------------------
    def busy(self) -> bool:
        f = self._finishing
        return (self.active is not None
                or bool(self._emergency and self._emergency["state"] == "sending")
                or bool(f and f["state"] == "running"))

    def worth_saving(self) -> bool:
        """Unfinished business for the next session; an ending that failed is tried once more there."""
        return self.busy() or self._finishing is not None

    def status(self, s: HeaterState, now: float) -> dict:
        p = self.active
        e = self._emergency
        emergency = None
        if e and (e["state"] == "sending" or now - e["at"] <= EMERGENCY_SHOW_S.get(e["state"], 30)):
            emergency = e["state"]
        cooldown = None
        if s.phase == "cooldown" and self._cool_from is not None and s.case_temp is not None:
            target = max((s.cabin_temp if s.cabin_temp is not None else 20) + 20, 40)
            span = self._cool_from - target
            cooldown = 1.0 if span <= 0 else round(min(1.0, max(0.0, (self._cool_from - s.case_temp) / span)), 2)
        remaining = None
        if p is not None:
            remaining = max(0.0, p.ends_at - now) if p.ends_at is not None else p.duration_s
        f = self._finishing
        return {
            "program": p.kind if p else None,
            "reason": p.reason if p else None,
            "then": p.then if p else None,
            "remaining_s": remaining,
            "total_s": p.duration_s if p else None,
            "emergency": emergency,
            "finishing": None if not f else ("failed" if f["state"] == "failed" else f["kind"]),
            "cooldown": cooldown,
        }
