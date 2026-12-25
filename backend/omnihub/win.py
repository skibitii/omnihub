"""What Windows can do at once, without an AI: windows, sound, music keys. Nothing here looks at the screen."""
from __future__ import annotations

import ctypes
import re
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

ON_WINDOWS = os.name == "nt"
MEDIA = {"play": 0xB3, "next": 0xB0, "previous": 0xB1}
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "chromium"}
NAMES = {"google chrome": "chrome", "google": "chrome", "browser": "chrome", "edge": "msedge", "microsoft edge": "msedge", "file explorer": "explorer", "files": "explorer", "word": "winword",
         "microsoft word": "winword", "powerpoint": "powerpnt", "visual studio code": "code", "vs code": "code", "roblox": "robloxplayerbeta", "minecraft": "javaw", "task manager": "taskmgr"}
SW = {"minimise": 6, "maximise": 3, "restore": 9}


_pinned: Any = None


def com() -> Any:
    """comtypes, ready for this thread. It has to be told before the first import that threads do not pump messages."""
    global _pinned
    sys.coinit_flags = 0
    import comtypes
    if not _pinned:  # Python may free one of these objects on any thread and at any time, so Windows must not take their home away
        _pinned = ctypes.c_void_p()
        ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(_pinned))
    try:
        comtypes.CoInitializeEx(0)
    except OSError:  # this thread was started another way, which works too
        pass
    return comtypes


def _user() -> Any:
    return ctypes.windll.user32


def _process(hwnd: int) -> str:
    pid = wintypes.DWORD()
    _user().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    if not (h := k.OpenProcess(0x1000, False, pid.value)):
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return Path(buf.value).stem if k.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(n)) else ""
    finally:
        k.CloseHandle(wintypes.HANDLE(h))


def windows() -> list[dict[str, Any]]:
    """The windows a person would see in the taskbar, the front one first. OmniHub's own box is not one of them."""
    out: list[dict[str, Any]] = []
    u = _user()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd: int, _: int) -> bool:
        if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4) or u.GetWindowLongW(hwnd, -20) & 0x80:  # owned, or a tool window
            return True
        hidden = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(hidden), 4)
        buf = ctypes.create_unicode_buffer(300)
        u.GetWindowTextW(hwnd, buf, 300)
        if hidden.value or not buf.value or buf.value in ("Program Manager", "OmniHub box", "OmniHub stage"):
            return True
        out.append({"id": hwnd, "title": buf.value, "program": _process(hwnd)})
        return True
    u.EnumWindows(each, 0)
    return out


def popups(hwnd: int) -> list[int]:
    """Open menus, lists and small boxes that belong to a window, but are windows of their own."""
    if not ON_WINDOWS:
        return []
    u, out = _user(), []
    u.GetWindow.restype = wintypes.HWND
    mine, theirs, frame = wintypes.DWORD(), wintypes.DWORD(), wintypes.RECT()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(mine))

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h: int, _: int) -> bool:
        if h == hwnd or not u.IsWindowVisible(h):
            return True
        u.GetWindowThreadProcessId(h, ctypes.byref(theirs))
        if theirs.value != mine.value:
            return True
        name = ctypes.create_unicode_buffer(100)
        u.GetClassNameW(h, name, 100)
        u.GetWindowRect(h, ctypes.byref(frame))
        hidden = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(h), 14, ctypes.byref(hidden), 4)
        popup = u.GetWindowLongW(h, -16) & 0x80000000 and (u.GetWindow(h, 4) == hwnd or name.value in ("#32768", "ComboLBox"))
        if popup and not hidden.value and frame.right - frame.left > 20 and frame.bottom - frame.top > 12 and name.value not in ("tooltips_class32", "SysShadow", "IME"):
            out.append(h)
        return len(out) < 6
    u.EnumWindows(each, 0)
    return out


def front() -> dict[str, Any] | None:
    """The window the user works in. While they talk to the box, that is the one behind it."""
    if not ON_WINDOWS:
        return None
    seen = [w for w in windows() if not _user().IsIconic(w["id"])]
    now = _user().GetForegroundWindow()
    return next((w for w in seen if w["id"] == now), seen[0] if seen else None)


