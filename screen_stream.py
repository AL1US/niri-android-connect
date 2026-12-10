"""Screen capture streamer for Niri (uses grim if installed, otherwise niri screenshot-screen)."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import threading
import time

from PIL import Image


class ScreenStreamer:
    """Captures the active Niri screen and serves JPEG frames to MJPEG clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._latest_jpeg: bytes = b""
        self._frame_seq = 0
        self._running = False
        self._error: str = ""
        self._tmp_png = "/dev/shm/niri-connect-frame.png"

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_error(self) -> str:
        return self._error

    def start(self) -> tuple[bool, str]:
        if not shutil.which("grim"):
            return False, "Установите grim: sudo pacman -S grim"
        with self._lock:
            if self._running:
                return True, "already running"
            self._error = ""
            self._running = True

        threading.Thread(target=self._capture_loop, daemon=True).start()

        # Wait for the first frame so caller immediately knows it works.
        seq, frame = self.wait_next_frame(0, timeout=3.0)
        if not frame:
            self.stop()
            return False, self._error or "Не удалось получить кадр экрана"
        return True, f"started ({len(frame)} bytes)"

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._cond.notify_all()
        try:
            if os.path.exists(self._tmp_png):
                os.remove(self._tmp_png)
        except OSError:
            pass

    def wait_next_frame(self, last_seq: int, timeout: float = 2.0) -> tuple[int, bytes]:
        with self._cond:
            if self._frame_seq == last_seq and self._running:
                self._cond.wait(timeout=timeout)
            return self._frame_seq, self._latest_jpeg

    def _capture_loop(self) -> None:
        while self._running:
            try:
                jpeg = self._grab_grim()
                if jpeg:
                    with self._cond:
                        self._latest_jpeg = jpeg
                        self._frame_seq += 1
                        self._cond.notify_all()
                else:
                    time.sleep(0.05)
            except Exception as exc:
                self._error = str(exc)
                time.sleep(0.3)

    def _grab_grim(self) -> bytes:
        env = dict(os.environ)
        if not env.get("WAYLAND_DISPLAY"):
            runtime_dir = os.path.join("/run/user", str(os.getuid()))
            for name in sorted(os.listdir(runtime_dir)):
                if name.startswith("wayland-") and not name.endswith(".lock"):
                    env["WAYLAND_DISPLAY"] = name
                    break
        proc = subprocess.run(
            ["grim", "-c", "-t", "jpeg", "-q", "72", "-s", "0.5", "-"],
            capture_output=True,
            timeout=2.0,
            env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace").strip())
        return proc.stdout

    def _grab_niri_shot(self) -> bytes:
        if os.path.exists(self._tmp_png):
            os.remove(self._tmp_png)
        proc = subprocess.run(
            [
                "niri", "msg", "action", "screenshot-screen",
                "--path", self._tmp_png,
                "--write-to-disk", "true",
                "--show-pointer", "true",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "niri screenshot-screen failed")

        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if os.path.exists(self._tmp_png) and os.path.getsize(self._tmp_png) > 0:
                break
            time.sleep(0.015)
        time.sleep(0.02)

        im = Image.open(self._tmp_png).convert("RGB")
        im.thumbnail((960, 540))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=70)
        return buf.getvalue()
