"""Boucle de lecture en arrière-plan : capture -> OCR -> position -> chunk confirmé."""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from .parser import Position


@dataclass
class Confirmer:
    """Évite d'enregistrer des chunks à cause d'une erreur de lecture : il faut lire le même
    chunk plusieurs fois d'affilée (et une fois de plus après un grand saut, ex. /home)."""
    needed: int = 2
    far_jump: int = 12
    current: Optional[tuple[int, int]] = None
    _cand: Optional[tuple[int, int]] = None
    _count: int = 0

    def feed(self, chunk: Optional[tuple[int, int]]) -> Optional[tuple[int, int]]:
        """Renvoie le chunk quand il vient d'être confirmé (ou reconfirmé), sinon None."""
        if chunk is None:
            return None
        if chunk == self._cand:
            self._count += 1
        else:
            self._cand, self._count = chunk, 1
        need = max(1, self.needed)
        if self.current is not None:
            dist = max(abs(chunk[0] - self.current[0]), abs(chunk[1] - self.current[1]))
            if dist > self.far_jump:
                need += 1
        if self._count >= need:
            self.current = chunk
            return chunk
        return None


@dataclass
class Reading:
    ok: bool
    text: str = ""
    pos: Optional[Position] = None
    confirmed: Optional[tuple[int, int]] = None
    error: str = ""
    at: float = field(default_factory=time.time)


class TrackerThread(threading.Thread):
    def __init__(self, get_settings, engine):
        """get_settings() -> dict(region, interval_ms, confirm_reads, text_filter)."""
        super().__init__(daemon=True)
        self.get_settings = get_settings
        self.engine = engine
        self.out: "queue.Queue[Reading]" = queue.Queue()
        self.paused = threading.Event()
        self._stop = threading.Event()
        self.confirmer = Confirmer()

    def stop(self):
        self._stop.set()

    def run(self):
        from . import ocr
        grabber = None
        try:
            grabber = ocr.Grabber()
        except Exception as e:
            self.out.put(Reading(ok=False, error=f"Capture d'écran impossible : {e}"))
            return
        try:
            while not self._stop.is_set():
                s = self.get_settings()
                t0 = time.time()
                from .winutil import game_active
                if not self.paused.is_set() and game_active():
                    try:
                        img = grabber.grab(s["region"])
                        text, _, pos = ocr.read_image(self.engine, img, s.get("text_filter", "auto"))
                        self.confirmer.needed = int(s.get("confirm_reads", 2))
                        conf = self.confirmer.feed(pos.chunk if pos else None)
                        self.out.put(Reading(ok=pos is not None, text=text, pos=pos, confirmed=conf))
                    except Exception as e:
                        self.out.put(Reading(ok=False, error=str(e)))
                wait = max(0.05, s.get("interval_ms", 700) / 1000 - (time.time() - t0))
                self._stop.wait(wait)
        finally:
            grabber.close()