def unfold(hwnd: int) -> None:
    """A minimised window has no contents to read. It comes back without taking the keyboard."""
    if _user().IsIconic(hwnd):
        _user().ShowWindowAsync(hwnd, 4)


def show(hwnd: int, how: str) -> None:
    _user().ShowWindowAsync(hwnd, SW[how])


def bring(hwnd: int) -> bool:
    """Puts a window in front. Windows only lets a program do that right after a key press, so Alt is tapped."""
    u = _user()
    if u.IsIconic(hwnd):
        u.ShowWindowAsync(hwnd, SW["restore"])
    u.keybd_event(0x12, 0, 0, 0)
    ok = u.SetForegroundWindow(hwnd)
    u.keybd_event(0x12, 0, 2, 0)
    return bool(ok)


def close(hwnd: int) -> None:
    """Like the X of the window: a program with unsaved work still asks."""
    _user().PostMessageW(hwnd, 0x0010, 0, 0)


def pick(name: str, seen: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The window somebody means: the program itself first, then a title. A browser has other people's words in its title, so it comes last."""
    want = " ".join(re.findall(r"[^\W_]+", name.lower()))
    if not want:
        return None
    tight = want.replace(" ", "")
    prog = lambda w: "".join(re.findall(r"[^\W_]+", w["program"].lower()))
    title = lambda w: " ".join(re.findall(r"[^\W_]+", w["title"].lower()))
    last = lambda w: " ".join(re.findall(r"[^\W_]+", w["title"].rsplit(" - ", 1)[-1].lower()))
    web = lambda w: prog(w) in BROWSERS
    tests = (lambda w: prog(w) == tight or prog(w) == NAMES.get(want), lambda w: last(w) == want, lambda w: tight in prog(w), lambda w: not web(w) and want in title(w),
             lambda w: want in title(w), lambda w: set(want.split()) <= set(title(w).split()))
    return next((w for ok in tests for w in seen if ok(w)), None)


def screens() -> list[tuple[int, int, int, int]]:
    """The free area of each screen without the taskbar: left, top, width, height. The main one first."""
    out: list[tuple[int, int, int, int]] = []

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, wintypes.LPARAM)
    def each(m: int, *_: Any) -> bool:
        i = Info(ctypes.sizeof(Info))
        _user().GetMonitorInfoW(wintypes.HANDLE(m), ctypes.byref(i))
        r = i.work
        out.insert(0 if i.flags & 1 else len(out), (r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True
    _user().EnumDisplayMonitors(None, None, each, 0)
    return out


def _frame(hwnd: int) -> wintypes.RECT:
    r = wintypes.RECT()
    _user().GetWindowRect(hwnd, ctypes.byref(r))
    return r


def on_screen(hwnd: int) -> int:
    """The number of the screen that shows most of a window."""
    r, best = _frame(hwnd), (0, 0)
    for i, (x, y, w, h) in enumerate(screens()):
        shown = max(0, min(r.right, x + w) - max(r.left, x)) * max(0, min(r.bottom, y + h) - max(r.top, y))
        best = max(best, (shown, -i))
    return -best[1]


def state(hwnd: int) -> str:
    return "minimised" if _user().IsIconic(hwnd) else "maximised" if _user().IsZoomed(hwnd) else "normal"


def place(hwnd: int, where: str, screen: int | None = None) -> None:
    """Puts a window on the left or right half, or on another screen. Nothing else changes, also not who has the keyboard."""
    u, all_ = _user(), screens()
    was, at = state(hwnd), on_screen(hwnd)
    to = at if screen is None else screen
    if not 0 <= to < len(all_):
        raise ValueError(f"There {'is' if len(all_) == 1 else 'are'} only {len(all_)} screen{'s' * (len(all_) > 1)}.")
    if was != "normal":
        u.ShowWindow(hwnd, 9)
    x, y, w, h = all_[to]
    if where in ("left", "right"):
        r, seen = _frame(hwnd), wintypes.RECT()  # Windows 10 and 11 draw an invisible border around a window
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen), ctypes.sizeof(seen))
        pad = (seen.left - r.left, r.right - seen.right, r.bottom - seen.bottom) if seen.right else (0, 0, 0)
        pad = tuple(p if 0 <= p < 20 else 0 for p in pad)
        half = w // 2
        u.SetWindowPos(hwnd, 0, x + (half if where == "right" else 0) - pad[0], y, half + pad[0] + pad[1], h + pad[2], 0x14)
    else:
        r, (ox, oy, ow, oh) = _frame(hwnd), all_[at]
        cw, ch = min(r.right - r.left, w), min(r.bottom - r.top, h)
        nx, ny = x + min(max(r.left - ox, 0), w - cw), y + min(max(r.top - oy, 0), h - ch)
        u.SetWindowPos(hwnd, 0, nx, ny, cw, ch, 0x14)
        if was == "maximised":
            u.ShowWindow(hwnd, 3)


