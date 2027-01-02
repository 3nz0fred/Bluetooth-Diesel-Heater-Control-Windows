"""The bridge the web UI calls (pywebview js_api, or the --dev HTTP bridge).
Every return value must be JSON-serialisable."""
from __future__ import annotations

import platform
import re
import time
import webbrowser
from pathlib import Path
from typing import Callable, Optional

from . import APP_NAME, BUILD_DATE, LICENSE, REVISION, __version__, config, support

PUBLIC = ("heater_action", "get_snapshot", "scan", "connect", "start_demo", "disconnect", "power", "set_mode",
          "set_level", "set_temp", "set_setting", "set_timers", "scene", "change_pin", "factory_reset", "prime_pump", "clear_error", "get_config", "set_config",
          "log_text", "export_log", "support_report", "save_support_report", "clear_log", "app_info", "third_party_notices", "open_url", "set_dark_titlebar",
          "turbo", "burn_off_now", "stop_heater", "cancel_program", "emergency_stop",
          "refill", "add_fuel", "set_tank", "set_fuel_left", "set_rates", "reset_run_total",
          "set_fuel_type", "reset_soot",
          "get_update_state", "set_beta_updates", "check_updates", "download_update", "cancel_update", "install_update")
_MAC_RE = re.compile(r"\b([0-9A-Fa-f]{2}(?::|-)){3}([0-9A-Fa-f]{2}(?::|-)[0-9A-Fa-f]{2}(?::|-)[0-9A-Fa-f]{2})\b")
# Some heaters carry their address in their name, such as BYD-AABBCCDDEEFF (but leave UUIDs alone).
_BARE_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])(?<![0-9A-Fa-f]{4}-)[0-9A-Fa-f]{6,}([0-9A-Fa-f]{6})(?![0-9A-Fa-f])")
_REPO_URL = "https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows"


def _redact_mac(text: str) -> str:
    text = _MAC_RE.sub(lambda m: f"**:**:**:{m.group(2)}", text)
    return _BARE_MAC_RE.sub(lambda m: f"******{m.group(1)}", text)


def _redact_hcalory_pin(hex_str: str) -> str:
    """Hcalory MVP2 sign-in: the PIN is in our message and repeated in the heater's reply."""
    parts = hex_str.split()
    if len(parts) >= 18 and parts[0] == "00" and parts[7] in ("0a", "0b") and parts[8] == "0c":
        for i in (13, 14, 15, 16, -1):
            parts[i] = "**"
        return " ".join(parts)
    return hex_str


def _redact_rx_hex(hex_str: str) -> str:
    """Replies that repeat a PIN or password: Hcalory's sign-in and Sunster Neo's settings."""
    parts = _redact_hcalory_pin(hex_str).split()
    if len(parts) > 2 and parts[0].lower() == "5d" and int(parts[1], 16) == len(parts) - 2:     # a Neo's serial number
        hide = range(3, 11) if len(parts) >= 23 else range(2, len(parts))
        return " ".join("**" if i in hide or i >= len(parts) - 2 else x for i, x in enumerate(parts))
    if len(parts) >= 23 and parts[0].lower() == "5c" and int(parts[1], 16) == len(parts) - 2:
        for i in (17, 18, 19, 20, -2, -1):       # the check bytes would give it away
            parts[i] = "**"
    return " ".join(parts)


def _redact_tx_hex(hex_str: str) -> str:
    parts = _redact_hcalory_pin(hex_str).strip().split()
    if len(parts) >= 8 and parts[0].lower() == "aa" and parts[1].lower() in ("55", "66"):
        parts[2] = "**"
        parts[3] = "**"
        parts[-1] = "**"
    elif len(parts) >= 11 and parts[:4] == ["fe", "aa", "00", "00"] and parts[6:8] == ["06", "00"]:
        parts[8] = "**"
        parts[9] = "**"
        parts[-1] = "**"
    elif len(parts) >= 14 and parts[:2] == ["29", "0d"]:
        for i in range(8, min(12, len(parts) - 2)):
            parts[i] = "**"
        parts[-2] = "**"
        parts[-1] = "**"
    return " ".join(parts)


