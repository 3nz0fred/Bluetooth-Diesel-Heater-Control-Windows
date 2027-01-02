"""Shared types for every heater protocol family."""
from __future__ import annotations

import dataclasses
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

PHASES = ("off", "standby", "self_test", "ignition", "running", "cooldown",
          "priming", "ventilation", "cleaning", "waiting", "shutting_down", "fault", "unknown")
# "waiting": switched on, but stopped until the room cools; it lights by itself
ASK_AT = (1, 11, 21)          # ask for the slower readings with these status replies until they come
REFRESH_EVERY = 60            # status replies between reads of timers that may be changed on the heater


def uuid16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def c_to_f(c: float) -> int:
    return int(round(c * 9 / 5 + 32))


def f_to_c(f: float) -> float:
    return round((f - 32) * 5 / 9, 1)


@dataclass
class Timer:
    """One start, by the heater's own clock."""
    enabled: bool = False
    days: int = 127                       # bit 0 Monday to bit 6 Sunday; 0: once, at the next such time
    on: int = 0                           # minutes after midnight
    off: int = 0
    minutes: Optional[int] = None         # a run time in place of the off time; 0: until stopped
    repeat: bool = True                   # every week, not just once
    mode: Optional[str] = None
    value: Optional[int] = None           # level, or target in the heater's own unit


@dataclass
class TimerSpec:
    count: int                            # how many the heater holds
    per_day: bool = False                 # one per weekday, Monday first
    fixed: bool = False                   # always exactly `count` of them
    choose_days: bool = False
    once: bool = False                    # per_day only: each can run just once
    run_time: bool = False                # timers have a run time, not an off time
    run_step: int = 1
    minute_step: int = 1
    modes: List[str] = field(default_factory=list)
    reported: bool = True                 # False: the heater never says what is set
    kept: List[str] = field(default_factory=list)   # of modes: only for a timer that already has it


@dataclass
class HeaterState:
    power_on: Optional[bool] = None
    phase: str = "unknown"
    phase_raw: Optional[int] = None
    mode: Optional[str] = None            # level | temperature | ventilation | boost | manual
    set_level: Optional[int] = None
    set_temp: Optional[float] = None      # always degC
    gear: Optional[int] = None            # level actually running (thermostat mode)
    cabin_temp: Optional[float] = None
    case_temp: Optional[float] = None
    voltage: Optional[float] = None
    altitude: Optional[int] = None
    altitude_unit: Optional[str] = None   # m | ft
    temp_unit: Optional[str] = None       # C | F (heater display unit)
    error_code: Optional[int] = None
    error_text: Optional[str] = None
    co_ppm: Optional[float] = None
    remaining_min: Optional[int] = None
    priming_remaining_s: Optional[int] = None
    settings: Dict[str, int] = field(default_factory=dict)
    info: Dict[str, str] = field(default_factory=dict)
    timers: Optional[List[Timer]] = None  # None: not reported (yet)
    scenes: Optional[List[dict]] = None   # saved targets: id, temp and diff in the heater's own unit
    scene: Optional[int] = None           # the one that is running
    pump_on: Optional[bool] = None        # as the heater reports it; None: it doesn't say
    glow_on: Optional[bool] = None        # the same for the glow plug

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class SettingSpec:
    key: str
    label: str
    kind: str                                  # choice | int | bool | action
    options: Optional[List[Tuple[int, str]]] = None
    min: Optional[int] = None
    max: Optional[int] = None
    experimental: bool = False
    help: str = ""
    step: int = 1
    button: str = ""                           # an action's button text
    confirm: str = ""                          # what to ask before sending it
    group: str = ""                            # "installer": values that must match the parts fitted
    scale: int = 1                             # shown divided by this
    unit: str = ""                             # C or F (a difference), m or ft: what the value counts in, shown after the label


@dataclass
class Capabilities:
    modes: List[str]
    level_range: Tuple[int, int] = (1, 10)
    level_step: int = 1
    temp_range: Tuple[int, int] = (8, 36)
    absolute_level: bool = True
    supports_priming: bool = False
    settings: List[SettingSpec] = field(default_factory=list)
    timers: Optional[TimerSpec] = None
    prime_faults: Tuple[int, ...] = ()    # fault codes that do not stand in the way of priming
    credential: str = ""                  # "pin" or "password": what this heater asks for
    pin_change: str = ""                  # what to do before changing the PIN; "": it can't be changed from here
    factory_reset: bool = False
    scenes: Optional[dict] = None         # count, and the range of temp and diff
    fan_opt_in: bool = False              # fan only isn't known to work, but can be tried

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


# Shared option tables -------------------------------------------------------
LANGUAGES = [(0, "English"), (1, "Chinese"), (2, "Russian"), (3, "Silent"), (4, "German"),
             (5, "Turkish"), (6, "Korean")]
