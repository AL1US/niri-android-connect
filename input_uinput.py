"""Virtual mouse and keyboard input via Linux /dev/uinput (evdev)."""

from __future__ import annotations

import subprocess
import time
from evdev import UInput, ecodes as e

SPECIAL_KEYS: dict[str, int] = {
    "enter": e.KEY_ENTER,
    "backspace": e.KEY_BACKSPACE,
    "esc": e.KEY_ESC,
    "tab": e.KEY_TAB,
    "space": e.KEY_SPACE,
    "left": e.KEY_LEFT,
    "right": e.KEY_RIGHT,
    "up": e.KEY_UP,
    "down": e.KEY_DOWN,
    "f5": e.KEY_F5,
    "super": e.KEY_LEFTMETA,
}

BUTTON_MAP: dict[str, int] = {
    "left": e.BTN_LEFT,
    "right": e.BTN_RIGHT,
    "middle": e.BTN_MIDDLE,
}


class VirtualInput:
    """Separate virtual pointer and keyboard devices backed by /dev/uinput."""

    def __init__(self) -> None:
        self._mouse = UInput(
            {
                e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL],
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
            },
            name="niri-connect-mouse",
        )
        kbd_keys = list(set(SPECIAL_KEYS.values()) | {e.KEY_LEFTCTRL, e.KEY_V})
        self._kbd = UInput({e.EV_KEY: kbd_keys}, name="niri-connect-keyboard")

    def move(self, dx: int, dy: int) -> None:
        if dx:
            self._mouse.write(e.EV_REL, e.REL_X, dx)
        if dy:
            self._mouse.write(e.EV_REL, e.REL_Y, dy)
        self._mouse.syn()

    def scroll(self, dy: int) -> None:
        if dy:
            self._mouse.write(e.EV_REL, e.REL_WHEEL, dy)
            self._mouse.syn()

    def click(self, button: str = "left") -> None:
        btn = BUTTON_MAP.get(button, e.BTN_LEFT)
        self._mouse.write(e.EV_KEY, btn, 1)
        self._mouse.syn()
        time.sleep(0.01)
        self._mouse.write(e.EV_KEY, btn, 0)
        self._mouse.syn()

    def press_key(self, name: str) -> None:
        code = SPECIAL_KEYS.get(name.lower())
        if not code:
            return
        self._kbd.write(e.EV_KEY, code, 1)
        self._kbd.syn()
        time.sleep(0.01)
        self._kbd.write(e.EV_KEY, code, 0)
        self._kbd.syn()

    def type_text(self, text: str) -> None:
        """Paste text via wl-copy + Ctrl+V so any language works regardless of active layout."""
        if not text:
            return
        proc = subprocess.Popen(
            ["wl-copy"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdin is not None
        proc.stdin.write(text.encode("utf-8"))
        proc.stdin.close()
        time.sleep(0.06)
        self._kbd.write(e.EV_KEY, e.KEY_LEFTCTRL, 1)
        self._kbd.syn()
        time.sleep(0.01)
        self._kbd.write(e.EV_KEY, e.KEY_V, 1)
        self._kbd.syn()
        time.sleep(0.01)
        self._kbd.write(e.EV_KEY, e.KEY_V, 0)
        self._kbd.syn()
        time.sleep(0.01)
        self._kbd.write(e.EV_KEY, e.KEY_LEFTCTRL, 0)
        self._kbd.syn()
