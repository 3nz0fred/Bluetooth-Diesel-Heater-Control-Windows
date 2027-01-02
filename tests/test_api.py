from pathlib import Path
import json
import time

from heater_app import config
from heater_app.api import Api
from heater_app.controller import HeaterController
from heater_app.simulator import SimTransport


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_config_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    cfg = config.load(path)
    assert cfg["pin"] == 1234 and cfg["theme"] == "glass"
    cfg["pin"] = 4321
    config.save(cfg, path)
    assert config.load(path)["pin"] == 4321


def test_corrupt_config_falls_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert config.load(path) == config.DEFAULTS


def test_api_roundtrip_demo(tmp_path):
    saved = []
    cfg = dict(config.DEFAULTS, poll_interval_s=0.05)
    ctrl = HeaterController(cfg, transport_factory=lambda a: SimTransport(time_scale=30))
    api = Api(ctrl, cfg, save=saved.append, export_dir=tmp_path)
    try:
        api.start_demo()
        assert wait_for(lambda: api.get_snapshot(0)["state"] is not None)
        snap = api.get_snapshot(0)
        json.dumps(snap)  # must be JSON-serialisable for the JS bridge
        assert api.power(True)["ok"] is True

        out = api.set_config({"pin": "4321", "theme": "dark", "bogus": 1, "poll_interval_s": "0.01"})
        assert out["pin"] == 4321 and out["theme"] == "dark"
        assert "bogus" not in out
        assert out["poll_interval_s"] == 0.25          # clamped to a sane minimum
        assert saved and saved[-1]["pin"] == 4321

        res = api.export_log()
        assert res["ok"] is True
        text = open(res["path"], encoding="utf-8").read()
        assert "status request" in text
    finally:
        ctrl.shutdown()


def test_load_coerces_hand_edited_values(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"poll_interval_s": "abc", "pin": "12x", "theme": 5, "auto_connect": "yes"}',
                    encoding="utf-8")
    cfg = config.load(path)
    assert cfg["poll_interval_s"] == 1.0 and cfg["pin"] == 1234 and cfg["theme"] == "glass"
    path.write_text('{"poll_interval_s": "2", "pin": "0042"}', encoding="utf-8")
    cfg = config.load(path)
    assert cfg["poll_interval_s"] == 2.0 and cfg["pin"] == 42


def test_changing_pin_while_connected_reconnects(tmp_path):
    from heater_app.simulator import SimHeater
    heater_pin = [1234]
    cfg = dict(config.DEFAULTS, poll_interval_s=0.05)
    ctrl = HeaterController(cfg, transport_factory=lambda a: SimTransport(
        time_scale=30, heater=SimHeater(pin=heater_pin[0])))
    api = Api(ctrl, cfg, save=lambda c: None, export_dir=tmp_path)
    try:
        api.connect("AA:BB:CC:DD:EE:01")
        assert wait_for(lambda: api.get_snapshot(0)["fresh"])
        heater_pin[0] = 4321                     # the heater's PIN was changed on its own panel
        out = api.set_config({"pin": "4321"})
        assert "reconnect" in out.get("notice", "").lower()
        assert "notice" not in api.get_config()
        assert wait_for(lambda: api.get_snapshot(0)["fresh"])          # back up with the new PIN
    finally:
        ctrl.shutdown()


def test_programme_and_style_settings_are_validated():
    cfg = dict(config.DEFAULTS)
    api = Api(None, cfg, save=lambda c: None)
    out = api.set_config({"style": "colourful", "burn_off_minutes": "45", "turbo_minutes": "0",
                          "burn_off_on_stop": True, "low_fuel_pct": 2, "fan_only_opt_in": "yes"})
    assert out["style"] == "colourful"
    assert out["burn_off_minutes"] == 45            # 1-60 allowed; clamped at 60
    assert api.set_config({"burn_off_minutes": "90"})["burn_off_minutes"] == 60
    assert out["turbo_minutes"] == 0                # 0 = until changed
    assert out["burn_off_on_stop"] is True
    assert out["low_fuel_pct"] == 5                 # clamped to 5-50
    assert out["fan_only_opt_in"] is False          # only real booleans
    assert api.set_config({"style": "neon"})["style"] == "colourful"


def test_infinity_in_settings_file_does_not_crash(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"poll_interval_s": Infinity, "burn_off_minutes": -Infinity, "low_fuel_pct": NaN}',
                    encoding="utf-8")
    cfg = config.load(path)
    assert cfg["poll_interval_s"] == 1.0 and cfg["burn_off_minutes"] == 10 and cfg["low_fuel_pct"] == 15


def test_set_config_rejects_bad_values():
    cfg = dict(config.DEFAULTS)
    api = Api(None, cfg, save=lambda c: None)
    out = api.set_config({"pin": "abc", "theme": "purple"})
    assert out["pin"] == 1234 and out["theme"] == "glass"


