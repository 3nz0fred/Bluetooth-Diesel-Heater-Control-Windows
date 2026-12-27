"""Integrated GitHub Releases updater for Bluetooth Diesel Heater Control."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional, Tuple
from urllib.parse import urljoin, urlparse

REPO = "3nz0fred/Bluetooth-Diesel-Heater-Control-Windows"
RELEASES_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ALLOWED_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
DAY_S = 86400.0
REQUEST_TIMEOUT_S = 15.0
CHUNK_BYTES = 64 * 1024
STATE_FILE_NAME = "check_state.json"

_VERSION_RE = re.compile(r"^\s*v?(\d+(?:\.\d+)*)\s*$", re.IGNORECASE)
_FALLBACK_EXE_RE = re.compile(r"^BluetoothDieselHeaterControl-.+\.exe$")


def parse_version(tag: object) -> Optional[Tuple[int, ...]]:
    """Parse a release tag like 'v2.4.0' or '2.4.0' into an integer tuple."""
    if not isinstance(tag, str):
        return None
    m = _VERSION_RE.match(tag)
    if not m:
        return None
    return tuple(int(part) for part in m.group(1).split("."))


def is_newer_version(latest: object, current: object) -> bool:
    """Return True when `latest` parses to a strictly higher version than `current`."""
    def split(value):
        base, marker, suffix = str(value).strip().partition("-beta.")
        if marker and not re.fullmatch(r"[1-9][0-9]{0,8}", suffix):
            return None, 0
        return parse_version(base), int(suffix) if marker else math.inf

    lv, lb = split(latest)
    cv, cb = split(current)
    if lv is None or cv is None:
        return False
    width = max(len(lv), len(cv))
    return (lv + (0,) * (width - len(lv)), lb) > (cv + (0,) * (width - len(cv)), cb)


def is_allowed_download_url(url: object) -> bool:
    """Return True only for clean HTTPS URLs targeting an allowed GitHub download host."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if not parsed.netloc or "@" in parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower()
    return host in ALLOWED_HOSTS


def _select_asset(assets: list, version: str) -> Optional[dict]:
    """Choose the best valid .exe installer asset from a GitHub release asset list."""
    preferred_setup = f"BluetoothDieselHeaterControl-{version}-win64-setup.exe"
    preferred_portable = f"BluetoothDieselHeaterControl-{version}-win64.exe"

    valid = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        size = asset.get("size")
        if not name or not is_allowed_download_url(url):
            continue
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > MAX_DOWNLOAD_BYTES:
            continue
        valid.append({"name": name, "url": url, "size": size})

    for target_name in (preferred_setup, preferred_portable):
        for item in valid:
            if item["name"] == target_name:
                return item
    for item in valid:
        if _FALLBACK_EXE_RE.match(item["name"]):
            return item
    return None


def channel_release(data, current_version, beta):
    rows = data if beta and isinstance(data, list) else [data]
    best = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        tag = str(row.get("tag_name", ""))
        preview = "-beta." in tag
        if preview != bool(row.get("prerelease")) or (preview and not beta):
            continue
        candidate = parse_release(row, best["version"] if best else current_version)
        if candidate:
            best = candidate
    return best


def parse_release(data: object, current_version: str) -> Optional[dict]:
    """Extract an actionable update descriptor from GitHub release JSON, or None."""
    if not isinstance(data, dict) or data.get("draft"):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not is_newer_version(tag, current_version):
        return None
    ver = tag.lstrip("vV").strip()
    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    chosen = _select_asset(assets, ver)
    if chosen is None:
        return None
    return {
        "version": ver,
        "tag": tag,
        "asset_name": chosen["name"],
        "download_url": chosen["url"],
        "size": chosen["size"],
        "notes": str(data.get("body") or "").strip(),
        "release_url": str(data.get("html_url") or "").strip(),
        "published_at": str(data.get("published_at") or "").strip(),
    }