V21_LANGUAGES = list(enumerate(("Off", "English", "Chinese", "Russian", "German", "Turkish", "Korean",
                                "French", "Polish")))  # Sunster V2.1 numbers them differently
TEMP_UNITS = [(0, "°C"), (1, "°F")]
ALT_UNITS = [(0, "Metres"), (1, "Feet")]
TANKS = [(0, "Off")] + [(i, f"{i * 5} L") for i in range(1, 11)]
NEO_TANKS = (5, 7, 9, 10, 15, 20)   # litres, by the number a Sunster Neo reports
HEATER_TANKS = {"tank_volume": {i: 5.0 * i for i in range(1, 11)}, "neo_tank": {i: float(n) for i, n in enumerate(NEO_TANKS)}}
FITTED = "This must match the parts fitted in the heater. A wrong value can overheat it or fill it with fuel. Change it?"


def heater_tank(settings: Optional[dict]) -> Optional[Tuple[str, float]]:
    """The tank size the heater itself is set to: (setting, litres), or None."""
    for key, sizes in HEATER_TANKS.items():
        litres = sizes.get((settings or {}).get(key))
        if litres is not None:
            return key, litres
    return None


PUMPS = [(0, "16 µl"), (1, "22 µl"), (2, "28 µl"), (3, "32 µl")]