# Programs people talk to, or talk to others through. Games and recorders keep the microphone open all the time, so they do not count.
TALKED_TO = {"claude": "Claude", "chatgpt": "ChatGPT", "codex": "Codex", "speechruntime": "Voice typing", "textinputhost": "Voice typing", "voiceaccess": "Voice access", "natspeak": "Dragon", "wispr flow": "Wispr Flow",
             "wisprflow": "Wispr Flow", "superwhisper": "Superwhisper", "cursor": "Cursor", "code": "VS Code", "antigravity": "Antigravity", "copilot": "Copilot", "chrome": "Chrome", "msedge": "Edge",
             "firefox": "Firefox", "brave": "Brave", "opera": "Opera", "discord": "Discord", "teams": "Teams", "ms-teams": "Teams", "msteams": "Teams", "zoom": "Zoom", "slack": "Slack", "skype": "Skype", "webex": "Webex", "whatsapp": "WhatsApp", "telegram": "Telegram"}
_mic: tuple[float, str] = (0.0, "")


def also_listening() -> str:
    """Which other program uses the microphone right now to talk with somebody. Windows notes this for its privacy page."""
    global _mic
    if not ON_WINDOWS or time.monotonic() - _mic[0] < 0.7:
        return _mic[1]
    import winreg
    base, found = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone", ""

    def using(path: str) -> list[str]:
        out = []
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    name = winreg.EnumKey(k, i)
                    try:
                        with winreg.OpenKey(k, name) as one:
                            if winreg.QueryValueEx(one, "LastUsedTimeStart")[0] and not winreg.QueryValueEx(one, "LastUsedTimeStop")[0]:
                                out.append(name)
                    except OSError:
                        pass
        except OSError:
            pass
        return out
    names = [(n.rsplit("#", 1)[-1].lower().removesuffix(".exe"), n) for n in using(base + r"\NonPackaged")] + [(re.split(r"[._]", n.split("_")[0])[-1].lower(), n) for n in using(base)]
    names = [(TALKED_TO[s], n) for s, n in names if s in TALKED_TO]
    if names:  # a program that crashed can stay in the list
        import psutil
        run = {(p.info["exe"] or "").lower() for p in psutil.process_iter(["exe"])}
        found = next((nice for nice, n in names if (n.replace("#", "\\").lower() in run if "#" in n else any(f"\\{n.split('_')[0].lower()}_" in r for r in run))), "")
    _mic = (time.monotonic(), found)
    return found


def media(what: str) -> None:
    _user().keybd_event(MEDIA[what], 0, 1, 0)
    _user().keybd_event(MEDIA[what], 0, 3, 0)


def button_down() -> bool:
    """Whether the user holds the left mouse button, or pressed it since the last question."""
    left = 0x02 if _user().GetSystemMetrics(23) else 0x01  # mouse buttons can be swapped
    return bool(_user().GetAsyncKeyState(left) & 0x8001)


def captured() -> bool:
    """True when the mouse pointer is hidden, as in games where the mouse turns the camera."""
    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("cursor", ctypes.c_void_p), ("at", wintypes.POINT)]
    i = Info(ctypes.sizeof(Info))
    return os.name == "nt" and bool(_user().GetCursorInfo(ctypes.byref(i))) and i.flags == 0


def lock() -> None:
    _user().LockWorkStation()


