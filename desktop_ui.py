#!/usr/bin/env python3
"""Minimal GTK4 desktop companion window for Niri Connect."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import urllib.request
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

API_BASE = "http://127.0.0.1:8765"
SHARE_DIR = Path.home() / "Downloads" / "niri-connect"
SHARE_DIR.mkdir(parents=True, exist_ok=True)
TOKEN_FILE = Path.home() / ".config" / "niri-connect" / "token"


def read_token() -> str:
    return TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.is_file() else ""

CSS = b"""
window {
    background-color: #09090b;
    color: #f4f4f5;
}
.card {
    background-color: #18181b;
    border: 1px solid #27272a;
    border-radius: 14px;
    padding: 14px;
}
.title-label {
    font-size: 16px;
    font-weight: 700;
}
.muted {
    color: #a1a1aa;
    font-size: 12px;
}
.accent-btn {
    background-color: #0ea5e9;
    color: #09090b;
    font-weight: 600;
    border-radius: 10px;
    padding: 8px 12px;
}
.dark-btn {
    background-color: #27272a;
    color: #f4f4f5;
    border-radius: 10px;
    padding: 8px 12px;
}
.warn-btn {
    background-color: #451a03;
    color: #fcd34d;
    border: 1px solid #78350f;
    border-radius: 10px;
    padding: 8px 12px;
}
"""


def api_request(path: str, payload: dict | None = None) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    tok = read_token()
    if tok:
        headers["X-Token"] = tok
    req = urllib.request.Request(f"{API_BASE}{path}", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=2.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


class NiriConnectWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title="Niri Connect")
        self.set_default_size(380, 440)
        self.ringing = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.set_child(root)

        # Header card
        header_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        header_card.add_css_class("card")
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Телефон")
        title.add_css_class("title-label")
        title.set_halign(Gtk.Align.START)
        title.set_hexpand(True)
        self.status_label = Gtk.Label(label="Проверка...")
        self.status_label.add_css_class("muted")
        top_row.append(title)
        top_row.append(self.status_label)

        self.battery_label = Gtk.Label(label="Батарея: —")
        self.battery_label.add_css_class("muted")
        self.battery_label.set_halign(Gtk.Align.START)

        header_card.append(top_row)
        header_card.append(self.battery_label)
        root.append(header_card)

        # Quick actions card
        actions_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        actions_card.add_css_class("card")
        actions_title = Gtk.Label(label="Действия с телефоном")
        actions_title.add_css_class("muted")
        actions_title.set_halign(Gtk.Align.START)
        actions_card.append(actions_title)

        btn_grid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.ring_btn = Gtk.Button(label="Найти телефон")
        self.ring_btn.add_css_class("warn-btn")
        self.ring_btn.set_hexpand(True)
        self.ring_btn.connect("clicked", self.on_ring_clicked)

        self.scrcpy_btn = Gtk.Button(label="Экран (scrcpy)")
        self.scrcpy_btn.add_css_class("accent-btn")
        self.scrcpy_btn.set_hexpand(True)
        self.scrcpy_btn.connect("clicked", self.on_scrcpy_clicked)

        btn_grid.append(self.ring_btn)
        btn_grid.append(self.scrcpy_btn)
        actions_card.append(btn_grid)
        root.append(actions_card)

        # Files card
        files_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        files_card.add_css_class("card")
        files_title = Gtk.Label(label="Файлы и буфер")
        files_title.add_css_class("muted")
        files_title.set_halign(Gtk.Align.START)
        files_card.append(files_title)

        send_file_btn = Gtk.Button(label="Отправить файл на телефон")
        send_file_btn.add_css_class("dark-btn")
        send_file_btn.connect("clicked", self.on_send_file_clicked)

        open_dir_btn = Gtk.Button(label="Открыть папку ~/Downloads/niri-connect")
        open_dir_btn.add_css_class("dark-btn")
        open_dir_btn.connect("clicked", lambda *_: subprocess.Popen(["xdg-open", str(SHARE_DIR)]))

        copy_tok_btn = Gtk.Button(label="Скопировать токен доступа")
        copy_tok_btn.add_css_class("dark-btn")
        copy_tok_btn.connect("clicked", self.on_copy_token_clicked)

        files_card.append(send_file_btn)
        files_card.append(open_dir_btn)
        files_card.append(copy_tok_btn)
        root.append(files_card)

        # Info footer
        self.info_label = Gtk.Label(label="Сервер: http://192.168.1.61:8765")
        self.info_label.add_css_class("muted")
        self.info_label.set_wrap(True)
        root.append(self.info_label)

        self.refresh_async()
        GLib.timeout_add_seconds(3, self.on_tick)

    def on_tick(self) -> bool:
        self.refresh_async()
        return True

    def refresh_async(self) -> None:
        def worker() -> None:
            try:
                phone = api_request("/api/phone")
                GLib.idle_add(self.apply_phone_state, phone)
            except Exception:
                GLib.idle_add(self.apply_offline)

        threading.Thread(target=worker, daemon=True).start()

    def apply_offline(self) -> None:
        self.status_label.set_text("Сервер недоступен")
        self.battery_label.set_text("Запустите ~/dev/niri-connect/start.sh")

    def apply_phone_state(self, phone: dict) -> None:
        connected = bool(phone.get("connected"))
        self.status_label.set_text("Online" if connected else "Ожидание телефона")
        bat = phone.get("battery")
        bolt = " ⚡" if phone.get("charging") else ""
        if bat is not None:
            self.battery_label.set_text(f"Батарея: {bat}%{bolt}")
        else:
            self.battery_label.set_text("Батарея: нет данных (откройте APK)")

        self.ringing = bool(phone.get("ring"))
        self.ring_btn.set_label("Остановить звонок" if self.ringing else "Найти телефон")

    def on_ring_clicked(self, _btn: Gtk.Button) -> None:
        target = not self.ringing
        def worker() -> None:
            try:
                api_request("/api/ring", {"active": target})
                GLib.idle_add(self.refresh_async)
            except Exception as exc:
                GLib.idle_add(self.info_label.set_text, f"Ошибка: {exc}")
        threading.Thread(target=worker, daemon=True).start()

    def on_scrcpy_clicked(self, _btn: Gtk.Button) -> None:
        if not shutil.which("scrcpy"):
            self.info_label.set_text("scrcpy не установлен: выполните sudo pacman -S scrcpy")
            return
        self.info_label.set_text("Подключение к экрану телефона...")
        def worker() -> None:
            adb_out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
            lines = [l for l in adb_out.splitlines()[1:] if l.strip().endswith("\tdevice")]
            if not lines:
                mdns = subprocess.run(["adb", "mdns", "services"], capture_output=True, text=True).stdout
                for mline in mdns.splitlines():
                    if "_adb-tls-connect._tcp" in mline:
                        addr = mline.split()[-1]
                        subprocess.run(["adb", "connect", addr], capture_output=True, text=True, timeout=3)
                adb_out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
                lines = [l for l in adb_out.splitlines()[1:] if l.strip().endswith("\tdevice")]
            if not lines:
                GLib.idle_add(
                    self.info_label.set_text,
                    "Телефон не найден по ADB: подключите USB или включите Wireless debugging",
                )
                return
            has_usb = any(":" not in l.split()[0] for l in lines)
            flag = "-d" if has_usb else "-e"
            proc = subprocess.Popen(
                [
                    "scrcpy",
                    flag,
                    "--no-audio",
                    "-m", "1024",
                    "-b", "4M",
                    "--max-fps=60",
                    "--video-codec=h264",
                    "--keyboard=uhid",
                    "--window-title", "Телефон (scrcpy)",
                ],
                stderr=subprocess.PIPE,
                text=True,
            )
            GLib.idle_add(self.info_label.set_text, "Экран запущен (scrcpy)")
            rc = proc.wait()
            if rc != 0:
                err = (proc.stderr.read() if proc.stderr else "").strip().splitlines()
                msg = err[-1] if err else f"scrcpy завершился с кодом {rc}"
                GLib.idle_add(self.info_label.set_text, msg)
        threading.Thread(target=worker, daemon=True).start()

    def on_copy_token_clicked(self, _btn: Gtk.Button) -> None:
        tok = read_token()
        if not tok:
            self.info_label.set_text("Токен ещё не создан")
            return
        subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE).communicate(tok.encode("utf-8"))
        self.info_label.set_text("Токен скопирован в буфер обмена")

    def on_send_file_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog()
        dialog.open(self, None, self.on_file_chosen)

    def on_file_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
            src = Path(gfile.get_path())
            dest = SHARE_DIR / src.name
            if src != dest:
                shutil.copy2(src, dest)
            self.info_label.set_text(f"Готово: {src.name} доступен в разделе «Файлы» на телефоне")
        except Exception:
            pass


class NiriConnectApp(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="dev.niri.connect.desktop")

    def do_activate(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        win = self.get_active_window() or NiriConnectWindow(self)
        win.present()


if __name__ == "__main__":
    NiriConnectApp().run()