class Protocol(ABC):
    """One heater family. Holds the last parsed state so commands can be
    built read-modify-write where the family needs it."""

    family: str = "?"
    toggle_power: bool = False       # start and stop are the same button: never repeat it blindly
    toggle_waiting: Optional[bool] = None   # for such a heater: its last press is still unanswered
    stepped: Tuple[str, ...] = ()    # "level" / "temperature": changed by up/down presses, one step each
    service_uuid: str = ""
    write_uuid: str = ""
    notify_uuid: str = ""

    def __init__(self) -> None:
        self.state = HeaterState()
        self._pending: List[bytes] = []
        self.problem: Optional[str] = None  # user-facing link problem (e.g. PIN refused)
        # (minutes, when) of the sync the heater's reported time comes from; kept between connections
        self.clock_set: Optional[Tuple[int, float]] = None
        self._statuses = 0

    @property
    def controls_locked(self) -> Optional[str]:
        return None

    @property
    def counts_in(self) -> str:
        """The unit whose whole degrees the heater's target moves in."""
        return self.state.temp_unit or "C"

    @property
    def stop_only(self) -> Optional[str]:
        """Why nothing but Stop can be used: a fault to clear first, a password to enter."""
        return None

    def supports_programmes(self) -> bool:
        return "level" in self.capabilities().modes

    def can_auto_burn(self) -> bool:
        # A relative command needs a known starting step. Never delay Stop to find it.
        return (not self.stop_only and not self.controls_locked and self.supports_programmes()
                and (self.capabilities().absolute_level or self.step_value("level") is not None))

    def open_modes(self) -> List[str]:
        """The modes that can be chosen right now: the rest are shown, but can't be pressed."""
        if self.stop_only:
            return []
        out = []
        for mode in self.capabilities().modes:
            try:
                self.cmd_mode(mode)
            except ValueError:
                continue
            out.append(mode)
        return out

    # -- changing the PIN ---------------------------------------------------
    pin_answer: Optional[bool] = None        # the heater's answer to the PIN being tried
    trying_pin = False

    def try_pin(self, pin: int) -> List[bytes]:
        raise ValueError("This heater's PIN can't be changed over Bluetooth.")

    def end_pin_try(self) -> None:
        self.pin_answer, self.trying_pin = None, False

    def cmd_factory_reset(self) -> List[bytes]:
        raise ValueError("This heater can't be reset over Bluetooth.")

    def handshake(self) -> List[bytes]:
        return []

    def take_pending(self) -> List[bytes]:
        """Frames the protocol wants sent unprompted (e.g. a re-handshake
        after a 'locked' beacon). Clears the queue."""
        out, self._pending = self._pending, []
        return out

    @abstractmethod
    def status_request(self) -> bytes: ...

    @abstractmethod
    def parse(self, frame: bytes) -> bool: ...

    @abstractmethod
    def cmd_power(self, on: bool) -> List[bytes]: ...

    @abstractmethod
    def cmd_mode(self, mode: str) -> List[bytes]: ...

    @abstractmethod
    def cmd_level(self, n: int) -> List[bytes]: ...

    @abstractmethod
    def cmd_temp(self, c: float) -> List[bytes]: ...

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        raise ValueError(f"Setting '{key}' is not supported by {self.family}")

    # -- scenes -------------------------------------------------------------
    advert: str = ""                         # the maker data the heater advertises, as hex

    def cmd_scene(self, action: str, scene: int, temp: Optional[int] = None, diff: Optional[int] = None) -> List[bytes]:
        raise ValueError(f"Scenes are not supported by {self.family}")

    # -- timers -------------------------------------------------------------
    MAX_RUN_MIN = 600

    def cmd_timers(self, items: list) -> List[bytes]:
        raise ValueError(f"Timers are not supported by {self.family}")

    def _check_timers(self, items: list) -> List[Timer]:
        """The requested timers, checked: a timer starts a heater with nobody there, so nothing is guessed."""
        spec = self.capabilities().timers
        if spec is None or (spec.reported and self.state.timers is None):
            raise ValueError("The heater hasn't reported its timers yet.")
        if len(items) > spec.count or ((spec.fixed or spec.per_day) and len(items) != spec.count):
            raise ValueError(f"This heater holds {spec.count} timers.")
        out = []
        for i, item in enumerate(items):
            t = Timer(**item)
            t.enabled, t.on, t.off = bool(t.enabled), int(t.on), int(t.off)
            t.days = 1 << i if spec.per_day else int(t.days) & 127 if spec.choose_days else 127
            t.repeat = bool(t.repeat) if spec.per_day and spec.once else t.days != 0
            if not (0 <= t.on < 1440 and 0 <= t.off < 1440):
                raise ValueError("Timer times must be between 00:00 and 23:59.")
            if spec.run_time:
                t.off, t.minutes = 0, int(t.minutes or 0)
                if not 0 <= t.minutes <= self.MAX_RUN_MIN:
                    raise ValueError(f"A timer can run for up to {self.MAX_RUN_MIN} minutes.")
            else:
                t.minutes = None
                if t.enabled and t.on == t.off:
                    raise ValueError("A timer's start and stop times must differ.")
            if not spec.modes:
                t.mode = t.value = None
            elif t.mode is None:
                if t.enabled:
                    raise ValueError("Choose what the heater should do when the timer starts it.")
                t.value = None
            else:
                if t.mode not in spec.modes or t.value is None:
                    raise ValueError("Choose what the heater should do when the timer starts it.")
                t.value = int(t.value)
            out.append(t)
        return out

    def _read_timers(self) -> bytes:
        raise NotImplementedError

    def _unanswered(self) -> List[bytes]:
        """Requests for the slower readings the heater hasn't given yet."""
        return [] if self.state.timers is not None else [self._read_timers()]

    def _ask(self) -> None:
        """Call once per status."""
        self._statuses += 1
        if self._statuses in ASK_AT:
            self._pending += self._unanswered()
        elif self._statuses % REFRESH_EVERY == 0 and self.state.timers is not None:
            self._pending.append(self._read_timers())

    def _need_standby(self, what: str) -> None:
        if self.state.power_on is not False or self.state.phase not in ("off", "standby"):
            raise ValueError(f"{what} can only be started while the heater is off and has cooled down.")

    def _need_stop(self) -> None:
        if self.state.phase in ("ventilation", "cleaning", "waiting"):
            raise ValueError("Press Stop first, then choose another mode.")

    # -- values that can only be stepped ----------------------------------
    def step_sequence(self, status_seq: int) -> int:
        """Controllers with separate setting reports count only those replies."""
        return status_seq

    def step_value(self, kind: str) -> Optional[int]:
        """The reported value in the heater's own unit; None while it isn't in that mode."""
        return None

    def step_target(self, kind: str, value: float) -> int:
        lo, hi = self._level_range() if kind == "level" else self._temp_range()
        v = clamp(float(value), lo, hi)
        return c_to_f(v) if kind == "temperature" and self.state.temp_unit == "F" else int(round(v))

    def cmd_step(self, kind: str, up: bool) -> bytes:
        raise ValueError(f"{self.family} has no {kind} steps")

    def note_step_limit(self, kind: str, value: int) -> None:
        """The heater would not go above this value."""

    def cmd_prime(self, start: bool) -> List[bytes]:
        raise ValueError(f"Fuel pump priming is not supported by {self.family}")

    def note_sending(self, frame: bytes) -> None:
        """This command frame is about to be written."""

    def commands_cancelled(self) -> None:
        """Queued command frames were dropped before they were written."""

    def starts_frame(self, chunk: bytes) -> bool:
        """This chunk is certainly the start of a new frame, whatever was being assembled."""
        return False

    min_head_length: int = 6

    def is_partial_head(self, head: bytes) -> bool:
        return False

    def is_complete_on_stale(self, buf: bytes) -> bool:
        return False

    def frame_length(self, head: bytes) -> Optional[int]:
        return None

    @abstractmethod
    def capabilities(self) -> Capabilities: ...

    # helpers -------------------------------------------------------------
    def _temp_range(self) -> Tuple[int, int]:
        return self.capabilities().temp_range

    def _level_range(self) -> Tuple[int, int]:
        return self.capabilities().level_range
