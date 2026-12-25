"""Work out which heater family is on the other end of a BLE link."""
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from .aa import AAProtocol
from .abba import ABBAProtocol
from .base import Protocol, uuid16
from .cbff import CBFFProtocol, _valid_feaa, crypt
from .cronus import CronusProtocol, valid_cronus
from .demo import DemoProtocol
from .fdik import STATUS, FDIKProtocol, valid_fdik
from .hcalory import Hcalory2Protocol, Hcalory12Protocol, HcaloryProtocol, has_hcalory_prefix, hcalory_version
from .heatgenie import HeatGenieProtocol
from .neo import NeoProtocol

FFE1, FFF1, FFF2 = uuid16(0xFFE1), uuid16(0xFFF1), uuid16(0xFFF2)
ENV_SENSING = uuid16(0x181A)
BD39 = uuid16(0xBD39)
BDF7 = uuid16(0xBDF7)
BDF8 = uuid16(0xBDF8)
CRONUS_NOTIFY = "4229d528-33d0-4aa7-9af1-00b03fc128f9"
CRONUS_WRITE = "2ed964d9-1371-45ee-a84b-1d134d5ce7b7"
WRITES = {"write", "write-without-response"}
NOTIFIES = {"notify", "indicate"}
Candidate = Tuple[str, str, str]  # family, write uuid, notify uuid
LABELS = {"AA": "AirHeaterBLE (AA55/AA66)", "CBFF": "Sunster V2.1 (CBFF)",
          "NEO": "Sunster Neo (DZ06)", "ABBA": "HeaterCC (ABBA)",
          "HCALORY": "Hcalory (MVP1)", "HCALORY2": "Hcalory (MVP2)", "HCALORY12": "Hcalory (MVP1.2)",
          "FDIK": "FDIK A5.0", "HEATGENIE": "HeatGenie / Boygu", "CRONUS": "Webasto Cronus"}


def recognised_only(
    chars: Dict[str, Set[str]],
    services: Optional[Set[str]] = None,
) -> Optional[str]:
    """A heater family we recognise from its GATT layout but have no protocol for."""
    if families_for_gatt(chars, services=services):
        return None
    c = {k.lower() for k in chars}
    sv = {s.lower() for s in services} if services else set()
    if BD39 in sv or (BDF7 in c and BDF8 in c):
        return "Hcalory MVP2 (BD39)"
    if CRONUS_NOTIFY in c or CRONUS_WRITE in c:
        return "Webasto Cronus"
    if ENV_SENSING in sv:
        return "HeatGenie / Boygu"
    return None


def unsupported_message(family: str) -> str:
    return (
        f"This heater ({family}) is recognised but not supported yet. "
        "Please send a diagnostics log so support can be added."
    )


def families_for_gatt(
    chars: Dict[str, Set[str]],
    services: Optional[Set[str]] = None,
    service_chars: Optional[Dict[str, Set[str]]] = None,
) -> List[Candidate]:
    """Ordered (family, write_uuid, notify_uuid) candidates for a GATT layout."""
    chars = {k.lower(): set(v) for k, v in chars.items()}
    out: List[Candidate] = []
    if FFE1 in chars:
        out += [("AA", FFE1, FFE1), ("CBFF", FFE1, FFE1), ("ABBA", FFE1, FFE1)]
    p1, p2 = chars.get(FFF1), chars.get(FFF2)
    if p1 is not None and p2 is not None:
        if p1 & WRITES and "notify" in p2:
            out.append(("NEO", FFF1, FFF2))
        if "notify" in p1 and p2 & WRITES:
            out.append(("ABBA", FFF2, FFF1))
            out.append(("HCALORY", FFF2, FFF1))
            out.append(("FDIK", FFF2, FFF1))
            out.append(("NEO", FFF2, FFF1))      # older units, as the maker's app falls back to
            out.append(("HCALORY12", FFF2, FFF1))
    elif p1 is not None and p1 & WRITES and "notify" in p1 and FFE1 not in chars:
        out += [("CBFF", FFF1, FFF1), ("AA", FFF1, FFF1)]
    if chars.get(BDF7, set()) & WRITES and chars.get(BDF8, set()) & NOTIFIES:
        out.append(("HCALORY2", BDF7, BDF8))
    if chars.get(CRONUS_WRITE, set()) & WRITES and chars.get(CRONUS_NOTIFY, set()) & NOTIFIES:
        out.append(("CRONUS", CRONUS_WRITE, CRONUS_NOTIFY))
    sv = {s.lower() for s in services} if services else set()
    if ENV_SENSING in sv:
        scoped = {k.lower() for k in (service_chars or {}).get(ENV_SENSING, ())}
        pool = {k: v for k, v in chars.items() if k in scoped} if scoped else chars
        writes = [k for k, v in pool.items() if v & WRITES]
        notifies = [k for k, v in pool.items() if "notify" in v] + [
            k for k, v in pool.items() if "notify" not in v and "indicate" in v
        ]
        for w in writes:
            for n in notifies:
                out.append(("HEATGENIE", w, n))
    return out


