"""Units as shown. By default temperatures and altitude follow the heater and fuel is in litres; choosing units here
changes only what this app shows: the heater goes on counting in its own unit, and nothing is sent to it."""
from __future__ import annotations

from typing import Optional

from .protocols.base import Protocol

M_TO_FT = 3.28084
SYSTEMS = {"metric": ("C", "m", "L"), "imperial": ("F", "ft", "gal_uk"), "us": ("F", "ft", "gal_us")}


def shown(p: Optional[Protocol], cfg: dict) -> dict:
    s = p.state if p else None
    own_temp, own_alt = (s and s.temp_unit) or "C", (s and s.altitude_unit) or "m"
    temp, alt, volume = SYSTEMS.get(cfg.get("units"), (own_temp, own_alt, "L"))
    height = s.altitude if s else None
    if height is not None and alt != own_alt:
        height = int(round(height * M_TO_FT if alt == "ft" else height / M_TO_FT))
    return {"temp_unit": temp, "step_unit": p.counts_in if p else "C", "altitude": height, "altitude_unit": alt, "volume_unit": volume}
