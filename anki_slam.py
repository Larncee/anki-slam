#!/usr/bin/env python3
"""Anki Slam - every so often, drag yourself into Anki for a flashcard, then go back.

Requires Anki to be running with the AnkiConnect add-on (code 2055492159).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import ttk

APP_NAME = "Anki Slam"
ANY_DECK = "(Any deck with cards due)"
ANKI_ERROR_HINT = "Can't reach Anki. Make sure Anki is open and the AnkiConnect add-on is installed."

DEFAULTS = {
    "interval_minutes": 10,
    "cards_per_slam": 1,
    "deck": "",
    "keep_anki_in_front": True,
    "play_sounds": True,
    "require_correct": True,
    "block_keys": True,
    "tension_music": True,
    "ankiconnect_url": "http://127.0.0.1:8765",
}


# --------------------------------------------------------------------------- config

def config_path():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "AnkiSlam", "config.json")


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(config_path(), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    path = config_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


# --------------------------------------------------------------------------- sounds

SOUND_NAMES = ("slam", "wrong", "angry", "done", "tension", "tension_fast")
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".m4a", ".flac", ".wma")
CUSTOM_SOUNDS_HELP = """Put your own sound files in this folder to replace Anki Slam's built-in ones.
Name them after the sound they replace (any of .wav .mp3 .ogg .m4a .flac):

  slam          plays when a slam starts
  wrong         plays when you press Again (with "I have to get it right" on)
  angry         plays when you try to escape and get dragged back
  done          plays when you're released
  tension       loops in the background during a slam (e.g. your own tense music)
  tension_fast  replaces "tension" once you've got one wrong or tried to escape

If you add a "tension" file but no "tension_fast", your tension track just keeps playing.
Changes are picked up at the next slam. On Linux, MP3 needs ffplay or mpv installed.
"""


def resource_path(*parts):
    # PyInstaller unpacks bundled data into sys._MEIPASS.
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def bundled_sounds_dir():
    return resource_path("sounds")


def custom_sounds_dir():
    return os.path.join(os.path.dirname(config_path()), "sounds")


def find_sounds():
    """Maps each sound name to a file, preferring the user's own files over the built-in ones."""
    def first(folder, name):
        for ext in SOUND_EXTS:
            path = os.path.join(folder, name + ext)
            if os.path.isfile(path):
                return path
        return None

    custom, bundled = custom_sounds_dir(), bundled_sounds_dir()
    sounds = {name: first(custom, name) or first(bundled, name) for name in SOUND_NAMES}
    if first(custom, "tension") and not first(custom, "tension_fast"):
        sounds["tension_fast"] = sounds["tension"]
    return sounds


class WindowsSoundPlayer:
    """Plays through MCI, which can mix several sounds at once and handles WAV, MP3 and WMA."""

    def __init__(self):
        import ctypes
        self.ctypes = ctypes
        self.mci = ctypes.windll.winmm.mciSendStringW
        self.mci.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        self.count = 0
        self.oneshots = []
        self.loop_alias = None
        self.loop_path = None

    def _open(self, path):
        if not path:
            return None
        self.count += 1
        alias = f"snd{self.count}"
        if self.mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, None) != 0:
            return None
        return alias

    def play(self, path):
        alias = self._open(path)
        if alias:
            self.mci(f"play {alias}", None, 0, None)
            self.oneshots.append(alias)

    def loop(self, path):
        if path == self.loop_path:
            return
        self.stop_loop()
        self.loop_alias = self._open(path)
        if self.loop_alias:
            self.loop_path = path
            self.mci(f"play {self.loop_alias} repeat", None, 0, None)

    def stop_loop(self):
        if self.loop_alias:
            self.mci(f"close {self.loop_alias}", None, 0, None)
        self.loop_alias = self.loop_path = None

    def tick(self):
        # Close one-shots that have finished playing.
        buf = self.ctypes.create_unicode_buffer(32)
        for alias in list(self.oneshots):
            self.mci(f"status {alias} mode", buf, 32, None)
            if buf.value != "playing":
                self.mci(f"close {alias}", None, 0, None)
                self.oneshots.remove(alias)

    def close(self):
        self.mci("close all", None, 0, None)


