"""Real Bluetooth LE transport (bleak / WinRT)."""
from __future__ import annotations

import asyncio
from typing import Callable, Dict, List, Optional, Set

from bleak import BleakClient, BleakScanner

from .protocols.base import uuid16

NAME_HINTS = ("byd", "bac", "hc-", "heater", "air heater", "airheater", "cronus", "boygu",
              "heatgenie", "nk", "nordkapp", "sunster", "diesel", "hcalory", "vevor", "mudiro",
              "warm drive", "booyood", "s-a2", "tb10")
SERVICE_HINTS = {uuid16(0xFFE0), uuid16(0xFFF0), uuid16(0x181A), uuid16(0xBD39)}


class BleTransport:
    def __init__(self) -> None:
        self._client: Optional[BleakClient] = None
        self._props: Dict[str, Set[str]] = {}
        self._objs: Dict[str, object] = {}
        self.services: Set[str] = set()
        self.service_chars: Dict[str, Set[str]] = {}
        self._on_frame: Optional[Callable[[bytes], None]] = None
        self.mac: Optional[str] = None

    async def scan(self, timeout: float = 6.0) -> List[dict]:
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        out = []
        for dev, adv in found.values():
            name = adv.local_name or dev.name or ""
            uuids = {u.lower() for u in (adv.service_uuids or [])}
            hint = name.lower().startswith(NAME_HINTS) or bool(uuids & SERVICE_HINTS)
            out.append({"address": dev.address, "name": name or "Unnamed device",
                        "rssi": adv.rssi, "heater_hint": hint})
        out.sort(key=lambda d: (not d["heater_hint"], -(d["rssi"] if d["rssi"] is not None else -999)))
        return out

    async def connect(self, address: str, on_frame, on_disconnect) -> Dict[str, Set[str]]:
        loop = asyncio.get_running_loop()
        self._on_frame = on_frame
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass
        self._client = BleakClient(
            address, timeout=20.0,
            disconnected_callback=lambda _c: loop.call_soon_threadsafe(on_disconnect))
        await self._client.connect()
        self.mac = address
        self._props, self._objs, self.services, self.service_chars = {}, {}, set(), {}
        for service in self._client.services:
            svc_uuid = service.uuid.lower()
            self.services.add(svc_uuid)
            for ch in service.characteristics:
                key = ch.uuid.lower()
                self.service_chars.setdefault(svc_uuid, set()).add(key)
                if key not in self._objs:   # first occurrence wins
                    self._objs[key] = ch
                    self._props[key] = set(ch.properties)
        return dict(self._props)

    async def start_notify(self, uuid: str) -> None:
        await self._client.start_notify(
            self._objs[uuid], lambda _c, data: self._on_frame and self._on_frame(bytes(data)))

    async def write(self, uuid: str, data: bytes) -> None:
        props = self._props.get(uuid, set())
        response = "write-without-response" not in props
        await self._client.write_gatt_char(self._objs[uuid], bytes(data), response=response)

    async def disconnect(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass
