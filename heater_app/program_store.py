"""Persists an active heater programme across app restarts."""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from .programs import Program

VERSION = 1
MAX_AGE_S = 12 * 3600
FAILED_RETRY_MAX_AGE_S = 30 * 60      # a failed ending is tried again only this long after it failed
TOO_OLD = "The saved programme was more than 12 hours old, so it wasn't resumed."
OTHER_VERSION = "The saved programme came from a different version of the app, so it wasn't resumed."
FAILED_LONG_AGO = ("The heater didn't confirm a programme's ending more than 30 minutes ago, "
                   "so it wasn't tried again.")


class ProgramStore:
    """Atomic JSON store for a single running programme (cleared once finished)."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path else None
        self.refused: Optional[str] = None        # why the last load() left a programme behind, for the user
        self._mem: Optional[dict] = None
        self._on_disk: Optional[bool] = None
        self._clear_owed = False                  # the file was in use when it was cleared

    def save(self, address: str, name: str, engine_state: dict) -> bool:
        """False: the file couldn't be written just now (another program has it open), so try again."""
        payload = {
            "version": VERSION,
            "address": address,
            "name": name,
            "saved_at_wall": time.time(),
            "saved_at_mono": time.monotonic(),
            "engine": _serialize_engine(engine_state),
        }
        self._mem = payload
        self._clear_owed = False
        if self._path is None:
            return True
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self._path)
            self._on_disk = True
            return True
        except OSError:
            return False

    def clear(self) -> None:
        if self._mem is None and self._on_disk is False:
            return
        self._mem = None
        self._clear_owed = False
        if self._path is not None:
            try:
                self._path.unlink(missing_ok=True)
            except OSError:                       # in use: the next call tries again
                self._on_disk, self._clear_owed = None, True
                return
        self._on_disk = False

    def load(self) -> Optional[dict]:
        self.refused = None
        if self._clear_owed:
            self.clear()
            if self._clear_owed:
                return None
        data = self._mem
        if data is None and self._path is not None:
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        if not isinstance(data, dict):
            return None
        if data.get("version") != VERSION:
            self.refused = OTHER_VERSION
            self.clear()
            return None
        wall = data.get("saved_at_wall")
        if not isinstance(wall, (int, float)) or time.time() - wall > MAX_AGE_S:
            self.refused = TOO_OLD
            self.clear()
            return None
        if not data.get("address") or not isinstance(data.get("engine"), dict):
            return None
        f = data["engine"].get("_finishing")
        if isinstance(f, dict) and f.get("state") == "failed" and time.time() - wall > FAILED_RETRY_MAX_AGE_S:
            # the heater may have been changed at its own panel since: don't override it hours later
            self.refused = FAILED_LONG_AGO
            self.clear()
            return None
        return data


def _serialize_engine(state: dict) -> dict:
    out = dict(state)
    p = out.get("active")
    if isinstance(p, Program):
        d = asdict(p)
        if isinstance(d.get("restore"), tuple):
            d["restore"] = list(d["restore"])
        out["active"] = d
    f = out.get("_finishing")
    if isinstance(f, dict) and isinstance(f.get("action"), tuple):
        f2 = dict(f)
        f2["action"] = list(f2["action"])
        out["_finishing"] = f2
    return out


def deserialize_engine(state: dict) -> dict:
    out = dict(state)
    p = out.get("active")
    if isinstance(p, dict):
        p2 = dict(p)
        if isinstance(p2.get("restore"), list) and len(p2["restore"]) == 2:
            p2["restore"] = (p2["restore"][0], p2["restore"][1])
        out["active"] = Program(**p2)
    f = out.get("_finishing")
    if isinstance(f, dict) and isinstance(f.get("action"), list) and len(f["action"]) == 2:
        f2 = dict(f)
        f2["action"] = (f2["action"][0], f2["action"][1])
        out["_finishing"] = f2
    return out