class ProcessSoundPlayer:
    """Plays by launching a command-line player (afplay on macOS)."""

    def __init__(self):
        if sys.platform == "darwin":
            candidates = [["afplay"]]
        else:
            candidates = [["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"],
                          ["mpv", "--no-video", "--really-quiet"], ["paplay"], ["pw-play"], ["aplay", "-q"]]
        self.cmd = next((c for c in candidates if shutil.which(c[0])), None)
        self.loop_path = None
        self.loop_proc = None

    def _start(self, path):
        if not (self.cmd and path):
            return None
        try:
            return subprocess.Popen(self.cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return None

    def play(self, path):
        self._start(path)

    def loop(self, path):
        if path == self.loop_path:
            return
        self.stop_loop()
        self.loop_path = path
        self.loop_proc = self._start(path)

    def stop_loop(self):
        if self.loop_proc and self.loop_proc.poll() is None:
            self.loop_proc.terminate()
        self.loop_proc = self.loop_path = None

    def tick(self):
        # These players can't loop by themselves, so restart the loop whenever it ends.
        if self.loop_path and (self.loop_proc is None or self.loop_proc.poll() is not None):
            self.loop_proc = self._start(self.loop_path)

    def close(self):
        self.stop_loop()


def open_folder(path):
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])


# --------------------------------------------------------------------------- AnkiConnect

class AnkiError(Exception):
    pass