def output() -> dict[str, Any]:
    """Where sound comes out right now: its name, and whether it is headphones or a headset."""
    comtypes = com()
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    i, p = ctypes.c_int, ctypes.POINTER

    class Key(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint)]

    class Value(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("n", ctypes.c_void_p), ("m", ctypes.c_void_p)]

    class Store(IUnknown):
        _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
        _methods_ = [COMMETHOD([], HRESULT, "a", (["out"], p(ctypes.c_uint))), COMMETHOD([], HRESULT, "b", (["in"], ctypes.c_uint), (["in"], p(Key))),
                     COMMETHOD([], HRESULT, "Get", (["in"], p(Key)), (["in"], p(Value)))]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "a", (["in"], p(GUID)), (["in"], ctypes.c_uint), (["in"], ctypes.c_void_p), (["in"], ctypes.c_void_p)),
                     COMMETHOD([], HRESULT, "Open", (["in"], ctypes.c_uint), (["out"], p(p(Store))))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "a", (["in"], i), (["in"], i), (["in"], ctypes.c_void_p)),
                     COMMETHOD([], HRESULT, "Default", (["in"], i), (["in"], i), (["out"], p(p(Device))))]
    x = s = None
    try:
        x = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_ALL)
        s = x.Default(0, 1).Open(0)
        kind, name = Value(), Value()
        s.Get(ctypes.byref(Key(GUID("{1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E}"), 0)), ctypes.byref(kind))
        s.Get(ctypes.byref(Key(GUID("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)), ctypes.byref(name))
        title = ctypes.wstring_at(name.n) if name.vt == 31 and name.n else ""
        for v in (kind, name):
            ctypes.windll.ole32.PropVariantClear(ctypes.byref(v))
        return {"name": title, "headphones": (kind.vt == 19 and (kind.n or 0) & 0xFFFFFFFF in (3, 5)) or bool(re.search(r"(?i)head(phone|set)|earphone|earbud|airpod|buds\b", title))}
    finally:
        x = s = None  # let go on the thread that made them


def volume(to: int | None = None, by: int = 0, mute: bool | None = None) -> int:
    """Sets the volume in percent and returns it."""
    comtypes = com()
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    f, i, p = ctypes.c_float, ctypes.c_int, ctypes.POINTER
    none = p(GUID)

    class Endpoint(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [COMMETHOD([], HRESULT, "a", (["in"], ctypes.c_void_p)), COMMETHOD([], HRESULT, "b", (["in"], ctypes.c_void_p)),
                     COMMETHOD([], HRESULT, "c", (["out"], p(ctypes.c_uint))), COMMETHOD([], HRESULT, "d", (["in"], f), (["in"], none)),
                     COMMETHOD([], HRESULT, "Set", (["in"], f), (["in"], none)), COMMETHOD([], HRESULT, "e", (["out"], p(f))),
                     COMMETHOD([], HRESULT, "Get", (["out"], p(f))),
                     *(COMMETHOD([], HRESULT, f"g{n}", (["in"], ctypes.c_uint), (["in"], f), (["in"], none)) for n in range(2)),
                     *(COMMETHOD([], HRESULT, f"h{n}", (["in"], ctypes.c_uint), (["out"], p(f))) for n in range(2)),
                     COMMETHOD([], HRESULT, "Mute", (["in"], i), (["in"], none))]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], p(GUID)), (["in"], ctypes.c_uint), (["in"], ctypes.c_void_p), (["out"], p(p(Endpoint))))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "a", (["in"], i), (["in"], i), (["in"], ctypes.c_void_p)),
                     COMMETHOD([], HRESULT, "Default", (["in"], i), (["in"], i), (["out"], p(p(Device))))]
    x = v = None
    try:
        x = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_ALL)
        v = x.Default(0, 1).Activate(ctypes.byref(Endpoint._iid_), comtypes.CLSCTX_ALL, None)
        if to is not None or by:
            v.Set(max(0.0, min(1.0, to / 100 if to is not None else v.Get() + by / 100)), None)
        if mute is not None:
            v.Mute(int(mute), None)
        elif to or by > 0:
            v.Mute(0, None)
        return round(v.Get() * 100)
    finally:
        x = v = None  # let go on the thread that made them
