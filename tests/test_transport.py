"""The Windows Bluetooth layer, with bleak replaced by a stand-in that closes in steps like the real one."""
import asyncio

import pytest

from heater_app import transport as tr

ADDR = "AA:BB:CC:DD:EE:FF"


class Dev:
    address = ADDR


class Client:
    made = []

    def __init__(self, device, timeout, disconnected_callback):
        self.device, self.cb, self.closed, self.services = device, disconnected_callback, False, []
        Client.made.append(self)

    async def connect(self):
        if Client.fail:
            raise OSError("no")

    async def start_notify(self, characteristic, callback):
        self.notify = callback

    async def disconnect(self):
        self.cb(self)
        await asyncio.sleep(0.05)
        self.closed = True


class Scanner:
    scans = 0
    found = Dev()

    @staticmethod
    async def find_device_by_filter(wanted, timeout):
        Scanner.scans += 1
        dev = Scanner.found
        adv = type("Adv", (), {"manufacturer_data": {0x02EC: b"\x01\x02"}})
        return dev if dev is not None and wanted(dev, adv) else None


@pytest.fixture(autouse=True)
def bleak(monkeypatch):
    Client.made, Client.fail, Scanner.scans, Scanner.found = [], False, 0, Dev()
    monkeypatch.setattr(tr, "BleakClient", Client)
    monkeypatch.setattr(tr, "BleakScanner", Scanner)


def test_cancelled_close_still_finishes():
    async def go():
        t = tr.BleTransport()
        await t.connect(ADDR, None, lambda: None)
        task = asyncio.create_task(t.disconnect())
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0.1)
        assert Client.made[0].closed
    asyncio.run(go())


def test_new_link_waits_for_the_old_one_to_close():
    async def go():
        t = tr.BleTransport()
        await t.connect(ADDR, None, lambda: None)
        await t.connect(ADDR, None, lambda: None)
        assert Client.made[0].closed and len(Client.made) == 2
    asyncio.run(go())


def test_late_callback_from_an_old_link_is_ignored():
    async def go():
        lost = []
        t = tr.BleTransport()
        await t.connect(ADDR, None, lambda: lost.append(1))
        await t.connect(ADDR, None, lambda: lost.append(2))
        Client.made[0].cb(Client.made[0])
        await asyncio.sleep(0.01)
        assert lost == []
        Client.made[1].cb(Client.made[1])
        await asyncio.sleep(0.01)
        assert lost == [2]
    asyncio.run(go())


def test_late_notification_cannot_reach_new_subscription():
    async def go():
        t = tr.BleTransport()
        old, new = [], []
        for reports in (old, new):
            await t.connect(ADDR, reports.append, lambda: None)
            t._objs["status"] = object()
            await t.start_notify("status")
        Client.made[0].notify(None, b"running")
        Client.made[1].notify(None, b"off")
        assert new == [b"off"]
    asyncio.run(go())


def test_reconnect_skips_the_scan_once_then_scans_again():
    async def go():
        t = tr.BleTransport()
        await t.connect(ADDR, None, lambda: None)
        await t.connect(ADDR, None, lambda: None)
        assert Scanner.scans == 1
        Client.fail = True
        with pytest.raises(OSError):
            await t.connect(ADDR, None, lambda: None)
        Client.fail = False
        await t.connect(ADDR, None, lambda: None)
        assert Scanner.scans == 2
    asyncio.run(go())


def test_missing_heater_is_reported_as_not_found():
    from heater_app.controller import NOT_FOUND, connect_error_text
    Scanner.found = None

    async def go():
        with pytest.raises(Exception) as e:
            await tr.BleTransport().connect(ADDR, None, lambda: None)
        assert connect_error_text(e.value, "Heater") == NOT_FOUND.format(name="Heater")
    asyncio.run(go())


def test_the_advertised_maker_data_is_kept():
    assert tr.advert_hex({0x02EC: b"\x01\x02", 0x01: b"\xff"}) == "0100FF" + "EC020102" and tr.advert_hex({}) == ""
