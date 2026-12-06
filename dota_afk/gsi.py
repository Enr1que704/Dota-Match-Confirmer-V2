"""Valve Game State Integration: config install and a local listener."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)
MAX_BODY = 2 * 1024 * 1024
CFG_NAME = "gamestate_integration_dota_afk.cfg"


def steam_libraries() -> list[Path]:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
        steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    libs = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        for match in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            path = Path(match.replace("\\\\", "\\"))
            if path not in libs:
                libs.append(path)
    return libs


def find_dota_dir(libraries: list[Path] | None = None) -> Path | None:
    for lib in libraries if libraries is not None else steam_libraries():
        candidate = lib / "steamapps" / "common" / "dota 2 beta" / "game" / "dota"
        if candidate.is_dir():
            return candidate
    return None


def render_cfg(port: int, token: str) -> str:
    return f'''"dota_afk"
{{
    "uri"       "http://127.0.0.1:{port}/"
    "timeout"   "5.0"
    "buffer"    "0.1"
    "throttle"  "0.25"
    "heartbeat" "30.0"
    "data"
    {{
        "provider" "1"
        "map"      "1"
        "player"   "1"
        "hero"     "1"
        "draft"    "1"
    }}
    "auth"
    {{
        "token" "{token}"
    }}
}}
'''


def install_cfg(dota_dir: Path, port: int, token: str) -> Path:
    """Writes only this tool's own config file inside Dota's GSI folder."""
    folder = dota_dir / "cfg" / "gamestate_integration"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / CFG_NAME
    path.write_text(render_cfg(port, token), encoding="utf-8")
    return path


class GSIServer:
    """Accepts authenticated state posts on localhost and records them raw."""

    def __init__(self, port: int, token: str, on_state: Callable[[dict], None], record_path: Path | None = None):
        self.on_state = on_state
        self.token = token
        self.record_path = record_path
        self.last_seen: float | None = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                if length <= 0 or length > MAX_BODY:
                    self.send_response(413)
                    self.end_headers()
                    return
                body = self.rfile.read(length)
                self.send_response(200)
                self.end_headers()
                outer._handle(body)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def _handle(self, body: bytes) -> None:
        try:
            state = json.loads(body)
        except ValueError:
            log.warning("Ignored a GSI post that wasn't valid JSON")
            return
        if not isinstance(state, dict) or (state.get("auth") or {}).get("token") != self.token:
            log.warning("Ignored a GSI post with a bad token")
            return
        self.last_seen = time.monotonic()
        state.pop("auth", None)
        if self.record_path:
            with self.record_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.time(), "state": state}) + "\n")
        try:
            self.on_state(state)
        except Exception:
            log.exception("GSI state handler failed")

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
