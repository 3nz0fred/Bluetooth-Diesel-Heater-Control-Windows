"""Work out which heater family is on the other end of a BLE link."""
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from .aa import AAProtocol
from .abba import ABBAProtocol
from .base import Protocol, uuid16
from .cbff import CBFFProtocol, _valid_feaa, crypt
from .heatgenie import HeatGenieProtocol
from .neo import NeoProtocol

FFE1, FFF1, FFF2 = uuid16(0xFFE1), uuid16(0xFFF1), uuid16(0xFFF2)
ENV_SENSING = uuid16(0x181A)
WRITES = {"write", "write-without-response"}
NOTIFIES = {"notify", "indicate"}
Candidate = Tuple[str, str, str]  # family, write uuid, notify uuid
LABELS = {"AA": "AirHeaterBLE (AA55/AA66)", "CBFF": "Sunster V2.1 (CBFF)",
          "NEO": "Sunster Neo (DZ06)", "ABBA": "HeaterCC (ABBA)",
          "HEATGENIE": "HeatGenie / Boygu"}


def families_for_gatt(
    chars: Dict[str, Set[str]],
    services: Optional[Set[str]] = None,
    service_chars: Optional[Dict[str, Set[str]]] = None,
) -> List[Candidate]:
    """Ordered (family, write_uuid, notify_uuid) candidates for a GATT layout."""
    chars = {k.lower(): set(v) for k, v in chars.items()}
    out: List[Candidate] = []
    if FFE1 in chars:
        out += [("AA", FFE1, FFE1), ("CBFF", FFE1, FFE1)]
    p1, p2 = chars.get(FFF1), chars.get(FFF2)
    if p1 is not None and p2 is not None:
        if p1 & WRITES and "notify" in p2:
            out.append(("NEO", FFF1, FFF2))
        if "notify" in p1 and p2 & WRITES:
            out.append(("ABBA", FFF2, FFF1))
    elif p1 is not None and p1 & WRITES and "notify" in p1 and FFE1 not in chars:
        out += [("CBFF", FFF1, FFF1), ("AA", FFF1, FFF1)]
    sv = {s.lower() for s in services} if services else set()
    if ENV_SENSING in sv:
        scoped = {k.lower() for k in (service_chars or {}).get(ENV_SENSING, ())}
        pool = {k: v for k, v in chars.items() if k in scoped} if scoped else chars
        write_c = next((k for k, v in pool.items() if v & WRITES), None)
        notify_c = next((k for k, v in pool.items() if v & NOTIFIES), None)
        if write_c and notify_c:
            out.append(("HEATGENIE", write_c, notify_c))
    return out


def classify(frame: bytes, mac: Optional[str]) -> Optional[str]:
    if not frame:
        return None
    if AAProtocol().parse(frame):
        return "AA"
    if len(frame) == 10 and frame[:2] == b"\xAA\x77":
        return "CBFF-locked"
    if CBFFProtocol(mac=mac).parse(frame):
        return "CBFF"
    if _valid_feaa(frame) or (mac and _valid_feaa(crypt(frame, mac))):
        return "CBFF"
    if frame[:2] == b"\xAB\xBA":
        return "ABBA"
    if HeatGenieProtocol().parse(frame):
        return "HEATGENIE"
    if len(frame) >= 4 and frame[0] in (0x5A, 0x5C, 0xA5, 0x5D) and frame[1] == len(frame) - 2:
        return "NEO"
    return None


def make(family: str, cfg: dict, mac: Optional[str],
         uuids: Optional[Tuple[str, str]] = None) -> Protocol:
    pin = int(cfg.get("pin", 1234))
    if family == "AA":
        p: Protocol = AAProtocol(pin=pin, allow_ventilation=bool(cfg.get("fan_only_opt_in")))
    elif family == "CBFF":
        p = CBFFProtocol(pin=pin, mac=mac)
    elif family == "NEO":
        p = NeoProtocol(password=int(cfg.get("neo_password", 100000000)))
    elif family == "ABBA":
        p = ABBAProtocol()
    elif family == "HEATGENIE":
        p = HeatGenieProtocol(controls_enabled=bool(cfg.get("heatgenie_controls_opt_in")))
    else:
        raise ValueError(f"Unknown heater family {family}")
    if uuids:
        p.write_uuid, p.notify_uuid = uuids
    return p


def probe_frames(family: str, cfg: dict, mac: Optional[str]) -> List[bytes]:
    p = make(family, cfg, mac)
    if family == "CBFF":
        frames = p.handshake() + [p.status_request()]
        if mac:  # also try the unencrypted dialect
            plain = CBFFProtocol(pin=int(cfg.get("pin", 1234)))
            frames += plain.handshake() + [plain.status_request()]
        return frames
    if family == "NEO":
        return p.handshake()  # its replies identify the heater; polling waits for its altitude
    return [p.status_request()]