class Api:
    def __init__(self, controller, cfg: dict, save: Callable[[dict], None] = config.save,
                 export_dir: Optional[Path] = None, updater=None) -> None:
        self._c = controller
        self._cfg = cfg
        self._save = save
        self._export_dir = Path(export_dir) if export_dir else Path.home() / "Documents" / "Bluetooth Diesel Heater Control"
        self._updater = updater
        self._report = ""    # the support report last shown
        self._window = None  # set by main for title-bar theming

    # -- heater -------------------------------------------------------------
    FIGURES = ("refill", "add_fuel", "set_tank", "set_fuel_left", "set_rates", "reset_run_total", "reset_soot")

    def heater_action(self, address, method, args):
        """Every action on one heater comes through here, with the address it was meant for."""
        if method in self.FIGURES and not address and self._c.idle():
            return getattr(self, method)(*args)              # the last heater's figures, with nothing connected
        if method not in self.FIGURES + ("set_timers", "scene", "change_pin", "factory_reset", "power", "set_mode", "set_level", "set_temp", "set_setting", "prime_pump",
                          "turbo", "burn_off_now", "stop_heater", "cancel_program", "emergency_stop"):
            return {"ok": False, "error": "Unknown heater action."}
        if method in ("change_pin", "factory_reset"):
            args = [*args, address]
        return self._c.for_heater(address, lambda: getattr(self, method)(*args))

    def get_snapshot(self, since=0):
        return self._c.snapshot(since)

    def scan(self):
        return self._c.scan()

    def connect(self, address, name=None):
        return self._c.connect(address, name)

    def start_demo(self):
        return self._c.start_demo()

    def disconnect(self):
        return self._c.disconnect()

    def power(self, on):
        return self._c.power(bool(on))

    def set_mode(self, mode):
        return self._c.set_mode(mode)

    def set_level(self, n):
        return self._c.set_level(n)

    def set_temp(self, c):
        return self._c.set_temp(c)

    def set_setting(self, key, value=0):
        return self._c.set_setting(key, value)

    def set_timers(self, items):
        return self._c.set_timers(items)

    def scene(self, action, scene, temp=None, diff=None):
        return self._c.scene(action, scene, temp, diff)

    def change_pin(self, new, address=None):
        return self._keep_pin(self._c.change_pin(new), address)

    def factory_reset(self, address=None):
        return self._keep_pin(self._c.factory_reset(), address)

    def _keep_pin(self, res, address):
        """The heater has it: save it here too, without a reconnect."""
        if "pin" in res:
            config.change(self._cfg, {"pin": res["pin"]}, address)
            try:
                self._save(self._cfg)
            except OSError:
                return {**res, "notice": "The PIN couldn't be saved here. Note it down."}
        return res

    def prime_pump(self, start):
        return self._c.prime_pump(bool(start))

    # programmes
    def turbo(self, minutes=None):
        return self._c.turbo(minutes)

    def burn_off_now(self, minutes=None):
        return self._c.burn_off_now(minutes)

    def stop_heater(self, skip_burn_off=False):
        return self._c.stop_heater(bool(skip_burn_off))

    def cancel_program(self):
        return self._c.cancel_program()

    def emergency_stop(self):
        return self._c.emergency_stop()

    # run time & fuel
    def refill(self, litres_added=None):
        return self._c.refill(litres_added)

    def add_fuel(self, litres):
        return self._c.add_fuel(litres)

    def set_tank(self, litres):
        return self._c.set_tank(litres)

    def set_fuel_left(self, litres):
        return self._c.set_fuel_left(litres)

    def set_rates(self, lph_min, lph_max):
        return self._c.set_rates(lph_min, lph_max)

    def reset_run_total(self):
        return self._c.reset_run_total()

    def set_fuel_type(self, fuel_type):
        return self._c.set_fuel_type(str(fuel_type))

    def reset_soot(self):
        return self._c.reset_soot()

    def clear_error(self):
        self._c.clear_error()
        return {"ok": True}

    # -- app config -----------------------------------------------------------
    def get_config(self):
        return dict(self._cfg)

    def set_config(self, patch, address=None):
        """`address`: the heater a PIN, password or typed address in the patch belongs to."""
        def in_use():
            cfg = self._c.own_config() if self._c is not None else self._cfg
            return [cfg.get(k) for k in config.DETAILS]
        before = in_use()
        config.change(self._cfg, patch, address)
        try:
            self._save(self._cfg)
        except OSError:
            pass
        if self._c is not None:
            self._c.apply_options()
        out = dict(self._cfg)
        if in_use() != before and self._c is not None and self._c.reconnect():
            out["notice"] = "Saved. Reconnecting to the heater to use the new details."
        return out

    def app_info(self):
        return {"name": APP_NAME, "version": __version__, "revision": REVISION,
                "build_date": BUILD_DATE, "license": LICENSE}

    def third_party_notices(self):
        for base in (Path(__file__).resolve().parent.parent, Path(getattr(__import__("sys"), "_MEIPASS", "."))):
            p = base / "THIRD_PARTY_NOTICES.md"
            if p.is_file():
                try:
                    return {"ok": True, "text": p.read_text(encoding="utf-8")}
                except OSError as e:
                    return {"ok": False, "error": str(e)}
        return {"ok": False, "error": "THIRD_PARTY_NOTICES.md not found."}

    def open_url(self, url: str):
        u = str(url or "").strip()
        if u != _REPO_URL and not u.startswith(_REPO_URL + "/"):
            return {"ok": False, "error": "Blocked external URL."}
        webbrowser.open(u)
        return {"ok": True}

    # -- diagnostics ----------------------------------------------------------
    def log_text(self):
        """The log as it is copied and exported, without what identifies the heater or opens it."""
        snap = self._c.snapshot(0)
        state = snap.get("state")
        if state and state.get("info"):
            state = {**state, "info": {k: "**" if k in support.PRIVATE_INFO else v for k, v in state["info"].items()}}
        lines = [f"{APP_NAME} {__version__} (revision {REVISION}) diagnostics log",
                 f"Device: {_redact_mac(str(snap.get('device')))}", f"Protocol: {snap.get('family_label')}",
                 f"State: {state}", ""]
        for e in self._c.log_entries():
            stamp = time.strftime("%H:%M:%S", time.localtime(e["t"])) + f".{int(e['t'] % 1 * 1000):03d}"
            hx = _redact_tx_hex(e["hex"]) if e["dir"] == "tx" else _redact_rx_hex(e["hex"])
            lines.append(f"{stamp}  {e['dir'].upper():5}  {hx:<150}  {_redact_mac(e['note'])}".rstrip())
        return {"ok": True, "text": "\n".join(lines) + "\n"}

    def export_log(self):
        try:
            self._export_dir.mkdir(parents=True, exist_ok=True)
            path = self._export_dir / time.strftime("heater-log-%Y%m%d-%H%M%S.txt")
            path.write_text(self.log_text()["text"], encoding="utf-8")
            return {"ok": True, "path": str(path)}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    def support_report(self):
        recording = bool(self._cfg.get("diagnostics_log", True))
        self._report = support.report(self._c.snapshot(0), self._c.report_history(), self._c.report_events(), __version__, REVISION,
                                      f"Windows {platform.version()}", time.time(), recording)
        return {"ok": True, "text": self._report}

    def save_support_report(self):
        """Saves exactly what was shown."""
        if not self._report:
            return {"ok": False, "error": "Open the report first."}
        try:
            self._export_dir.mkdir(parents=True, exist_ok=True)
            path = self._export_dir / time.strftime("heater-support-%Y%m%d-%H%M%S.txt")
            path.write_text(self._report, encoding="utf-8", newline="\n")
            return {"ok": True, "path": str(path)}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    def clear_log(self):
        self._c.clear_log()
        return {"ok": True}

    def set_dark_titlebar(self, dark):
        """Match the native Windows title bar to the UI theme (best effort)."""
        try:
            import ctypes
            hwnd = self._window.native.Handle.ToInt32()
            value = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old builds)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                    break
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # -- updates --------------------------------------------------------------
    def get_update_state(self):
        if self._updater is None:
            return {"state": "idle", "current_version": __version__, "supported": False, "error": None}
        return self._updater.snapshot()

    def set_beta_updates(self, enabled, acknowledgement=False):
        return self._updater.set_beta(enabled, acknowledgement) if self._updater else {"ok": False}

    def check_updates(self, silent=False):
        if self._updater is None:
            return {"ok": False, "error": "Updater unavailable."}
        return self._updater.check(silent=bool(silent))

    def download_update(self):
        if self._updater is None:
            return {"ok": False, "error": "Updater unavailable."}
        return self._updater.download()

    def cancel_update(self):
        if self._updater is None:
            return {"ok": False, "error": "Updater unavailable."}
        return self._updater.cancel()

    def install_update(self):
        if self._updater is None:
            return {"ok": False, "error": "Updater unavailable."}
        return self._updater.install()
