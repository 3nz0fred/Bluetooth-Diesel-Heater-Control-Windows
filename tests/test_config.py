import json

from heater_app import config


def test_migrates_legacy_settings_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / "SunsterHeater" / "settings.json"
    old.parent.mkdir()
    old.write_text(json.dumps({"pin": 4321, "style": "colourful"}), encoding="utf-8")

    assert config.migrate_legacy_settings() is True

    new = tmp_path / "BluetoothDieselHeaterControl" / "settings.json"
    assert new.is_file()
    assert old.is_file()  # the old copy is left in place
    cfg = config.load()
    assert cfg["pin"] == 4321 and cfg["style"] == "colourful"
    assert config.config_path() == new


def test_migration_does_not_overwrite_new_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / "SunsterHeater" / "settings.json"
    new = tmp_path / "BluetoothDieselHeaterControl" / "settings.json"
    old.parent.mkdir()
    new.parent.mkdir()
    old.write_text(json.dumps({"pin": 1111}), encoding="utf-8")
    new.write_text(json.dumps({"pin": 2222}), encoding="utf-8")

    assert config.migrate_legacy_settings() is False
    assert config.load()["pin"] == 2222


def test_migration_is_noop_without_legacy_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.migrate_legacy_settings() is False
    assert config.load()["pin"] == config.DEFAULTS["pin"]
    assert not (tmp_path / "BluetoothDieselHeaterControl" / "settings.json").exists()


def test_new_defaults_preserve_existing_user_settings(tmp_path):
    p = tmp_path / "settings.json"
    fresh = config.load(p)
    assert fresh["look_mode"] == "system"
    assert fresh["look_colour"] == "slate"
    assert fresh["look_surface"] == "glass"
    assert fresh["calm_visuals"] is True

    p.write_text('{"look_mode": "dark", "look_colour": "ember", "look_surface": "glass", "calm_visuals": false}', encoding="utf-8")
    existing = config.load(p)
    assert existing["look_mode"] == "dark"
    assert existing["look_colour"] == "ember"
    assert existing["look_surface"] == "glass"
    assert existing["calm_visuals"] is False


def test_display_settings_are_checked():
    d = config.DEFAULTS
    assert (d["units"], d["clock_12h"], d["label_fuel"], d["label_soot"]) == ("", False, True, True)
    for good in ("", "metric", "imperial", "us"):
        assert config.coerce("units", good, "metric") == good
    assert config.coerce("units", "furlongs", "us") == "us"
    for key in ("clock_12h", "label_fuel", "label_soot"):
        assert config.coerce(key, True, False) is True and config.coerce(key, "yes", False) is False