class AnkiConnect:
    def __init__(self, url):
        self.url = url
        # Ignore any system proxy settings - we only ever talk to localhost.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, action, **params):
        payload = json.dumps({"action": action, "version": 6, "params": params}).encode()
        req = urllib.request.Request(self.url, payload, {"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=3) as resp:
                reply = json.load(resp)
        except Exception as e:
            raise AnkiError(ANKI_ERROR_HINT) from e
        if reply.get("error"):
            raise AnkiError(f"Anki said: {reply['error']}")
        return reply.get("result")


# --------------------------------------------------------------------------- window control

def run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class WindowsControl:
    """Uses the Win32 API directly via ctypes."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u.GetForegroundWindow.restype = w.HWND
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.BringWindowToTop.argtypes = [w.HWND]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.IsIconic.argtypes = [w.HWND]
        u.IsWindow.argtypes = [w.HWND]
        u.IsWindowVisible.argtypes = [w.HWND]
        u.GetWindow.argtypes = [w.HWND, w.UINT]
        u.GetWindow.restype = w.HWND
        u.GetWindowTextLengthW.argtypes = [w.HWND]
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
        u.keybd_event.argtypes = [w.BYTE, w.BYTE, w.DWORD, ctypes.c_size_t]
        self.EnumProc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumWindows.argtypes = [self.EnumProc, w.LPARAM]
        self.u, self.ctypes, self.w = u, ctypes, w

    def warning(self):
        return None

    def _pid(self, hwnd):
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, self.ctypes.byref(pid))
        return pid.value

    def _title(self, hwnd):
        n = self.u.GetWindowTextLengthW(hwnd)
        buf = self.ctypes.create_unicode_buffer(n + 1)
        self.u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _find_anki(self):
        found = []

        def cb(hwnd, _):
            # Anki's main window is an un-owned, visible window titled "Anki" or "<profile> - Anki".
            if self.u.IsWindowVisible(hwnd) and not self.u.GetWindow(hwnd, 4):  # 4 = GW_OWNER
                title = self._title(hwnd)
                if title == "Anki" or title.endswith(" - Anki"):
                    found.append(hwnd)
                    return False
            return True

        self.u.EnumWindows(self.EnumProc(cb), 0)
        return found[0] if found else None

    def foreground(self):
        return self.u.GetForegroundWindow()

    def activate(self, hwnd):
        u = self.u
        if not hwnd or not u.IsWindow(hwnd):
            return False
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, 9)  # SW_RESTORE
        fg = u.GetForegroundWindow()
        if fg == hwnd:
            return True
        # Windows blocks background apps from stealing focus; borrowing the input
        # queue of the current foreground thread gets around that.
        me = self.kernel32.GetCurrentThreadId()
        other = u.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(other and other != me and u.AttachThreadInput(me, other, True))
        try:
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u.AttachThreadInput(me, other, False)
        if u.GetForegroundWindow() != hwnd:
            # Fallback: a synthetic Alt tap also unlocks SetForegroundWindow.
            u.keybd_event(0x12, 0, 0, 0)
            u.keybd_event(0x12, 0, 2, 0)
            u.SetForegroundWindow(hwnd)
        return u.GetForegroundWindow() == hwnd

    def raise_anki(self):
        return self.activate(self._find_anki())

    def anki_pid(self):
        anki = self._find_anki()
        return self._pid(anki) if anki else 0

    def anki_focused(self):
        anki = self._find_anki()
        fg = self.foreground()
        return bool(anki and fg and self._pid(fg) == self._pid(anki))

    def self_focused(self):
        fg = self.foreground()
        return bool(fg and self._pid(fg) == os.getpid())


class MacControl:
    """Uses lsappinfo/open, which need no extra permissions."""

    def warning(self):
        return None

    def _front(self):
        asn = run(["lsappinfo", "front"]).strip()
        if not asn:
            return None
        info = run(["lsappinfo", "info", asn])
        name = re.search(r'^"([^"]*)"', info, re.M)
        bundle = re.search(r'bundleID="([^"]*)"', info)
        pid = re.search(r"\bpid\s*=\s*(\d+)", info)
        return {
            "name": name.group(1) if name else "",
            "bundle": bundle.group(1) if bundle else "",
            "pid": int(pid.group(1)) if pid else 0,
        }

    def foreground(self):
        return self._front()

    def activate(self, app):
        if not app:
            return False
        if app["bundle"]:
            run(["open", "-b", app["bundle"]])
        elif app["pid"]:
            run(["osascript", "-e",
                 'tell application "System Events" to set frontmost of '
                 f'(first process whose unix id is {app["pid"]}) to true'])
        return True

    def raise_anki(self):
        run(["open", "-a", "Anki"])
        return True

    def anki_focused(self):
        front = self._front()
        return bool(front and front["name"] == "Anki")

    def self_focused(self):
        front = self._front()
        return bool(front and front["pid"] == os.getpid())


class LinuxControl:
    """Uses xdotool (preferred) or wmctrl + xprop. X11 only."""

    def __init__(self):
        self.xdotool = shutil.which("xdotool")
        self.wmctrl = shutil.which("wmctrl")
        self.xprop = shutil.which("xprop")

    def warning(self):
        if not self.xdotool and not (self.wmctrl and self.xprop):
            return "Install 'xdotool' so Anki Slam can switch windows (e.g. sudo apt install xdotool)."
        return None

    def _anki_windows(self):
        if self.xdotool:
            return [int(x) for x in run([self.xdotool, "search", "--class", "^anki$"]).split() if x.isdigit()]
        if self.wmctrl:
            ids = []
            for line in run([self.wmctrl, "-lx"]).splitlines():
                parts = line.split(None, 3)
                if len(parts) >= 3 and "anki" in parts[2].lower().split("."):
                    ids.append(int(parts[0], 16))
            return ids
        return []

    def foreground(self):
        if self.xdotool:
            out = run([self.xdotool, "getactivewindow"]).strip()
            return int(out) if out.isdigit() else None
        if self.xprop:
            m = re.search(r"window id # (0x[0-9a-fA-F]+)", run([self.xprop, "-root", "_NET_ACTIVE_WINDOW"]))
            return int(m.group(1), 16) if m else None
        return None

    def activate(self, wid):
        if not wid:
            return False
        if self.xdotool:
            return subprocess.call([self.xdotool, "windowactivate", str(wid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
        if self.wmctrl:
            return subprocess.call([self.wmctrl, "-i", "-a", hex(wid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
        return False

    def raise_anki(self):
        if self.xdotool:
            visible = run([self.xdotool, "search", "--onlyvisible", "--class", "^anki$"]).split()
            return any(self.activate(int(w)) for w in reversed(visible) if w.isdigit())
        if self.wmctrl:
            return subprocess.call([self.wmctrl, "-x", "-a", "anki"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
        return False

    def anki_focused(self):
        fg = self.foreground()
        return fg is not None and fg in self._anki_windows()

    def self_focused(self):
        fg = self.foreground()
        if fg is None or not self.xdotool:
            return False
        return run([self.xdotool, "getwindowpid", str(fg)]).strip() == str(os.getpid())


def make_window_control():
    if sys.platform == "win32":
        return WindowsControl()
    if sys.platform == "darwin":
        return MacControl()
    return LinuxControl()


class WindowsKeyBlocker:
    """While active, swallows every key press except Space and 1-4 when Anki is in front.

    Uses a low-level keyboard hook on its own thread, installed only for the duration
    of a slam so it costs nothing while you're gaming. Key releases are always let
    through so keys held down when the slam hit don't get stuck.
    """

    ALLOWED = {0x20, 0x31, 0x32, 0x33, 0x34, 0x61, 0x62, 0x63, 0x64}  # Space, 1-4, numpad 1-4

    def __init__(self):
        self.thread_id = 0
        self.thread = None
        self.installed = False

    def start(self, anki_pid):
        """Returns True if keys are now being blocked."""
        if self.thread or not anki_pid:
            return self.installed
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(anki_pid, ready), daemon=True)
        self.thread.start()
        ready.wait(2)
        return self.installed

    def stop(self):
        if self.thread:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(2)
            self.thread = None

    def _run(self, anki_pid, ready):
        import ctypes
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD),
                        ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD]
        u.SetWindowsHookExW.restype = w.HHOOK
        u.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
        u.CallNextHookEx.restype = LRESULT
        u.UnhookWindowsHookEx.argtypes = [w.HHOOK]
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        k.GetModuleHandleW.restype = w.HMODULE

        def proc(code, wparam, lparam):
            if code == 0 and wparam in (0x0100, 0x0104):  # WM_KEYDOWN, WM_SYSKEYDOWN
                kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not kb.flags & 0x10 and kb.vkCode not in self.ALLOWED:  # 0x10 = injected
                    pid = w.DWORD()
                    u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
                    if pid.value == anki_pid:
                        return 1
            return u.CallNextHookEx(None, code, wparam, lparam)

        callback = HOOKPROC(proc)  # must stay referenced while the hook is installed
        self.thread_id = k.GetCurrentThreadId()
        hook = u.SetWindowsHookExW(13, callback, k.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
        self.installed = bool(hook)
        ready.set()
        msg = w.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        if hook:
            u.UnhookWindowsHookEx(hook)
        self.installed = False


# --------------------------------------------------------------------------- app

class AnkiSlamApp:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.anki = AnkiConnect(self.cfg["ankiconnect_url"])
        self.win = make_window_control()
        self.key_blocker = WindowsKeyBlocker() if sys.platform == "win32" else None
        self.player = WindowsSoundPlayer() if sys.platform == "win32" else ProcessSoundPlayer()
        self.sounds = find_sounds()
        self.running = False
        self.next_at = 0.0
        self.slam = None  # active slam state, or None

        self._build_ui()
        self.refresh_decks(quiet=True)
        self.set_status(self.win.warning() or "Press Start and get back to work. Anki Slam will come for you.")
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.after(500, self.tick)

    # ----- UI

    def _build_ui(self):
        root = self.root
        root.title(APP_NAME)
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")

        ttk.Label(frame, text=APP_NAME, font=("TkDefaultFont", 18, "bold")).grid(row=0, column=0, columnspan=3)
        self.countdown_var = tk.StringVar(value="Paused")
        ttk.Label(frame, textvariable=self.countdown_var, font=("TkDefaultFont", 14)).grid(
            row=1, column=0, columnspan=3, pady=(4, 0))
        self.status_var = tk.StringVar()
        ttk.Label(frame, textvariable=self.status_var, wraplength=340, justify="center").grid(
            row=2, column=0, columnspan=3, pady=(4, 12))

        settings = ttk.LabelFrame(frame, text="Settings", padding=10)
        settings.grid(row=3, column=0, columnspan=3, sticky="ew")

        self.interval_var = tk.StringVar(value=str(self.cfg["interval_minutes"]))
        ttk.Label(settings, text="Slam me every").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(settings, from_=1, to=600, width=6, textvariable=self.interval_var).grid(
            row=0, column=1, sticky="w", padx=6)
        ttk.Label(settings, text="minutes").grid(row=0, column=2, sticky="w")

        self.cards_var = tk.StringVar(value=str(self.cfg["cards_per_slam"]))
        ttk.Label(settings, text="Cards per slam").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Spinbox(settings, from_=1, to=100, width=6, textvariable=self.cards_var).grid(
            row=1, column=1, sticky="w", padx=6)

        self.deck_var = tk.StringVar(value=self.cfg["deck"] or ANY_DECK)
        ttk.Label(settings, text="Deck").grid(row=2, column=0, sticky="w")
        self.deck_box = ttk.Combobox(settings, textvariable=self.deck_var, state="readonly", width=28)
        self.deck_box.grid(row=2, column=1, columnspan=2, sticky="w", padx=6)
        ttk.Button(settings, text="Refresh", width=8, command=self.refresh_decks).grid(row=2, column=3)

        self.front_var = tk.BooleanVar(value=self.cfg["keep_anki_in_front"])
        ttk.Checkbutton(settings, text="Keep pulling me back to Anki until I'm done",
                        variable=self.front_var).grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))

        self.correct_var = tk.BooleanVar(value=self.cfg["require_correct"])
        ttk.Checkbutton(settings, text="I have to get it right ('Again' doesn't count)",
                        variable=self.correct_var).grid(row=4, column=0, columnspan=4, sticky="w")

        self.block_var = tk.BooleanVar(value=self.cfg["block_keys"] and self.key_blocker is not None)
        block_text = "Block every key except Space and 1-4 while in Anki"
        ttk.Checkbutton(settings, text=block_text if self.key_blocker else block_text + " (Windows only)",
                        variable=self.block_var, state="normal" if self.key_blocker else "disabled").grid(
            row=5, column=0, columnspan=4, sticky="w")

        self.sound_var = tk.BooleanVar(value=self.cfg["play_sounds"])
        ttk.Checkbutton(settings, text="Play sounds", variable=self.sound_var).grid(
            row=6, column=0, columnspan=2, sticky="w")
        ttk.Button(settings, text="Sounds folder...", command=self.open_sounds_folder).grid(
            row=6, column=2, columnspan=2, sticky="e")

        self.tension_var = tk.BooleanVar(value=self.cfg["tension_music"])
        ttk.Checkbutton(settings, text="Heartbeat (or your own tense music) during slams",
                        variable=self.tension_var).grid(row=7, column=0, columnspan=4, sticky="w")

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=3, pady=(12, 0))
        self.start_btn = ttk.Button(buttons, text="Start", command=self.toggle_running)
        self.start_btn.grid(row=0, column=0, padx=4)
        self.slam_btn = ttk.Button(buttons, text="Slam now", command=self.start_slam)
        self.slam_btn.grid(row=0, column=1, padx=4)
        self.giveup_btn = ttk.Button(buttons, text="Let me off", command=self.give_up, state="disabled")
        self.giveup_btn.grid(row=0, column=2, padx=4)

    def set_status(self, text):
        self.status_var.set(text)

    def read_settings(self):
        def num(text, default, cast):
            try:
                return max(1, cast(text))
            except ValueError:
                return default

        self.cfg["interval_minutes"] = num(self.interval_var.get(), self.cfg["interval_minutes"], float)
        self.cfg["cards_per_slam"] = num(self.cards_var.get(), self.cfg["cards_per_slam"], int)
        deck = self.deck_var.get()
        self.cfg["deck"] = "" if deck == ANY_DECK else deck
        self.cfg["keep_anki_in_front"] = bool(self.front_var.get())
        self.cfg["require_correct"] = bool(self.correct_var.get())
        if self.key_blocker:
            self.cfg["block_keys"] = bool(self.block_var.get())
        self.cfg["play_sounds"] = bool(self.sound_var.get())
        self.cfg["tension_music"] = bool(self.tension_var.get())
        save_config(self.cfg)

    def play(self, name):
        if self.cfg["play_sounds"]:
            self.player.play(self.sounds.get(name))

    def set_tension(self, panic):
        if self.cfg["play_sounds"] and self.cfg["tension_music"]:
            self.player.loop(self.sounds.get("tension_fast" if panic else "tension"))

    def open_sounds_folder(self):
        folder = custom_sounds_dir()
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "HOW TO USE.txt"), "w", encoding="utf-8") as f:
                f.write(CUSTOM_SOUNDS_HELP)
            open_folder(folder)
        except OSError as e:
            self.set_status(f"Couldn't open the sounds folder: {e}")

    def refresh_decks(self, quiet=False):
        try:
            names = sorted(self.anki.call("deckNames"))
        except AnkiError as e:
            if not quiet:
                self.set_status(str(e))
            names = []
        self.deck_box["values"] = [ANY_DECK] + names
        if not quiet and names:
            self.set_status(f"Found {len(names)} deck(s).")

    # ----- scheduling

    def toggle_running(self):
        self.read_settings()
        self.running = not self.running
        self.start_btn.config(text="Pause" if self.running else "Start")
        if self.running:
            self.schedule_next()
            self.set_status("Running. Get back to work!")
        else:
            self.set_status("Paused.")

    def schedule_next(self, retry=False):
        delay = 60 if retry else self.cfg["interval_minutes"] * 60
        self.next_at = time.monotonic() + delay

    def tick(self):
        try:
            if self.slam:
                self.check_slam()
            elif self.running and time.monotonic() >= self.next_at:
                self.start_slam()
            self.update_countdown()
            self.player.tick()
        finally:
            self.root.after(500, self.tick)

    def update_countdown(self):
        if self.slam:
            self.countdown_var.set("SLAM!")
        elif self.running:
            left = max(0, int(self.next_at - time.monotonic()))
            self.countdown_var.set(f"Next slam in {left // 60}:{left % 60:02d}")
        else:
            self.countdown_var.set("Paused")

    # ----- slams

    def due_counts(self, names):
        stats = self.anki.call("getDeckStats", decks=names) or {}
        return {s["name"]: s["new_count"] + s["learn_count"] + s["review_count"] for s in stats.values()}

    def pick_deck(self):
        """Returns a deck name with cards due, or None."""
        names = sorted(self.anki.call("deckNames"))
        wanted = self.cfg["deck"]
        if wanted:
            if wanted not in names:
                raise AnkiError(f"Deck '{wanted}' doesn't exist any more. Pick another one.")
            return wanted if self.due_counts([wanted]).get(wanted, 0) > 0 else None
        due = self.due_counts(names)
        return next((n for n in names if due.get(n, 0) > 0), None)

    def start_slam(self):
        if self.slam:
            return
        self.read_settings()
        try:
            deck = self.pick_deck()
            if deck is None:
                self.set_status("No cards due right now. Nice work! I'll check again later.")
                self.schedule_next()
                return
            reviewed = self.anki.call("getNumCardsReviewedToday")
            prev = self.win.foreground()
            self.anki.call("guiDeckReview", name=deck)
        except AnkiError as e:
            self.set_status(f"{e} Retrying in a minute.")
            self.schedule_next(retry=True)
            return

        self.slam = {"prev": prev, "deck": deck, "last_count": reviewed, "started_ms": int(time.time() * 1000),
                     "seen": 0, "done": 0, "wrong": 0, "last_raise": 0.0}
        self.giveup_btn.config(state="normal")
        self.slam_btn.config(state="disabled")
        self.sounds = find_sounds()  # pick up any custom sounds added since last time
        self.play("slam")
        self.set_tension(panic=False)
        self.bring_anki_forward()
        if self.key_blocker and self.cfg["block_keys"]:
            self.slam["keys_failed"] = not self.key_blocker.start(self.win.anki_pid())
        self.show_progress()

    def bring_anki_forward(self):
        self.slam["last_raise"] = time.monotonic()
        self.win.raise_anki()

    def show_progress(self):
        s = self.slam
        left = self.cfg["cards_per_slam"] - s["done"]
        verb = "Get" if self.cfg["require_correct"] else "Answer"
        text = f"Slam! {verb} {left} more card(s) {'right ' if verb == 'Get' else ''}in '{s['deck']}'."
        if s["wrong"]:
            text += f"\nWrong so far: {s['wrong']}"
        if s.get("keys_failed"):
            text += "\n(Couldn't block keys this time.)"
        self.set_status(text)

    def answers_since(self, since_ms):
        """Button numbers (1 = Again ... 4 = Easy) pressed since since_ms, oldest first."""
        cards = self.anki.call("findCards", query="rated:1")
        if not cards:
            return []
        reviews = self.anki.call("getReviewsOfCards", cards=cards) or {}
        found = sorted((r["id"], r["ease"]) for revs in reviews.values() for r in revs if r["id"] >= since_ms)
        return [ease for _, ease in found]

    def check_slam(self):
        s = self.slam
        try:
            count = self.anki.call("getNumCardsReviewedToday")
            if count != s["last_count"]:
                s["last_count"] = count
                answers = self.answers_since(s["started_ms"])
                wrong_now = False
                for ease in answers[s["seen"]:]:
                    if ease == 1 and self.cfg["require_correct"]:
                        s["wrong"] += 1
                        wrong_now = True
                    else:
                        s["done"] += 1
                s["seen"] = len(answers)
                if s["done"] < self.cfg["cards_per_slam"]:
                    if self.due_counts([s["deck"]]).get(s["deck"], 0) == 0:
                        self.finish_slam("You've cleared the deck! Back to what you were doing.")
                        return
                    if wrong_now:
                        self.play("wrong")
                        self.set_tension(panic=True)
        except AnkiError:
            self.finish_slam("Lost contact with Anki, so you're off the hook.")
            return

        if s["done"] >= self.cfg["cards_per_slam"]:
            self.play("done")
            self.finish_slam("Done! Back to what you were doing.")
            return
        self.show_progress()
        if (self.cfg["keep_anki_in_front"]
                and time.monotonic() - s["last_raise"] > 1.5
                and not self.win.anki_focused()
                and not self.win.self_focused()):
            self.play("angry")
            self.set_tension(panic=True)
            self.bring_anki_forward()

    def finish_slam(self, message):
        prev = self.slam["prev"]
        self.slam = None
        self.player.stop_loop()
        if self.key_blocker:
            self.key_blocker.stop()  # before switching back, so the game gets its keys again
        self.giveup_btn.config(state="disabled")
        self.slam_btn.config(state="normal")
        self.win.activate(prev)
        if self.running:
            self.schedule_next()
        self.set_status(message)

    def give_up(self):
        if self.slam:
            self.finish_slam("Let off the hook this time...")

    def quit(self):
        if self.key_blocker:
            self.key_blocker.stop()
        self.player.close()
        self.read_settings()
        self.root.destroy()


def main():
    root = tk.Tk(className="AnkiSlam")
    try:
        root.iconphoto(True, tk.PhotoImage(file=resource_path("assets", "logo.png")))
    except tk.TclError:
        pass
    AnkiSlamApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
