"""Webasto "Cronus" controller (the ThermoConnect app's heaters): readings only.

Records are read one at a time: 00 00 00 00 55 00 01 ID, answered by .. 56 00 LEN ID STATUS TOTAL DATA. There is no
checksum. From the maker's app, not tried on a heater. How it starts and stops one isn't known, so nothing but
those questions is ever sent: not even the clock, which the maker's app sets on connecting.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, List, Optional

from .base import Capabilities, Protocol

WRITE = "2ed964d9-1371-45ee-a84b-1d134d5ce7b7"
NOTIFY = "4229d528-33d0-4aa7-9af1-00b03fc128f9"
READ, REPLY = 0x55, 0x56
KIND, TEMP, VOLTS = 17, 32, 24
#        state, as it really is, mode, target, run time, interlock, level
AIR, WATER = (26, 36, 40, 50, 53, 48, 49), (25, 37, 16, None, 18, 39, None)
MODES = {0: "temperature", 1: "ventilation", 2: "boost", 3: "level"}
MODE_NAMES = {0: "Heating", 1: "Ventilation", 2: "Boost", 3: "Eco"}
MALFUNCTION = 6
ANSWER_S = 2.0


def request(record: int) -> bytes:
    return bytes((0, 0, 0, 0, READ, 0, 1, record))


def valid_cronus(f: bytes) -> bool:
    return len(f) >= 10 and f[4] == REPLY and f[7] in (KIND, TEMP, VOLTS, *AIR, *WATER[:3], *WATER[4:6])


class CronusProtocol(Protocol):
    family = "CRONUS"
    write_uuid, notify_uuid = WRITE, NOTIFY

    def __init__(self, now: Optional[Callable[[], float]] = None) -> None:
        super().__init__()
        self._now = now or time.monotonic
        self._values: Dict[int, int] = {}
        self._missing: set = set()
        self._todo: List[int] = []
        self._asked: Optional[int] = None
        self._asked_at = 0.0

    @property
    def controls_locked(self) -> Optional[str]:
        return "Readings only: this app can't control Webasto heaters yet."

    def _records(self) -> List[int]:
        ids = [KIND] if KIND not in self._values else []
        ids += [TEMP, VOLTS, *(WATER if self._values.get(KIND) == 1 else AIR)]
        return [i for i in ids if i is not None and i not in self._missing]

    def _next(self) -> bytes:
        if not self._todo:
            self._todo = self._records() or [TEMP]
        self._asked, self._asked_at = self._todo.pop(0), self._now()
        return request(self._asked)

    def status_request(self) -> bytes:
        """One question at a time: the same one again until it is answered or has had its time."""
        if self._asked is not None and self._now() - self._asked_at < ANSWER_S:
            return request(self._asked)
        return self._next()

    def parse(self, frame: bytes) -> bool:
        if not valid_cronus(frame):
            return False
        record, refused, size = frame[7], frame[8] != 0, frame[9]
        if refused or not 1 <= size <= 5 or len(frame) < 10 + size:
            if refused:
                self._missing.add(record)
        else:
            self._values[record] = int.from_bytes(frame[10:10 + size], "big")
            self._show()
        if record == self._asked:
            self._asked = None
            if self._todo:
                self._pending.append(self._next())
        return not refused

    def _show(self) -> None:
        s, v = self.state, self._values
        water = v.get(KIND) == 1
        state, real, mode, target, run, interlock, level = WATER if water else AIR
        s.temp_unit = "C"
        if TEMP in v:
            s.cabin_temp = v[TEMP] - 50
        if VOLTS in v:
            s.voltage = round(v[VOLTS] / 1000, 1)
        s.mode = MODES.get(v.get(mode))
        s.set_temp = v[target] - 50 if target in v else None
        s.set_level = v.get(level)
        s.phase = "fault" if v.get(real) == MALFUNCTION else "unknown"     # what the other states mean isn't known
        s.error_code = int(s.phase == "fault")
        s.error_text = "Heater malfunction" if s.phase == "fault" else ""
        if KIND in v:
            s.info["Heater type"] = "Water heater" if water else "Air heater"
        if mode in v:
            s.info["Work mode"] = MODE_NAMES.get(v[mode], f"Unknown ({v[mode]})")
        if run in v:
            s.info["Run time set"] = f"{v[run]} min"
        if interlock in v:
            s.info["Interlock"] = "Active" if v[interlock] else "Off"
        if state in v:
            s.info["Run state (raw)"] = str(v[state])

    def cmd_power(self, on: bool) -> List[bytes]:
        raise ValueError(self.controls_locked)

    def cmd_mode(self, mode: str) -> List[bytes]:
        raise ValueError(self.controls_locked)

    def cmd_level(self, n: int) -> List[bytes]:
        raise ValueError(self.controls_locked)

    def cmd_temp(self, c: float) -> List[bytes]:
        raise ValueError(self.controls_locked)

    def capabilities(self) -> Capabilities:
        return Capabilities(modes=[])
