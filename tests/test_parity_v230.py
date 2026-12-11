"""Tests for v2.3.0 protocol, controller safety, log redaction, and config parity."""
import math
from pathlib import Path

from heater_app import config
from heater_app.api import Api, _redact_mac, _redact_tx_hex
from heater_app.controller import HeaterController
from heater_app.protocols.abba import ABBAProtocol
from heater_app.protocols.cbff import CBFFProtocol, build_feaa
from heater_app.protocols.neo import NeoProtocol


def test_neo_cleaning_level_target_and_config():
    p = NeoProtocol()
    f = bytearray(39)
    f[0], f[1] = 0x5A, 37
    f[3] = 170
    f[6] = 126
    f[15] = 4
    f[32], f[33] = 0, 100
    f[34] = 1
    f[35] = 20
    assert p.parse(bytes(f))
    assert p.state.phase == "cleaning"
    assert p.state.power_on is True
    assert p.state.info["Level target"] == "17 °C"

    cfg = bytearray(19)
    cfg[0], cfg[1] = 0x5C, 17
    cfg[4], cfg[5] = 8, 36
    cfg[13], cfg[14], cfg[15], cfg[16] = 2, 1, 10, 22
    p.parse(bytes(cfg))
    assert p.state.info["Work mode"] == "Max heat"
    assert p.state.info["Auto start/stop"] == "On"
    assert p.state.info["Tank"] == "10 L"
    assert p.state.info["Pump flow"] == "22 ml"


def test_cbff_temp_offset_minus_one_and_mac_length():
    p = CBFFProtocol(mac="DC:32:62:35:28:D3")
    assert p.mac == "DC32623528D3"
    bad = CBFFProtocol(mac="1234")
    assert bad.mac is None

    f = bytearray(47)
    f[:8] = b"\xfe\xaa\x00\x00\x2f\x00\x80\x00"
    f[10] = 0
    f[18], f[19] = 20, 0
    f[23], f[24] = 125, 0
    f[34] = 0xFF  # -1 signed temp_offset!
    f[46] = sum(f[:-1]) & 0xFF
    assert CBFFProtocol().parse(bytes(f))
    proto = CBFFProtocol()
    assert proto.parse(bytes(f))
    assert proto.state.settings["temp_offset"] == -1


def test_abba_cmd_level_clamps_out_of_range_state():
    p = ABBAProtocol()
    p.state.mode = "level"
    p.state.set_level = 255
    assert len(p.cmd_level(1)) <= 9


def test_config_v230_keys():
    c = dict(config.DEFAULTS)
    assert c["theme"] == "glass"
    assert c["update_check"] is False
    for theme in (
        "system", "light", "dark", "colourful", "neon", "glass",
        "colourful_light", "neon_light", "glass_light",
    ):
        assert config.coerce("theme", theme, c["theme"]) == theme
    assert config.coerce("theme", "invalid_theme", c["theme"]) == "glass"
    assert config.coerce("update_check", True, c["update_check"]) is True
    assert config.coerce("update_check", "yes", c["update_check"]) is False
    assert config.coerce("hints_dismissed", " programme_ending ", c["hints_dismissed"]) == "programme_ending"
    assert config.coerce("neon_glow", "#AA00FF", c["neon_glow"]) == "#aa00ff"
    assert config.coerce("neon_glow", "bad", c["neon_glow"]) == "#ff2bd6"
    assert config.coerce("calm_visuals", True, c["calm_visuals"]) is True
    assert config.coerce("diagnostics_log", False, c["diagnostics_log"]) is False


def test_controller_cooldown_and_nan_guards():
    c = HeaterController(dict(config.DEFAULTS))
    try:
        assert not c.set_temp(float("nan"))["ok"]
        assert not c.turbo(float("inf"))["ok"]
        assert not c.burn_off_now(99)["ok"]
    finally:
        c.shutdown()


def test_api_redaction_and_notices(tmp_path):
    assert _redact_mac("DC:32:62:35:28:D3") == "**:**:**:35:28:D3"
    assert _redact_tx_hex("aa 55 12 34 01 00 00 99") == "aa 55 ** ** 01 00 00 **"
    assert _redact_tx_hex("fe aa 00 00 0b 00 06 00 22 0c e7") == "fe aa 00 00 0b 00 06 00 ** ** **"
    assert _redact_tx_hex("29 0d 5c 00 11 22 33 44 05 f5 e1 00 01 aa bb") == "29 0d 5c 00 11 22 33 44 ** ** ** ** 01 ** **"
    c = HeaterController(dict(config.DEFAULTS))
    try:
        api = Api(c, dict(config.DEFAULTS), export_dir=tmp_path)
        res = api.third_party_notices()
        assert res["ok"] and "Majchrzak" in res["text"]
    finally:
        c.shutdown()
