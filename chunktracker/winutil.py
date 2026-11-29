"""Petites fonctions Windows (via ctypes, sans hook ni injection)."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time

IS_WIN = sys.platform == "win32"

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32


def set_dpi_aware() -> None:
    """Pour que les coordonnées de capture correspondent aux vrais pixels de l'écran."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- uniquement sur Paladium

GAME = {"enabled": True, "title": "Paladium - "}
_cache = {"t": 0.0, "v": True}
_lock = threading.Lock()


def configure_game(enabled: bool, title: str) -> None:
    GAME["enabled"] = bool(enabled)
    GAME["title"] = title if (title or "").strip() else "Paladium - "
    _cache["t"] = 0.0


def foreground_window() -> tuple[str, int]:
    """(titre, pid) de la fenêtre au premier plan.

    Le pid est lu en premier : si la fenêtre est à nous, on ne lit pas son titre. GetWindowTextW
    sur une de nos propres fenêtres, depuis un autre thread, attend que la fenêtre principale
    réponde, et pouvait bloquer l'app (« ne répond plus »). InternalGetWindowText n'envoie aucun
    message, il ne peut pas bloquer."""
    if not IS_WIN:
        return "", 0
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return "", pid.value
    buf = ctypes.create_unicode_buffer(512)
    user32.InternalGetWindowText(hwnd, buf, 512)
    return buf.value, pid.value


def title_matches(title: str, pid: int, keyword: str, own_pid: int) -> bool:
    """Vrai si la fenêtre est celle du jeu (et pas une fenêtre de cette app, « Paladium Outils »)."""
    t, k = title.strip().lower(), keyword.strip().lower()
    if not t or pid == own_pid:
        return False
    if "launcher" in t or "luncher" in t:   # « Paladium Games Launcher » n'est pas le jeu
        return False
    return t.startswith(k) if k.endswith("-") else k in t


def game_active() -> bool:
    """La fenêtre de Paladium est-elle au premier plan ? (toujours vrai si l'option est coupée
    ou hors Windows). Résultat gardé 150 ms : appelable souvent, depuis n'importe quel thread.
    Aucun verrou n'est gardé pendant les appels Windows (sinon risque de blocage entre threads)."""
    if not GAME["enabled"] or not IS_WIN:
        return True
    now = time.monotonic()
    with _lock:
        if now - _cache["t"] <= 0.15:
            return _cache["v"]
    try:
        title, pid = foreground_window()
        v = title_matches(title, pid, GAME["title"], os.getpid())
    except Exception:
        v = True
    with _lock:
        _cache["v"], _cache["t"] = v, now
    return v


GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


def make_click_through(tk_window) -> None:
    """La fenêtre laisse passer les clics de souris vers le jeu et ne prend jamais le focus."""
    if not IS_WIN:
        return
    tk_window.update_idletasks()
    hwnd = user32.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
    get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_ = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get.restype = ctypes.c_ssize_t
    set_.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    style = get(hwnd, GWL_EXSTYLE)
    set_(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
         | WS_EX_NOACTIVATE | WS_EX_TOPMOST)


# ---------------------------------------------------------------- touches globales

VK = {f"F{i}": 0x6F + i for i in range(1, 25)}
VK.update({"INSERT": 0x2D, "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
           "PAUSE": 0x13, "SCROLLLOCK": 0x91})
VK.update({f"NUM{i}": 0x60 + i for i in range(10)})
VK.update({chr(c): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({str(i): 0x30 + i for i in range(10)})
MODS = {"ALT": 0x1, "CTRL": 0x2, "SHIFT": 0x4, "WIN": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'Ctrl+Shift+F6' -> (modificateurs, code touche)."""
    parts = [p.strip().upper() for p in text.replace("-", "+").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for p in parts[:-1]:
        if p not in MODS:
            return None
        mods |= MODS[p]
    vk = VK.get(parts[-1])
    return (mods, vk) if vk else None


class HotkeyThread(threading.Thread):
    """Raccourcis globaux via RegisterHotKey : Windows nous prévient quand la touche est
    pressée, sans espionner le clavier. Les événements arrivent dans `events` (une queue)."""

    def __init__(self, bindings: dict[str, str]):
        super().__init__(daemon=True)
        self.bindings = bindings
        self.events: "queue.Queue[str]" = queue.Queue()
        self.failed: list[str] = []
        self._tid = None
        self._ready = threading.Event()

    def run(self):
        """Les touches ne sont réservées que quand Paladium est au premier plan : dans les
        autres applis, elles gardent leur fonction normale."""
        if not IS_WIN:
            self._ready.set()
            return
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        combos = {i: (action, combo) for i, (action, combo) in enumerate(self.bindings.items(), start=1)}
        ids: dict[int, str] = {}

        def register():
            failed = []
            for i, (action, combo) in combos.items():
                hk = parse_hotkey(combo or "")
                if hk and user32.RegisterHotKey(None, i, hk[0] | MOD_NOREPEAT, hk[1]):
                    ids[i] = action
                elif combo:
                    failed.append(f"{action} ({combo})")
            self.failed = failed

        def unregister():
            for i in list(ids):
                user32.UnregisterHotKey(None, i)
            ids.clear()

        active = game_active()
        if active:
            register()
        else:  # vérifie quand même que les touches sont valides / libres
            register()
            unregister()
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while True:
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE
                    if msg.message == 0x0012:  # WM_QUIT
                        return
                    if msg.message == WM_HOTKEY and msg.wParam in ids and game_active():
                        self.events.put(ids[msg.wParam])
                now = game_active()
                if now != active:
                    active = now
                    register() if active else unregister()
                time.sleep(0.05)
        finally:
            unregister()

    def wait_ready(self, timeout=2.0):
        self._ready.wait(timeout)

    def stop(self):
        if IS_WIN and self._tid:
            user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
