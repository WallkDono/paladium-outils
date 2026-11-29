"""Journal d'erreurs : donnees/journal.txt. Si la fenêtre ne répond plus pendant plusieurs
secondes, on y écrit ce que fait chaque partie de l'app, pour pouvoir corriger le problème."""
from __future__ import annotations

import datetime as dt
import sys
import threading
import time
import traceback
from pathlib import Path

_path: Path | None = None


def setup(folder: Path) -> Path:
    global _path
    folder.mkdir(parents=True, exist_ok=True)
    _path = folder / "journal.txt"
    try:   # garde le fichier petit
        if _path.exists() and _path.stat().st_size > 500_000:
            _path.write_text("", encoding="utf-8")
    except OSError:
        pass
    return _path


def write(title: str, body: str = "") -> None:
    if _path is None:
        return
    try:
        with _path.open("a", encoding="utf-8") as f:
            f.write(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S} — {title}\n{body}\n")
    except OSError:
        pass


def exception(title: str, exc_type, exc, tb) -> None:
    write(title, "".join(traceback.format_exception(exc_type, exc, tb)))


def all_threads() -> str:
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        out.append(f"--- thread {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(out)


class Watchdog(threading.Thread):
    """La fenêtre principale « tape » toutes les 500 ms ; si elle ne tape plus pendant `limit` s,
    on note l'état de tous les threads dans le journal (une fois par blocage)."""

    def __init__(self, root, version: str, limit: float = 6.0):
        super().__init__(daemon=True, name="watchdog")
        self.root, self.version, self.limit = root, version, limit
        self.beat = time.monotonic()
        self._beat()

    def _beat(self):
        self.beat = time.monotonic()
        try:
            self.root.after(500, self._beat)
        except Exception:
            pass

    def run(self):
        reported = False
        while True:
            time.sleep(1.0)
            late = time.monotonic() - self.beat
            if late > self.limit and not reported:
                write(f"La fenêtre ne répond plus depuis {late:.0f} s (version {self.version})", all_threads())
                reported = True
            elif late < self.limit:
                reported = False
