"""Real Bluetooth LE transport (bleak / WinRT)."""
from __future__ import annotations

import asyncio
from typing import Callable, Dict, List, Optional, Set

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakDeviceNotFoundError

from .protocols.base import uuid16

NAME_HINTS = ("byd", "bac", "hc-", "heater", "air heater", "airheater", "cronus", "boygu",
              "heatgenie", "nk", "nordkapp", "sunster", "diesel", "hcalory", "vevor", "mudiro",
              "warm drive", "booyood", "s-a2", "tb10")
SERVICE_HINTS = {uuid16(0xFFE0), uuid16(0xFFF0), uuid16(0x181A), uuid16(0xBD39)}

FIND_TIMEOUT_S = 20.0
CONNECT_TIMEOUT_S = 20.0


def advert_hex(maker_data: Dict[int, bytes]) -> str:
    """Company number and data of each entry, as they go over the air."""
    return "".join((cid.to_bytes(2, "little") + bytes(d)).hex() for cid, d in sorted((maker_data or {}).items())).upper()


class BleTransport:
    def __init__(self) -> None:
        self._client: Optional[BleakClient] = None
        self._props: Dict[str, Set[str]] = {}
        self._objs: Dict[str, object] = {}
        self.services: Set[str] = set()
        self.service_chars: Dict[str, Set[str]] = {}
        self._on_frame: Optional[Callable[[bytes], None]] = None
        self.mac: Optional[str] = None
        self.advert = ""               # the maker data it advertises, as hex: some heaters name their model there
        self._device = None            # found by the last scan; saves a scan when reconnecting
        self._closing: Optional[asyncio.Task] = None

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
        await self.disconnect()
        device, self._device = self._device, None      # used once: a failure means scanning again
        if device is None or device.address != address:
            def ours(dev, adv) -> bool:
                if dev.address.upper() != address.upper():
                    return False
                self.advert = advert_hex(adv.manufacturer_data)
                return True
            self.advert = ""
            device = await BleakScanner.find_device_by_filter(ours, timeout=FIND_TIMEOUT_S)
            if device is None:
                raise BleakDeviceNotFoundError(address, f"Device with address {address} was not found.")

        def dropped(client) -> None:
            def tell() -> None:
                if client is self._client:             # not a late callback from an older link
                    on_disconnect()
            loop.call_soon_threadsafe(tell)

        client = self._client = BleakClient(device, timeout=CONNECT_TIMEOUT_S, disconnected_callback=dropped)
        await client.connect()
        self._device = device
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
        on_frame = self._on_frame  # Keep a late notification tied to its original session.
        await self._client.start_notify(
            self._objs[uuid], lambda _c, data: on_frame and on_frame(bytes(data)))

    async def write(self, uuid: str, data: bytes) -> None:
        props = self._props.get(uuid, set())
        response = "write-without-response" not in props
        await self._client.write_gatt_char(self._objs[uuid], bytes(data), response=response)

    async def disconnect(self) -> None:
        """Close the link completely. bleak closes the Windows session in several steps, and an
        unfinished close keeps the heater's only connection, so a cancelled caller can't cut it short."""
        client, self._client = self._client, None
        if client is not None:
            previous = self._closing

            async def close() -> None:
                if previous is not None and not previous.done():
                    await asyncio.wait({previous})
                try:
                    await client.disconnect()
                except Exception:
                    pass
            self._closing = asyncio.get_running_loop().create_task(close())
        if self._closing is not None:
            await asyncio.shield(self._closing)