def test_api_updater_bridge():
    from heater_app.api import PUBLIC
    for name in ("get_update_state", "check_updates", "download_update", "cancel_update", "install_update"):
        assert name in PUBLIC

    api = Api(None, dict(config.DEFAULTS), save=lambda c: None)
    assert api.get_update_state()["state"] == "idle"
    assert api.check_updates()["ok"] is False
    assert api.download_update()["ok"] is False
    assert api.cancel_update()["ok"] is False
    assert api.install_update()["ok"] is False

    class FakeUpdater:
        def snapshot(self):
            return {"state": "available", "latest_version": "2.5.0"}

        def check(self, silent=False):
            return {"ok": True, "silent": silent}

        def download(self):
            return {"ok": True, "state": "downloading"}

        def cancel(self):
            return {"ok": True, "state": "available"}

        def install(self):
            return {"ok": True}

    wired = Api(None, dict(config.DEFAULTS), save=lambda c: None, updater=FakeUpdater())
    assert wired.get_update_state() == {"state": "available", "latest_version": "2.5.0"}
    assert wired.check_updates(True) == {"ok": True, "silent": True}
    assert wired.download_update() == {"ok": True, "state": "downloading"}
    assert wired.cancel_update() == {"ok": True, "state": "available"}
    assert wired.install_update() == {"ok": True}


def test_exported_log_hides_the_hcalory_pin():
    from heater_app.api import _redact_tx_hex
    from heater_app.protocols.hcalory import Hcalory2Protocol
    sent = Hcalory2Protocol(pin=4321).handshake()[0].hex(" ")
    assert _redact_tx_hex(sent) == "00 02 00 01 00 01 00 0a 0c 00 00 05 01 ** ** ** ** **"
    reply = "00 03 00 01 00 01 00 0b 0c 00 00 06 01 01 02 03 04 01 1e"      # the heater repeats the PIN
    assert _redact_tx_hex(reply) == "00 03 00 01 00 01 00 0b 0c 00 00 06 01 ** ** ** ** 01 **"
    status = "00 03 00 01 00 01 00 23 03 00 00 1a 00"
    assert _redact_tx_hex(status) == status


def test_exported_log_hides_the_pin_in_received_frames(tmp_path):
    class Ctrl:
        def snapshot(self, _since):
            return {"device": None, "family_label": "Hcalory (MVP2)", "state": None}

        def log_entries(self):
            return [{"t": 0.0, "dir": "rx", "note": "",
                     "hex": "00 03 00 01 00 01 00 0b 0c 00 00 06 01 01 02 03 04 01 1e"}]

    res = Api(Ctrl(), {}, save=lambda c: None, export_dir=tmp_path).export_log()
    text = open(res["path"], encoding="utf-8").read()
    assert "01 02 03 04" not in text and "0b 0c" in text


def test_exported_log_hides_an_address_inside_the_heater_name(tmp_path):
    class Ctrl:
        def snapshot(self, _since):
            return {"device": {"address": "AA:BB:CC:DD:EE:FF", "name": "BYD-AABBCCDDEEFF"},
                    "family_label": "AirHeaterBLE (AA66)", "state": None}

        def log_entries(self):
            return [{"t": 0.0, "dir": "info", "hex": "", "note": "Connecting to BYD-aabbccddeeff (AA:BB:CC:DD:EE:FF)"},
                    {"t": 0.0, "dir": "info", "hex": "", "note": "Service 0000ffe0-0000-1000-8000-00805f9b34fb"}]

    res = Api(Ctrl(), {}, save=lambda c: None, export_dir=tmp_path).export_log()
    text = open(res["path"], encoding="utf-8").read()
    assert "aabbcc" not in text.lower()
    assert "'name': 'BYD-******DDEEFF'" in text and "BYD-******ddeeff (**:**:**:DD:EE:FF)" in text
    assert "0000ffe0-0000-1000-8000-00805f9b34fb" in text        # a service id isn't an address


NEO_BOARD = "5d 17 01 00 11 22 33 44 55 66 77 00 00 01 2c 00 05 01 01 00 01 00 00 ab cd"


def _neo_log(tmp_path):
    class Ctrl:
        def snapshot(self, _since):
            return {"device": None, "family_label": "Neo", "state": {"phase": "off", "info": {
                "Serial number": "0011223344556677", "Board info": "00 11 22 33", "Ignitions": "5"}}}

        def log_entries(self):
            return [{"t": 0.0, "dir": "rx", "note": "", "hex": NEO_BOARD}, {"t": 0.0, "dir": "tx", "note": "aa", "hex": "aa 55 12 34 01 00 00 47"}]

    return Api(Ctrl(), {}, save=lambda c: None, export_dir=tmp_path)


def test_the_log_hides_serial_numbers(tmp_path):
    text = Path(_neo_log(tmp_path).export_log()["path"]).read_text(encoding="utf-8")
    assert "11 22 33" not in text and "001122" not in text and "ab cd" not in text
    assert "5d 17 01 ** ** ** ** ** ** ** ** 00 00 01 2c 00 05" in text and "'Ignitions': '5'" in text


def test_a_copied_log_hides_what_an_exported_one_hides(tmp_path):
    api = _neo_log(tmp_path)
    text = api.log_text()["text"]
    assert text == Path(api.export_log()["path"]).read_text(encoding="utf-8") and "12 34" not in text
    page = (Path(__file__).parent.parent / "heater_app/web/app.js").read_text(encoding="utf-8")
    copy = page[page.index("$('copyLog')"):page.index("$('exportLog')")]
    assert "log_text" in copy and "S.log" not in copy                 # the page's own list still has the PIN in it


def test_the_dev_page_may_call_all_it_uses():
    import re
    from pathlib import Path
    from heater_app.api import PUBLIC
    web = Path(__file__).parents[1] / "heater_app/web"
    used = {n for f in web.glob("*.js") for n in re.findall(r"bridge\.call\('(\w+)'", f.read_text(encoding="utf-8"))}
    assert len(used) > 20 and not used - set(PUBLIC)
