#!/usr/bin/env python3
"""Minimal backend for Niri Connect PWA & Android APK."""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import threading
import time
from email.parser import BytesParser
from email.policy import default as email_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from input_uinput import VirtualInput
from screen_stream import ScreenStreamer

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = Path.home() / "Downloads" / "niri-connect"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get("NIRI_CONNECT_PORT", "8765"))
TOKEN_FILE = Path.home() / ".config" / "niri-connect" / "token"


def load_or_create_token() -> str:
    """Load auth token from ~/.config/niri-connect/token or generate a new one."""
    env_tok = os.environ.get("NIRI_CONNECT_TOKEN", "").strip()
    if env_tok:
        return env_tok
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.is_file():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(18)
    TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
    os.chmod(TOKEN_FILE, 0o600)
    return tok


AUTH_TOKEN = load_or_create_token()

STATE_LOCK = threading.Lock()
PHONE_STATE: dict[str, object] = {
    "battery": None,
    "charging": False,
    "call_state": "idle",
    "last_seen": 0.0,
    "ring": False,
    "open_url": "",
}
AUTO_CALL_PAUSED = False
AUTO_CALL_MUTED = False

try:
    VINPUT: VirtualInput | None = VirtualInput()
except Exception:
    VINPUT = None

STREAMER = ScreenStreamer()


def _runtime_env() -> dict[str, str]:
    """Ensure NIRI_SOCKET and WAYLAND_DISPLAY are present even when started before Niri."""
    env = dict(os.environ)
    runtime_dir = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    if not env.get("WAYLAND_DISPLAY"):
        socks = sorted(p.name for p in runtime_dir.glob("wayland-*") if not p.name.endswith(".lock"))
        if socks:
            env["WAYLAND_DISPLAY"] = socks[0]
    if not env.get("NIRI_SOCKET"):
        niri_socks = sorted(runtime_dir.glob("niri.*.sock"), key=lambda p: p.stat().st_mtime, reverse=True)
        if niri_socks:
            env["NIRI_SOCKET"] = str(niri_socks[0])
    return env


def run_cmd(cmd: list[str], input_text: str | None = None, timeout: float = 3.0) -> tuple[int, str]:
    """Run a local command safely and return (returncode, stdout)."""
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=_runtime_env(),
        )
        return proc.returncode, proc.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return 1, ""