def probe_order(candidates: List[Candidate], advert: str = "") -> List[Candidate]:
    """Twice round: a first reply that was slow or lost must not write off a working heater. The later Hcalory
    models come after that: an older one that was only slow would be taken for them."""
    last = [c for c in candidates if c[0] == "HCALORY12"]
    order = [c for c in candidates if c not in last] * 2 + last
    own = {"MVP1": "HCALORY", "MVP1_2": "HCALORY12", "MVP1_3": "HCALORY12"}.get(hcalory_version(advert))
    return [c for c in candidates if c[0] == own] + order       # an Hcalory heater that says what it is


def classify(frame: bytes, mac: Optional[str]) -> Optional[str]:
    if not frame:
        return None
    aa = AAProtocol()
    if aa.parse(frame) or (len(frame) == 48 and aa.starts_frame(frame)):  # even a blank reply names the family
        return "AA"
    if len(frame) == 10 and frame[:2] == b"\xAA\x77":
        return "CBFF-locked"
    if CBFFProtocol(mac=mac).parse(frame):
        return "CBFF"
    if _valid_feaa(frame) or (mac and _valid_feaa(crypt(frame, mac))):
        return "CBFF"
    if frame[:2] == b"\xAB\xBA":
        return "ABBA"
    if valid_cronus(frame):
        return "CRONUS"
    if valid_fdik(frame, (STATUS,)):
        return "FDIK"
    if has_hcalory_prefix(frame):
        return "HCALORY"
    if HeatGenieProtocol().parse(frame):
        return "HEATGENIE"
    if len(frame) >= 4 and frame[0] in (0x5A, 0x5C, 0xA5, 0x5D) and frame[1] == len(frame) - 2:
        return "NEO"
    return None


def frame_length(head: bytes, mac: Optional[str]) -> Optional[int]:
    for fn in (
        AAProtocol().frame_length,
        CBFFProtocol(mac=mac).frame_length,
        NeoProtocol().frame_length,
        ABBAProtocol().frame_length,
        FDIKProtocol().frame_length,
        HcaloryProtocol().frame_length,
        HeatGenieProtocol().frame_length,
    ):
        n = fn(head)
        if n is not None:
            return n
    return None


def is_partial_head(head: bytes, mac: Optional[str]) -> bool:
    return any(
        fn(head)
        for fn in (
            CBFFProtocol(mac=mac).is_partial_head,
            HcaloryProtocol().is_partial_head,
            HeatGenieProtocol().is_partial_head,
        )
    )


def is_complete_on_stale(head: bytes, mac: Optional[str]) -> bool:
    return CBFFProtocol(mac=mac).is_complete_on_stale(head)


def make(family: str, cfg: dict, mac: Optional[str],
         uuids: Optional[Tuple[str, str]] = None, advert: str = "") -> Protocol:
    pin = int(cfg.get("pin", 1234))
    if family == "AA":
        p: Protocol = AAProtocol(pin=pin, allow_ventilation=bool(cfg.get("fan_only_opt_in")))
    elif family == "DEMO":        # never detected: the controller picks it for the simulated heater
        p = DemoProtocol(pin=pin)
    elif family == "CBFF":
        p = CBFFProtocol(pin=pin, mac=mac, allow_ventilation=bool(cfg.get("fan_only_opt_in")))
    elif family == "NEO":
        p = NeoProtocol(password=int(cfg.get("neo_password", 100000000)))
    elif family == "ABBA":
        p = ABBAProtocol()
    elif family == "HCALORY":
        p = HcaloryProtocol()
    elif family == "HCALORY2":
        p = Hcalory2Protocol(pin=pin)
    elif family == "HCALORY12":
        p = Hcalory12Protocol(pin=pin)
    elif family == "FDIK":
        p = FDIKProtocol()
    elif family == "CRONUS":
        p = CronusProtocol()
    elif family == "HEATGENIE":
        p = HeatGenieProtocol()
    else:
        raise ValueError(f"Unknown heater family {family}")
    p.advert = advert
    if isinstance(p, HcaloryProtocol):
        p.version = hcalory_version(advert)
    if uuids:
        p.write_uuid, p.notify_uuid = uuids
    return p


def probe_frames(family: str, cfg: dict, mac: Optional[str], advert: str = "") -> List[bytes]:
    p = make(family, cfg, mac, advert=advert)
    if family == "CBFF":
        frames = p.handshake() + [p.status_request()]
        if mac:  # also try the unencrypted dialect
            plain = CBFFProtocol(pin=int(cfg.get("pin", 1234)))
            frames += plain.handshake() + [plain.status_request()]
        return frames
    if family == "NEO":
        return p.handshake()  # its replies identify the heater; polling waits for its altitude
    if family == "FDIK":
        return [p.status_request()] * 2  # it answers with its status and its settings in turn
    return p.handshake() + [p.status_request()]
