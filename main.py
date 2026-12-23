"""Bluetooth Diesel Heater Control — Windows desktop app entry point.

    BluetoothDieselHeaterControl.exe            normal window
    BluetoothDieselHeaterControl.exe --demo     start straight into the simulated heater
    python main.py --dev [port]  serve the UI on http://127.0.0.1:<port>/ for browser previews
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from heater_app import APP_NAME, __version__, config, power
from heater_app.api import PUBLIC, Api
from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from heater_app.updater import AppUpdater

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".json": "application/json"}


def web_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "heater_app" / "web"


def window_size(default=(1220, 820), minimum=(960, 680)):
    """Fit the window to the primary screen (pywebview sizes are in logical px)."""
    try:
        import webview
        screen = webview.screens[0]
        scale = getattr(screen, "scale", 1.0) or 1.0
        avail_w, avail_h = screen.width / scale - 40, screen.height / scale - 90
        w, h = int(min(default[0], avail_w)), int(min(default[1], avail_h))
        return (w, h), (min(minimum[0], w), min(minimum[1], h))
    except Exception:
        return default, minimum


def run_dev_server(api: Api, port: int) -> None:
    root = web_dir().resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            rel = self.path.split("?", 1)[0].lstrip("/") or "index.html"
            target = (root / rel).resolve()
            if root not in target.parents or not target.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, target.read_bytes(), MIME.get(target.suffix, "application/octet-stream"))

        def do_POST(self):
            name = self.path[len("/api/"):] if self.path.startswith("/api/") else ""
            if name not in PUBLIC:
                return self._send(404, b"{}", "application/json")
            # Block cross-site requests: a JSON content type forces a CORS preflight
            # (which this server never answers), and the Origin must be this server.
            origin = self.headers.get("Origin")
            if (not (self.headers.get("Content-Type") or "").startswith("application/json")
                    or (origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"))):
                return self._send(403, b'{"ok": false, "error": "forbidden"}', "application/json")
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                result = getattr(api, name)(*body.get("args", []))
                self._send(200, json.dumps(result).encode(), "application/json")
            except Exception as e:  # surface errors to the UI like pywebview would
                self._send(500, json.dumps({"ok": False, "error": str(e)}).encode(), "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    if sys.stdout:
        print(f"{APP_NAME} dev UI on http://127.0.0.1:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(prog="BluetoothDieselHeaterControl")
    parser.add_argument("--dev", nargs="?", const=5173, type=int, metavar="PORT")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()

    cfg = config.load()
    controller = HeaterController(
        cfg,
        save_config=config.save,
        usage_path=config.config_path().with_name("usage.json"),
        program_store=ProgramStore(config.config_path().with_name("programme.json")),
    )
    window_ref = [None]

    def _on_update_launch_exit() -> None:
        win = window_ref[0]
        if win is not None:
            threading.Timer(0.15, win.destroy).start()

    updater = AppUpdater(
        __version__,
        config.config_path().with_name("updates"),
        lambda: controller.snapshot(0),
        on_launch_exit=_on_update_launch_exit,
        before_launch=controller.disconnect,
    )
    api = Api(controller, cfg, updater=updater)
    if args.demo:
        controller.start_demo()
    elif not controller.resume_saved() and cfg.get("auto_connect") and cfg.get("last_device"):
        controller.connect(cfg["last_device"], cfg.get("last_device_name") or None, retry=True)

    # Lid closed / Sleep: finish programmes first so the heater isn't left at full power
    power.on_suspend(controller.prepare_for_sleep)
    threading.Thread(
        target=updater.auto_check_if_due,
        args=(bool(cfg.get("update_check", False)),),
        daemon=True,
    ).start()

    try:
        if args.dev is not None:
            run_dev_server(api, args.dev)
        else:
            import webview
            (width, height), min_size = window_size()
            window = webview.create_window(
                APP_NAME, url=str(web_dir() / "index.html"), js_api=api,
                width=width, height=height, min_size=min_size, background_color="#0b1220")
            window_ref[0] = window
            api._window = window
            webview.start(http_server=True)
    finally:
        controller.shutdown()  # frees the heater for the phone app
        power.unregister()


if __name__ == "__main__":
    main()