def notify(title: str, body: str) -> None:
    """Send a desktop notification without blocking."""
    try:
        subprocess.Popen(
            ["notify-send", "-a", "Niri Connect", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def get_media_info() -> dict[str, str]:
    """Read current MPRIS player status and metadata."""
    rc, status = run_cmd(["playerctl", "status"])
    if rc != 0 or not status:
        return {"status": "Stopped", "title": "Ничего не играет", "artist": ""}
    _, title = run_cmd(["playerctl", "metadata", "title"])
    _, artist = run_cmd(["playerctl", "metadata", "artist"])
    return {
        "status": status,
        "title": title or "Без названия",
        "artist": artist,
    }


def get_volume_info() -> dict[str, object]:
    """Read default audio sink volume and mute state via wpctl."""
    rc, out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if rc != 0 or not out:
        return {"volume": 0, "muted": False}
    match = re.search(r"Volume:\s*([0-9.]+)", out)
    volume = round(float(match.group(1)) * 100) if match else 0
    return {"volume": volume, "muted": "[MUTED]" in out}


def get_dnd_status() -> bool:
    """Read DMS Do Not Disturb status."""
    rc, out = run_cmd(["dms", "ipc", "call", "notifications", "getDoNotDisturb"])
    return rc == 0 and out.lower() in {"on", "true", "1", "enabled"}


def get_clipboard_text() -> str:
    """Read current Wayland text clipboard (ignoring non-text/image payloads)."""
    rc, out = run_cmd(["wl-paste", "--no-newline", "--type", "text/plain;charset=utf-8"])
    if rc != 0:
        rc, out = run_cmd(["wl-paste", "--no-newline", "--type", "text/plain"])
    return out[:4000] if rc == 0 else ""


def set_clipboard_text(text: str) -> bool:
    """Write text to Wayland clipboard via wl-copy."""
    try:
        proc = subprocess.Popen(
            ["wl-copy"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_runtime_env(),
        )
        assert proc.stdin is not None
        proc.stdin.write(text.encode("utf-8"))
        proc.stdin.close()
        return True
    except OSError:
        return False


def get_niri_info() -> dict[str, str]:
    """Read active Niri workspace and focused window title."""
    rc, ws_out = run_cmd(["niri", "msg", "-j", "workspaces"])
    workspace = ""
    if rc == 0 and ws_out:
        try:
            for ws in json.loads(ws_out):
                if ws.get("is_active"):
                    workspace = str(ws.get("idx", ""))
                    break
        except json.JSONDecodeError:
            pass

    rc, win_out = run_cmd(["niri", "msg", "-j", "focused-window"])
    window_title = ""
    if rc == 0 and win_out:
        try:
            win = json.loads(win_out)
            if isinstance(win, dict):
                window_title = win.get("title") or win.get("app_id") or ""
        except json.JSONDecodeError:
            pass
    return {"workspace": workspace, "window": window_title[:80]}


def get_phone_snapshot() -> dict[str, object]:
    """Return current phone status including online freshness."""
    with STATE_LOCK:
        snap = dict(PHONE_STATE)
    last_seen = float(snap.get("last_seen") or 0.0)
    snap["connected"] = (time.time() - last_seen) < 20.0
    return snap


def handle_call_transition(new_state: str) -> None:
    """Auto-pause media & mute audio on incoming/active call, restore on idle."""
    global AUTO_CALL_PAUSED, AUTO_CALL_MUTED
    if new_state in {"ringing", "offhook"}:
        media = get_media_info()
        if media["status"] == "Playing":
            run_cmd(["playerctl", "pause"])
            AUTO_CALL_PAUSED = True
        vol = get_volume_info()
        if not vol.get("muted"):
            run_cmd(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"])
            AUTO_CALL_MUTED = True
        notify("Звонок на телефоне", "Медиа на паузе, звук приглушён")
    elif new_state == "idle":
        if AUTO_CALL_MUTED:
            run_cmd(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
            AUTO_CALL_MUTED = False
        if AUTO_CALL_PAUSED:
            run_cmd(["playerctl", "play"])
            AUTO_CALL_PAUSED = False


NIRI_ACTIONS: dict[str, list[str]] = {
    "overview": ["niri", "msg", "action", "toggle-overview"],
    "workspace-up": ["niri", "msg", "action", "focus-workspace-up"],
    "workspace-down": ["niri", "msg", "action", "focus-workspace-down"],
    "screenshot": ["niri", "msg", "action", "screenshot"],
    "dnd": ["dms", "ipc", "call", "notifications", "toggleDoNotDisturb"],
    "lock": ["dms", "ipc", "call", "lock", "lock"],
    "sleep": ["systemctl", "suspend"],
    "shutdown": ["systemctl", "poweroff"],
}

MEDIA_ACTIONS: dict[str, list[str]] = {
    "play-pause": ["playerctl", "play-pause"],
    "next": ["playerctl", "next"],
    "previous": ["playerctl", "previous"],
    "vol-up": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+", "-l", "1.0"],
    "vol-down": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
    "mute": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
}


class NiriConnectHandler(BaseHTTPRequestHandler):
    """HTTP request handler for API endpoints and static PWA assets."""

    server_version = "NiriConnect/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _is_authorized(self, query: str = "") -> bool:
        hdr = self.headers.get("X-Token", "").strip()
        if hdr and hmac.compare_digest(hdr, AUTH_TOKEN):
            return True
        qs = parse_qs(query)
        qtok = (qs.get("token") or [""])[0].strip()
        return bool(qtok and hmac.compare_digest(qtok, AUTH_TOKEN))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/") and not self._is_authorized(parsed.query):
            self._send_json({"error": "Unauthorized"}, HTTPStatus.UNAUTHORIZED)
            return

        if path == "/api/status":
            self._send_json(
                {
                    "host": os.uname().nodename,
                    "media": get_media_info(),
                    "audio": get_volume_info(),
                    "niri": get_niri_info(),
                    "dnd": get_dnd_status(),
                    "phone": get_phone_snapshot(),
                    "clipboard": get_clipboard_text(),
                    "uinput": VINPUT is not None,
                    "screen_streaming": STREAMER.is_running,
                    "screen_error": STREAMER.last_error,
                }
            )
            return

        if path == "/api/screen.mjpeg":
            self._stream_mjpeg()
            return

        if path == "/api/phone":
            self._send_json(get_phone_snapshot())
            return

        if path == "/api/clipboard":
            self._send_json({"text": get_clipboard_text()})
            return

        if path == "/api/files":
            files = sorted(
                (p for p in UPLOAD_DIR.iterdir() if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:20]
            self._send_json(
                {
                    "files": [
                        {"name": f.name, "size": f.stat().st_size}
                        for f in files
                    ]
                }
            )
            return

        if path.startswith("/api/files/"):
            filename = Path(unquote(path.removeprefix("/api/files/"))).name
            target = UPLOAD_DIR / filename
            if not target.is_file():
                self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(target.name)
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        rel = "index.html" if path == "/" else path.lstrip("/")
        static_file = (STATIC_DIR / rel).resolve()
        if not str(static_file).startswith(str(STATIC_DIR.resolve())) or not static_file.is_file():
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        mime, _ = mimetypes.guess_type(static_file.name)
        if static_file.suffix == ".apk":
            mime = "application/vnd.android.package-archive"
        data = static_file.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/") and not self._is_authorized(parsed.query):
            self._send_json({"error": "Unauthorized"}, HTTPStatus.UNAUTHORIZED)
            return

        if path == "/api/clipboard":
            data = self._read_json_body()
            text = str(data.get("text", ""))
            ok = set_clipboard_text(text)
            if ok and text:
                notify("Буфер обновлён с телефона", text[:80])
            self._send_json({"ok": ok})
            return

        if path == "/api/media":
            data = self._read_json_body()
            action = str(data.get("action", ""))
            if action == "vol-set":
                pct = max(0, min(100, int(data.get("value", 40))))  # type: ignore[arg-type]
                run_cmd(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct}%", "-l", "1.0"])
                self._send_json({"ok": True, "media": get_media_info(), "audio": get_volume_info()})
                return
            cmd = MEDIA_ACTIONS.get(action)
            if not cmd:
                self._send_json({"ok": False, "error": "Unknown action"}, HTTPStatus.BAD_REQUEST)
                return
            run_cmd(cmd)
            self._send_json({"ok": True, "media": get_media_info(), "audio": get_volume_info()})
            return

        if path == "/api/niri":
            data = self._read_json_body()
            action = str(data.get("action", ""))
            cmd = NIRI_ACTIONS.get(action)
            if not cmd:
                self._send_json({"ok": False, "error": "Unknown action"}, HTTPStatus.BAD_REQUEST)
                return
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_runtime_env())
            self._send_json({"ok": True})
            return

        if path == "/api/input":
            self._handle_input()
            return

        if path == "/api/phone":
            data = self._read_json_body()
            prev_call = "idle"
            with STATE_LOCK:
                prev_call = str(PHONE_STATE.get("call_state", "idle"))
                if "battery" in data and data["battery"] is not None:
                    PHONE_STATE["battery"] = int(data["battery"])  # type: ignore[arg-type]
                if "charging" in data:
                    PHONE_STATE["charging"] = bool(data["charging"])
                if "call_state" in data:
                    PHONE_STATE["call_state"] = str(data["call_state"])
                PHONE_STATE["last_seen"] = time.time()
                new_call = str(PHONE_STATE["call_state"])
            if new_call != prev_call:
                handle_call_transition(new_call)
            snap = get_phone_snapshot()
            with STATE_LOCK:
                PHONE_STATE["open_url"] = ""
            self._send_json(snap)
            return

        if path == "/api/notify":
            # Phone -> PC notification mirroring disabled by user preference.
            self._send_json({"ok": True, "ignored": True})
            return

        if path == "/api/open-url":
            data = self._read_json_body()
            url = str(data.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                self._send_json({"ok": False, "error": "Invalid URL"}, HTTPStatus.BAD_REQUEST)
                return
            with STATE_LOCK:
                PHONE_STATE["open_url"] = url
            self._send_json({"ok": True})
            return

        if path == "/api/ring":
            data = self._read_json_body()
            active = bool(data.get("active", True))
            with STATE_LOCK:
                PHONE_STATE["ring"] = active
            self._send_json({"ok": True, "ring": active})
            return

        if path == "/api/screen/start":
            ok, msg = STREAMER.start()
            self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/screen/stop":
            STREAMER.stop()
            self._send_json({"ok": True})
            return

        if path == "/api/files":
            self._handle_file_upload()
            return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _stream_mjpeg(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        seq = 0
        try:
            while STREAMER.is_running:
                seq, frame = STREAMER.wait_next_frame(seq, timeout=2.0)
                if not frame:
                    continue
                header = (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                )
                self.wfile.write(header + frame + b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _handle_input(self) -> None:
        if VINPUT is None:
            self._send_json({"ok": False, "error": "uinput unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
            return
        data = self._read_json_body()
        kind = str(data.get("type", ""))
        if kind == "move":
            VINPUT.move(int(data.get("dx", 0)), int(data.get("dy", 0)))  # type: ignore[arg-type]
        elif kind == "scroll":
            VINPUT.scroll(int(data.get("dy", 0)))  # type: ignore[arg-type]
        elif kind == "click":
            VINPUT.click(str(data.get("button", "left")))
        elif kind == "key":
            VINPUT.press_key(str(data.get("key", "")))
        elif kind == "text":
            VINPUT.type_text(str(data.get("text", "")))
        else:
            self._send_json({"ok": False, "error": "Unknown input type"}, HTTPStatus.BAD_REQUEST)
            return
        self._send_json({"ok": True})

    def _handle_file_upload(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or "multipart/form-data" not in content_type:
            self._send_json({"ok": False, "error": "Invalid upload"}, HTTPStatus.BAD_REQUEST)
            return

        raw_body = self.rfile.read(length)
        header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
        msg = BytesParser(policy=email_policy).parsebytes(header_bytes + raw_body)

        saved: list[str] = []
        for part in msg.iter_parts():
            filename = part.get_filename()
            if not filename:
                continue
            safe_name = Path(filename).name
            dest = UPLOAD_DIR / safe_name
            payload = part.get_payload(decode=True) or b""
            dest.write_bytes(payload)
            saved.append(safe_name)

        if not saved:
            self._send_json({"ok": False, "error": "No file part"}, HTTPStatus.BAD_REQUEST)
            return

        notify("Файл получен с телефона", f"{', '.join(saved)} → ~/Downloads/niri-connect")
        self._send_json({"ok": True, "saved": saved})


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), NiriConnectHandler)
    print(f"Niri Connect listening on http://0.0.0.0:{PORT} (uinput={'OK' if VINPUT else 'OFF'})")
    print(f"Files directory: {UPLOAD_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
