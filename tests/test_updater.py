"""Tests for heater_app.updater (versioning, release parsing, URL/redirect security, lifecycle)."""
from __future__ import annotations

import io
import json
import os
import time
import urllib.error
import urllib.request
from email.message import Message

import pytest

from heater_app import updater
from heater_app.updater import (
    DAY_S,
    MAX_DOWNLOAD_BYTES,
    AppUpdater,
    SafeRedirectHandler,
    auto_check_due,
    is_allowed_download_url,
    is_newer_version,
    parse_release,
    parse_version,
    update_blocked_reason,
)


def _wait_until(pred, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


class _FakeResponse:
    def __init__(self, payload: bytes, headers: dict | None = None):
        self._buf = io.BytesIO(payload)
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeOpener:
    def __init__(self, handler):
        self._handler = handler

    def open(self, req, timeout=15.0):
        return self._handler(req, timeout)


def test_parse_version_and_comparison():
    assert parse_version("v2.4.0") == (2, 4, 0)
    assert parse_version("2.10.3") == (2, 10, 3)
    assert parse_version("  V3.0  ") == (3, 0)
    assert parse_version("") is None
    assert parse_version("v2.4.0-beta.1") is None
    assert parse_version(None) is None

    assert is_newer_version("v2.5.0", "2.4.0") is True
    assert is_newer_version("v2.10.0", "v2.4.9") is True
    assert is_newer_version("2.4.0", "2.4") is False
    assert is_newer_version("v2.4.0", "2.4.0") is False
    assert is_newer_version("v2.3.9", "2.4.0") is False
    assert is_newer_version("invalid", "2.4.0") is False


def test_is_allowed_download_url():
    assert is_allowed_download_url("https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/download/v2.5.0/a.exe")
    assert is_allowed_download_url("https://objects.githubusercontent.com/github-production-release-asset-2e65be/a.exe")
    assert is_allowed_download_url("https://release-assets.githubusercontent.com/some/path/a.exe")

    assert not is_allowed_download_url("http://github.com/3nz0fred/repo/releases/download/v2.5.0/a.exe")
    assert not is_allowed_download_url("https://github.com@evil.com/a.exe")
    assert not is_allowed_download_url("https://user:pass@github.com/a.exe")
    assert not is_allowed_download_url("https://evil.com/a.exe")
    assert not is_allowed_download_url("https://api.github.com/repos/a/b")
    assert not is_allowed_download_url("")
    assert not is_allowed_download_url(None)


def test_parse_release_draft_assets_and_size():
    base_url = "https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/download/v2.5.0/"

    # Drafts are ignored
    assert parse_release({
        "tag_name": "v2.5.0",
        "draft": True,
        "assets": [{"name": "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe", "browser_download_url": base_url + "s.exe", "size": 1000}],
    }, "2.4.0") is None

    # Not newer -> None
    assert parse_release({
        "tag_name": "v2.4.0",
        "draft": False,
        "assets": [{"name": "BluetoothDieselHeaterControl-2.4.0-win64-setup.exe", "browser_download_url": base_url + "s.exe", "size": 1000}],
    }, "2.4.0") is None

    # Prefers -win64-setup.exe over -win64.exe and generic .exe
    rel = parse_release({
        "tag_name": "v2.5.0",
        "draft": False,
        "body": "Bug fixes",
        "assets": [
            {"name": "BluetoothDieselHeaterControl-custom.exe", "browser_download_url": base_url + "c.exe", "size": 500},
            {"name": "BluetoothDieselHeaterControl-2.5.0-win64.exe", "browser_download_url": base_url + "p.exe", "size": 600},
            {"name": "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe", "browser_download_url": base_url + "s.exe", "size": 700},
        ],
    }, "2.4.0")
    assert rel is not None
    assert rel["version"] == "2.5.0"
    assert rel["asset_name"] == "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe"
    assert rel["size"] == 700

    # Falls back to -win64.exe, then generic BluetoothDieselHeaterControl-*.exe
    rel2 = parse_release({
        "tag_name": "v2.5.0",
        "draft": False,
        "assets": [
            {"name": "BluetoothDieselHeaterControl-extra.exe", "browser_download_url": base_url + "e.exe", "size": 500},
            {"name": "BluetoothDieselHeaterControl-2.5.0-win64.exe", "browser_download_url": base_url + "p.exe", "size": 600},
        ],
    }, "2.4.0")
    assert rel2["asset_name"] == "BluetoothDieselHeaterControl-2.5.0-win64.exe"

    rel3 = parse_release({
        "tag_name": "v2.5.0",
        "draft": False,
        "assets": [
            {"name": "notes.txt", "browser_download_url": base_url + "notes.txt", "size": 100},
            {"name": "BluetoothDieselHeaterControl-beta.exe", "browser_download_url": base_url + "b.exe", "size": 800},
        ],
    }, "2.4.0")
    assert rel3["asset_name"] == "BluetoothDieselHeaterControl-beta.exe"

    # Rejects oversized assets and untrusted URLs
    assert parse_release({
        "tag_name": "v2.5.0",
        "draft": False,
        "assets": [
            {"name": "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe", "browser_download_url": base_url + "s.exe", "size": MAX_DOWNLOAD_BYTES + 1},
            {"name": "BluetoothDieselHeaterControl-2.5.0-win64.exe", "browser_download_url": "https://evil.com/p.exe", "size": 1000},
        ],
    }, "2.4.0") is None


def test_redirect_handler_validates_target():
    handler = SafeRedirectHandler()
    req = urllib.request.Request("https://github.com/3nz0fred/repo/releases/download/v2.5.0/app.exe")
    headers = Message()

    redirected = handler.redirect_request(
        req, None, 302, "Found", headers,
        "https://objects.githubusercontent.com/github-production-release-asset/app.exe",
    )
    assert redirected is not None
    assert redirected.full_url.startswith("https://objects.githubusercontent.com/")

    for bad in (
        "http://objects.githubusercontent.com/app.exe",
        "https://github.com@evil.com/app.exe",
        "https://evil.com/app.exe",
        "/relative/path.exe",
    ):
        # Note: relative path resolves against github.com so it's allowed; non-github host/http/@ fails
        if bad.startswith("/"):
            res = handler.redirect_request(req, None, 302, "Found", headers, bad)
            assert res.full_url == "https://github.com/relative/path.exe"
        else:
            with pytest.raises(urllib.error.HTTPError):
                handler.redirect_request(req, None, 302, "Found", headers, bad)


def test_update_blocked_reason():
    assert update_blocked_reason(None) is None
    assert update_blocked_reason({}) is None
    assert update_blocked_reason({"program": {"program": None, "emergency": None}}) is None
    assert update_blocked_reason({"program": {"program": "turbo"}}) is not None
    assert update_blocked_reason({"program": {"program": None, "emergency": "sending"}}) is not None
    assert update_blocked_reason({"emergency": {"state": "sending"}}) is not None
    for ending in ("restore", "stop"):                       # not confirmed by the heater yet
        assert update_blocked_reason({"program": {"program": None, "finishing": ending}}) is not None
    assert update_blocked_reason({"program": {"program": None, "finishing": "failed"}}) is None
    assert update_blocked_reason({"emergency": {"state": "confirmed"}}) is None


def test_auto_check_due():
    assert auto_check_due(None, 100000.0) is True
    assert auto_check_due(0, 100000.0) is True
    assert auto_check_due(float("nan"), 100000.0) is True
    assert auto_check_due(10000.0, 10000.0 + DAY_S - 1.0) is False
    assert auto_check_due(10000.0, 10000.0 + DAY_S) is True


def test_updater_check_download_cancel_and_install(tmp_path, monkeypatch):
    asset_bytes = b"MZfake-installer-payload"
    release_payload = json.dumps({
        "tag_name": "v2.5.0",
        "draft": False,
        "body": "Release notes",
        "html_url": "https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v2.5.0",
        "assets": [{
            "name": "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe",
            "browser_download_url": "https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/download/v2.5.0/BluetoothDieselHeaterControl-2.5.0-win64-setup.exe",
            "size": len(asset_bytes),
        }],
    }).encode("utf-8")

    def fake_handler(req, timeout):
        if "api.github.com" in req.full_url:
            return _FakeResponse(release_payload)
        return _FakeResponse(asset_bytes, {"Content-Length": str(len(asset_bytes))})

    snap_state = {"program": {"program": None, "emergency": None}}
    launched = []
    exited = []
    events = []
    monkeypatch.setattr(os, "startfile", lambda p: (launched.append(p), events.append("launch")), raising=False)

    up = AppUpdater(
        "2.4.0",
        tmp_path / "updates",
        lambda: snap_state,
        on_launch_exit=lambda: (exited.append(True), events.append("exit")),
        before_launch=lambda: events.append("before"),
        opener_factory=lambda: _FakeOpener(fake_handler),
    )

    assert up.check()["ok"] is True
    assert _wait_until(lambda: up.snapshot()["state"] == "available")
    s = up.snapshot()
    assert s["latest_version"] == "2.5.0"
    assert s["asset_name"] == "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe"

    # auto_check_if_due should skip now since checked_at was just recorded
    assert up.auto_check_if_due(False)["skipped"] is True
    assert up.auto_check_if_due(True)["skipped"] is True

    assert up.download()["ok"] is True
    assert _wait_until(lambda: up.snapshot()["state"] == "ready")
    ready_snap = up.snapshot()
    assert ready_snap["progress"] == 1.0
    assert (tmp_path / "updates" / "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe").is_file()

    # Safety block prevents install and before_launch
    snap_state["program"]["program"] = "burn_off"
    blocked = up.install()
    assert blocked["ok"] is False
    assert not launched
    assert events == []

    # Unblock and verify path-escape guard
    snap_state["program"]["program"] = None
    evil = tmp_path / "outside.exe"
    evil.write_bytes(asset_bytes)
    with up._lock:
        saved_path = up._file_path
        up._file_path = str(evil)
    assert up.install()["ok"] is False
    assert events == []
    with up._lock:
        up._file_path = saved_path

    # Install calls before_launch strictly before launching, then on_launch_exit
    res = up.install()
    assert res == {"ok": True}
    assert len(launched) == 1
    assert exited == [True]
    assert events == ["before", "launch", "exit"]


def test_updater_silent_check_failure_stays_idle(tmp_path):
    def fail_handler(req, timeout):
        raise urllib.error.URLError("offline")

    up = AppUpdater(
        "2.4.0",
        tmp_path / "updates",
        lambda: {},
        opener_factory=lambda: _FakeOpener(fail_handler),
    )

    up.check(silent=True)
    assert _wait_until(lambda: up.snapshot()["state"] == "idle")
    assert up.snapshot()["error"] is None

    up.check(silent=False)
    assert _wait_until(lambda: up.snapshot()["state"] == "failed")
    assert "offline" in up.snapshot()["error"]


def test_updater_cancel_aborts_download(tmp_path):
    release_payload = json.dumps({
        "tag_name": "v2.5.0",
        "draft": False,
        "assets": [{
            "name": "BluetoothDieselHeaterControl-2.5.0-win64-setup.exe",
            "browser_download_url": "https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/download/v2.5.0/BluetoothDieselHeaterControl-2.5.0-win64-setup.exe",
            "size": 1024,
        }],
    }).encode("utf-8")

    class _SlowResponse:
        headers = Message()

        def read(self, n=-1):
            time.sleep(0.05)
            return b"x" * 16

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def handler(req, timeout):
        if "api.github.com" in req.full_url:
            return _FakeResponse(release_payload)
        return _SlowResponse()

    up = AppUpdater("2.4.0", tmp_path / "updates", lambda: {}, opener_factory=lambda: _FakeOpener(handler))
    up.check()
    assert _wait_until(lambda: up.snapshot()["state"] == "available")

    up.download()
    assert up.cancel()["state"] == "available"
    time.sleep(0.1)
    assert up.snapshot()["state"] == "available"
    assert not list((tmp_path / "updates").glob("*.exe"))


def test_beta_channel_order_and_opt_out(tmp_path):
    def release(version):
        return dict(tag_name="v" + version, prerelease="-beta." in version, assets=[
            dict(name=f"BluetoothDieselHeaterControl-{version}-win64-setup.exe",
                 browser_download_url="https://github.com/test/setup.exe", size=100)])
    rows = [release("3.4.0-beta.10"), release("3.4.0-beta.2"), release("3.3.0")]
    assert updater.channel_release(rows[0], "3.3.0", False) is None
    assert updater.channel_release(rows, "3.4.0-beta.1", True)["version"] == "3.4.0-beta.10"
    assert updater.channel_release(rows, "3.4.0", True) is None
    assert updater.channel_release(release("3.4.0"), "3.4.0-beta.10", False)
    create = lambda: AppUpdater("3.3.0", tmp_path, dict)
    assert not create().snapshot()["beta"]
    assert create().set_beta(True)["ok"]
    assert create().snapshot()["beta_requested"]
    assert not create().snapshot()["beta"]
    assert create().set_beta(True, acknowledgement=True)["ok"]
    saved = create()
    assert saved.snapshot()["beta"]
    saved._release = rows[0]
    assert saved.set_beta(False)["ok"]
    assert not saved.download()["ok"]
    assert not create().snapshot()["beta"]
    assert create().snapshot()["beta_acknowledged"]
    assert create().set_beta(True)["ok"]
    assert create().snapshot()["beta"]
    assert create().set_beta(False, acknowledgement=True)["ok"]
    assert not create().snapshot()["beta"]