def update_blocked_reason(snap: Optional[dict]) -> Optional[str]:
    """Return a human-readable reason if installing an update is unsafe right now."""
    if not isinstance(snap, dict):
        return None
    prog = snap.get("program")
    if isinstance(prog, dict):
        if prog.get("program"):
            return "A heater programme is running. Wait until it finishes before updating."
        if prog.get("finishing") in ("restore", "stop"):
            return "The heater hasn't confirmed the end of the last programme or stop. Wait until it does before updating."
        prog_emerg = prog.get("emergency")
        if prog_emerg == "sending" or (isinstance(prog_emerg, dict) and prog_emerg.get("state") == "sending"):
            return "An emergency stop is in progress. Wait until the heater confirms it."
    emerg = snap.get("emergency")
    if emerg == "sending" or (isinstance(emerg, dict) and emerg.get("state") == "sending"):
        return "An emergency stop is in progress. Wait until the heater confirms it."
    return None


def auto_check_due(last_check_s: Optional[float], now_s: Optional[float] = None) -> bool:
    """Return True when at least DAY_S seconds have elapsed since the last check."""
    if last_check_s is None or isinstance(last_check_s, bool):
        return True
    try:
        last = float(last_check_s)
    except (TypeError, ValueError):
        return True
    if not math.isfinite(last) or last <= 0:
        return True
    now = time.time() if now_s is None else float(now_s)
    return (now - last) >= DAY_S


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every HTTP redirect target against `is_allowed_download_url`."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if not is_allowed_download_url(target):
            raise urllib.error.HTTPError(
                target, code, f"Blocked redirect to untrusted URL: {target}", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(SafeRedirectHandler())


class AppUpdater:
    """Thread-safe GitHub Releases checker, downloader, and installer launcher."""

    def __init__(
        self,
        current_version: str,
        updates_dir: Path,
        snap_fn: Callable[[], dict],
        on_launch_exit: Optional[Callable[[], None]] = None,
        before_launch: Optional[Callable[[], None]] = None,
        opener_factory: Callable[[], urllib.request.OpenerDirector] = _build_opener,
    ) -> None:
        self._current_version = str(current_version)
        self._updates_dir = Path(updates_dir)
        self._snap_fn = snap_fn
        self._on_launch_exit = on_launch_exit
        self._before_launch = before_launch
        self._opener_factory = opener_factory

        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._op_id = 0

        self._state = "idle"
        self._release: Optional[dict] = None
        self._latest_version: Optional[str] = None
        self._asset_name: Optional[str] = None
        self._size: Optional[int] = None
        self._downloaded = 0
        self._progress: Optional[float] = None
        self._notes = ""
        self._release_url: Optional[str] = None
        self._file_path: Optional[str] = None
        self._error: Optional[str] = None
        self._beta_requested = (self._updates_dir / "beta.enabled").is_file()
        self._beta_acknowledged = (self._updates_dir / "beta.acknowledged").is_file()
        self._checked_at: Optional[float] = self._load_last_check()

    def _state_file(self) -> Path:
        return self._updates_dir / STATE_FILE_NAME

    def _load_last_check(self) -> Optional[float]:
        try:
            data = json.loads(self._state_file().read_text(encoding="utf-8"))
            val = data.get("checked_at") if isinstance(data, dict) else None
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                return float(val)
        except (OSError, ValueError):
            pass
        return None

    def _save_last_check(self, ts: float) -> None:
        try:
            self._updates_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._state_file().with_suffix(".tmp")
            tmp.write_text(json.dumps({"checked_at": ts}), encoding="utf-8")
            os.replace(tmp, self._state_file())
        except OSError:
            pass

    def _safe_snap(self) -> dict:
        try:
            snap = self._snap_fn()
            return snap if isinstance(snap, dict) else {}
        except Exception:
            return {}

    def snapshot(self) -> dict:
        """Return a JSON-serialisable snapshot of current updater state."""
        blocked = update_blocked_reason(self._safe_snap())
        with self._lock:
            return {
                "state": self._state,
                "beta": self._beta,
                "beta_requested": self._beta_requested,
                "beta_acknowledged": self._beta_acknowledged,
                "current_version": self._current_version,
                "latest_version": self._latest_version,
                "asset_name": self._asset_name,
                "size": self._size,
                "downloaded": self._downloaded,
                "progress": self._progress,
                "notes": self._notes,
                "release_url": self._release_url,
                "file_path": self._file_path,
                "error": self._error,
                "checked_at": self._checked_at,
                "blocked_reason": blocked,
            }

    @property
    def _beta(self):
        return self._beta_requested and self._beta_acknowledged

    def set_beta(self, enabled, acknowledgement=False):
        with self._lock:
            if not isinstance(acknowledgement, bool):
                return {"ok": False, "error": "Invalid beta preference."}
            if self._state in ("checking", "downloading") or not isinstance(enabled, bool):
                return {"ok": False, "error": "Finish the current update check or download first."}
            flag = self._updates_dir / ("beta.acknowledged" if acknowledgement else "beta.enabled")
            try:
                if enabled:
                    flag.parent.mkdir(parents=True, exist_ok=True)
                    flag.touch()
                else:
                    flag.unlink(missing_ok=True)
            except OSError:
                return {"ok": False, "error": "Could not save the update channel."}
            if acknowledgement:
                self._beta_acknowledged = enabled
            else:
                self._beta_requested = enabled
            self._op_id += 1
            self._release = self._file_path = self._latest_version = self._asset_name = None
            self._notes = ""
            self._state = "idle"
            return {"ok": True}

    def check(self, silent: bool = False) -> dict:
        """Start an asynchronous check against GitHub Releases."""
        with self._lock:
            if self._state in ("checking", "downloading"):
                return {"ok": True, "state": self._state}
            self._op_id += 1
            op_id = self._op_id
            self._cancel_event.clear()
            self._state = "checking"
            self._error = None

        threading.Thread(target=self._run_check, args=(op_id, bool(silent)), daemon=True).start()
        return {"ok": True, "state": "checking"}

    def auto_check_if_due(self, enabled: bool) -> dict:
        """Trigger a silent update check if enabled and at least one day has passed."""
        if not enabled:
            return {"ok": False, "skipped": True}
        with self._lock:
            last = self._checked_at
        if not auto_check_due(last, time.time()):
            return {"ok": True, "skipped": True}
        return self.check(silent=True)

    def _run_check(self, op_id: int, silent: bool) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"BluetoothDieselHeaterControl/{self._current_version}",
        }
        url = RELEASES_API_URL.removesuffix("/latest") + "?per_page=30" if self._beta else RELEASES_API_URL
        req = urllib.request.Request(url, headers=headers)
        try:
            opener = self._opener_factory()
            with opener.open(req, timeout=REQUEST_TIMEOUT_S) as resp:
                raw = resp.read(MAX_DOWNLOAD_BYTES)
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            with self._lock:
                if op_id != self._op_id or self._cancel_event.is_set():
                    return
                if silent:
                    self._state = "idle"
                    self._error = None
                else:
                    self._state = "failed"
                    self._error = str(e)
            return

        now = time.time()
        release = channel_release(data, self._current_version, self._beta)
        with self._lock:
            if op_id != self._op_id or self._cancel_event.is_set():
                return
            self._checked_at = now
            self._save_last_check(now)
            if release is None:
                self._release = None
                tag_ver = str(data.get("tag_name") or "").lstrip("vV").strip() if isinstance(data, dict) else ""
                self._latest_version = tag_ver or self._current_version
                self._asset_name = None
                self._size = None
                self._downloaded = 0
                self._progress = None
                self._notes = ""
                self._release_url = None
                self._file_path = None
                self._error = None
                self._state = "up_to_date"
            else:
                self._release = release
                self._latest_version = release["version"]
                self._asset_name = release["asset_name"]
                self._size = release["size"]
                self._downloaded = 0
                self._progress = 0.0
                self._notes = release["notes"]
                self._release_url = release["release_url"]
                self._file_path = None
                self._error = None
                self._state = "available"

    def download(self) -> dict:
        """Download the currently discovered release asset into `updates_dir`."""
        with self._lock:
            if self._state == "downloading":
                return {"ok": True, "state": "downloading"}
            if not self._release:
                return {"ok": False, "error": "No update available to download."}
            if not is_allowed_download_url(self._release["download_url"]):
                return {"ok": False, "error": "Update download URL is not allowed."}
            release = dict(self._release)
            self._op_id += 1
            op_id = self._op_id
            self._cancel_event.clear()
            self._state = "downloading"
            self._downloaded = 0
            self._progress = 0.0
            self._file_path = None
            self._error = None

        threading.Thread(target=self._run_download, args=(op_id, release), daemon=True).start()
        return {"ok": True, "state": "downloading"}

    def _run_download(self, op_id: int, release: dict) -> None:
        safe_name = Path(release["asset_name"]).name
        if not safe_name or not safe_name.lower().endswith(".exe"):
            with self._lock:
                if op_id == self._op_id:
                    self._state = "failed"
                    self._error = "Invalid installer filename."
            return

        base_dir = self._updates_dir.resolve()
        dest_path = (base_dir / safe_name).resolve()
        tmp_path = (base_dir / f"{safe_name}.part").resolve()
        if base_dir not in dest_path.parents or base_dir not in tmp_path.parents:
            with self._lock:
                if op_id == self._op_id:
                    self._state = "failed"
                    self._error = "Invalid download destination."
            return

        self._updates_dir.mkdir(parents=True, exist_ok=True)
        headers = {"User-Agent": f"BluetoothDieselHeaterControl/{self._current_version}"}
        req = urllib.request.Request(release["download_url"], headers=headers)
        expected_size = release.get("size") or 0
        total_read = 0

        try:
            opener = self._opener_factory()
            with opener.open(req, timeout=REQUEST_TIMEOUT_S) as resp:
                content_len = resp.headers.get("Content-Length") if resp.headers else None
                if content_len is not None:
                    try:
                        if int(content_len) > MAX_DOWNLOAD_BYTES:
                            raise ValueError("Download exceeds maximum allowed size.")
                    except ValueError as exc:
                        if "maximum" in str(exc):
                            raise
                with open(tmp_path, "wb") as out_fp:
                    while True:
                        if self._cancel_event.is_set() or op_id != self._op_id:
                            raise RuntimeError("cancelled")
                        chunk = resp.read(CHUNK_BYTES)
                        if not chunk:
                            break
                        total_read += len(chunk)
                        if total_read > MAX_DOWNLOAD_BYTES:
                            raise ValueError("Download exceeds maximum allowed size.")
                        out_fp.write(chunk)
                        with self._lock:
                            if op_id != self._op_id or self._cancel_event.is_set():
                                raise RuntimeError("cancelled")
                            self._downloaded = total_read
                            if expected_size > 0:
                                self._progress = round(min(1.0, total_read / expected_size), 4)

            if total_read <= 0:
                raise ValueError("Downloaded file is empty.")
            os.replace(tmp_path, dest_path)
        except Exception as exc:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            with self._lock:
                if op_id == self._op_id and not self._cancel_event.is_set():
                    self._state = "failed"
                    self._error = str(exc)
            return

        with self._lock:
            if op_id != self._op_id or self._cancel_event.is_set():
                try:
                    if dest_path.exists():
                        dest_path.unlink()
                except OSError:
                    pass
                return
            self._file_path = str(dest_path)
            self._downloaded = total_read
            self._progress = 1.0
            self._error = None
            self._state = "ready"

    def cancel(self) -> dict:
        """Cancel an in-flight update check or download."""
        with self._lock:
            self._cancel_event.set()
            self._op_id += 1
            if self._state in ("checking", "downloading"):
                if self._release:
                    self._state = "available"
                    self._progress = 0.0
                else:
                    self._state = "idle"
                    self._progress = None
                self._downloaded = 0
                self._error = None
            return {"ok": True, "state": self._state}

    def install(self) -> dict:
        """Verify the downloaded installer and launch it, then trigger exit callback."""
        blocked = update_blocked_reason(self._safe_snap())
        if blocked:
            return {"ok": False, "error": blocked}

        with self._lock:
            if self._state != "ready" or not self._file_path:
                return {"ok": False, "error": "No downloaded update is ready to install."}
            file_path = self._file_path

        base_dir = self._updates_dir.resolve()
        target = Path(file_path).resolve()
        if base_dir not in target.parents:
            return {"ok": False, "error": "Update file is outside the updates directory."}
        if not target.is_file() or target.suffix.lower() != ".exe":
            return {"ok": False, "error": "Update installer file is missing or invalid."}
        try:
            size = target.stat().st_size
        except OSError as e:
            return {"ok": False, "error": f"Could not inspect update file: {e}"}
        if size <= 0 or size > MAX_DOWNLOAD_BYTES:
            return {"ok": False, "error": "Update file size exceeds allowed limit."}

        if self._before_launch is not None:
            try:
                self._before_launch()
            except Exception:
                pass

        try:
            if hasattr(os, "startfile"):
                os.startfile(str(target))
            else:
                subprocess.Popen([str(target)], close_fds=True)
        except OSError as e:
            return {"ok": False, "error": f"Could not launch installer: {e}"}

        if self._on_launch_exit is not None:
            try:
                self._on_launch_exit()
            except Exception:
                pass
        return {"ok": True}
