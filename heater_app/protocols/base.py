"""Shared types for every heater protocol family."""
from __future__ import annotations

import dataclasses
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

PHASES = ("off", "standby", "self_test", "ignition", "running", "cooldown",
          "priming", "ventilation", "shutting_down", "fault", "unknown")


def uuid16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def c_to_f(c: float) -> int:
    return int(round(c * 9 / 5 + 32))


def f_to_c(f: float) -> float:
    return round((f - 32) * 5 / 9, 1)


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


@dataclass
class Capabilities:
    modes: List[str]
    level_range: Tuple[int, int] = (1, 10)
    temp_range: Tuple[int, int] = (8, 36)
    absolute_level: bool = True
    supports_priming: bool = False
    settings: List[SettingSpec] = field(default_factory=list)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


# Shared option tables -------------------------------------------------------
LANGUAGES = [(0, "English"), (1, "Chinese"), (2, "Russian"), (3, "Silent"), (4, "German")]
V21_LANGUAGES = list(enumerate(("Off", "English", "Chinese", "Russian", "German", "Turkish", "Korean",
                                "French", "Polish")))  # Sunster V2.1 numbers them differently
TEMP_UNITS = [(0, "°C"), (1, "°F")]
ALT_UNITS = [(0, "Metres"), (1, "Feet")]
TANKS = [(0, "Off")] + [(i, f"{i * 5} L") for i in range(1, 11)]
PUMPS = [(0, "16 µl"), (1, "22 µl"), (2, "28 µl"), (3, "32 µl")]


class Protocol(ABC):
    """One heater family. Holds the last parsed state so commands can be
    built read-modify-write where the family needs it."""

    family: str = "?"
    toggle_power: bool = False       # start and stop are the same button: never repeat it blindly
    stepped: Tuple[str, ...] = ()    # "level" / "temperature": changed by up/down presses, one step each
    service_uuid: str = ""
    write_uuid: str = ""
    notify_uuid: str = ""

    def __init__(self) -> None:
        self.state = HeaterState()
        self._pending: List[bytes] = []
        self.problem: Optional[str] = None  # user-facing link problem (e.g. PIN refused)

    @property
    def controls_locked(self) -> Optional[str]:
        return None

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

    # -- values that can only be stepped ----------------------------------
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
