"""Desktop control: screen capture, input injection and the kill switch.

Every run that wants to touch the mouse or keyboard holds a Lease. The kill
switch revokes all leases at once; each primitive step checks its lease first,
so nothing more is injected after a kill, and held keys are let go.
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import io
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

WINDOWS = os.name == "nt"
if WINDOWS:  # work in real pixels on scaled displays; must happen before any window or capture call
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass

import numpy as np  # noqa: E402
from PIL import Image, ImageChops, ImageColor  # noqa: E402

from . import draw  # noqa: E402

KEY_ALIASES = {
    "return": "enter", "control": "ctrl", "super": "win", "cmd": "win", "command": "win", "meta": "win", "windows": "win",
    "option": "alt", "escape": "esc", "del": "delete", "page_up": "pageup", "page_down": "pagedown", "pgup": "pageup",
    "pgdn": "pagedown", "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "spacebar": "space", "back": "backspace", "ins": "insert", "caps_lock": "capslock", "print": "printscreen", "plus": "+", "minus": "-",
    # a mouse button can be held like a key, for example to mine a block
    **{f"{a}{sep}{b}": f"mouse_{a}" for a in ("left", "right", "middle") for sep in ("", "_", " ") for b in ("click", "mouse", "mousebutton", "mouse_button", "button")},
    **{f"mouse{sep}{a}": f"mouse_{a}" for a in ("left", "right", "middle") for sep in ("", " ")},
    "lmb": "mouse_left", "rmb": "mouse_right", "mmb": "mouse_middle", "mouse1": "mouse_left", "mouse2": "mouse_right", "mouse3": "mouse_middle", "click": "mouse_left", "mouse": "mouse_left",
}


class Killed(RuntimeError):
    def __init__(self, reason: str = "The kill switch stopped this run."):
        super().__init__(reason)


class InputIO(Protocol):
    def grab(self, monitor: int) -> tuple[Image.Image, int, int]: ...
    def move(self, x: int, y: int) -> None: ...
    def look(self, dx: int, dy: int) -> None: ...
    def button(self, name: str, down: bool) -> None: ...
    def scroll(self, dx: int, dy: int) -> None: ...
    def key(self, name: str, down: bool) -> None: ...
    def text(self, chunk: str) -> None: ...
    def corner(self) -> bool: ...


OWN_WINDOWS = ("OmniHub box", "OmniHub stage")


class RealIO:
    def __init__(self) -> None:
        self.game_input = False
        self._tls = threading.local()

    @property
    def _pg(self):
        import pyautogui
        pyautogui.PAUSE = 0
        pyautogui.FAILSAFE = False  # checked in Desktop, so it also ends the run properly
        return pyautogui

    @property
    def _keyboard(self):
        if not hasattr(self._tls, "kb"):
            from pynput.keyboard import Controller
            self._tls.kb = Controller()
        return self._tls.kb

    def monitors(self) -> list[dict[str, Any]]:
        """Every screen. The one Windows calls the main screen is always first, then from left to right."""
        import mss
        if not hasattr(self._tls, "mss"):
            self._tls.mss = mss.MSS()
        every = self._tls.mss.monitors
        main = lambda m: m.get("is_primary", m["left"] == 0 and m["top"] == 0)
        return sorted(every[1:] or every[:1], key=lambda m: (not main(m), m["left"], m["top"]))

    def grab(self, monitor: int):
        mons = self.monitors()
        m = mons[monitor - 1] if 0 < monitor <= len(mons) else mons[0]
        shot = self._tls.mss.grab({k: m[k] for k in ("left", "top", "width", "height")})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"), m["left"], m["top"]

    def box(self, left: int, top: int, w: int, h: int) -> Image.Image:
        """Only a part of the screen, which is much quicker than all of it."""
        import mss
        if not hasattr(self._tls, "mss"):
            self._tls.mss = mss.MSS()
        shot = self._tls.mss.grab({"left": left, "top": top, "width": w, "height": h})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def screens(self) -> int:
        return len(self.monitors())

    def where(self) -> tuple[int, int]:
        x, y = self._pg.position()
        return int(x), int(y)

    def move(self, x, y):
        if WINDOWS:  # real input events: games and drag targets ignore a cursor that is only placed somewhere
            u = ctypes.windll.user32
            left, top, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            u.mouse_event(0xC001, ((x - left) * 65536 + w - 1) // w, ((y - top) * 65536 + h - 1) // h, 0, 0)
            if self.where() != (x, y):
                u.SetCursorPos(x, y)
        else:
            self._pg.moveTo(x, y, _pause=False)

    def refocus(self) -> None:
        """Typing goes to the user's app, not to OmniHub's own box when that was used last."""
        if not WINDOWS:
            return
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        u.GetForegroundWindow.restype = u.GetWindow.restype = ctypes.c_void_p

        def title(h: Any) -> str:
            buf = ctypes.create_unicode_buffer(200)
            u.GetWindowTextW(ctypes.c_void_p(h), buf, 200)
            return buf.value
        front = u.GetForegroundWindow()
        if front and title(front) not in OWN_WINDOWS:
            return
        h = u.GetTopWindow(None) if not front else front
        for _ in range(500):
            h = u.GetWindow(ctypes.c_void_p(h), 2)
            if not h:
                return
            p, cloaked = ctypes.c_void_p(h), ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(p, 14, ctypes.byref(cloaked), 4)
            if u.IsWindowVisible(p) and not u.IsIconic(p) and not cloaked.value and title(h) not in ("", "Program Manager", *OWN_WINDOWS):
                break
        else:
            return
        mine, theirs = k.GetCurrentThreadId(), u.GetWindowThreadProcessId(ctypes.c_void_p(front or h), None)
        u.AttachThreadInput(mine, theirs, True)
        u.SetForegroundWindow(p)
        u.AttachThreadInput(mine, theirs, False)

    def look(self, dx, dy):
        if WINDOWS:
            ctypes.windll.user32.mouse_event(0x0001, dx, dy, 0, 0)  # relative motion, which game cameras read
        else:
            self._pg.moveRel(dx, dy, _pause=False)

    def button(self, name, down):
        (self._pg.mouseDown if down else self._pg.mouseUp)(button=name, _pause=False)

    def scroll(self, dx, dy):
        if dy:
            self._pg.scroll(dy * (120 if WINDOWS else 1), _pause=False)
        if dx:
            self._pg.hscroll(dx * (120 if WINDOWS else 1), _pause=False)

    def key(self, name, down):
        if name not in self._pg.KEYBOARD_KEYS:
            raise ValueError(f"Unknown key: {name}")
        if self.game_input and WINDOWS:
            _scancode(self._pg, name, down)
        else:
            (self._pg.keyDown if down else self._pg.keyUp)(name, _pause=False)

    def text(self, chunk):
        self._keyboard.type(chunk)

    def corner(self):
        x, y = self._pg.position()
        return x <= 0 and y <= 0


def _scancode(pg: Any, name: str, down: bool) -> None:
    """Many games read scan codes and ignore ordinary virtual-key events."""
    vk = pg._pyautogui_win.keyboardMapping.get(name)
    if vk is None:
        raise ValueError(f"Unknown key: {name}")
    vk &= 0xFF
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
    if not scan:
        (pg.keyDown if down else pg.keyUp)(name, _pause=False)
        return
    extended = name in ("up", "down", "left", "right", "home", "end", "pageup", "pagedown", "insert", "delete", "win")
    ctypes.windll.user32.keybd_event(vk, scan, (1 if extended else 0) | (0 if down else 2) | 8, 0)


def fit(w: int, h: int, max_edge: int) -> tuple[int, int]:
    """Largest size every vision model accepts without resizing it again (which would shift click points)."""
    def ok(a: int, b: int) -> bool:
        return max(a, b) <= max_edge and math.ceil(a / 28) * 28 <= 1568 and math.ceil(b / 28) * 28 <= 1568 \
            and math.ceil(a / 28) * math.ceil(b / 28) <= 1568
    if ok(w, h):
        return w, h
    lo, hi = 1, max(w, h)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        s = mid / max(w, h)
        lo, hi = (mid, hi) if ok(max(round(w * s), 1), max(round(h * s), 1)) else (lo, mid)
    s = lo / max(w, h)
    return max(round(w * s), 1), max(round(h * s), 1)


class Lease:
    def __init__(self, run_id: str, max_edge: int, monitor: int, coord_space: str):
        self.run_id, self.max_edge, self.monitor, self.coord_space = run_id, max_edge, monitor, coord_space
        self.dead = threading.Event()
        self.nudge = threading.Event()  # the user said something: finish the current wait early
        self.polite = False  # wait while the user moves the mouse or types
        self.glide = 0.0
        self.reason = ""
        self.frame: tuple[int, int, int, int, int, int] | None = None  # sent w,h  real w,h  left,top
        self.views: dict[int, tuple[int, int, int, int, int, int]] = {}  # the same for the latest picture of every screen

    def check(self) -> None:
        if self.dead.is_set():
            raise Killed(self.reason or "The kill switch stopped this run.")


class Desktop:
    def __init__(self, io_: InputIO | None = None, on_kill: Callable[[str, list[str]], None] | None = None):
        self.io: Any = io_ or RealIO()
        self.on_kill = on_kill
        self.delay = 0.08
        self.hotkeys: list[frozenset[str]] = []
        self._leases: dict[str, Lease] = {}
        self._held_keys: list[str] = []
        self._held_buttons: list[str] = []
        self._pool = ThreadPoolExecutor(1, "omnihub-input")
        self._eyes = ThreadPoolExecutor(1, "omnihub-eyes")
        self.sound: Any = None  # tells whether a sound is playing, for react
        self._listener: Any = None
        self._down: set[str] = set()
        self._mutex = threading.Lock()
        self.on_user: Callable[[bool], None] | None = None  # the user took the mouse, or gave it back
        self.on_click: Callable[[int, int], None] | None = None
        self._mouse: Any = None
        self.paused = False  # the helper is frozen: prepared reactions wait too
        self._until = 0.0
        self._burst: tuple[float, int, int] = (0.0, 0, 0)
        self._own: tuple[float, int, int] = (0.0, 0, 0)
        self._esc = 0.0

    # the user's own hands ------------------------------------------------
    def hold(self, seconds: float) -> None:
        """Keeps a polite run waiting this long. 0 lets it go on at once."""
        self._until = time.monotonic() + seconds if seconds else 0.0

    @property
    def held(self) -> bool:
        return time.monotonic() < self._until

    def _touch(self, seconds: float = 1.2) -> None:
        self._until = max(self._until, time.monotonic() + seconds)

    def user_moved(self, x: int, y: int) -> None:
        """A nudge of the desk is not a takeover, so it takes a real movement."""
        now = time.monotonic()
        if now - self._own[0] < 0.15 and abs(x - self._own[1]) < 4 and abs(y - self._own[2]) < 4:
            return
        if now - self._burst[0] > 0.4 and not self.held:
            self._burst = (now, x, y)
        elif self.held or abs(x - self._burst[1]) + abs(y - self._burst[2]) > 24:
            self._touch()

    def _yield(self, lease: Lease) -> None:
        """Waits until the user has let go of the mouse and keyboard."""
        if not (lease.polite and self.held):
            return
        self._let_go()
        if self.on_user:
            self.on_user(True)
        while self.held:
            self._sleep(lease, 0.05)
        if self.on_user:
            self.on_user(False)

    def _nap(self, lease: Lease, seconds: float) -> bool:
        """A longer wait. Ends early when the user takes over or says something."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if lease.nudge.is_set() or (lease.polite and self.held):
                return False
            self._sleep(lease, min(left, 0.05))
        return True

    # leases and the kill switch -----------------------------------------
    def acquire(self, run_id: str, *, max_edge: int = 1456, monitor: int = 1, coord_space: str = "pixel", polite: bool = False, glide: float = 0.0) -> Lease:
        with self._mutex:
            if self._leases.keys() - {run_id}:
                raise RuntimeError("Another run is already controlling this computer. Stop it first.")
            lease = self._leases[run_id] = Lease(run_id, max_edge, monitor, coord_space)
            lease.polite, lease.glide = polite, glide
            self._until = 0.0
        self._listen()
        return lease

    def release(self, run_id: str) -> None:
        with self._mutex:
            lease = self._leases.pop(run_id, None)
            idle = not self._leases
        if lease:
            lease.reason = lease.reason or "This run has ended."
            lease.dead.set()
        if idle:
            self._unlisten()

    def kill(self, reason: str = "The kill switch stopped this run.") -> list[str]:
        """Safe to call from any thread. Returns the runs it stopped."""
        with self._mutex:
            leases = list(self._leases.values())
            self._leases.clear()
        for lease in leases:
            lease.reason = reason
            lease.dead.set()
        self._let_go()
        ids = [x.run_id for x in leases]
        if self.on_kill:
            self.on_kill(reason, ids)
        return ids

    @property
    def active(self) -> list[str]:
        return list(self._leases)

    def _let_go(self) -> None:
        for k in reversed(self._held_keys):
            try:
                self.io.key(k, False)
            except Exception:  # releasing the rest matters more than one failure
                pass
        for b in self._held_buttons:
            try:
                self.io.button(b, False)
            except Exception:
                pass
        self._held_keys, self._held_buttons = [], []

    # The key listener only exists while a run controls the computer, and only
    # compares held keys with the kill combinations. Nothing is recorded.
    def set_hotkeys(self, combos: list[str]) -> None:
        self.hotkeys = [frozenset(normal_key(k) for k in c.split("+")) for c in combos if c.strip()]

    def _listen(self) -> None:
        if self._listener or not isinstance(self.io, RealIO):
            return
        from pynput import keyboard

        def name(key: Any) -> str:
            if isinstance(key, keyboard.Key):
                n = key.name
                for side in ("_l", "_r", "_gr"):
                    n = n.removesuffix(side)
                return normal_key(n)
            if key is not None and key.vk and 0x30 <= key.vk <= 0x5A:  # letters keep their name while Ctrl is held
                return chr(key.vk).lower()
            return (getattr(key, "char", None) or "").lower()

        def press(key: Any, injected: bool = False) -> None:
            if not injected:
                self.key_event(name(key), True)

        def release(key: Any, injected: bool = False) -> None:
            if not injected:
                self.key_event(name(key), False)

        self._down.clear()
        self._listener = keyboard.Listener(on_press=press, on_release=release)
        self._listener.start()
        if not any(x.polite for x in self._leases.values()):
            return
        from pynput import mouse

        def moved(x: int, y: int, injected: bool = False) -> None:
            if not injected:
                self.user_moved(int(x), int(y))

        def pressed(x: int, y: int, button: Any, down: bool, injected: bool = False) -> None:
            if not injected:
                self._touch()
        self._mouse = mouse.Listener(on_move=moved, on_click=pressed)
        self._mouse.start()

    def _unlisten(self) -> None:
        if self._listener:
            self._listener.stop()
            self._listener = None
        if self._mouse:
            self._mouse.stop()
            self._mouse = None

    def key_event(self, name: str, down: bool) -> None:
        (self._down.add if down else self._down.discard)(name)
        if down and any(combo <= self._down for combo in self.hotkeys):
            self._down.clear()
            threading.Thread(target=self.kill, args=("Stopped with the keyboard shortcut.",), daemon=True).start()
        elif down and any(x.polite for x in list(self._leases.values())):
            self._touch()
            now = time.monotonic()
            if name == "esc" and now - self._esc < 1:
                threading.Thread(target=self.kill, args=("Stopped with Esc.",), daemon=True).start()
            self._esc = now if name == "esc" else 0.0

    # capture ------------------------------------------------------------
    async def _do(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    def _capture(self, lease: Lease, screen: int = 0, edge: int = 0) -> dict[str, Any]:
        lease.check()
        img, left, top = self.io.grab(screen or lease.monitor)
        w, h = fit(*img.size, edge or lease.max_edge)
        lease.views[screen or lease.monitor] = (w, h, *img.size, left, top)
        if not screen or screen == lease.monitor:
            lease.frame = lease.views[lease.monitor]
        if (w, h) != img.size:
            img = img.resize((w, h), Image.Resampling.BILINEAR if w < 1300 else Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        return {"type": "image", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}

    async def screenshot(self, lease: Lease) -> dict[str, Any]:
        return await self._do(self._capture, lease)

    async def view(self, lease: Lease, screen: int, edge: int = 0) -> dict[str, Any]:
        """Looks at another screen. The mouse stays with the one it works on."""
        return await self._do(self._capture, lease, screen, edge)

    def _area(self, lease: Lease, a: dict[str, Any], screen: int = 0) -> tuple[int, int, int, int]:
        """A part of the latest picture of a screen as real pixels: left, top, width, height."""
        if screen and screen != lease.monitor and screen not in lease.views:
            raise ValueError(f"Look at screen {screen} first.")
        frame = lease.views[screen] if screen and screen != lease.monitor else lease.frame
        x0, y0 = self._point(lease, {"action": "area", **a}, frame=frame)
        w, h, rw, rh, left, top = frame
        mw, mh = (1000, 1000) if lease.coord_space == "norm1000" else (w, h)
        return x0, y0, min(max(int(a["width"] * rw / mw), 1), left + rw - x0), min(max(int(a["height"] * rh / mh), 1), top + rh - y0)

    def _part(self, lease: Lease, box: tuple[int, int, int, int], screen: int = 0) -> Image.Image:
        if hasattr(self.io, "box"):
            return self.io.box(*box)
        img, left, top = self.io.grab(screen or lease.monitor)
        x, y = box[0] - left, box[1] - top
        return img.crop((x, y, x + box[2], y + box[3]))

    def _zoom(self, lease: Lease, a: dict[str, Any], screen: int = 0) -> dict[str, Any]:
        lease.check()
        img = self._part(lease, self._area(lease, a, screen), screen)
        k = min(4.0, 1200 / max(img.size))
        img = img.resize((max(round(img.width * k), 1), max(round(img.height * k), 1)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        return {"type": "image", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}

    async def zoom(self, lease: Lease, area: dict[str, Any], screen: int = 0) -> dict[str, Any]:
        return await self._do(self._zoom, lease, area, screen)

    async def part(self, lease: Lease, area: dict[str, Any], screen: int = 0) -> tuple[Image.Image, tuple[int, int, int, int]]:
        """A part of a screen in full sharpness, and where it is."""
        box = self._area(lease, area, screen)
        return await self._do(self._part, lease, box, screen), box

    def _signature(self, lease: Lease) -> bytes:
        img, *_ = self.io.grab(lease.monitor)
        return img.convert("L").resize((64, 36), Image.Resampling.BOX).tobytes()

    async def watch(self, lease: Lease, timeout: float, fps: float, sensitivity: float = 0.01) -> bool:
        """Wait until the screen changes. Returns False when nothing changed in time."""
        end = time.monotonic() + timeout
        base = await self._do(self._signature, lease)
        while time.monotonic() < end:
            lease.check()
            if lease.nudge.is_set():
                return False
            await asyncio.sleep(1 / max(fps, 0.2))
            now = await self._do(self._signature, lease)
            if sum(abs(a - b) > 12 for a, b in zip(base, now)) >= max(1, len(base) * sensitivity):
                return True
        return False

    # reacting without the model ------------------------------------------
    def _share(self, img: Image.Image, color: str, tolerance: int) -> float:
        diff = ImageChops.difference(img, Image.new("RGB", img.size, ImageColor.getrgb(color))).split()
        worst = ImageChops.lighter(ImageChops.lighter(diff[0], diff[1]), diff[2])
        return sum(worst.histogram()[:tolerance + 1]) / (img.width * img.height)

    def _true(self, lease: Lease, c: dict[str, Any], start: dict[int, Image.Image]) -> bool:
        if c.get("sound") and not self.sound.true(c["sound"]):
            return False
        if c.get("width") is None:
            return True
        img = self._part(lease, self._area(lease, c))
        share = float(c.get("share") or 0.02)
        if c.get("color"):
            hit = self._share(img, c["color"], int(c.get("tolerance") or 40)) >= share
        else:
            first = start.setdefault(id(c), img)
            hit = first.size == img.size and 1 - self._share(ImageChops.difference(first, img), "#000000", 24) >= share
        return hit != bool(c.get("gone"))

    def _react(self, lease: Lease, rules: list[dict[str, Any]], seconds: float, stop: dict[str, Any] | None) -> tuple[str, list[int]]:
        fired, last, start = [0] * len(rules), [0.0] * len(rules), {}
        for c in [r["when"] for r in rules if r.get("when")] + ([stop] if stop else []):
            if c.get("sound"):
                self.sound.check(c["sound"])
            if c.get("width") is None and c.get("sound"):
                continue
            if any(c.get(k) is None for k in ("x", "y", "width", "height")):
                raise ValueError("A condition needs an area (x, y, width, height), a sound, or both.")
            self._area(lease, c)  # a wrong area is an error now, not halfway through a game
            if c.get("color"):
                ImageColor.getrgb(c["color"])
        end = time.monotonic() + max(0.5, min(seconds, 120))
        try:
            while time.monotonic() < end:
                lease.check()
                if lease.nudge.is_set():
                    return "Stopped early, because the user said something or a known sound was heard.", fired
                self._yield(lease)
                if stop and self._true(lease, stop, start):
                    return "The stop condition was met.", fired
                for i, r in enumerate(rules):
                    if time.monotonic() - last[i] >= float(r.get("every") or 0.15) and (not r.get("when") or self._true(lease, r["when"], start)):
                        last[i] = time.monotonic()
                        fired[i] += 1
                        for a in r["do"]:
                            self._act(lease, a, quick=True)
                        break  # look again before anything else, the screen has moved on
                else:
                    self._sleep(lease, 0.008)
        finally:
            self._let_go()
        return "The time was up.", fired

    async def react(self, lease: Lease, rules: list[dict[str, Any]], seconds: float, stop: dict[str, Any] | None = None) -> tuple[str, list[int]]:
        return await self._do(self._react, lease, rules, seconds, stop)

    # input --------------------------------------------------------------
    def _go(self, lease: Lease, x: int, y: int, quick: bool = False) -> None:
        """Moves the way a hand does, so the user can follow it."""
        if lease.glide and not quick and hasattr(self.io, "where"):
            x0, y0 = self.io.where()
            far = math.hypot(x - x0, y - y0)
            steps = int(min(1.0, 0.35 + far / 1400) * lease.glide / 0.012) if far > 6 else 0
            for i in range(1, steps):
                if lease.polite and self.held:
                    self._yield(lease)
                    return self._go(lease, x, y, quick)
                t = i / steps
                t = t * t * (3 - 2 * t)
                self._place(round(x0 + (x - x0) * t), round(y0 + (y - y0) * t))
                self._sleep(lease, 0.012)
        self._place(x, y)

    def _place(self, x: int, y: int) -> None:
        self._own = (time.monotonic(), x, y)
        self.io.move(x, y)

    def _point(self, lease: Lease, a: dict[str, Any], xk: str = "x", yk: str = "y", frame: Any = None) -> tuple[int, int]:
        if not (frame := frame or lease.frame):
            raise ValueError("Take a screenshot before using coordinates.")
        w, h, rw, rh, left, top = frame
        x, y = a.get(xk), a.get(yk)
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            raise ValueError(f"{a['action']} needs {xk} and {yk}.")
        mw, mh = (1000, 1000) if lease.coord_space == "norm1000" else (w, h)
        if not (0 <= x <= mw and 0 <= y <= mh):
            raise ValueError(f"({x}, {y}) is outside the screenshot, which is {mw} by {mh}.")
        return left + min(int(x * rw / mw), rw - 1), top + min(int(y * rh / mh), rh - 1)

    def _sleep(self, lease: Lease, seconds: float) -> None:
        lease.dead.wait(seconds)
        lease.check()

    def _press(self, lease: Lease, name: str, down: bool) -> None:
        if name in ("mouse_left", "mouse_right", "mouse_middle"):
            return self._button(lease, name[6:], down)
        if down:
            lease.check()
            self._held_keys.append(name)
        self.io.key(name, down)
        if not down and name in self._held_keys:
            self._held_keys.remove(name)

    def _button(self, lease: Lease, name: str, down: bool) -> None:
        if down:
            lease.check()
            self._held_buttons.append(name)
        self.io.button(name, down)
        if not down and name in self._held_buttons:
            self._held_buttons.remove(name)

    def _act(self, lease: Lease, a: dict[str, Any], quick: bool = False) -> None:
        lease.check()
        self._yield(lease)
        if self.io.corner():
            self.kill("Stopped because the mouse was moved to the top left corner.")
            lease.check()
        kind = a["action"]
        if lease.polite and kind in ("type", "key", "hold_key") and not quick and hasattr(self.io, "refocus"):
            self.io.refocus()
        if kind in ("click", "double_click", "triple_click", "right_click", "middle_click", "move"):
            if a.get("x") is not None or kind == "move":
                at = self._point(lease, a)
                self._go(lease, *at, quick)
                if kind != "move" and self.on_click and not quick:
                    self.on_click(*at)
                self._sleep(lease, 0.01 if quick else 0.03)
            button = {"right_click": "right", "middle_click": "middle"}.get(kind, "left")
            mods = keys_of(a.get("keys") or "") if kind != "move" else []
            for k in mods:
                self._press(lease, k, True)
            for _ in range({"double_click": 2, "triple_click": 3, "move": 0}.get(kind, 1)):
                self._button(lease, button, True)
                self._sleep(lease, 0.02)
                self._button(lease, button, False)
                self._sleep(lease, 0.03)
            for k in reversed(mods):
                self._press(lease, k, False)
        elif kind == "drag":
            x0, y0 = self._point(lease, a)
            x1, y1 = self._point(lease, a, "to_x", "to_y")
            self._go(lease, x0, y0, quick)
            self._sleep(lease, 0.03)
            self._button(lease, "left", True)
            n = max(4, min(int(float(a.get("seconds") or 0.25) / 0.02), 500))
            for i in range(1, n + 1):
                self._sleep(lease, 0.02)
                self._place(x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n)
            self._sleep(lease, 0.05)
            self._button(lease, "left", False)
        elif kind == "scroll":
            if a.get("x") is not None:
                self._go(lease, *self._point(lease, a), quick)
            n = max(1, min(int(a.get("amount") or 3), 30))
            d = a.get("direction", "down")
            for _ in range(n):
                lease.check()
                self.io.scroll({"left": -1, "right": 1}.get(d, 0), {"down": -1, "up": 1}.get(d, 0))
                self._sleep(lease, 0.01)
        elif kind == "type":
            text = a.get("text") or ""
            for i in range(0, len(text), 8):
                lease.check()
                self.io.text(text[i:i + 8])
                self._sleep(lease, 0.01)
        elif kind in ("key", "hold_key"):
            keys = keys_of(a.get("keys") or "")
            if not keys:
                raise ValueError(f"{kind} needs keys, for example ctrl+s.")
            for _ in range(max(1, min(int(a.get("amount") or 1), 100)) if kind == "key" else 1):
                for k in keys:
                    self._press(lease, k, True)
                self._nap(lease, min(float(a.get("seconds") or 1), 30) if kind == "hold_key" else 0.03)
                for k in reversed(keys):
                    self._press(lease, k, False)
                self._sleep(lease, 0.02)
        elif kind == "look":
            dx, dy = int(a.get("dx") or 0), int(a.get("dy") or 0)
            for i in range(10):
                lease.check()
                self.io.look(dx * (i + 1) // 10 - dx * i // 10, dy * (i + 1) // 10 - dy * i // 10)
                self._sleep(lease, 0.01)
        elif kind == "wait":
            self._nap(lease, max(0.0, min(float(a.get("seconds") or 1), 30)))
        elif kind in ("press", "release"):
            for k in keys_of(a.get("keys") or ""):
                self._press(lease, k, kind == "press")
        else:
            raise ValueError(f"Unknown action: {kind}")

    def _batch(self, lease: Lease, actions: list[dict[str, Any]], quick: bool = False) -> bool:
        try:
            for a in actions:
                if lease.nudge.is_set():
                    return False
                self._act(lease, a, quick)
                self._sleep(lease, self.delay)
            return True
        finally:
            self._let_go()

    # drawing ------------------------------------------------------------
    def _draw(self, lease: Lease, strokes: list[draw.Stroke], swatches: dict[str, tuple[int, int]], box: tuple[int, int, int, int], pace: float, seconds: float) -> int:
        """Draws until it is done, the time is up or the user says something. Returns how many strokes are drawn."""
        left, top, w, h = box
        color, end = None, time.monotonic() + seconds
        for n, (want, line) in enumerate(strokes):
            lease.check()
            if lease.nudge.is_set() or time.monotonic() > end:
                return n
            if self.io.corner():
                self.kill("Stopped because the mouse was moved to the top left corner.")
                lease.check()
            if want and want != color and want in swatches:
                self._yield(lease)
                self._go(lease, *swatches[want], quick=False)
                self._sleep(lease, 0.03)
                self._button(lease, "left", True)
                self._sleep(lease, 0.03)
                self._button(lease, "left", False)
                self._sleep(lease, 0.08)
                color = want
            line = np.clip(line, [left, top], [left + w - 1, top + h - 1])
            self._stroke(lease, line, draw.timing(line, pace))
        return len(strokes)

    def _stroke(self, lease: Lease, line: Any, when: Any) -> None:
        """One line without lifting the pen. When the user takes the mouse, it lifts the pen and goes on from the same place."""
        at = 0.0
        while True:
            self._yield(lease)
            first = (int(round(float(np.interp(at, when, line[:, 0])))), int(round(float(np.interp(at, when, line[:, 1])))))
            if hasattr(self.io, "where"):
                x0, y0 = self.io.where()
                far = math.hypot(first[0] - x0, first[1] - y0)
                for i in range(1, steps := int(min(14, far / 45))):
                    t = i / steps
                    t = t * t * (3 - 2 * t)
                    self._place(round(x0 + (first[0] - x0) * t), round(y0 + (first[1] - y0) * t))
                    time.sleep(0.006)
            self._place(*first)
            time.sleep(0.012)
            self._button(lease, "left", True)
            try:
                time.sleep(0.012)
                begun, start, last = time.perf_counter(), at, first
                while at < when[-1]:
                    time.sleep(0.004)
                    lease.check()
                    if lease.polite and self.held:
                        break
                    # a slow moment of the PC must not cut a corner, so a step has a longest length
                    at = min(start + time.perf_counter() - begun, at + 0.03, float(when[-1]))
                    p = (int(round(float(np.interp(at, when, line[:, 0])))), int(round(float(np.interp(at, when, line[:, 1])))))
                    if p != last:
                        self._place(*p)
                        last = p
                    if start + time.perf_counter() - begun > at + 0.03:
                        begun, start = time.perf_counter(), at
                time.sleep(0.012)
            finally:
                self._button(lease, "left", False)
            if at >= when[-1]:
                time.sleep(0.01)
                return

    async def draw(self, lease: Lease, strokes: list[draw.Stroke], swatches: dict[str, tuple[int, int]], box: tuple[int, int, int, int], pace: float = 1.0, seconds: float = 600) -> int:
        def do() -> int:
            try:
                return self._draw(lease, strokes, swatches, box, pace, seconds)
            finally:
                self._let_go()
        return await self._do(do)

    async def act(self, lease: Lease, actions: list[dict[str, Any]], quick: bool = False) -> bool:
        """False when the user said something and the rest was left out."""
        return await self._do(self._batch, lease, actions, quick)

    def go(self, lease: Lease, actions: list[dict[str, Any]]) -> Any:
        """Starts actions without waiting for them, so the AI can think while they run. The next actions wait for their turn."""
        return self._pool.submit(self._batch, lease, actions)

    def reflex(self, lease: Lease, actions: list[dict[str, Any]], more: Callable[[], bool]) -> None:
        """A prepared reaction. The nudge that came with it has already ended whatever was going on."""
        def do() -> None:
            lease.nudge.clear()  # or it would end this one as well
            try:
                if self.paused or (lease.polite and self.held):
                    return  # the user is playing right now, or wants a break
                for a in actions:
                    self._act(lease, a, quick=True)
            except (Killed, ValueError):
                pass
            finally:
                self._let_go()
                if more():
                    lease.nudge.set()
        try:
            self._pool.submit(do)
        except RuntimeError:  # OmniHub is closing
            pass

    async def glance(self, lease: Lease, screen: int) -> dict[str, Any]:
        """Looks at a screen for a question on the side. The lease is one of its own, so the work does not notice."""
        return await asyncio.get_running_loop().run_in_executor(self._eyes, self._capture, lease, screen)

    async def peek(self, lease: Lease) -> dict[str, Any]:
        """A screenshot while something is still moving."""
        return await asyncio.get_running_loop().run_in_executor(self._eyes, self._capture, lease)

    async def click(self, lease: Lease, x: int, y: int, button: str = "left", times: int = 1) -> None:
        """A click at a place in real pixels, for something that has no other way."""
        def do() -> None:
            self._yield(lease)
            self._go(lease, x, y)
            if self.on_click:
                self.on_click(x, y)
            for i in range(times):
                if i:
                    self._sleep(lease, 0.06)
                self._button(lease, button, True)
                self._sleep(lease, 0.02)
                self._button(lease, button, False)
        await self._do(do)

    # single small things the user asked for in words. No run holds the mouse then
    def _tap(self, keys: list[str]) -> None:
        if hasattr(self.io, "refocus"):
            self.io.refocus()
        try:
            for k in keys:
                self._held_keys.append(k)
                self.io.key(k, True)
                time.sleep(0.02)
        finally:
            self._let_go()

    async def tap(self, keys: list[str]) -> None:
        await self._do(self._tap, keys)

    async def wheel(self, steps: int) -> None:
        def turn() -> None:
            for _ in range(abs(steps)):
                self.io.scroll(0, 1 if steps > 0 else -1)
                time.sleep(0.012)
        await self._do(turn)

    async def write(self, text: str) -> None:
        def put() -> None:
            if hasattr(self.io, "refocus"):
                self.io.refocus()
            for i in range(0, len(text), 8):
                self.io.text(text[i:i + 8])
                time.sleep(0.01)
        await self._do(put)

    def rect(self, lease: Lease) -> tuple[int, int, int, int]:
        """The controlled screen in real pixels."""
        if lease.frame:
            return lease.frame[4], lease.frame[5], lease.frame[2], lease.frame[3]
        img, left, top = self.io.grab(lease.monitor)
        return left, top, *img.size

    def share_of_screen(self, lease: Lease, x: float, y: float) -> tuple[float, float]:
        px, py = self._point(lease, {"action": "mark", "x": x, "y": y})
        left, top, w, h = self.rect(lease)
        return (px - left) / w, (py - top) / h

    def close(self) -> None:
        self.kill("OmniHub is closing.")
        self._unlisten()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._eyes.shutdown(wait=False, cancel_futures=True)


def normal_key(k: str) -> str:
    k = k.strip().lower()
    return KEY_ALIASES.get(k, k)


def keys_of(combo: str) -> list[str]:
    combo = combo.strip()
    if combo == "+":
        return ["+"]
    return [normal_key(k) for k in combo.replace("++", "+plus").split("+") if k.strip()] if combo else []


def supported() -> bool:
    return WINDOWS or sys.platform == "darwin" or bool(os.environ.get("DISPLAY"))
